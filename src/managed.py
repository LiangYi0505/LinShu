"""Owned process tracking and sequential operations for the desktop controller."""
import os
import time
import threading
import ctypes
import json
import http.client
import subprocess
import links,accel
from ctypes import wintypes

class Job:
    """A private job, not a global job name. Only attach a fresh Popen's process handle."""
    def __init__(self,proc):
        self.handle=None
        if os.name!='nt' or proc.poll() is not None:return
        api=ctypes.WinDLL('kernel32',use_last_error=True)
        api.CreateJobObjectW.argtypes=[ctypes.c_void_p,wintypes.LPCWSTR]
        api.CreateJobObjectW.restype=wintypes.HANDLE
        api.AssignProcessToJobObject.argtypes=[wintypes.HANDLE,wintypes.HANDLE]
        api.TerminateJobObject.argtypes=[wintypes.HANDLE,wintypes.UINT]
        api.CloseHandle.argtypes=[wintypes.HANDLE]
        handle=api.CreateJobObjectW(None,None)
        if handle:
            if api.AssignProcessToJobObject(handle,int(proc._handle)):
                self.api=api
                self.handle=handle
            else:
                api.CloseHandle(handle)
    def end(self):
        return bool(self.handle and self.api.TerminateJobObject(self.handle,1))
    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle=None
    def __del__(self):
        self.close()

def live(rt):
    if getattr(rt,'gate',None) is not None:return True
    proc=rt.proc
    return proc is not None and proc.poll() is None

def probe(port,path='/health',timeout=.85):
    con=http.client.HTTPConnection('127.0.0.1',int(port),timeout=timeout)
    try:
        con.request('GET',path)
        resp=con.getresponse()
        if resp.status!=200:return None
        content=resp.read(262144)
        try:return json.loads(content)
        except ValueError:return None
    except (OSError,http.client.HTTPException):
        return None
    finally:
        con.close()

def pid_for(host,s):
    return host.pid_listening_on(s.port) if s.port else None

def matches(host,s):
    try:
        pid=pid_for(host,s)
        if not pid or not host.psutil:return False
        return links.match_cmd(s,host.psutil.Process(pid).cmdline())
    except Exception:return False

def local_listener(host,proc,s):
    if not s.port:return True
    if proc is None or proc.poll() is not None:return False
    pid=pid_for(host,s)
    if pid==proc.pid:return True
    try:
        return bool(pid and any(p.pid==pid for p in host.psutil.Process(proc.pid).children(recursive=True)))
    except Exception:return False

def ready(s):
    if not s.port:return True
    if s.group in ('embedding','rerank') or s.key=='qwen35' or s.key.startswith('ls_'):
        result=probe(s.port)
        return isinstance(result,dict) and result.get('status')=='ok'
    if s.group=='tts':
        health=probe(s.port)
        return (isinstance(health,dict)
            and (not health.get('model_dir') or os.path.basename(str(health['model_dir'])).casefold()==s.serves.casefold())
            and (health.get('loaded') is True or '--no-prewarm' in s.command))
    if s.key=='ollama-qwen25':
        health=probe(s.port,'/api/tags')
        return isinstance(health,dict) and any(m.get('name')==s.name for m in health.get('models',[]) if isinstance(m,dict))
    return True

def measured_limit(s):
    """Lower bound only, not a claim to predict peak memory."""
    if s.group=='tts':return 1200 if s.key=='tts_06b' else 3200
    if s.key=='qwen35' or s.group in ('embedding','rerank'):
        models=links.options(s.command,'-m','--model')
        if models:
            try:return int(os.path.getsize(os.path.join(s.cwd,models[0]))/1048576)
            except OSError:pass
    return 0

def vram_guard(s,record,reclaim=0):
    estimate=max(measured_limit(s),record.get(s.key,0))
    if not estimate:return
    try:
        p=subprocess.run(['nvidia-smi','--query-gpu=memory.free','--format=csv,noheader,nounits'],
                         capture_output=True,timeout=3,text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        free=float(p.stdout.splitlines()[0].strip())
    except (ValueError,IndexError,subprocess.SubprocessError,OSError):
        return
    if free+reclaim<estimate+768:
        raise ValueError(f'{s.name}：显存余量偏低，可用 {free:.0f} MB，预计需要 {estimate:.0f} MB，另预留 768 MB。')

def priority(specs):
    return sorted(specs,key=lambda k:(k!=links.PREFERRED.get(specs[k].group),k=='snowluma'))

class Manager:
    """All lifecycle writes pass through a single worker; polling never rewrites a pending state."""
    def __init__(self,app,host):
        self.app=app
        self.host=host
        self.pool=None
        if hasattr(host,'MODEL_ROOT') and hasattr(app,'library'):
            import dispatch
            self.pool=dispatch.Pool(app,host)
        self.lock=threading.RLock()
        self.cancel=threading.Event()
        self.busy=False
        self.pending=set()
        self.phase={}
        self.peak={}
        self.owned_watch={}
        self.stop_requested=False
        self.closing=False

    def active(self,rt):
        return live(rt) or rt.state in ('running','starting')

    def request(self,keys,mode='start',switch=False):
        keys=list(dict.fromkeys(keys))
        if self.closing or self.stop_requested or not keys:return False
        if self.busy:
            self.app.toast('上一项操作正在执行，请稍候。','error')
            return False
        if mode!='stop':
            reason=links.plan_error(keys,self.app.specs)
            if reason:
                self.app.toast(reason,'error')
                return False
        if mode!='recover':
            for k in keys:self.owned_watch.pop(k,None)
        self.cancel.clear()
        self.busy=True
        self.pending=set(keys)
        self.phase={k:'排队中' for k in keys}
        self.app.redraw()
        threading.Thread(target=self.worker,args=(keys,mode,switch),daemon=True,name='lifecycle').start()
        return True

    def report(self,text,ok=False,source='panel'):
        self.app.log('ok' if ok else 'warn',text,source)
        self.app.ui_queue.put(('notice',text,'ok' if ok else 'error'))

    def update(self,key,text):
        if self.phase.get(key)==text:return
        self.phase[key]=text
        self.app.ui_queue.put('redraw')

    def poll(self,k,rt):
        if k in self.pending or self.closing:return
        with self.lock:
            if k in self.pending or self.closing or self.app.runtimes.get(k) is not rt:return
            value=rt.compute_state()
            if value!=rt.state:rt._push_state(value)

    def remember(self,k,rt):
        import dispatch,copy
        if not self.pool or not dispatch.supported(rt.spec) or rt.adopted or getattr(rt,'gate',None):return
        if k not in self.owned_watch:
            self.owned_watch[k]=(rt,copy.deepcopy(rt.spec),dispatch.Recovery())
        self.owned_watch[k][2].success(time.monotonic())
    def recover_one(self):
        if self.busy or self.closing or self.stop_requested or getattr(self.app,'_closing',False):return
        if getattr(getattr(self.app,'content_page',None),'busy',False):return
        now=time.monotonic()
        for k,(rt,s,guard) in list(self.owned_watch.items()):
            if (self.app.runtimes.get(k) is not rt or rt.spec!=s or rt.adopted or rt.user_stopped or getattr(rt,'gate',None)):
                self.owned_watch.pop(k,None);continue
            if live(rt) or guard.blocked or guard.busy:continue
            if not guard.due:
                guard.failed(now)
                self.app.log('warn',s.name+' · '+guard.text())
            if guard.due and now>=guard.due:
                if any(self.active(other) and (links.collision(s,other.spec) or links.incompatible(s,other.spec))
                       for other in self.app.runtimes.values() if other is not rt):continue
                if self.pool and ((self.pool.ram and self.pool.ram<max(768,self.pool.slack)) or self.pool.control.limited):continue
                if guard.take(now):
                    self.app.log('info',s.name+f' · 异常恢复 {guard.count}/3')
                    if not self.request([k],mode='recover'):guard.failed(now)
                    return
    def stop_one(self,k):
        self.owned_watch.pop(k,None)
        rt=self.app.runtimes[k]
        if not live(rt):return
        self.update(k,'停止中')
        rt.stop()
        if live(rt):raise ValueError(rt.spec.name+' 未能停止，已取消后续操作。')
        if rt.spec.port:
            until=time.monotonic()+9
            while self.host.port_open(rt.spec.port,timeout=.10):
                if time.monotonic()>until:raise ValueError(f'{rt.spec.port} 仍被占用，不会强制结束其他进程。')
                time.sleep(.18)
        self.update(k,'已停止')

    def preflight(self,keys,switch):
        specs=self.app.specs
        reason=links.plan_error(keys,specs)
        if reason:raise ValueError(reason)
        for k in keys:
            if self.cancel.is_set():return
            self._checking=k
            s=specs[k]
            reason=links.validate(s,specs)
            if reason:raise ValueError(s.name+'：'+reason)
            if s.key==links.SHIM and 'qwen35' not in keys and not self.upstream_ok(s):
                raise ValueError('适配器需要先启动 8894 上的 Qwen3.5。')
            old=self.check_others(k,switch)
            if not old and not live(self.app.runtimes[k]) and s.port and not self.host.port_open(s.port,timeout=.1):
                ok,error=self.host.port_bindable(s.port)
                if not ok:raise ValueError(f'固定端口 {s.port} 无法使用：{error}')

    def upstream_ok(self,s):
        target=s.target_port()
        expected=self.app.specs.get('qwen35')
        return bool(expected and expected.port==target and self.host.port_open(target,timeout=.15)
                    and (getattr(self.app.runtimes['qwen35'],'gate',None) or matches(self.host,expected)) and ready(expected))

    def check_others(self,k,switch):
        s=self.app.specs[k]
        old=None
        for oid,other in list(self.app.runtimes.items()):
            if oid==k:continue
            conflict=links.incompatible(s,other.spec)
            overlap=links.collision(s,other.spec)
            if not (conflict or overlap):continue
            external=False
            if not live(other) and other.spec.port:
                external=self.host.port_open(other.spec.port,timeout=.12) and matches(self.host,other.spec)
            if not (self.active(other) or external):continue
            if conflict:raise ValueError(f'{s.name} 与 {other.spec.name} 资源冲突，请先停止冲突项。')
            if oid!=switch or not live(other):
                raise ValueError(f'{other.spec.name} 已在使用。未改动该服务，请先单独确认切换。')
            old=oid
        if s.port and self.host.port_open(s.port,timeout=.18) and not live(self.app.runtimes[k]):
            if old and self.app.specs[old].port==s.port and (getattr(self.app.runtimes[old],'gate',None) or local_listener(self.host,self.app.runtimes[old].proc,s)):
                return old
            if not matches(self.host,s):
                raise ValueError(f'端口 {s.port} 已被其他进程占用。未换端口，也未结束占用者。')
        return old

    def start_one(self,k,switch,restart=False,force_cpu=False):
        s=self.app.specs[k]
        rt=self.app.runtimes[k]
        self.update(k,'检查中')
        if k.startswith('component_snow_'):
            import components
            components.verify(s,self.cancel)
        old=self.check_others(k,switch)
        if self.cancel.is_set():return
        if k==links.SHIM and not self.upstream_ok(s):
            raise ValueError('上游 8894 未就绪，适配器暂不启动。')
        if restart:
            if rt.adopted or not live(rt):raise ValueError('仅可重启林枢本次启动的服务。')
            self.stop_one(k)
        if s.port and self.host.port_open(s.port,timeout=.1) and not old and not live(rt):
            if matches(self.host,s) and ready(s):
                rt.adopted=True
                rt._push_state('running')
                self.update(k,'外部运行')
                return
            raise ValueError(f'端口 {s.port} 正在使用，但无法确认服务已就绪。未触碰外部进程。')
        if old:
            oldrt=self.app.runtimes[old]
            reclaim=(oldrt.usage() or {}).get('vram_mb') or measured_limit(oldrt.spec)
            if self.pool and self.pool.handles(s):pass
            elif hasattr(self.app,'library') and accel.weight(s):
                accel.launch(self.host.MODEL_ROOT,self.host.PERSONAL,s)
            else:vram_guard(s,self.peak,reclaim)
            if self.cancel.is_set():return
            self.pending.add(old)
            self.stop_one(old)
            if self.cancel.is_set():return
            try:
                self.cancel.wait(.55)
                return self.start_one(k,None)
            except Exception as failed:
                if self.cancel.is_set() or live(rt):raise
                self.app.log('warn',f'切换未完成，尝试恢复 {oldrt.spec.name}。',old)
                try:
                    self.start_one(old,None)
                except Exception as rollback:
                    raise ValueError(f'{failed} 原服务未能恢复：{rollback}') from failed
                if self.cancel.is_set():return
                raise ValueError(f'{failed} 已恢复原服务 {oldrt.spec.name}。') from failed
        if getattr(rt,'gate',None):return
        if self.pool and not live(rt) and self.pool.handles(s):
            if not self.cancel.is_set():
                self.pool.attach(rt)
                self.update(k,rt.gate.status)
            return
        spawned=False
        fallback=False
        if not live(rt):
            if self.cancel.is_set():return
            if hasattr(self.app,'library') and accel.weight(s):
                self.update(k,'评估硬件')
                command,label,fallback=accel.launch(self.host.MODEL_ROOT,self.host.PERSONAL,s,force_cpu)
                rt._runner.next_command=command
                rt._runner.compute=label
                self.app.log('info',s.name+' · '+label)
            else:vram_guard(s,self.peak)
            if self.cancel.is_set():return
            ok,error=self.host.port_bindable(s.port)
            if not ok:raise ValueError(f'无法使用固定端口 {s.port}：{error}')
            self.update(k,'启动中')
            rt._push_state('starting')
            rt.start()
            spawned=True
        deadline=time.monotonic()+(180 if s.group=='tts' else 120)
        while not self.cancel.is_set():
            if not live(rt):
                if spawned and fallback and not self.cancel.is_set():
                    self.app.log('warn',s.name+' · GPU 加载失败，自动重试 CPU')
                    self.cancel.wait(.45)
                    if not self.cancel.is_set():return self.start_one(k,None,force_cpu=True)
                    return
                rt._push_state('error')
                raise ValueError(f'{s.name} 启动失败，详见日志。')
            state=rt.compute_state()
            if state=='running':
                rt._push_state('running')
                self.remember(k,rt)
                self.update(k,'已就绪')
                return
            if time.monotonic()>=deadline:
                if spawned:self.stop_one(k)
                raise ValueError(f'{s.name} 等待就绪超时。')
            self.update(k,'加载中')
            self.cancel.wait(.55)

    def worker(self,keys,mode,switch):
        source=keys[0] if len(keys)==1 else 'panel'
        self._checking=source
        try:
            with self.lock:
                if mode!='stop':self.preflight(keys,switch)
                for key in keys:
                    if self.cancel.is_set():break
                    self._checking=key
                    if mode=='stop':self.stop_one(key)
                    else:self.start_one(key,switch,mode=='restart')
                if not self.cancel.is_set():
                    self.report('已完成服务操作。' if not getattr(self.host,'PERSONAL',True) else '已完成服务操作，未改动 AstrBot 配置。',True,source)
        except Exception as exc:
            self.report(str(exc),source=self._checking)
        finally:
            if mode=='recover' and source in self.owned_watch:
                guard=self.owned_watch[source][2]
                if guard.busy:guard.failed(time.monotonic())
            self.phase={}
            self.pending=set()
            self.busy=False
            self.app.ui_queue.put('finished')

    def stop_owned(self,quit_after=False):
        self.owned_watch.clear()
        if self.busy:
            self.cancel.set()
            self.stop_requested=True
            self.closing=self.closing or quit_after
            return
        self.closing=quit_after
        self.stop_requested=False
        self.busy=True
        self.pending={k for k,rt in self.app.runtimes.items() if live(rt)}
        self.phase={k:'停止中' for k in self.pending}
        def end_all():
            failures=[]
            with self.lock:
                gw=getattr(self.app,'gateway',None)
                if gw and gw.enabled:
                    gw.close()
                    if not self.closing:
                        try:gw.persist(False,gw.keys)
                        except Exception as ex:failures.append(('panel',str(ex)))
                for k in sorted(self.pending,key=lambda x:x!=links.SHIM):
                    try:self.stop_one(k)
                    except Exception as exc:failures.append((k,str(exc)))
            self.pending=set()
            self.phase={}
            self.stop_requested=False
            if failures:
                self.closing=False
                for key,reason in failures:self.app.log('warn',reason,key)
                self.app.ui_queue.put(('notice','；'.join(reason for _,reason in failures),'error'))
            self.busy=False
            self.app.ui_queue.put('exit-ready' if self.closing else 'redraw')
        threading.Thread(target=end_all,daemon=True,name='owned-stop').start()
        self.app.redraw()

