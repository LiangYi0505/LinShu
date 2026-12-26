"""Local model leases: keep the public endpoint, not necessarily the weights, alive."""
import os,sys,time,json,queue,tempfile,socket,threading,http.client,ipaddress,select
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from dataclasses import replace
from urllib.parse import urlsplit
import psutil
import links,accel,managed,recognize as rec
from engines import HOST

MB=1024**2
LEVELS={'eco':('轻量',1,2),'balanced':('均衡',2,10),'fast':('性能',3,20)}
MODES=('按需','常驻','直连')
PRIORITY=('低','普通','高')
def choose_profile(total,cores):
    if total<14*1024 or cores<=4:return 'eco'
    if total>=30*1024 and cores>=8:return 'fast'
    return 'balanced'

def supported(s):
    if not s.command or not s.port or s.is_bridge or s.runner not in ('','local-process'):return False
    hosts=links.options(s.command,'--host')
    if any(h not in ('localhost',HOST) for h in hosts):return False
    if s.key=='laya':
        return (s.env or {}).get('LAYA_HOST',os.getenv('LAYA_HOST',HOST)) in ('localhost',HOST)
    if links.options(s.command,'--port','-p')!=[str(s.port)]:return False
    if accel.weight(s):
        return not any(a.split('=')[0] in ('--api-key','--api-key-file','--ssl-key-file','--ssl-cert-file','--api-prefix','--path') for a in s.command)
    return s.group=='tts' or (s.key.startswith('ls_') and '--task' in s.command and s.final_category() in (rec.ASR,rec.TTS,rec.JUDGE))

def arg(cmd,flags,value):
    result=[]
    i=0
    while i<len(cmd):
        word,eq,_=cmd[i].partition('=')
        if word in flags:i+=1 if eq else 2
        else:result.append(cmd[i]);i+=1
    return result+[flags[0],str(value)]

def adjusted(s,profile):
    if profile!='eco' or not accel.weight(s):return s
    cmd=s.command
    ctx=int((links.options(cmd,'-c','--ctx-size') or ['4096'])[0]) or 4096
    threads=int((links.options(cmd,'-t','--threads') or ['8'])[0])
    cap=max(1,min(4,(os.cpu_count() or 2)//2))
    if s.final_category()==rec.CHAT:
        cmd=arg(cmd,('-c','--ctx-size'),min(ctx,4096))
    cmd=arg(cmd,('-t','--threads'),min(threads if threads>0 else cap,cap))
    cmd=arg(cmd,('--parallel','-np'),1)
    for flag,alias,limit in [('-b','--batch-size',256),('-ub','--ubatch-size',128)]:
        if s.final_category()==rec.CHAT:
            prev=int((links.options(cmd,flag,alias) or [str(limit)])[0])
            cmd=arg(cmd,(flag,alias),min(prev,limit))
    return replace(s,command=cmd)

from agent_service import Recovery
import load_control

class Policy:
    def __init__(self,root):
        self.path=Path(root)/'linshu_schedule.json'
        self.detected=choose_profile(psutil.virtual_memory().total/MB,psutil.cpu_count(False) or os.cpu_count() or 2)
        self.data={'profile':'auto','minutes':0,'rules':{}}
        self.problem=''
        if self.path.exists():
            try:
                d=json.loads(self.path.read_bytes())
                if not load_control.valid(d) or d['profile'] not in ('auto','off',*LEVELS) or d['minutes'] not in (0,1,2,5,10,20,30,60):raise ValueError('未知配置')
                for k,v in d['rules'].items():
                    if 'startup' in v and type(v['startup']) is not bool:raise ValueError('启动策略无效')
                    if not isinstance(k,str) or v['mode'] not in MODES or v['priority'] not in PRIORITY:raise ValueError('无效规则')
                self.data=d
            except Exception as ex:
                self.problem='调度配置损坏，保留原文件，使用直连：'+str(ex)
                self.data['profile']='off'
    def save(self,**changes):
        if self.problem:raise ValueError(self.problem)
        data={**self.data,**changes}
        if not load_control.valid(data):raise ValueError('游戏模式或程序列表无效。')
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.path.parent,delete=False) as f:
            p=Path(f.name)
            f.write(json.dumps(data,ensure_ascii=False,indent=2).encode())
            f.flush();os.fsync(f.fileno())
        try:p.replace(self.path)
        finally:p.unlink(missing_ok=True)
        self.data=data
    @property
    def profile(self):return self.data['profile'] if self.data['profile'] in LEVELS else self.detected
    @property
    def cap(self):return LEVELS[self.profile][1]
    @property
    def seconds(self):return (self.data['minutes'] or LEVELS[self.profile][2])*60
    def rule(self,k):
        return self.data['rules'].get(k,dict(mode='按需',priority='高' if k in (links.QRE,links.BIG,'laya') else '普通'))
    def edit(self,k,**change):
        if "startup" in change and type(change["startup"]) is not bool:raise ValueError("启动策略无效")
        self.save(rules={**self.data['rules'],k:{**self.rule(k),**change}})

def model_id(s):
    alias=links.options(s.command,'--alias','-a')
    if alias:return alias[0]
    if s.key=='qwen35':return links.options(s.command,'-m','--model')[0]
    return links.PROVIDER_IDS.get(s.key,s.serves or s.name)

def idle_order(slot):
    return (slot.priority,slot.last+min(120,slot.heat*20))

def idle_seconds(slot):
    """Explicit timeouts win. Keep recent bursts warm, cool quiet models earlier."""
    policy=slot.pool.policy
    base=policy.seconds
    if slot.pool.control.active:return min(12 if getattr(slot.backend,'compute','').startswith(('CUDA','Vulkan')) else 30,base)
    if policy.data['minutes'] or policy.data['profile']!='auto':return base
    if slot.pool.control.limited:return min(60,base)
    if slot.heat>=3:return min(1800,base+base//2)
    if slot.priority==0 and not slot.heat:return max(60,base//2)
    return base

class Pool:
    def __init__(self,app,host):
        self.app=app
        self.host=host
        self.policy=Policy(host.MODEL_ROOT)
        self.control=load_control.Governor(self.policy)
        self.slots={}
        self.cv=threading.Condition()
        self.waiters=[]
        self.loading=None
        self.releases=0
        self.slack=0
        self.dead=threading.Event()
        self.thread=None
        self.body_budget=threading.BoundedSemaphore(8 if self.policy.profile!='eco' else 4)
        self.reason=''
        self.ram=psutil.virtual_memory().available/MB
    def note(self,msg,level='info'):
        self.reason=msg
        self.app.log(level,msg)
        self.app.ui_queue.put('redraw')
    def handles(self,s):
        return self.policy.data['profile']!='off' and supported(s) and self.policy.rule(s.key)['mode']!='直连'
    def attach(self,rt):
        slot=Slot(self,rt)
        with self.cv:
            if self.dead.is_set() or rt.spec.key in self.slots:raise ValueError('该接口已存在或正在退出')
            slot.open()
            self.slots[slot.key]=slot
            rt.gate=slot
            rt.adopted=False
            rt._push_state('running')
            if not self.thread:
                self.thread=threading.Thread(target=self.reaper,daemon=True,name='memory-guard')
                self.thread.start()
        self.note(f'{rt.spec.name} · 本机端口 {rt.spec.port} 已就绪，首次请求加载')
        if slot.pinned:
            try:
                with self.lease(slot,wait=10):pass
            except Exception:
                slot.close()
                raise
    @property
    def capacity(self):
        return self.control.capacity(self.slots.copy().values())
    @property
    def profile(self):return 'eco' if self.control.limited else self.policy.profile
    def sample(self):
        old=self.control.label
        reserve=self.limits()
        self.control.update(self.app,self.ram,reserve)
        if old!=self.control.label:self.note('动态调度 · '+self.control.label)
    def limits(self):
        vm=psutil.virtual_memory()
        self.ram=vm.available/MB
        self.slack=self.control.reserve(vm.total/MB)
        return self.slack
    def candidates(self,exclude=None):
        return sorted((x for x in self.slots.values() if x is not exclude and x.ready and not x.pinned and not x.active and not x.closing and not x.waiting),key=idle_order)
    def best(self):
        now=time.monotonic()
        allowed=[t for t in self.waiters if not t[1].active and not t[1].closing]
        if self.loading is not None:allowed=[t for t in allowed if t[1].ready]
        if not allowed:return None
        return max(allowed,key=lambda t:t[1].priority+(now-t[0])/8)
    @contextmanager
    def lease(self,slot,wait=150,aborted=lambda:False):
        ticket=(time.monotonic(),slot,object())
        reserved=False
        with self.cv:
            if len(self.waiters)>=24:raise ValueError('请求队列已满，请稍后重试')
            self.waiters.append(ticket)
            slot.waiting+=1
            try:
                while True:
                    if slot.closing or self.dead.is_set() or aborted():raise InterruptedError('请求已取消')
                    if time.monotonic()-ticket[0]>wait:raise TimeoutError('排队超时，请减少常驻模型或稍后重试。')
                    if slot.ready and not slot.alive():slot.crashed()
                    if not slot.ready and slot.recovery.text() and not slot.recovery.busy:
                        if slot.recovery.due and self.control.limited and not slot.recovery.blocked and time.monotonic()>=slot.recovery.due:
                            # A real request may wake a model whose optional background warm-up was deferred.
                            slot.recovery.due=0
                        else:raise ValueError(slot.recovery.text())
                    if self.best() is ticket and (slot.ready or self.loading is None):
                        if not slot.ready:
                            loaded=[x for x in self.slots.values() if x.ready]
                            if len(loaded)>=self.capacity and not self.candidates():
                                if any(x.active and not x.pinned for x in loaded):
                                    self.cv.wait(.18);continue
                                if all(x.pinned for x in loaded):raise ValueError('驻留名额已被常驻模型占满，请改为按需或提高档位。')
                                # Do not let other queued requests block eviction indefinitely.
                                if any(x.waiting for x in loaded):
                                    target=next((x for x in sorted(loaded,key=idle_order) if not x.active and not x.pinned),None)
                                    if target:target.release('优先处理排队请求')
                            self.loading=slot
                        slot.active=True
                        reserved=True
                        break
                    self.cv.wait(.18)
            finally:
                self.waiters.remove(ticket)
                slot.waiting-=1
                self.cv.notify_all()
        try:
            if not slot.ready:
                try:
                    self.make_room(slot)
                    if aborted():raise InterruptedError('请求已取消')
                    slot.load()
                    slot.error=''
                    slot.ready=True
                    slot.recovery.success(time.monotonic())
                    self.note(slot.spec.name+' · 加载完成')
                except Exception as ex:
                    slot.release('加载未完成')
                    slot.error=str(ex)[:240]
                    self.note(slot.spec.name+' · '+slot.error,'warn')
                    raise
                finally:
                    with self.cv:
                        self.loading=None
                        self.cv.notify_all()
            if slot.closing or aborted():raise InterruptedError('请求已取消')
            yield slot
        finally:
            if reserved:
                with self.cv:
                    now=time.monotonic()
                    if slot.ready:
                        slot.heat=min(6,slot.heat+1) if now-slot.last<=90 else 1
                    slot.last=now
                    slot.active=False
                    self.cv.notify_all()
                self.app.ui_queue.put('redraw')
    def make_room(self,slot):
        s=adjusted(slot.spec,self.profile)
        needed=900
        if accel.weight(s):
            try:
                info=accel.estimate(s)
                needed=info['need']
                if not self.control.active and accel.read_mode(self.host.MODEL_ROOT)!='cpu':
                    gpu=accel.devices(self.host.MODEL_ROOT,self.host.PERSONAL)[0]
                    if gpu:needed=max(800,needed-max(0,gpu['free']-accel.MARGIN-512))
            except Exception:pass
        elif s.key=='laya':needed=1550
        elif s.final_category()==rec.TTS:needed=2400 if s.group=='tts' else 4600
        elif s.final_category()==rec.ASR:needed=1200
        elif s.final_category()==rec.JUDGE:
            try:needed=max(700,int(os.path.getsize(links.options(s.command,'--model')[0])*2.5/MB)+440)
            except (IndexError,OSError):needed=1550
        while True:
            with self.cv:
                reserve=self.limits()
                full=sum(x.ready for x in self.slots.values())>=self.capacity
                low=self.ram<needed+reserve
                if not full and not low:break
                candidates=self.candidates(slot)
                if not candidates:
                    if full:raise ValueError('驻留名额不足，未中断正在使用或常驻的模型。')
                    raise ValueError('可用内存约 '+accel.gb(self.ram)+'，需约 '+accel.gb(needed+reserve)+'（含系统预留）。请释放其他应用或换用更小的模型。')
                candidates[0].release('腾出驻留名额' if full else '内存不足')
            time.sleep(.18)
        if s.group=='tts':
            try:managed.vram_guard(s,{})
            except ValueError:
                with self.cv:
                    for x in self.candidates(slot):
                        if not x.backend or not getattr(x.backend,'compute','').startswith(('Vulkan','CUDA')):continue
                        x.release('为语音合成腾出显存')
                        try:managed.vram_guard(s,{});break
                        except ValueError:continue
                managed.vram_guard(s,{})
    def prepare_drawing(self,cancel):
        # Same lock and idle rules as the reaper. The public endpoints stay live;
        # the next real request, not a timer, reloads a released backend.
        with self.cv:
            if (self.dead.is_set() or self.loading is not None or self.waiters
                    or self.policy.data['profile']=='off'):return 0
            count=0
            for slot in self.candidates():
                if cancel.is_set():raise InterruptedError('已取消绘画')
                if slot.rt.adopted or self.policy.rule(slot.key)['mode']!='按需':continue
                if slot.spec.final_category()!=rec.CHAT or slot.recovery.busy:continue
                if not str(getattr(slot.backend,'compute','')).startswith(('CUDA','Vulkan')):continue
                if not slot.owned():continue
                slot.release('为本机绘画腾出显存')
                count+=1
            return count
    def sweep(self,manual=False):
        with self.cv:
            if self.loading is not None:return 0
            now=time.monotonic()
            n=0
            used,total=getattr(self.app,'vmem',(None,None))
            gpu_low=bool(total and used and total-used<420 and time.monotonic()-getattr(self.app,'gpu_time',0)<5)
            reserve=self.limits()
            for x in list(self.slots.values()):
                if x.ready and not x.active and not x.alive():
                    x.crashed()
                if not manual and not x.ready and not x.active and not x.closing and x.recovery.due and not self.dead.is_set():
                    if (x.pinned or not self.control.limited) and self.ram>=reserve and not gpu_low and not getattr(self.app,'_closing',False) and x.recovery.take(now):
                        self.warm(x.key,recover=True)
            for x in self.candidates():
                if manual:reason='手动释放'
                elif now-x.last>=idle_seconds(x):reason='游戏让行' if self.control.active else '空闲到期'
                elif sum(y.ready for y in self.slots.values())>self.capacity:reason='调整驻留上限'
                elif self.ram<reserve and now-x.last>=5:reason='系统内存紧张'
                elif gpu_low and now-x.last>=15 and getattr(x.backend,'compute','').startswith(('CUDA','Vulkan')):reason='显存紧张'
                else:continue
                x.release(reason)
                n+=1
                if not manual and reason in ('系统内存紧张','显存紧张'):break
            return n
    def reaper(self):
        while not self.dead.wait(2):
            try:
                self.limits()
                if self.slots:self.sweep()
            except Exception as ex:self.note('自动释放失败：'+str(ex),'warn')
    def warm(self,k,recover=False):
        slot=self.slots.get(k)
        if not slot:return
        if not recover:
            if slot.active or slot.waiting or slot.recovery.busy:return
            slot.recovery.reset()
        def run():
            try:
                if recover:self.note(slot.spec.name+f' · 异常恢复 {slot.recovery.count}/3')
                with self.lease(slot,wait=15):pass
                if recover:self.note(slot.spec.name+' · 已恢复')
            except Exception as ex:
                if recover:slot.recovery.failed(time.monotonic())
                self.note(('恢复' if recover else '预热')+'失败：'+str(ex),'warn')
        threading.Thread(target=run,daemon=True).start()

class Slot:
    def __init__(self,pool,rt):
        self.pool=pool
        self.rt=rt
        self.spec=rt.spec
        self.key=self.spec.key
        self.backend=None
        self.closing=False
        self.ready=False
        self.active=False
        self.waiting=0
        self.last=time.monotonic()
        self.heat=0
        self.recovery=Recovery()
        self.error=''
        self.loads=0
        self.requests=0
        self.port=None
        self.server=None
    @property
    def priority(self):return PRIORITY.index(self.pool.policy.rule(self.key)['priority'])
    @property
    def pinned(self):return self.pool.policy.rule(self.key)['mode']=='常驻'
    @property
    def status(self):
        if self.closing:return '停止中'
        if self.active:return '推理中' if self.ready else '加载中'
        if self.waiting:return '排队中'
        if self.recovery.text():return '已暂停' if self.recovery.blocked else '恢复中'
        if self.ready:return '常驻' if self.pinned else '已加载'
        return '待重试' if self.error else '待唤醒'
    def crashed(self):
        self.release('后端异常退出')
        self.recovery.failed(time.monotonic())
        self.error=self.recovery.text()
        self.pool.note(self.spec.name+' · '+self.error,'warn')
    def alive(self):return self.backend is not None and managed.live(self.backend)
    def open(self):
        self.server=Server((HOST,self.spec.port),Forward)
        self.server.slot=self
        self.thread=threading.Thread(target=self.server.serve_forever,args=(.1,),name='listen-'+str(self.spec.port),daemon=True)
        self.thread.start()
    def close(self):
        with self.pool.cv:
            if self.closing:return
            if self.active or self.waiting:
                raise ValueError(self.spec.name+' 正在处理请求，请在请求结束后停止。')
            self.closing=True
            try:self.release('停止服务')
            except Exception:self.closing=False;raise
            self.pool.slots.pop(self.key,None)
            self.pool.cv.notify_all()
        self.server.shutdown()
        self.server.server_close()
        self.rt.gate=None
        self.rt._push_state('stopped')
    def release(self,reason):
        if self.backend:
            self.backend.stop()
            if self.alive():raise ValueError('后端仍在运行')
            self.backend=None
        if self.ready:
            self.pool.releases+=1
            self.pool.note(self.spec.name+' · '+reason+'，已释放权重')
        self.ready=False
        self.heat=0
        self.port=None
    def load(self):
        from runners.local_process import LocalProcessRunner
        if self.backend:self.release('重新加载')
        s=adjusted(self.spec,self.pool.profile)
        gaming=self.pool.control.active
        if gaming and accel.weight(s):s=replace(s,command=arg(s.command,('-t','--threads'),min(2,max(1,(os.cpu_count() or 2)//2))))
        root=self.pool.host.MODEL_ROOT
        for force in ((True,) if gaming and accel.read_mode(root)=='auto' else (False,True)):
            cmd,compute,fallback=accel.launch(root,self.pool.host.PERSONAL,s,force)
            with socket.socket() as sock:
                sock.bind((HOST,0))
                port=sock.getsockname()[1]
            env=dict(s.env or {})
            if s.key=='laya':env.update(LAYA_PORT=str(port),LAYA_HOST=HOST)
            else:
                cmd=arg(cmd,('--port','-p'),port)
                cmd=arg(cmd,('--host',),HOST)
            if self.pool.profile=='eco':
                count=str(max(1,min(2 if gaming else 4,(os.cpu_count() or 2)//2)))
                env.update(OMP_NUM_THREADS=count,MKL_NUM_THREADS=count,OPENBLAS_NUM_THREADS=count)
            child=replace(s,command=cmd,port=port,env=env)
            self.port=port
            self.backend=LocalProcessRunner(child,self.rt._emit_log,lambda *a:None)
            self.backend.compute=compute
            self.pool.note(s.name+' · 正在唤醒'+(' · '+compute if compute else ''))
            self.backend.start()
            if self.pool.profile=='eco' and self.alive():
                try:psutil.Process(self.backend.proc.pid).nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
                except (psutil.Error,OSError,AttributeError):pass
            end=time.monotonic()+(175 if s.final_category()==rec.TTS else 125)
            while self.alive():
                if time.monotonic()>end:raise TimeoutError('后端加载超时，请检查模型和运行环境。')
                if self.pool.host.port_open(port,timeout=.08):
                    if managed.local_listener(self.pool.host,self.backend.proc,child):
                        health=managed.probe(port,timeout=.8)
                        if isinstance(health,dict) and health.get('error'):raise ValueError(str(health['error'])[:180])
                        if isinstance(health,dict) and (s.key=='laya' or managed.ready(child)):
                            self.loads+=1
                            return
                time.sleep(.22)
            if not fallback:raise RuntimeError('模型加载失败，请查看运行日志。')
            self.release('GPU 加载失败')
            self.pool.note(s.name+' · 改用 CPU 重试','warn')
    def owned(self):
        return self.alive() and managed.local_listener(self.pool.host,self.backend.proc,self.backend.spec)

class Server(ThreadingHTTPServer):
    allow_reuse_address=False
    daemon_threads=True
    request_queue_size=24
    def server_bind(self):
        if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        self.limit=threading.BoundedSemaphore(20)
        self.socket.bind(self.server_address)
        self.server_address=self.socket.getsockname()
    def process_request(self,request,address):
        if not self.limit.acquire(False):
            self.shutdown_request(request)
            return
        try:super().process_request(request,address)
        except Exception:self.limit.release();raise
    def process_request_thread(self,*args):
        try:super().process_request_thread(*args)
        finally:self.limit.release()

class Forward(BaseHTTPRequestHandler):
    """Bound exclusively to loopback. Never resolve a destination from the request."""
    protocol_version='HTTP/1.1'
    timeout=30
    def log_message(self,*args):pass
    def respond(self,status,obj):
        self.close_connection=True
        body=json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Connection','close')
        self.end_headers()
        if self.command!='HEAD':self.wfile.write(body)
    def gone(self):
        try:return bool(select.select([self.connection],[],[],0)[0]) and not self.connection.recv(1,socket.MSG_PEEK)
        except OSError:return True
    def body(self):
        limit=26*MB
        sizes=self.headers.get_all('Content-Length') or []
        enc=self.headers.get('Transfer-Encoding','').lower()
        if len(sizes)>1 or enc and sizes:raise ValueError('请求长度不明确')
        if not enc:
            n=int(sizes[0]) if sizes else 0
            if not 0<=n<=limit:raise ValueError('请求超过限制')
            raw=self.rfile.read(n)
            if len(raw)!=n:raise ValueError('请求不完整')
            return raw
        if enc!='chunked':raise ValueError('不支持的传输编码')
        raw=bytearray()
        for _ in range(65536):
            n=int(self.rfile.readline(100).split(b';')[0].strip(),16)
            if n<0 or n+len(raw)>limit:raise ValueError('分块长度不正确')
            if n==0:return bytes(raw)
            raw.extend(self.rfile.read(n))
            if self.rfile.read(2)!=b'\r\n':raise ValueError('分块不完整')
        raise ValueError('分块数量超限')
    def do_GET(self):
        self.close_connection=True
        slot=self.server.slot
        path=urlsplit(self.path).path.rstrip('/')
        if self.headers.get('Host','').split(':')[0].lower() not in (HOST,'localhost') or self.headers.get('Origin') and urlsplit(self.headers['Origin']).hostname not in (HOST,'localhost'):
            return self.respond(403,{'error':'仅支持本机客户端'})
        if self.command in ('GET','HEAD'):
            if path in ('','/health','/v1/health'):
                return self.respond(200,dict(status='ok',loaded=slot.ready,scheduled=True,state=slot.status))
            if path in ('/v1/models','/models'):
                return self.respond(200,dict(object='list',data=[dict(id=model_id(slot.spec),object='model',owned_by='local')]))
        valid={'/v1/chat/completions','/chat/completions','/v1/completions','/completion','/completions','/v1/responses','/responses',
               '/v1/embeddings','/embedding','/embeddings','/v1/rerank','/rerank','/v1/reranking','/reranking','/v1/audio/speech',
               '/v1/audio/transcriptions','/v1/classify','/v1/systemone','/v1/systemone/batch','/tokenize','/detokenize','/apply-template','/props','/v1/messages'}
        if path not in valid or not self.path.startswith('/'):return self.respond(404,{'error':'不支持此推理路径，可使用直连模式'})
        if not slot.pool.body_budget.acquire(False):return self.respond(429,{'error':'请求队列繁忙，请稍后重试'})
        try:self.route(slot)
        finally:slot.pool.body_budget.release()
    def route(self,slot,body=None):
        try:body=self.body() if body is None else body
        except (ValueError,OSError) as ex:return self.respond(400,dict(error=str(ex)))
        con=None
        sent=False
        try:
            with slot.pool.lease(slot,aborted=self.gone):
                con=http.client.HTTPConnection(HOST,slot.port,timeout=300)
                con.connect()
                if not slot.owned():raise RuntimeError('无法确认模型进程归属')
                headers={k:v for k,v in self.headers.items() if k.lower() in ('content-type','accept','authorization','x-api-key','anthropic-version','content-encoding')}
                con.request(self.command,self.path,body,headers)
                slot.requests+=1
                res=con.getresponse()
                if self.command=='POST' and 200<=res.status<300:slot.last_success=int(time.time())
                sent=True
                self.send_response(res.status)
                for k,v in res.getheaders():
                    if k.lower() in ('content-type','content-encoding','cache-control','content-disposition','retry-after','x-request-id'):self.send_header(k,v)
                self.send_header('Connection','close')
                if self.command!='HEAD' and res.status not in (204,304):self.send_header('Transfer-Encoding','chunked')
                self.end_headers()
                if self.command!='HEAD' and res.status not in (204,304):
                    while data:=res.read1(65536):
                        self.wfile.write(('%x\r\n'%len(data)).encode()+data+b'\r\n')
                    self.wfile.write(b'0\r\n\r\n')
                return 200<=res.status<300
        except (BrokenPipeError,ConnectionResetError,InterruptedError):pass
        except Exception as ex:
            if not sent and not self.gone():self.respond(503,dict(error=dict(message=str(ex)[:300],type='scheduler')))
        finally:
            if con:con.close()
    do_HEAD=do_POST=do_GET
