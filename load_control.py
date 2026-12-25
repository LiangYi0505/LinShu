"""Live pressure governor. Process recognition is local; never open or change game processes."""
import time,os,threading
from pathlib import Path
import psutil
GAME_MODES={'off':'关闭','auto':'自动','on':'开启'}
KNOWN={'eldenring.exe','cyberpunk2077.exe','cs2.exe','r5apex.exe','r5apex_dx12.exe','overwatch.exe',
       'genshinimpact.exe','yuanshen.exe','starrail.exe','zenlesszonezero.exe','blackmythwukong.exe',
       'b1-win64-shipping.exe','valorant-win64-shipping.exe','league of legends.exe','gta5.exe','gta5_enhanced.exe',
       'fortniteclient-win64-shipping.exe','tslgame.exe','steamvr.exe','helldivers2.exe','dota2.exe','monsterhunterwilds.exe'}
def valid(options):
    games=options.get('games',[])
    return (options.get('game','off') in GAME_MODES and isinstance(games,list) and len(games)<=40
            and all(isinstance(p,str) and Path(p).is_absolute() and not p.startswith('\\\\') and p.lower().endswith('.exe') for p in games))
def detect(paths):
    selected={os.path.normcase(p) for p in paths}
    names={os.path.basename(p).casefold() for p in paths}
    for p in psutil.process_iter(['name']):
        try:
            name=(p.info['name'] or '').casefold()
            if name in KNOWN or (name in names and os.path.normcase(p.exe()) in selected):return True
        except (psutil.Error,OSError,ValueError):continue
    return False

class Governor:
    def __init__(self,policy):
        self.policy=policy;self.gaming=False;self.pressure=''
        self.free_gpu=None;self.cpu=None
        self.cool_until=0;self.game_until=0;self.hot=0
        self.lock=threading.Lock()
    @property
    def active(self):
        d=self.policy.data
        return d['profile']!='off' and (d.get('game')=='on' or d.get('game')=='auto' and self.gaming)
    @property
    def limited(self):return self.active or bool(self.pressure and self.policy.data['profile']=='auto')
    @property
    def label(self):
        if self.policy.data['profile']=='off':return '直连 · 不参与调度'
        if self.active:return '游戏让行'
        return self.pressure or '负载正常'
    def sample(self,ram,reserve,gpu,cpu,game,now):
        self.free_gpu=gpu;self.cpu=cpu
        if game:self.game_until=now+12
        elif self.policy.data.get('game')!='auto':self.game_until=0
        self.gaming=game or now<self.game_until
        self.hot=min(self.hot+1,5) if cpu>=93 else 0
        pressure=('内存紧张' if ram<reserve+448 else '显存紧张' if gpu is not None and gpu<600 else
                  'CPU 高负载' if self.hot>=3 else '')
        if pressure:self.pressure=pressure;self.cool_until=now+15
        elif now>=self.cool_until and ram>=reserve+640 and (gpu is None or gpu>=800) and cpu<85:self.pressure=''
    def update(self,app,ram,reserve):
        if not self.lock.acquire(False):return
        try:
            now=time.monotonic()
            used,total=getattr(app,'vmem',(None,None))
            gpu=max(0,total-used) if total and used is not None and now-getattr(app,'gpu_time',0)<10 else None
            d=self.policy.data
            game=d.get('game')=='auto' and d['profile']!='off' and detect(d.get('games',[]))
            self.sample(ram,reserve,gpu,psutil.cpu_percent(),game,now)
        finally:self.lock.release()
    def capacity(self,slots):
        if not self.limited:return self.policy.cap
        # Pinned models are protected and leave room for a demand slot within the configured cap.
        return min(self.policy.cap,1+sum(x.pinned for x in slots))
    def reserve(self,total):
        base=max(768,min(3072,total*.105))
        return base+(min(2048,total*.08) if self.active else 0)

def cpu_sample(runner,pids,now):
    current={}
    for pid in pids:
        try:
            proc=psutil.Process(pid)
            with proc.oneshot():
                times=proc.cpu_times()
                current[(pid,proc.create_time())]=times.user+times.system
        except (OSError,psutil.Error):continue
    previous=getattr(runner,'_cpu_sample',None)
    runner._cpu_sample=(now,current)
    if not previous:return None
    t,last=previous
    common=current.keys()&last.keys()
    if not common or now-t<.1 or now-t>12:return None
    delta=sum(max(0,current[k]-last[k]) for k in common)
    return min(100.,round(100*delta/((now-t)*(os.cpu_count() or 1)),1))
