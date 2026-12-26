"""Loopback-only unified API. Resolve a live, managed runtime, never a user-supplied destination."""
from pathlib import Path
from contextlib import contextmanager
import json,os,tempfile,threading,secrets,math,time
import agent_service as svc
import dispatch as d,managed,links,recognize as r,engines as eng

PORT=9820
HOST=eng.HOST
ROUTES={v:k for k,v in eng.ROUTE.items()}
ROUTES.update({'/v1/systemone':r.JUDGE,'/v1/systemone/batch':r.JUDGE,'/v1/classify':r.JUDGE,
               '/v1/completions':r.CHAT,'/v1/responses':r.CHAT})
def alias(s):
    return links.PROVIDER_IDS.get(s.key,s.key if s.key.startswith('ls_') or s.key=='qwen35' else s.name)

def available(g):
    app=g.app
    for key,rt in tuple(app.runtimes.copy().items()):
        slot=getattr(rt,'gate',None)
        spec=slot.spec if slot else rt.spec
        kind=spec.final_category()
        if kind not in ROUTES.values() or spec.is_bridge or spec.port==g.port or rt.state!='running':continue
        if slot and not slot.closing:yield key,spec,kind,slot
        elif not slot and not rt.adopted and managed.live(rt) and d.supported(spec):
            yield key,spec,kind,Direct(app,rt)

class Direct:
    """Reuse the streaming forwarder with ownership checks for direct-mode runtimes."""
    def __init__(self,app,rt):
        self.app=app;self.rt=rt;self.spec=rt.spec
        self.port=self.spec.port;self.requests=0;self.pool=self
    def owned(self):
        return (managed.live(self.rt) and not self.rt.adopted and self.rt.spec==self.spec and
                managed.local_listener(self.app.manager.host,self.rt.proc,self.spec))
    @contextmanager
    def lease(self,slot,aborted):
        if aborted() or not self.owned():raise RuntimeError('服务未就绪')
        yield self

class Router(d.Forward):
    def do_GET(self):
        self.close_connection=True
        g=self.server.gateway
        if (self.headers.get('Host','').lower() not in (HOST+':'+str(g.port),'localhost:'+str(g.port))
                or self.headers.get('Origin') or self.headers.get('Sec-Fetch-Site') or self.headers.get('Content-Encoding')):
            return self.respond(403,dict(error='仅支持本机客户端'))
        path=self.path.rstrip('/')
        if self.command in ('GET','HEAD'):
            if path in ('/health','/v1/health'):
                return self.respond(200,dict(status='ok',service='LinShu',instance=g.stamp))
            if path=='/v1/models':
                return self.respond(200,dict(object='list',data=[dict(id=alias(s),object='model',owned_by='linshu',task=k)
                    for _,s,k,slot in available(g)]))
            return self.respond(404,dict(error='未知路径'))
        if path not in ROUTES:return self.respond(404,dict(error='未知推理路径'))
        if not g.limiter.acquire(False):return self.respond(429,dict(error='网关繁忙'))
        try:
            try:
                body=self.body()
                kind=ROUTES[path]
                content=self.headers.get('Content-Type','').split(';')[0].strip().lower()
                payload=None
                if kind!=r.ASR or content=='application/json':
                    if content!='application/json':return self.respond(415,dict(error='请发送 JSON 请求'))
                    payload=json.loads(body)
                    if not isinstance(payload,dict):raise ValueError()
                model=(payload or {}).get('model','')
                if not isinstance(model,str):raise ValueError()
            except (ValueError,RecursionError,OSError):return self.respond(400,dict(error='无效的请求体'))
            matches=[]
            for key,s,k,slot in available(g):
                if k!=kind or (model and model not in (alias(s),key)):continue
                if kind==r.JUDGE:
                    fixed=g.app.library.entries.get(key,{}).get('judge_mode')=='fixed'
                    if fixed!=(path=='/v1/classify'):continue
                matches.append((s,slot))
            if not matches:return self.respond(503,dict(error='请在林枢启动对应模型，并核对模型 ID。'))
            if len(matches)!=1:return self.respond(409,dict(error='有多个可用模型，请指定唯一模型 ID。'))
            s,slot=matches[0]
            if payload is not None and kind!=r.JUDGE:
                payload['model']=d.model_id(s) if s.key=='qwen35' else alias(s)
                body=json.dumps(payload,ensure_ascii=False).encode()
            self.path=path
            for key in ('Authorization','X-Api-Key','Cookie'):del self.headers[key]
            g.requests+=1
            started=time.monotonic()
            ok=False
            try:
                ok=self.route(slot,body)
                return ok
            finally:g.meter.record(bool(ok),time.monotonic()-started)
        finally:g.limiter.release()
    do_HEAD=do_POST=do_GET

class Gateway:
    def __init__(self,app):
        self.app=app
        self.pref=app.library.file.parent/'linshu_gateway.json'
        self.port=PORT
        self.stamp=secrets.token_hex(12)
        self.meter=svc.Meter()
        self.profiles={}
        self.server=None
        self.requests=0
        self.error=''
        self.limiter=threading.BoundedSemaphore(4)
        self.keys=[]
        self.last=''
        self.resume=False
        if self.pref.exists():
            try:
                doc=json.loads(self.pref.read_bytes())
                if doc['version']!=1 or type(doc['port'])!=int or not 1024<=doc['port']<=65535 or doc['port'] in links.PORTS.values():raise ValueError()
                if not isinstance(doc['keys'],list) or not all(isinstance(k,str) for k in doc['keys']):raise ValueError()
                self.profiles={p:v for p,v in doc.get('profiles',{}).items() if svc.valid_profile(v)}
                self.keys=doc['keys']
                self.port=doc['port']
                self.resume=doc['resume'] is True
                self.last=doc.get('last','') if isinstance(doc.get('last'),str) else ''
            except Exception:self.error='网关偏好无法读取，未自动启动。';self.resume=False
        self.app.library.gateway_port=self.port
    @property
    def base(self):return f'http://{HOST}:{self.port}'
    @property
    def enabled(self):return self.server is not None
    def persist(self,resume,keys=(),last=None):
        path=self.pref
        path.parent.mkdir(exist_ok=True,parents=True)
        doc=dict(version=1,port=self.port,profiles=self.profiles,resume=resume,keys=list(keys),last=self.last if last is None else str(last))
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as fp:
            tmp=Path(fp.name)
            fp.write(json.dumps(doc,ensure_ascii=False,indent=2).encode());fp.flush();os.fsync(fp.fileno())
        try:tmp.replace(path)
        finally:tmp.unlink(missing_ok=True)
        self.resume=resume;self.keys=doc['keys'];self.last=doc['last']
        self.app.library.gateway_port=self.port
    def connect(self,change,keys,cancel):
        import astrbot_link as ab
        if cancel.is_set():return False
        if not self.healthy() or change.actions[0][2]!=self.base+'/v1':raise ValueError('网关状态已变化，未写入。')
        live={k:alias(s) for k,s,_,_ in available(self)}
        if [live.get(k) for k in keys]!=[row[3] for row in change.actions]:raise ValueError('模型状态已变化，请重新检测。')
        saved=self.pref.read_bytes() if self.pref.exists() else None
        previous=self.resume,self.keys,self.last,self.profiles
        self.profiles={**self.profiles,str(change.path):svc.profile(change,keys,self.port)}
        try:
            self.persist(True,keys,change.path)
            if cancel.is_set():raise InterruptedError('已取消，未写入。')
            return ab.apply(change)
        except Exception:
            self.resume,self.keys,self.last,self.profiles=previous
            if saved is None:self.pref.unlink(missing_ok=True)
            else:ab.atomic(self.pref,saved)
            raise
    def start(self):
        if self.enabled:return
        if type(self.port)!=int or not 1024<=self.port<=65535 or self.port in links.PORTS.values():raise ValueError('请使用未保留的网关端口。')
        if self.port in {s.port for s in self.app.specs.values()}:raise ValueError('网关端口与模型端口冲突，请更换网关端口。')
        try:server=d.Server((HOST,self.port),Router)
        except OSError:raise ValueError(f'网关端口 {self.port} 被占用，请换一个空闲端口。') from None
        server.gateway=self
        self.server=server
        try:threading.Thread(target=server.serve_forever,args=(.08,),daemon=True,name='linshu-api').start()
        except Exception:
            server.server_close();self.server=None;raise
        self.error=''
    def close(self):
        server=self.server
        self.server=None
        if server:server.shutdown();server.server_close()
    def restore(self,session=()):
        if self.app._closing or self.enabled or not (self.resume or session):return
        try:
            if self.resume:self.start()
            app=self.app
            pool=app.manager.pool
            allowed={links.BIG,links.QRE,'laya','embedding','reranker','tts','tts_06b','qwen35'}
            targets=[k for k in session if k in allowed] if session else self.keys
            keys=[k for k in dict.fromkeys(targets) if k in app.specs and (session or app.specs[k].final_category() in (r.EMBED,r.RANK))
                  and pool and pool.handles(app.specs[k]) and pool.policy.rule(k).get('startup') is not False and pool.policy.rule(k)['mode']=='按需' and not app.manager.active(app.runtimes[k])]
            if keys and not app.manager.busy:app.manager.request(keys)
            if self.enabled:app.log('info','统一网关已恢复 · '+self.base)
        except Exception as ex:
            self.error=str(ex)
            self.app.log('warn',self.error)
    def healthy(self):
        data=managed.probe(self.port,timeout=2) if self.enabled else None
        return isinstance(data,dict) and data.get('instance')==self.stamp
    def check_pair(self,models,cancel,report):
        if not self.healthy():raise ValueError('统一网关未就绪，未写入。')
        size=verify_pair(models,(self.port,self.port),cancel,report)
        if not self.healthy():raise ValueError('统一网关状态已变化，未写入。')
        return size

def verify_pair(models,ports,cancel,report):
    if cancel.is_set():raise InterruptedError('已取消，不改动 AstrBot。')
    if set(models) not in ({'embedding'},{'embedding','rerank'}):raise ValueError('请先选择向量模型。')
    em=models['embedding'][0]
    report('正在验证向量维度')
    try:
        response=eng.request(ports[0],'/v1/embeddings',dict(model=em,input=['林枢接口自检'],encoding_format='float'),300)
        vec=response['data'][0]['embedding']
        if not isinstance(vec,list) or not vec or not all(isinstance(n,(float,int)) and math.isfinite(n) for n in vec):raise ValueError()
    except Exception as ex:raise ValueError('向量验证未通过，请检查运行日志或模型 ID。') from ex
    if cancel.is_set():raise InterruptedError('已取消，不改动 AstrBot。')
    if 'rerank' not in models:return len(vec)
    rk=models['rerank'][0]
    report('正在验证重排结果')
    try:
        response=eng.request(ports[1],'/v1/rerank',dict(model=rk,query='苹果',documents=['水果','汽车'],top_n=2),300)
        results=response['results']
        if len(results)!=2 or {row['index'] for row in results}!={0,1} or not all(math.isfinite(row['relevance_score']) for row in results):raise ValueError()
    except Exception as ex:raise ValueError('重排验证未通过，请检查运行日志或模型 ID。') from ex
    if cancel.is_set():raise InterruptedError('已取消，不改动 AstrBot。')
    return len(vec)
