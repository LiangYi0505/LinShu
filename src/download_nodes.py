"""Pinned model downloads only. No custom proxies or global network settings."""
import json,re,queue,sys,tempfile,threading,time,urllib.request,urllib.error
from urllib.parse import quote
from pathlib import Path

LABEL={'auto':'自动优选','ms':'魔搭 · 国内','mirror':'HF-Mirror','hf':'Hugging Face','gh':'GitHub 原站'}
DOMAINS={'ms':'modelscope.cn','mirror':'hf-mirror.com','hf':'huggingface.co','gh':'github.com'}
HINT={'auto':'按每款模型的可用节点和首包延迟排序。若下载失败，自动尝试其他节点。',
      'ms':'ModelScope 魔搭社区 · 国内模型仓库，下载后校验原始文件。',
      'mirror':'国内镜像 hf-mirror.com · 部分文件可能跳转至原站 CDN。',
      'hf':'Hugging Face 原站 · 按清单锁定的版本下载。',
      'gh':'GitHub 项目与 Releases · 直下文件和仅项目入口分开显示。'}
def supports(r,k):
    if k=='auto':return True
    declared=r.get('sources',['hf','mirror']+(['gh'] if r.get('github') else []))
    return k in DOMAINS and k in declared and (k!='gh' or bool(r.get('github')))

def link(r,k,f):
    if not supports(r,k) or k=='auto':raise ValueError('该节点没有对应权重')
    if k=='gh':
        base=r['github']
        if not base.startswith('https://github.com/') or '/releases/download/' not in base:raise ValueError('GitHub 发布地址无效')
        name=f['name']
    else:
        spec=r.get('source_files',{}).get(k)
        if spec:
            match=next((item for item in spec['files'] if item['local']==f.get('local',f['name'])),None)
            if (not match or match.get('size')!=f.get('size')
                    or (f.get('sha256') and match.get('sha256')!=f['sha256'])
                    or (not f.get('sha256') and (not f.get('blob') or match.get('blob')!=f['blob']))):
                raise ValueError('此来源的文件与目标版本不一致')
            if not (re.fullmatch('[0-9a-f]{40}',spec.get('rev','')) and
                    re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*/[A-Za-z0-9_][A-Za-z0-9_.-]*',spec.get('repo',''))):
                raise ValueError('此来源的仓库或版本无效')
            repo,rev,name=spec['repo'],spec['rev'],match['name']
        elif k=='ms':repo,rev,name=r['repo'],'master',f['name']
        else:repo,rev,name=r['repo'].partition('#')[0],r['rev'],f['name']
        if (not isinstance(name,str) or not name or name.startswith('/') or '\\' in name or
                any(part in ('','.','..') for part in name.split('/'))):
            raise ValueError('模型文件路径无效')
        if k=='ms':base='https://modelscope.cn/models/'+repo+'/resolve/'+rev+'/'
        else:base='https://'+DOMAINS[k]+'/'+repo+'/resolve/'+rev+'/'
    return base+quote(name)

def page(r,k):
    if k=='gh' and not supports(r,k):return r['project']
    if k=='auto' and not supports(r,'hf'):k='gh'
    if k=='gh' and supports(r,k):return r['github'].replace('/download/','/tag/').rstrip('/')
    spec=r.get('source_files',{}).get(k,{})
    repo=spec.get('repo',r['repo']).partition('#')[0]
    if k=='ms':return 'https://modelscope.cn/models/'+repo
    return ('https://hf-mirror.com/' if k=='mirror' else 'https://huggingface.co/')+repo

def probe(r,k):
    """Same GGUF, redirects included. Read 64 bytes at most, never write a model."""
    f=r['files'][0]
    req=urllib.request.Request(link(r,k,f),headers={'Range':'bytes=0-63','User-Agent':'Linshu-Desktop/1.4','Accept-Encoding':'identity'})
    start=time.perf_counter()
    try:
        with urllib.request.urlopen(req,timeout=8) as resp:
            if not resp.geturl().startswith('https://'):return '跳转异常'
            if resp.status==206:
                if resp.getheader('Content-Range','')!='bytes 0-63/'+str(f['size']):return '文件异常'
            elif resp.status!=200 or resp.getheader('Content-Length')!=str(f['size']):return '响应异常'
            prefix=resp.read(64)
            if len(prefix)!=64 or prefix[:4]!=b'GGUF':return '文件异常'
            return max(1,round((time.perf_counter()-start)*1000))
    except urllib.error.HTTPError as ex:
        ex.close()
        return 'HTTP '+str(ex.code)
    except (OSError,TimeoutError) as ex:return '超时' if 'timed out' in str(ex).lower() else '连接失败'
    except Exception:return '响应异常'

class Nodes:
    def __init__(self,root,recipes):
        self.path=Path(root)/'linshu_nodes.json'
        self.sample=next((r for r in recipes if r.get('github')),None)
        self.samples={k:next((r for r in recipes if supports(r,k) and r.get('files') and
                              r['files'][0].get('name','').lower().endswith('.gguf')),None)
                      for k in DOMAINS}
        self.choice='auto'
        self.testing=False
        self.results={}
        self.updated=0
        self.offline=any(arg.startswith('--check') for arg in sys.argv)
        if self.offline:return
        try:
            key=json.loads(self.path.read_bytes())['preferred']
            if key in LABEL:self.choice=key
        except (OSError,KeyError,ValueError,TypeError):pass

    def choose(self,k):
        if k not in LABEL:raise ValueError(k)
        self.choice=k
        if self.offline:return
        with tempfile.NamedTemporaryFile(dir=self.path.parent,delete=False) as f:tmp=Path(f.name)
        try:
            tmp.write_text(json.dumps(dict(preferred=k)),encoding='utf8')
            tmp.replace(self.path)
        finally:tmp.unlink(missing_ok=True)

    def order(self,r=None):
        keys=[k for k in DOMAINS if r is None or supports(r,k)]
        def rank(k):
            ms=self.results.get(k)
            return ms if type(ms)==int else (1000000 if ms is None else 2000000)
        return sorted(keys,key=rank)
    def routes(self,r):
        if self.choice=='auto':return self.order(r)
        if not supports(r,self.choice):raise ValueError('该节点没有对应权重，请选择自动优选。')
        return [self.choice]
    def start(self,app,force=False):
        if self.offline or self.testing or (not force and self.updated and time.monotonic()-self.updated<300):return
        self.testing=True
        self.results={}
        inbox=queue.SimpleQueue()
        def work(k):
            sample=self.samples[k]
            try:result=probe(sample,k) if sample else '没有可测速模型'
            except (KeyError,TypeError,ValueError):result='来源信息无效'
            inbox.put((k,result))
        for key in DOMAINS:threading.Thread(target=work,args=(key,),daemon=True,name='node-'+key).start()
        deadline=time.monotonic()+12
        def poll():
            if app._closing:return
            prev=len(self.results)
            while True:
                try:k,value=inbox.get_nowait()
                except queue.Empty:break
                self.results[k]=value
            if time.monotonic()>=deadline:
                for k in DOMAINS:self.results.setdefault(k,'超时')
            if len(self.results)==len(DOMAINS):
                self.updated=time.monotonic()
                self.testing=False
            else:app.after(110,poll)
            current=app.content_page
            if prev!=len(self.results) and getattr(current,'screen',None)=='market' and not current.busy:
                current.canvas.schedule()
        app.after(90,poll)
