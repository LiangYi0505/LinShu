"""Strict recipe downloads, private CPU runtimes and short-lived checks."""
from pathlib import Path
import os,hashlib,tempfile,shutil,subprocess,urllib.request,json,time,zipfile,http.client,io,wave,math
import recognize as r
from recognize import SIZE,check,human
import download_nodes as nodes

ROOT=Path(__file__).resolve().parent
RECIPES=json.loads((ROOT/'recipes.json').read_text('utf8'))
ENGINE=json.loads((ROOT/'engine.json').read_text('utf8'))
UV_URL='https://files.pythonhosted.org/packages/38/82/94f08992eeb193dc3d5baac437d1867cd37f040f34c7b1a4b1bde2bc4b4b/uv-0.8.22-py3-none-win_amd64.whl'
UV_HASH='cda349c9ea53644d8d9ceae30db71616b733eb5330375ab4259765aef494b74e'
NAMES={'llama':'llama.cpp · GGUF','judge':'ONNX · 路由判断','emotion':'中文八类情绪 · PyTorch','tts':'Qwen3-TTS','asr':'faster-whisper','':'仅收录','external':'外部服务'}
HOST='127.0.0.1'
ROUTE={r.CHAT:'/v1/chat/completions',r.EMBED:'/v1/embeddings',r.RANK:'/v1/rerank',r.TTS:'/v1/audio/speech',r.ASR:'/v1/audio/transcriptions'}

def transfer(url,path,token,report,sha256=None,blob=None,size=None,*,quick=False,resume=False,pace=None):
    if not url.startswith('https://'):raise ValueError('仅支持 HTTPS')
    path.parent.mkdir(exist_ok=True,parents=True)
    digest=hashlib.sha256() if sha256 else hashlib.sha1(b'blob '+str(size).encode()+b'\0',usedforsecurity=False)
    got=failures=0
    total=size
    # Small first range gives visible progress even with buffering CDNs.
    block=256*1024 if size and size>SIZE else None
    if resume and (not size or path.is_symlink() or (path.exists() and (r.linked(path) or path.stat().st_nlink!=1))):raise ValueError('断点文件不安全')
    with path.open('r+b' if resume and path.exists() else 'x+b') as file:
        if resume:
            if file.seek(0,2)>size:file.seek(0);file.truncate()
            file.seek(0)
            while piece:=file.read(SIZE):
                check(token)
                got+=len(piece);digest.update(piece)
                report(got)
        while not size or got<size:
            check(token)
            start=got
            headers={'User-Agent':'Linshu-Desktop/1.4','Accept-Encoding':'identity'}
            if block:headers['Range']=f'bytes={got}-{min(size,got+block)-1}'
            elif got:headers['Range']=f'bytes={got}-'
            req=urllib.request.Request(url,headers=headers)
            began=time.monotonic()
            try:
                with urllib.request.urlopen(req,timeout=14 if quick and not got else 35) as resp:
                    if not resp.geturl().startswith('https://'):raise ValueError('非 HTTPS 跳转')
                    stop=None
                    if resp.status==206:
                        import re
                        span=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',resp.getheader('Content-Range',''))
                        if not span or int(span[1])!=got or int(span[2])<got or (size and int(span[3])!=size):
                            raise ValueError('下载片段与清单不一致')
                        stop=int(span[2])+1
                        if block and stop>min(size,got+block):raise ValueError('响应片段超出范围')
                    elif resp.status!=200:raise ValueError('文件请求失败')
                    elif got:
                        file.seek(0);file.truncate();got=start=0
                        digest=hashlib.sha256() if sha256 else hashlib.sha1(b'blob '+str(size).encode()+b'\0',usedforsecurity=False)
                    if not total and resp.status==200:total=int(resp.getheader('Content-Length') or 0)
                    read=getattr(resp,'read1',resp.read)
                    tick=0
                    while chunk:=read(256*1024):
                        check(token)
                        got+=len(chunk)
                        if got>(size or 64*SIZE) or (stop and got>stop):raise ValueError('下载超过清单声明的大小')
                        if pace:pace(len(chunk),token)
                        digest.update(chunk);file.write(chunk)
                        now=time.monotonic()
                        if now-tick>=.12 or got==total:
                            report(got)
                            tick=now
                    if not total or got==total:break
                    if stop==got and got>start:
                        failures=0
                        if block:
                            elapsed=max(.01,time.monotonic()-began)
                            block=max(256*1024,min(16*SIZE,block*4,int(6*(got-start)/elapsed)))
                        continue
            except InterruptedError:raise
            except (OSError,http.client.HTTPException) as exc:
                if isinstance(exc,PermissionError) or getattr(exc,'errno',None)==28:raise
                if failures>=3 or (quick and not got):raise
            failures+=1
            if failures>3:raise ValueError('文件传输不完整')
            if token.wait(.4*failures):check(token)
    if (size and size!=got) or digest.hexdigest()!=(sha256 or blob):
        if resume:path.unlink(missing_ok=True)
        raise ValueError(path.name+' 校验失败，文件没有安装')

def transfer_file(recipe,key,f,target,token,report,**options):
    """Verify the same manifest for direct installs and resumable jobs."""
    url=nodes.link(recipe,key,f)
    transfer(url,target,token,report,f.get('sha256'),f.get('blob'),f['size'],**options)
    # Config files in older catalogs have a canonical Git blob ID instead
    # of SHA-256. The verified secondary source also supplies a SHA-256.
    if f.get('sha256') or key not in recipe.get('source_files',{}):return
    meta=next(m for m in recipe['source_files'][key]['files'] if m['local']==f.get('local',f['name']))
    if r.linked(target) or target.stat().st_nlink!=1 or target.stat().st_size!=f['size']:
        raise ValueError('下载缓存已变化，请重试。')
    digest=hashlib.sha256()
    with target.open('rb') as src:
        while data:=src.read(SIZE):
            check(token)
            digest.update(data)
    if digest.hexdigest()!=meta['sha256']:raise ValueError('来源文件校验未通过，请更换节点。')

def fetch(recipe,folder,token,report):
    if shutil.disk_usage(folder).free<recipe['size']+100*SIZE:raise OSError('磁盘空间不足')
    routes=list(recipe.get('_nodes',['hf']))
    if not routes or not all(k in nodes.DOMAINS and nodes.supports(recipe,k) for k in routes):
        raise ValueError('节点不可用，请重新选择下载节点。')
    done=0
    for f in recipe['files']:
        check(token)
        target=folder/r.safe(f.get('local',f['name']))
        if target.exists():raise FileExistsError(str(target))
        errors=[]
        for key in tuple(routes):
            check(token)
            desc=('切换至 ' if errors else '下载并校验 · ')+nodes.LABEL[key]+' · '+f['name']
            def status(n):report(desc,done+n,recipe['size'])
            status(0)
            try:
                transfer_file(recipe,key,f,target,token,status,quick=len(routes)>1)
            except InterruptedError:raise
            except (FileExistsError,PermissionError):raise
            except (OSError,ValueError,http.client.HTTPException) as exc:
                if getattr(exc,'errno',None)==28:raise
                check(token)
                errors.append(nodes.LABEL[key]+'：'+str(exc)[:120])
                target.unlink(missing_ok=True)
                routes.remove(key)
                routes.append(key)
                continue
            break
        else:raise ValueError('下载未完成，请重测或换节点。'+'；'.join(errors))
        done+=f['size']

def run(cmd,cwd,token,report):
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('UV_','PYTHON','PIP_','VIRTUAL_ENV','CONDA_'))}
    env.update(HF_HOME=str(cwd/'hf-cache'),HF_HUB_OFFLINE='1',TEMP=str(cwd),TMP=str(cwd),UV_NO_CONFIG='1',UV_NO_PROGRESS='1',UV_PYTHON_INSTALL_DIR=str(cwd/'python'),UV_CACHE_DIR=str(cwd/'cache'))
    with tempfile.TemporaryFile(dir=cwd) as fp:
        p=subprocess.Popen(list(map(str,cmd)),cwd=cwd,env=env,stdout=fp,stderr=fp,stdin=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        while p.poll() is None:
            if token.wait(.2):
                p.terminate()
                p.wait(timeout=8)
                check(token)
        if p.returncode:
            fp.seek(max(0,fp.tell()-750))
            raise RuntimeError('环境准备失败：'+fp.read().decode('utf8','replace').strip())

class Engines:
    def __init__(self,root,legacy=False):
        self.home=Path(root)/'linshu-runtime'
        self.legacy=legacy
        self.llama=self.home/'llama-39febd2ad'/'llama-server.exe'
        self.audio=self.home/('audio-'+hashlib.sha256((ROOT/'voice_host.py').read_bytes()).hexdigest()[:12]+'.py')
    def judge_path(self,mode=None):
        # Models installed by 1.10 already reference the previous immutable host.
        if mode and not self.judge_path().exists():
            previous=['70ad9fdba06b724fe19f98d795575423a4423ba9ab5826d74bf442136fe7bf01']
            if mode=='judge':
                previous.append('0cd0c98498fb4b43255b842046e58bbef1e6546ef5ffa7c1503ca1cfd4f94f1b')
            for prev in previous:
                old=self.home/('judge-'+prev[:12]+'.py')
                if old.is_file() and hashlib.sha256(old.read_bytes()).hexdigest()==prev:return old
        return self.home/('judge-'+hashlib.sha256((ROOT/'judge_host.py').read_bytes()).hexdigest()[:12]+'.py')
    def python(self,mode):
        own=self.home.parent/'venv'/'tts-venv'/'Scripts'/'python.exe'
        if self.legacy and mode=='tts' and own.is_file():return own
        return self.home/(mode+'-cpu-v1')/'Scripts'/'python.exe'
    def ready(self,mode):
        if mode=='llama':return self.llama.exists()
        if mode in ('tts','asr','judge','emotion'):
            py=self.python(mode)
            return py.exists() and (self.home not in py.parents or (py.parent.parent/'ready.txt').exists())
        return False
    def prepare(self,mode,token,report):
        check(token)
        self.home.mkdir(parents=True,exist_ok=True)
        if mode=='llama':
            report('校验内置 llama.cpp 引擎',0,0)
            root=self.llama.parent
            root.mkdir(exist_ok=True)
            for name,expected in ENGINE.items():
                check(token)
                dest=root/name
                if dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest()==expected:continue
                src=ROOT/'engine'/name
                if hashlib.sha256(src.read_bytes()).hexdigest()!=expected:raise OSError('内置引擎校验失败：'+name)
                tmp=dest.with_suffix('.installing')
                shutil.copyfile(src,tmp)
                os.replace(tmp,dest)
            return
        if mode not in ('tts','asr','judge','emotion'):raise ValueError('没有可安装的引擎')
        filename='judge_host.py' if mode in ('judge','emotion') else 'voice_host.py'
        target=self.judge_path() if mode in ('judge','emotion') else self.audio
        payload=(ROOT/filename).read_bytes()
        if not target.exists() or target.read_bytes()!=payload:
            tmp=target.with_suffix('.tmp')
            tmp.write_bytes(payload)
            os.replace(tmp,target)
        if self.ready(mode):return
        if shutil.disk_usage(self.home).free<(8 if mode=='tts' else 4 if mode=='emotion' else 3)*1024**3:raise ValueError('运行环境所在磁盘空间不足')
        with tempfile.TemporaryDirectory(dir=self.home) as tmp:
            folder=Path(tmp)
            archive=folder/'uv.whl'
            transfer(UV_URL,archive,token,lambda n:report('准备 Python 安装器 · '+human(n),0,0),UV_HASH)
            uv=folder/'uv.exe'
            with zipfile.ZipFile(archive) as z:
                uv.write_bytes(z.read(next(n for n in z.namelist() if n.endswith('/uv.exe'))))
            def execute(*args):run([uv,'--no-config',*args],self.home,token,report)
            py=self.python(mode)
            report('准备独立的 Python 3.11 环境',0,0)
            if not py.exists():execute('venv','--python','3.11','--managed-python',py.parent.parent)
            def install(*args):execute('pip','install','--python',py,'--only-binary',':all:',*args)
            if mode=='tts':
                report('安装 CPU 版 PyTorch，首次使用需要几分钟',0,0)
                install('--index','https://download.pytorch.org/whl/cpu','torch==2.9.1+cpu','torchaudio==2.9.1+cpu')
                report('安装 Qwen3-TTS 与语音依赖',0,0)
                install('qwen-tts==0.1.1','transformers==4.57.3','accelerate==1.12.0')
            elif mode=='emotion':
                report('安装中文情绪推理环境 · PyTorch CPU',0,0)
                install('--index','https://download.pytorch.org/whl/cpu','torch==2.9.1+cpu')
                report('安装 Transformers 和中文分词器',0,0)
                install('transformers==4.57.3','tokenizers==0.22.1','safetensors==0.7.0','sentencepiece==0.2.1','numpy==2.3.5')
            elif mode=='judge':
                report('安装 ONNX Runtime 与分词器',0,0)
                install('onnxruntime==1.23.2','tokenizers==0.22.1','numpy==2.3.5')
            else:
                report('安装 faster-whisper 与音频解码器',0,0)
                install('faster-whisper==1.2.1')
            run([py,'-I','-c','import '+{'tts':'qwen_tts,torch','asr':'faster_whisper','judge':'onnxruntime,tokenizers,numpy','emotion':'torch,safetensors,sentencepiece;from transformers import DebertaV2ForSequenceClassification,DebertaV2TokenizerFast'}[mode]],self.home,token,report)
            (py.parent.parent/'ready.txt').write_text(mode)
    def command(self,item):
        mode=r.mode(item)
        port=str(item['port'])
        path=Path(item['path'])
        if mode=='llama':
            args=[str(self.llama),'-m',str(path),'--host',HOST,'--port',port,'--alias',item['id'],
                  '-ngl','0','-t',str(max(1,min(8,(os.cpu_count() or 4)//2))),'-c',str(min(2048,max(128,int(item.get('catalog_ctx',2048))))),'--parallel','1','--no-webui']
            if item.get('vision'):
                import vision
                projection=path.with_name(vision.PROJECTION)
                if not vision.enabled(item) or path.name!=vision.MAIN or str(projection) not in item['files']:
                    raise ValueError('请重新安装完整的看图模型。')
                args+=['--mmproj',str(projection),'--no-mmproj-offload']
            if item['kind']==r.RANK:args+=['--rerank','--pooling','rank']
            if item['kind']==r.EMBED:
                args+=['--embedding']
                if 'qwen' in (item['name']+item['why']).lower():args+=['--pooling','last']
            return args
        if mode in ('judge','emotion'):
            return [str(self.python(mode)),'-I','-u',str(self.judge_path(mode)),'--host',HOST,'--port',port,
                    '--model',str(path),'--task',item['judge_mode'],'--alias',item['id']]
        if mode in ('tts','asr'):
            return [str(self.python(mode)),'-I','-u',str(self.audio),'--host',HOST,'--port',port,'--model',str(path.parent),'--task',mode,'--alias',item['id']]
        return []

class HTTPStatusError(ValueError):
    def __init__(self,status,raw):
        self.status=status
        super().__init__('HTTP '+str(status)+' '+raw[:250].decode('utf8','replace'))

def request(port,path,body=None,timeout=4,ctype='application/json'):
    client=http.client.HTTPConnection(HOST,int(port),timeout=timeout)
    try:
        if isinstance(body,dict):body=json.dumps(body).encode()
        client.request('GET' if body is None else 'POST',path,body,{'Content-Type':ctype})
        res=client.getresponse()
        raw=res.read(8*SIZE)
        if res.status!=200:raise HTTPStatusError(res.status,raw)
        if raw.startswith(b'RIFF'):return raw
        return json.loads(raw)
    finally:client.close()

def external(port,protocol,*,allow_empty=False,timeout=4):
    ollama=protocol=='Ollama'
    info=request(port,'/api/tags' if ollama else '/v1/models',timeout=timeout)
    rows=info.get('models' if ollama else 'data') if isinstance(info,dict) else None
    if not isinstance(rows,list):raise ValueError('接口格式与所选协议不符。')
    names=[i.get('name' if ollama else 'id') for i in rows if isinstance(i,dict)]
    names=list(dict.fromkeys(n for n in names if isinstance(n,str) and n.strip() and not any(ord(c)<32 for c in n)))
    if not names and (rows or not allow_empty):raise ValueError('接口未返回可用模型，请检查协议和端口。')
    return names[:100]

def route(it):
    if it['kind']==r.JUDGE:
        return '/v1/classify' if it.get('judge_mode')=='fixed' else '/v1/systemone'
    return ROUTE.get(it['kind'],'')

def verify(item):
    kind=item['kind']
    body={'model':item['id']}
    if kind==r.JUDGE:
        choice=item.get('judge_mode')=='choice'
        body['state']='It is a sunny day.' if item.get('judge_lang')=='en' else '今天天气真好。'
        if choice:body['questions']={'intent':{'criteria':{'a':'weather','b':'sports'}}}
        result=request(item['port'],route(item),body,90)
        out=result['answers']['intent'] if choice else result
        label={'a':'天气','b':'运动'}.get(out['choice']) if choice else out['label']
        if label and 0<=out['confidence']<=1:return f"已返回判断 · {label}（{out['confidence']:.1%}）"
        raise ValueError('未收到有效的判断结果')
    if kind==r.CHAT:
        body.update(messages=[dict(role='user',content='只回答数字：1+1等于几？')],max_tokens=64,temperature=0,chat_template_kwargs={'enable_thinking':False})
    if kind==r.EMBED:body.update(input=['今天的天气'])
    if kind==r.RANK:body.update(query='苹果',documents=['水果','汽车'])
    if kind==r.TTS:body.update(input='你好',voice='serena')
    if kind==r.ASR:
        # A short WAV exercises the decoding and transcription pipeline; silence is valid.
        fp=io.BytesIO()
        with wave.open(fp,'wb') as f:
            f.setparams((1,2,16000,0,'NONE',''))
            f.writeframes(bytes(16000))
        content=fp.getvalue()
        result=request(item['port'],ROUTE[kind],content,120,'audio/wav')
        if isinstance(result.get('text'),str):return '解码与转写接口通过 · 静音样本'
    else:result=request(item['port'],ROUTE[kind],body,180)
    if kind==r.CHAT:
        text=result['choices'][0]['message'].get('content','')
        if text and text.strip():return '收到回复 · '+text.strip()[:60]
    elif kind==r.EMBED:
        vec=result['data'][0]['embedding']
        if vec and all(isinstance(v,(int,float)) and math.isfinite(v) for v in vec):return f'已返回 {len(vec)} 维向量'
    elif kind==r.RANK:
        rows=result.get('results',result.get('data',[]))
        if len(rows)==2 and all(math.isfinite(row.get('relevance_score',row.get('score',float('nan')))) for row in rows):return '两条候选已返回相关性得分'
    elif kind==r.TTS:
        with wave.open(io.BytesIO(result),'rb') as f:
            if f.getnframes()>0 and f.readframes(10):return f'收到 WAV 音频 · {f.getframerate()} Hz'
    raise ValueError('服务响应不符合当前模型用途，请检查分类或模型文件')

def trial(engines,item,token,report,host,spec,force_cpu=False):
    check(token)
    if not host.port_bindable(item['port'])[0]:raise ValueError('端口已被占用，请重新分配')
    report('正在加载 · '+item['name'],0,0)
    env=os.environ.copy()
    env.update(spec.env)
    with tempfile.TemporaryFile() as log:
        import accel,dispatch
        policy=dispatch.Policy(engines.home.parent)
        if policy.data['profile']!='off' and policy.rule(spec.key)['mode']!='直连':
            spec=dispatch.adjusted(spec,policy.profile)
        command,label,fallback=accel.launch(engines.home.parent,engines.legacy,spec,force_cpu)
        if label:report('推理验证 · '+label,0,0)
        proc=subprocess.Popen(command,cwd=spec.cwd,stdin=subprocess.DEVNULL,stdout=log,
             stderr=log,env=env,creationflags=subprocess.CREATE_NO_WINDOW)
        import managed,threading
        job=managed.Job(proc)
        try:
            until=time.monotonic()+240
            while True:
                check(token)
                if proc.poll() is not None:
                    if fallback:
                        job.close()
                        return trial(engines,item,token,report,host,spec,True)
                    log.seek(max(0,log.tell()-600))
                    raise ValueError('启动失败：'+log.read().decode('utf8','replace').strip())
                if managed.local_listener(host,proc,spec):
                    ready=managed.probe(spec.port)
                    if isinstance(ready,dict) and ready.get('status')=='ok':break
                elif host.port_open(spec.port,timeout=.1) and host.pid_listening_on(spec.port) is None:
                    raise RuntimeError('Windows 未返回监听进程信息，无法确认测试服务归属')
                if time.monotonic()>until:raise TimeoutError('等待加载超时，请检查内存、模型和环境')
                token.wait(.35)
            report('实际推理验证 · '+item['name'],0,0)
            res=[]
            def worker():
                try:res.append(verify(item))
                except Exception as exc:res.append(exc)
            thread=threading.Thread(target=worker,daemon=True)
            thread.start()
            while thread.is_alive():
                check(token)
                thread.join(.15)
            if isinstance(res[0],Exception):raise res[0]
            return res[0]
        finally:
            if proc.poll() is None:
                if not job.end():proc.terminate()
                proc.wait(timeout=10)
            job.close()

