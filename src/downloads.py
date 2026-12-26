"""Persistent two-lane download queue. Workers never touch Tk or the model registry."""
import hashlib,json,os,re,threading,time,shutil,tempfile,uuid,http.client,urllib.parse
from pathlib import Path
import engines as e,download_nodes as dn,recognize as r

ACTIVE=('等待中','下载中','暂停中')
READY='待安装'

class CacheMismatch(ValueError):
    pass

def identity(v):
    """The content fingerprint predates source_files; extra routes don't discard partials."""
    fields=[v['repo'],v.get('rev'),v.get('github'),v['files']]
    return hashlib.sha256(json.dumps(fields,sort_keys=True).encode()).hexdigest()
def atomic(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        try:f.write(data);f.flush();os.fsync(f.fileno())
        except Exception:f.close();tmp.unlink(missing_ok=True);raise
    try:tmp.replace(path)
    finally:tmp.unlink(missing_ok=True)
def parse_link(text,recipes):
    u=urllib.parse.urlsplit(text.strip())
    if u.scheme!='https' or u.netloc not in dn.DOMAINS.values():raise ValueError('请粘贴 HF、HF-Mirror、魔搭或 GitHub 的 HTTPS 地址。')
    node=next(k for k,d in dn.DOMAINS.items() if d==u.netloc)
    parts=urllib.parse.unquote(u.path).strip('/').split('/')
    if node=='ms' and parts[0]=='models':parts.pop(0)
    if len(parts)<2 or not all(re.fullmatch('[A-Za-z0-9_.-]+',p) and p not in ('.','..') for p in parts[:2]):
        raise ValueError('请提供完整的模型仓库或文件链接。')
    repo='/'.join(parts[:2]).casefold()
    results=[]
    for v in recipes:
        mapped=v.get('source_files',{}).get(node,v)
        if node=='gh':
            sources=[v.get('github',''),v.get('project','')]
            if not any(urllib.parse.urlsplit(x).path.strip('/').casefold().split('/')[:2]==repo.split('/') for x in sources):continue
            if parts[2:4] in (['releases','tag'],['releases','download']):
                release=urllib.parse.urlsplit(v.get('github','')).path.strip('/').split('/')
                if len(release)!=5 or len(parts)<5 or '/'.join(release[:2]).casefold()!=repo or release[4]!=parts[4]:continue
                if len(parts)>5 and '/'.join(parts[5:]) not in {f['name'] for f in v['files']}:continue
        elif mapped['repo'].partition('#')[0].casefold()!=repo:continue
        elif len(parts)>2 and parts[2] in ('blob','resolve','tree'):
            # A pasted file is a lookup in the verified per-site manifest, not a
            # request to fetch a similarly named file from some other revision.
            if len(parts)<4 or parts[3] not in ('master','main',mapped.get('rev')):continue
            if parts[2] in ('blob','resolve') and '/'.join(parts[4:]) not in {f['name'] for f in mapped['files']}:continue
        results.append(v)
    if not results:raise ValueError('已识别链接，目录中没有匹配的已校验权重。可先更新模型目录或下载后本地导入。')
    return node,results

def pinned(path,f,token,out=None,tick=None):
    if not path.is_file() or r.linked(path) or path.stat().st_nlink!=1 or path.stat().st_size!=f['size']:raise ValueError('下载缓存缺失或大小异常，请重新下载。')
    sha=f.get('sha256')
    h=hashlib.sha256() if sha else hashlib.sha1(b'blob '+str(f['size']).encode()+b'\0',usedforsecurity=False)
    with path.open('rb') as source:
        while block:=source.read(2*r.SIZE):
            r.check(token);h.update(block)
            if out:out.write(block)
            if tick:tick(source.tell())
    if h.hexdigest()!=(sha or f.get('blob')):raise ValueError('缓存校验未通过，请重新下载。')

class Queue:
    def __init__(self,library,recipes):
        self.lib=library;self.recipes=recipes
        self.path=library.file.parent/'linshu_downloads.json'
        self.lock=threading.RLock();self.limiter=threading.Lock()
        self.stopped=False;self.jobs=[];self.running={};self.limit=0;self.due=0
        self.problem='';self.parallel=2;self.auto=False
        if self.path.exists():
            try:
                obj=json.loads(self.path.read_bytes())
                if obj['version']!=1 or obj['limit'] not in (0,1,2,5,10,20,50) or obj['parallel'] not in (1,2,3):raise ValueError()
                self.limit=obj['limit'];self.parallel=obj['parallel'];self.auto=obj.get('auto') is True
                for j in obj['jobs']:
                    if not re.fullmatch('[a-f0-9]{32}',j['id']) or any(x['id']==j['id'] for x in self.jobs):raise ValueError()
                    if not isinstance(j['routes'],list) or not j['routes'] or not all(k in dn.DOMAINS for k in j['routes']):raise ValueError()
                    if not isinstance(j['store'],str) or not Path(j['store']).is_absolute() or j['store'].startswith('\\\\'):raise ValueError()
                    if j['state'] not in (*ACTIVE,READY,'已暂停','安装中','已完成','失败','版本已变') or not isinstance(j.get('note'),str) or not isinstance(j.get('node'),str):raise ValueError()
                    if not isinstance(j['name'],str) or type(j['total'])!=int or j['total']<=0 or type(j['done'])!=int:raise ValueError()
                    if j['state'] in ACTIVE or j['state']=='安装中':
                        j.update(state='已暂停',note='上次未完成，点击继续')
                    j.update(speed=0,tick=0)
                    current=self.get(j)
                    if not current and j['state']!='已完成':j.update(state='版本已变',note='请按最新清单新建任务',auto=False)
                    elif current and j['state'] in ('已暂停','失败'):
                        # v1 jobs may contain inferred (never verified) ModelScope
                        # routes. Drop only obsolete alternatives. A single pinned
                        # route must never silently switch to another host.
                        supported=[k for k in j['routes'] if dn.supports(current,k)]
                        if not supported:
                            j.update(state='已暂停',note='原来源已不可用，请点击「换源」继续。')
                        elif supported!=j['routes']:
                            j.update(routes=supported,note='已保留断点，继续时仅使用清单中的可用来源。')
                    self.jobs.append(j)
            except Exception:self.problem='任务记录损坏，已保留原文件。';self.jobs=[]
    def get(self,j):
        return next((v for v in self.recipes if identity(v)==j['ref']),None)
    def save(self):
        if self.problem:raise ValueError(self.problem)
        data=dict(version=1,jobs=self.jobs,parallel=self.parallel,limit=self.limit,auto=self.auto)
        atomic(self.path,json.dumps(data,ensure_ascii=False).encode())
    def snapshots(self):
        with self.lock:return [dict(j) for j in self.jobs]
    def settings(self,**changes):
        with self.lock:
            for k,v in changes.items():setattr(self,k,v)
            self.due=0
            self.save();self.pump()
    def folder(self,j):
        root=Path(j['store'])
        p=root/'.linshu-downloads'/j['id']
        if root.resolve()!=root or p.resolve()!=p or root.drive.startswith('\\\\'):raise ValueError('下载目录已移动或指向链接。')
        return p
    def add(self,v,routes):
        with self.lock:
            ref=identity(v)
            current=next((t for t in self.recipes if identity(t)==ref),None)
            if current is None:raise ValueError('目录已变化，请重新选择。')
            if not routes or not all(k in dn.DOMAINS and dn.supports(current,k) for k in routes):raise ValueError('没有可用下载节点。')
            v=current
            old=next((j for j in self.jobs if j['ref']==ref and j['state']!='已完成'),None)
            if old:
                if old['state'] in ('失败','已暂停'):
                    self.action(old['id'],'start',routes)
                return old['id']
            j=dict(id=uuid.uuid4().hex,ref=ref,store=str(self.lib.store.resolve()),name=v['name'],routes=list(routes),
                   state='等待中',done=0,total=v['size'],speed=0,node='',note='',auto=self.auto,tick=0)
            dest=self.folder(j)
            dest.parent.mkdir(parents=True,exist_ok=True)
            reserved=sum(max(0,x['total']-x['done']) for x in self.jobs if x['state'] in ACTIVE and x['store']==j['store'])
            if shutil.disk_usage(dest.parent).free<reserved+v['size']+100*r.SIZE:raise ValueError('可用空间不足，已计入排队任务。')
            self.jobs.append(j)
            try:self.save()
            except Exception:self.jobs.remove(j);raise
            self.pump()
            return j['id']
    def pump(self):
        for j in self.jobs:
            if self.stopped or len(self.running)>=self.parallel:break
            if j['state']!='等待中' or j['id'] in self.running:continue
            stop=threading.Event()
            self.running[j['id']]=stop
            j.update(state='下载中',speed=0,note='连接节点…')
            threading.Thread(target=self.worker,args=(j,stop),daemon=True,name='model-transfer').start()
    def pace(self,n,token):
        with self.limiter:
            if not self.limit:return
            now=time.monotonic()
            due=max(now,self.due)
            self.due=due+n/(self.limit*r.SIZE)
        if token.wait(max(0,due-now)):r.check(token)
    def worker(self,j,token):
        state=READY;note='完整性校验通过'
        try:
            v=self.get(j)
            if v is None:raise ValueError('模型目录版本已经变更')
            folder=self.folder(j);folder.mkdir(exist_ok=True,parents=True)
            total=0;routes=j['routes'].copy()
            for i,f in enumerate(v['files']):
                r.check(token)
                part=folder/(str(i)+'.part')
                for k in tuple(routes):
                    if not dn.supports(v,k):raise ValueError('下载节点变化，请重新选择。')
                    n0=part.stat().st_size if part.exists() else 0
                    start=time.monotonic()
                    with self.lock:j.update(node=k,note=f['name'],done=total+n0,speed=0,tick=start)
                    def report(n):
                        now=time.monotonic()
                        with self.lock:
                            previous=j['done'];dt=now-j['tick']
                            if dt>.25 or n==f['size']:
                                j.update(speed=round(max(0,total+n-previous)/max(dt,.02)),tick=now,done=total+n)
                    try:
                        try:
                            e.transfer_file(v,k,f,part,token,report,quick=len(routes)>1,resume=True,pace=self.pace)
                        except ValueError:
                            # transfer_file discards invalid resume bytes. Retry once
                            # from zero on the SAME authorized source, never on cancel.
                            if not n0 or part.exists():raise
                            r.check(token)
                            e.transfer_file(v,k,f,part,token,report,quick=len(routes)>1,resume=True,pace=self.pace)
                        break
                    except (InterruptedError,PermissionError):raise
                    except (ValueError,OSError,http.client.HTTPException) as exc:
                        if getattr(exc,'errno',None)==28:raise
                        r.check(token)
                        routes.remove(k);routes.append(k)
                        problem=str(exc).split('?')[0][:115]
                else:raise ValueError('未完成 · '+problem)
                total+=f['size']
                with self.lock:j['done']=total
            r.check(token)
        except InterruptedError:state='已暂停';note='已保留断点'
        except Exception as ex:state='失败';note=str(ex).split('?')[0][:155]
        if state!=READY:
            try:
                folder=self.folder(j)
                total=sum(min(p.stat().st_size,f['size']) for i,f in enumerate(v['files'])
                          if (p:=folder/(str(i)+'.part')).is_file() and not r.linked(p))
                with self.lock:j['done']=total
            except (OSError,ValueError,TypeError,UnboundLocalError):pass
        with self.lock:
            if token.is_set():state='已暂停';note='已保留断点'
            j.update(state=state,speed=0,note=note)
            self.running.pop(j['id'],None)
            try:self.save()
            except Exception:self.problem='无法保存下载记录，请检查磁盘。';return
            self.pump()
    def batch(self,idents,op):
        """Pause queued and running transfers together, or resume paused ones only."""
        if op not in ('pause','start'):raise ValueError('未知的批量操作。')
        wanted=set(idents)
        if not wanted:return
        with self.lock:
            changes=[]
            for j in self.jobs:
                if j['id'] not in wanted:continue
                if op=='pause' and j['state'] in ('等待中','下载中'):
                    new='暂停中' if j['id'] in self.running else '已暂停'
                elif op=='start' and j['state']=='已暂停':
                    v=self.get(j)
                    if not v or not j['routes'] or not all(dn.supports(v,k) for k in j['routes']):
                        raise ValueError('请先为「'+j['name']+'」换一个可用的下载源。')
                    new='等待中'
                else:continue
                changes.append((j,j['state'],new))
            if not changes:return
            for j,_,new in changes:j['state']=new
            try:self.save()
            except Exception:
                for j,old,_ in changes:j['state']=old
                raise
            for j,_,new in changes:
                if new=='暂停中':self.running[j['id']].set()
            self.pump()

    def action(self,ident,op,routes=None):
        with self.lock:
            j=next(x for x in self.jobs if x['id']==ident)
            if op=='pause':
                if ident in self.running:j['state']='暂停中';self.running[ident].set()
                elif j['state']=='等待中':j['state']='已暂停'
            elif op=='start' and j['state'] in ('已暂停','失败',READY):
                v=self.get(j)
                routes=routes if routes is not None else j['routes']
                if not v or not routes or not all(k in dn.DOMAINS and dn.supports(v,k) for k in routes):
                    raise ValueError('节点不可用，请重新选择。')
                j.update(routes=list(routes),state='等待中',note='等待空闲下载位')
            elif op=='forget' and ident not in self.running and j['state']!='安装中':
                self.discard(j);self.jobs.remove(j)
            self.save();self.pump()
    def discard(self,j):
        folder=self.folder(j)
        if not folder.is_dir():return
        for part in folder.iterdir():
            if re.fullmatch('[0-9]+[.]part',part.name) and part.is_file() and not r.linked(part):part.unlink()
        if not any(folder.iterdir()):folder.rmdir()
    def claim(self,ident):
        with self.lock:
            j=next(t for t in self.jobs if t['id']==ident)
            if j['state']!=READY:raise ValueError('请等待校验完成。')
            v=self.get(j)
            if not v:raise ValueError('清单已变更，请重新选择。')
            if self.lib.store.resolve()!=Path(j['store']):raise ValueError('模型目录已更换，请先切回原目录。')
            j.update(state='安装中',auto=False)
            self.save()
            return j,v
    def complete(self,j,ok,note,*,repair=False):
        with self.lock:
            j.update(state='已完成' if ok else '失败' if repair else READY,note=note[:210],auto=False)
            if ok:
                try:self.discard(j)
                except OSError:j['note']+=' · 缓存待清理'
            self.save()
    def materialize(self,j,v,dest,token,report):
        if shutil.disk_usage(dest).free<v['size']+100*r.SIZE:raise ValueError('安装还需 '+r.human(v['size'])+' 临时空间。')
        base=self.folder(j);done=0
        for i,f in enumerate(v['files']):
            path=dest/r.safe(f.get('local',f['name']))
            path.parent.mkdir(exist_ok=True,parents=True)
            with path.open('xb') as output:
                try:pinned(base/(str(i)+'.part'),f,token,output,lambda n:report('复核并准备安装',done+n,v['size']))
                except (ValueError,FileNotFoundError) as exc:
                    raise CacheMismatch('下载缓存异常，点「重试」重新核对，只补缺失或损坏的文件。') from exc
            done+=f['size']
    def close(self):
        with self.lock:
            self.stopped=True
            for stop in self.running.values():stop.set()
            if self.running:
                try:self.save()
                except OSError:pass
