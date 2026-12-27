"""Signed cumulative overlays. No remote modules, runtime definitions or startup requests."""
import sys
import vision
import hashlib,json,re,urllib.request,urllib.error,datetime
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.exceptions import InvalidSignature
import engines as e,downloads as dl,download_nodes as dn,recognize as r,model_search as search
from app_version import REPO
from drawing import catalog as art

BASE=tuple(e.RECIPES)
BUNDLE=(e.ROOT if getattr(sys,'frozen',False) else e.ROOT.parent)/'model-index.json'
PUBLIC='1fd2cb9a118797000fd84c4133644d9e9b254011da43a1103f2b5e20693d1b71'
URL='https://raw.githubusercontent.com/'+REPO+'/main/model-index.json'
LIMIT=2*r.SIZE
DOMAIN=b'LinShu/catalog/1\x00'
REPO_ID=r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,115}'
NEED=set('repo rev original name kind family license project files size model_date ram scale'.split())
ALLOW=NEED|set('github engine_project sources source_files judge_mode judge_lang runtime kv_per_token layers context architecture publisher price_status'.split())
KINDS={r.CHAT:('日常对话','角色扮演','代码编程','推理问答','文本翻译'),r.EMBED:('语义检索',),r.RANK:('结果重排',),
       r.TTS:('语音合成',),r.ASR:('语音识别',),r.JUDGE:search.JUDGE_FAMILIES}
EXT={'.json','.txt','.model','.safetensors','.bin','.onnx','.gguf'}
def canonical(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def pairs(items):
    if len(items)!=len(dict(items)):raise ValueError('目录包含重名字段。')
    return dict(items)
def require(value):
    if not value:raise ValueError('目录格式或模型参数不受支持，请保留当前版本。')
def read_file(path,limit=LIMIT):
    with Path(path).open('rb') as f:raw=f.read(limit+1)
    require(len(raw)<=limit)
    return raw
def valid(v):
    require(isinstance(v,dict) and NEED<=v.keys()<=ALLOW)
    for key in v.keys()-{'ram','layers','scale','size','kv_per_token','context','files','sources','source_files','engine_project'}:
        require(type(v[key]) is str and 0<len(v[key])<=240 and v[key].isprintable())
    require(v['kind'] in KINDS and v['family'] in KINDS[v['kind']])
    if 'price_status' in v:require(v['price_status'] in ('free','paid','subscription','unknown'))
    datetime.date.fromisoformat(v['model_date'])
    sources=v.get('sources',['hf','mirror']+(['gh'] if 'github' in v else []))
    require(type(sources) is list and 0<len(sources)==len(set(sources)) and set(sources)<=dn.DOMAINS.keys())
    require(('gh' in sources)==('github' in v) and ('hf' in sources or sources==['gh']))
    suffix = r'(?:#[A-Za-z0-9._-]+)?' if sources==['gh'] else ''
    if v['kind'] in (r.CHAT,r.EMBED,r.RANK) and sources==['hf','mirror']:
        suffix = r'(?:#(?:Q[345]_K_M|Q3_K_XL|Q8_0))?'
    require(re.fullmatch(REPO_ID+suffix,v['repo']))
    require(re.fullmatch(REPO_ID,v['original']) and re.fullmatch('https://github[.]com/'+REPO_ID,v['project']))
    require(type(v.get('engine_project',False)) is bool)
    if 'github' in v:require(re.fullmatch('https://github[.]com/'+REPO_ID+r'/releases/download/[A-Za-z0-9_][A-Za-z0-9_.-]*/',v['github']))
    require(re.fullmatch(r'[a-f0-9]{40}',v['rev']) or (sources==['gh'] and re.fullmatch(r'v[0-9.]+',v['rev']) and v['github'].endswith('/'+v['rev']+'/')))
    for key in ('ram','size','layers','context','kv_per_token'):
        if key in v:require(type(v[key]) is int and (0 if key=='kv_per_token' else 1)<=v[key]<=(2**40 if key=='size' else 2**28))
    require(type(v['scale']) in (float,int) and 0<v['scale']<100000)
    require(type(v['files']) is list and 1<=len(v['files'])<=64)
    names=set()
    for f in v['files']:
        require(type(f) is dict and {'name','sha256','blob','size'}<=f.keys()<={'name','local','size','sha256','blob'})
        require(type(f['size']) is int and 0<f['size']<=2**40)
        for name in (f['name'],f.get('local',f['name'])):
            require(isinstance(name,str) and len(name)<200 and re.fullmatch('[a-zA-Z0-9_./-]+',name) and not name.startswith('.') and not name.endswith('/'))
            require(r.safe(name).suffix.lower() in EXT)
        name=f.get('local',f['name']).lower()
        require(name not in names and Path(name).suffix==Path(f['name']).suffix.lower())
        names.add(name)
        require(f['blob'] is None or re.fullmatch('[0-9a-f]{40}',f['blob']))
        require((f['sha256'] is None and f['blob'] and f['size']<10*r.SIZE and Path(name).suffix in ('.json','.txt','.model')) or re.fullmatch('[0-9a-f]{64}',f['sha256'] or ''))
    if '#' in v['repo'] and sources!=['gh']:
        # A quant suffix must describe every local shard, not just the first file.
        suffix='-'+v['repo'].split('#')[1].lower()+'.gguf'
        require(all((re.sub(r'-[0-9]{5}-of-[0-9]{5}\.gguf$', '.gguf', n) if len(names)>1 else n).endswith(suffix) for n in names))
    require(sum(f['size'] for f in v['files'])==v['size'])
    source_files=v.get('source_files',{})
    require(type(source_files) is dict and set(source_files)<=set(sources)-{'gh'})
    canonical_files={f.get('local',f['name']):f for f in v['files']}
    for spec in source_files.values():
        require(type(spec) is dict and spec.keys()=={'repo','rev','files'})
        require(type(spec['repo']) is str and re.fullmatch(REPO_ID,spec['repo']))
        require(type(spec['rev']) is str and re.fullmatch(r'[a-f0-9]{40}',spec['rev']))
        require(type(spec['files']) is list and len(spec['files'])==len(canonical_files))
        mapped=set(); remote=set()
        for f in spec['files']:
            require(type(f) is dict and {'local','name','size','sha256'}<=f.keys()<={'local','name','size','sha256','blob'})
            require(type(f['local']) is str and f['local'] in canonical_files and f['local'] not in mapped)
            require(type(f['name']) is str and len(f['name'])<200 and re.fullmatch('[a-zA-Z0-9_./-]+',f['name']))
            require(f['name'] not in remote and Path(f['name']).suffix.lower()==Path(f['local']).suffix.lower())
            remote.add(f['name'])
            require(all(part not in ('','.','..') for part in f['name'].split('/')))
            require(type(f['size']) is int and type(f['sha256']) is str and re.fullmatch('[0-9a-f]{64}',f['sha256']))
            base=canonical_files[f['local']]
            require(f['size']==base['size'])
            # The small tokenizer/config entries in older signed catalogs carry
            # Git blob IDs. Keep the canonical manifest and queued job IDs stable.
            if base['sha256']:
                require(f['sha256']==base['sha256'] and 'blob' not in f)
            else:
                require(base['blob'] and f.get('blob')==base['blob'])
            mapped.add(f['local'])
        require(mapped==set(canonical_files))
    kind=v['kind']
    if kind!=r.JUDGE:require(not {'judge_mode','judge_lang','runtime'}.intersection(v))
    if kind in (r.EMBED,r.RANK,r.CHAT):
        require(v.get('layers') and 'kv_per_token' in v and all(n.endswith('.gguf') for n in names))
        if v['repo']==vision.REPO:
            require(vision.pair(v))
        elif len(names)>1:
            prefix=next(iter(names)).rsplit('-',3)[0]
            require(names=={f'{prefix}-{i+1:05d}-of-{len(names):05d}.gguf' for i in range(len(names))})
    elif kind==r.TTS:require({'config.json','model.safetensors','speech_tokenizer/model.safetensors'}<=names)
    elif kind==r.ASR:require({'config.json','model.bin','tokenizer.json'}<=names)
    else:
        require(v.get('judge_mode') in ('choice','fixed') and v.get('judge_lang') in ('multi','en','en_label','zh'))
        if 'runtime' in v:require(v['runtime']=='emotion' and v['repo']=='Johnson8187/Chinese-Emotion-Small' and v['judge_mode']=='fixed' and 'model.safetensors' in names)
        else:require(any(n.endswith('.onnx') for n in names) and 'tokenizer.json' in names)

def merge(entries):
    require(isinstance(entries,list) and len(entries)<=600)
    rows={v['repo']:v for v in BASE}
    seen=set()
    for v in entries:
        valid(v)
        key=v['repo']
        require(key.casefold() not in seen)
        seen.add(key.casefold())
        if key in rows:
            old=rows[key]
            require(all(old.get(k)==v.get(k) for k in ('kind','runtime','judge_mode')))
            if old['rev']==v['rev']:require(old['files']==v['files'])
        rows[key]=v
    require(len({k.casefold() for k in rows})==len(rows) and any(v.get('github') for v in rows.values()))
    return list(rows.values())

def unpack(raw):
    require(len(raw)<=LIMIT)
    try:
        obj=json.loads(raw,object_pairs_hook=pairs)
        require(type(obj) is dict and obj.keys()=={'payload','signature'})
        body=obj['payload']
        sig=bytes.fromhex(obj['signature'])
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(PUBLIC)).verify(sig,DOMAIN+canonical(body))
        require(body.keys() in ({'version','schema','entries'},{'version','schema','entries','images'}) and body['schema']==1)
        if 'images' in body:art.cards(body['images'])
        require(type(body['version']) is int and 1<=body['version']<2**53)
        return obj,merge(body['entries'])
    except InvalidSignature:raise ValueError('目录签名无效，原目录未改变。') from None
    except (AttributeError,IndexError,OverflowError,UnicodeError,TypeError,KeyError,RecursionError,json.JSONDecodeError):
        raise ValueError('无法解析这份模型目录。') from None

class Direct(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):raise ValueError('目录地址已重定向。')
def fetch(token):
    r.check(token)
    try:
        req=urllib.request.Request(URL,headers={'User-Agent':'LinShu-Catalog/1','Accept-Encoding':'identity'})
        with urllib.request.build_opener(Direct()).open(req,timeout=12) as f:
            if f.status!=200:raise ValueError('目录暂不可用。')
            buf=bytearray()
            while len(buf)<=LIMIT:
                r.check(token);data=f.read(65536)
                if not data:break
                buf.extend(data)
            require(len(buf)<=LIMIT)
            return bytes(buf)
    except urllib.error.HTTPError as ex:
        raise ValueError('仓库尚未发布目录。可用随包目录或导入签名文件。' if ex.code==404 else '目录服务暂不可用：HTTP '+str(ex.code)) from None
    except InterruptedError:raise
    except OSError:raise ValueError('网络连接失败，可导入离线目录。') from None

def version(obj):return obj['payload']['version'] if obj else 0
def identity(obj):return hashlib.sha256(canonical(obj)).hexdigest()
def changes(before,after):
    old={v['repo']:v for v in before}
    new={v['repo']:v for v in after}
    out=[]
    for k,v in new.items():
        if k not in old:out.append(('新增',v))
        elif v!=old[k]:out.append(('变更',v))
    for k in old.keys()-new.keys():out.append(('移出',old[k]))
    return out

def activate(rows,obj=None):
    import starter
    art.activate(obj['payload'].get('images',[]) if obj else ())
    e.RECIPES[:]=rows
    starter.CATALOG.clear()
    starter.CATALOG.update({v['repo']:v for v in rows})

def check_jobs(q,rows):
    by_ref={dl.identity(v):v for v in rows}
    for j in q.snapshots():
        if j['state'] in ('已完成','版本已变'):continue
        if q.get(j)!=by_ref.get(j['ref']) or j['ref'] not in by_ref:
            raise ValueError('该版本会改变进行中的任务，请先安装或移除：'+j['name'])

class Catalog:
    def __init__(self,root):
        self.path=Path(root)/'linshu_feed.json'
        self.current=self.previous=None;self.floor=0;self.mark='';self.raw=None
        self.error=''
        rows=list(BASE)
        if self.path.exists():
            try:
                self.raw=read_file(self.path,2*LIMIT+1024)
                data=json.loads(self.raw,object_pairs_hook=pairs)
                now,old=data['current'],data['previous']
                if now:now,rows=unpack(canonical(now))
                if old:unpack(canonical(old))
                floor=data['floor'];mark=data['mark']
                require(type(floor) is int and floor>=max(version(now),version(old)) and re.fullmatch('[a-f0-9]{64}',mark))
                if version(now)==floor:require(identity(now)==mark)
                self.current,self.previous,self.floor,self.mark=now,old,floor,mark
            except Exception:
                self.error='目录缓存异常，已回到内置目录，原文件保留。'
                rows=list(BASE)
        activate(rows,self.current)
    def preview(self,raw):
        obj,rows=unpack(raw)
        n=version(obj)
        if n<self.floor or (n==self.floor and self.mark!=identity(obj)):raise ValueError('版本过旧或版本号冲突，未替换当前目录。')
        extra=art.cards(obj['payload'].get('images',[]))
        delta=changes(e.RECIPES,rows)
        delta.extend(('新增',v) for k,v in extra.items() if k not in art.IMAGES)
        delta.extend(('变更',v) for k,v in extra.items() if k in art.IMAGES and v!=art.IMAGES[k])
        delta.extend(('移出',v) for k,v in art.IMAGES.items() if k not in extra)
        return obj,rows,delta
    def switch(self,q,proposed=None,undo=False):
        if undo:
            if not self.current:raise ValueError('当前已是内置目录。')
            obj=self.previous
            rows=unpack(canonical(obj))[1] if obj else list(BASE)
            previous=None
        else:
            obj,rows,_=self.preview(canonical(proposed))
            if obj==self.current:return
            previous=self.current
        floor,mark=(self.floor,self.mark) if undo else (version(obj),identity(obj))
        with q.lock:
            check_jobs(q,rows)
            if self.path.exists() and (self.path.is_symlink() or read_file(self.path,2*LIMIT+1024)!=self.raw):
                raise ValueError('目录文件已变化，请重启后重试。')
            if self.raw and not self.path.exists():raise ValueError('目录文件已移动，请重启后重试。')
            if self.error and self.raw:
                backup=self.path.with_suffix('.'+hashlib.sha256(self.raw).hexdigest()[:12]+'.bak')
                if not backup.exists():dl.atomic(backup,self.raw)
            raw=canonical(dict(current=obj,previous=previous,floor=floor,mark=mark))
            dl.atomic(self.path,raw)
            self.raw=raw;self.current=obj;self.previous=previous;self.floor=floor;self.mark=mark
            self.error=''
            activate(rows,obj)
