"""Conservative maintenance of the import library. Personal and linked weights are read-only."""
import os,time,json,shutil,hashlib,uuid,threading,re
from pathlib import Path
from collections import defaultdict
import downloads,recognize as r,engines as e,links

DAY=86400
def regular(path):
    return path.is_file() and not r.linked(path) and path.stat().st_nlink==1
def real(path):
    p=Path(path).absolute()
    if p.drive.startswith('\\\\') or p.resolve()!=p or p.is_symlink() or (p.exists() and r.linked(p)):
        raise ValueError('不支持链接或网络目录：'+p.name)
    return p
def stamp(path):
    st=path.stat()
    return st.st_size,st.st_mtime_ns
def manifest(folder,cancel,strict=False):
    files={}
    def fail(ex):
        if strict:raise ex
    if not folder.is_dir():return files
    for base,dirs,names in os.walk(folder,onerror=fail):
        r.check(cancel)
        dirs.sort()
        for d in dirs.copy():
            p=Path(base)/d
            if r.linked(p):
                if strict:raise ValueError('包含链接：'+p.name)
                dirs.remove(d)
            elif not strict and d.startswith('.linshu-'):dirs.remove(d)
        for name in sorted(names):
            path=Path(base)/name
            try:
                if not regular(path):
                    if strict:raise ValueError('不支持共享文件或链接：'+name)
                    continue
                files[path.relative_to(folder).as_posix()]=stamp(path)
            except OSError as ex:fail(ex)
    return files
def size(files):return sum(x[0] for x in files.values())
def digest(path,cancel,out=None):
    h=hashlib.sha256()
    before=stamp(path)
    with path.open('rb') as f:
        while block:=f.read(4*r.SIZE):
            r.check(cancel);h.update(block)
            if out:out.write(block)
    if stamp(path)!=before:raise ValueError('文件已变化，请重新扫描。')
    return h.hexdigest()
def fingerprint(files):
    return hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()

class History:
    """One timestamp per model, no prompts, responses or credentials."""
    def __init__(self,root):
        self.path=Path(root)/'linshu_last_use.json'
        self.guard=threading.Lock();self.error=False
        self.data={}
        if self.path.exists():
            try:
                d=json.loads(self.path.read_bytes())
                if not isinstance(d,dict):raise ValueError()
                self.data={k:t for k,t in d.items() if isinstance(t,int) and 0<t<=time.time()+DAY}
            except Exception:self.error=True
    def use(self,k,when=None):
        now=int(when or time.time())
        if self.error or now-self.data.get(k,0)<900:return
        with self.guard:
            try:
                self.data={**self.data,k:now}
                downloads.atomic(self.path,json.dumps(self.data).encode())
            except OSError:self.error=True
    def label(self,k):
        if k not in self.data:return '暂无使用记录'
        age=max(0,int((time.time()-self.data[k])/DAY))
        return ('低频 · ' if age>=30 else '')+(f'{age} 天前' if age else '今天使用过')

def managed_dir(lib,k,it):
    if not re.fullmatch('ls_[a-f0-9]{12}',k) or not it.get('path') or it.get('engine')=='external':return None
    folder=Path(it['path']).parent
    if folder.parent!=lib.store or not folder.name.endswith('-'+k):return None
    if not it.get('files') or it['path'] not in it['files'] or any(Path(p).parent!=folder for p in it['files']):return None
    return folder

def inspect(lib,specs,history,extra,cancel,report,deep=False):
    if extra:
        extra=real(extra)
        if not extra.is_dir() or not extra.name or extra.is_relative_to(lib.engines.home) or any(x.lower().startswith('.linshu-') for x in extra.parts):
            raise ValueError('请选择本地模型子目录，不要选择整块磁盘、缓存或运行环境。')
    rows=[];known={};by_size=defaultdict(list)
    total=0;count=0;seen=set();folders={}
    def add(tag,title,info,path=None,key=None,action=None,**kw):
        rows.append(dict(tag=tag,title=title,info=info,path=path,key=key,action=action,**kw))
    def weight(path):
        nonlocal total,count
        p=Path(path).resolve()
        if p in seen or not p.is_file():return
        seen.add(p);count+=1
        n=p.stat().st_size;total+=n
        if n:by_size[n].append(p)
    for k,it in lib.entries.copy().items():
        if not it.get('path') or it.get('engine')=='external':continue
        r.check(cancel)
        paths=[Path(p) for p in it.get('files') or [it['path']]]
        for p in paths:known[p.resolve()]=k
        path=Path(it['path'])
        report('检查 · '+it['name'],0,0)
        folder=managed_dir(lib,k,it)
        if folder:folders[folder]=k
        state='已收录';detail=history.label(k)
        try:
            if not path.is_file() or not all(p.is_file() for p in paths):raise ValueError('主文件或权重分片缺失')
            for p in paths:weight(p)
            if it.get('stamp') and r.fingerprint(paths)!=it['stamp']:raise ValueError('文件大小或首尾内容变动')
            if it.get('engine')=='tts' and not (path.parent/'speech_tokenizer'/'model.safetensors').exists():raise ValueError('缺少语音分词器')
            rec=next((v for v in e.RECIPES if v['repo']==it.get('repo')),None)
            if rec and it.get('revision') and rec.get('rev')!=it['revision']:
                state='可更新';detail='目录提供了不同的锁定版本 · 不自动替换'
            elif deep and rec and it.get('revision')==rec.get('rev') and folder:
                for f in rec['files']:
                    name=r.safe(f.get('local',f['name']))
                    downloads.pinned(folder/(name.name if name.suffix.lower()=='.gguf' else name),f,cancel)
                detail='完整校验通过 · '+detail
            elif detail.startswith('低频'):state='低频'
            if folder and folder.is_dir():n=size(manifest(folder,cancel))
            else:n=sum(p.stat().st_size for p in paths)
            detail=r.human(n)+'  ·  '+detail
        except InterruptedError:raise
        except (ValueError,OSError) as ex:state='异常';detail=str(ex)
        add(state,it['name'],detail,path,k,'update' if state=='可更新' else 'detail')
    for k,s in specs.copy().items():
        if k in lib.entries or not s.command or s.is_bridge:continue
        args=links.options(s.command,'-m','--model')
        base=lib.file.parent/'models'
        if s.group=='tts' and not args and s.serves:args=[s.serves]
        if k=='laya' and any(Path(a).name=='laya_serve_local.py' for a in s.command):
            args+=[str(base/d) for d in ('CharacterModels','GenieData') if (base/d).is_dir()]
        for raw in args:
            p=Path(s.cwd or '',raw)
            if s.group=='tts':p=base/raw
            if not p.is_absolute() or not (p.is_dir() or p.suffix.lower() in r.WEIGHTS|{'.gguf'}):continue
            p=p.resolve()
            if p in known:continue
            known[p]=k
            if not p.exists():add('异常',s.name,'原有服务权重缺失 · 只读',p,k);continue
            if p.is_dir():
                n=size(manifest(p,cancel))
                for f in r.enumerate_files(p,cancel):weight(f)
            else:n=p.stat().st_size;weight(p)
            add('原有服务',s.name+(' · '+p.name if len(args)>1 else ''),r.human(n)+'  ·  只读  ·  '+history.label(k),p,k)
    for root in dict.fromkeys([lib.store,extra]):
        if not root or not root.is_dir():continue
        report('发现本地权重 · '+root.name,0,0)
        try:
            for path in r.enumerate_files(root,cancel):
                p=path.resolve()
                if p in seen or p.is_relative_to(lib.engines.home):continue
                weight(p)
                if p in known or any(parent in known or parent in folders for parent in p.parents):continue
                if p.is_relative_to(lib.store/'LinShu-Art'):
                    add('绘画组件',p.name,r.human(p.stat().st_size)+'  ·  在 AI 绘画中使用，不单独导入',p)
                    continue
                if p.parent.name.lower().startswith('qwen3-tts-tokenizer'):
                    add('语音组件',p.parent.name,r.human(p.stat().st_size)+'  ·  分词器，不独立启动',p)
                    continue
                add('未收录',p.name,r.human(p.stat().st_size)+'  ·  '+str(p.parent),p,action='import')
        except InterruptedError:raise
        except (ValueError,OSError) as ex:add('异常',root.name,str(ex))
    for files in by_size.values():
        if len(files)<2:continue
        groups=defaultdict(list)
        for path in files:
            r.check(cancel)
            try:groups[r.fingerprint([path])].append(path)
            except OSError:continue
        for group in groups.values():
            if len(group)<2:continue
            confirmed=defaultdict(list)
            for path in group:
                report('核实重复文件 · '+path.name,0,0)
                try:confirmed[digest(path,cancel)].append(path)
                except InterruptedError:raise
                except (OSError,ValueError) as ex:add('异常',path.name,str(ex),path)
            for same in confirmed.values():
                if len(same)>1:add('重复',same[0].name,f'{len(same)} 份完全相同 · 单份 '+r.human(same[0].stat().st_size),same[0],action='compare',paths=same)
    home=lib.engines.home
    modes={r.mode(i) for i in lib.entries.values() if i.get('engine')}
    runtime=0
    env_groups=defaultdict(list)
    cache_bytes=0
    if home.is_dir():
        for p in home.iterdir():
            if not p.is_dir() or r.linked(p) or p.name in ('temp','studio','.linshu-vault'):continue
            files=manifest(p,cancel);n=size(files);runtime+=n
            if 'Scripts/python.exe' in files and 'pyvenv.cfg' in files and n:
                env_groups[tuple((k,v[0]) for k,v in files.items())].append((p,files))
            unused=p.name in {k+'-cpu-v1' for k in ('judge','emotion','tts','asr') if k not in modes}
            safe=not lib.error and (p.name=='cache' or unused) and not referenced(p,specs)
            if safe and p.name=='cache':
                archives=cache_archives(files)
                cache_bytes=size(archives)
                if cache_bytes:
                    add('可整理','过期安装包',f'{len(archives)} 个运行环境安装包 · 最多可释放 '+r.human(cache_bytes),p,
                        action='clean',sign=fingerprint(archives),archives=archives,amount=cache_bytes)
            add('可整理' if safe else '运行环境',p.name,r.human(n)+'  ·  '+('下载缓存' if p.name=='cache' else '未被引用' if safe else '运行环境'),p,action='archive' if safe else None,sign=fingerprint(files))
    for group in env_groups.values():
        if len(group)<2:continue
        candidates=[p for p,_ in group]
        if not deep:
            add('运行环境','疑似重复环境','文件清单与大小相同，点深度校验核实',candidates[0])
            continue
        confirmed=defaultdict(list)
        for p,files in group:
            try:
                if manifest(p,cancel,True)!=files:continue
                report('核对运行环境 · '+p.name,0,0)
                confirmed[tuple(digest(p/k,cancel) for k in files)].append(p)
            except InterruptedError:raise
            except (ValueError,OSError):continue
        for same in confirmed.values():
            if len(same)>1:add('重复','运行环境',f'{len(same)} 份文件内容相同 · 仅对比，不删除',same[0],action='compare',paths=same)
    if lib.store.is_dir():
        for p in lib.store.glob('.linshu-import-*'):
            if not p.is_dir() or r.linked(p) or time.time()-p.stat().st_mtime<7*DAY:continue
            files=manifest(p,cancel)
            if not lib.error and not referenced(p,specs):add('可整理',p.name,r.human(size(files))+'  ·  7 天前的导入残留',p,action='archive',sign=fingerprint(files))
    order=['异常','重复','可更新','未收录','可整理','低频','已收录','原有服务','语音组件','运行环境']
    return dict(rows=sorted(rows,key=lambda v:order.index(v['tag'])),total=total,count=count,runtime=runtime,cache_bytes=cache_bytes)
def cache_archives(files):
    # Only old standalone package archives, not unpacked libraries, checkpoints,
    # per-user settings, active partials or the model store.
    return {k:v for k,v in files.items() if re.fullmatch(r'(?:wheels|sdists)-v[0-9]+/(?:[^/]+/)*[^/]+\.whl',k)
            and v[1]<(time.time()-7*DAY)*1e9}

def clean_archives(lib,specs,row,cancel,report):
    p=real(row['path'])
    if (lib.error or p!=lib.engines.home/'cache' or p.is_relative_to(lib.store)
            or lib.store.is_relative_to(p) or referenced(p,specs)):
        raise ValueError('缓存位置不独立或正在使用，未清理。')
    if any(Path(f).resolve().is_relative_to(p) for v in lib.entries.values()
           for f in [v.get('path'),*v.get('files',[])] if f):raise ValueError('模型引用了缓存，已跳过。')
    chosen=cache_archives(manifest(p,cancel))
    if not chosen or fingerprint(chosen)!=row['sign']:raise ValueError('缓存已变化，请重新检查后再清理。')
    for i,(rel,signature) in enumerate(chosen.items()):
        r.check(cancel)
        path=real(p/rel)
        if not path.is_relative_to(p) or not regular(path) or stamp(path)!=signature:
            raise ValueError('文件发生变化，已停止。')
        report('清理过期安装包',i,len(chosen))
        path.unlink()
    return size(chosen)

def referenced(folder,specs):
    for s in specs.values():
        for word in (s.cwd,*(s.command or [])):
            try:
                p=Path(str(word))
                if p.is_absolute() and p.resolve().is_relative_to(folder):return True
            except (ValueError,OSError):pass
    return False

def journal(lib):return real(lib.file.parent/'linshu-maintenance')
def write(lib,record):
    j=journal(lib);j.mkdir(exist_ok=True,parents=True)
    dest=j/(str(time.time_ns())+'-'+uuid.uuid4().hex+'.json')
    downloads.atomic(dest,json.dumps(record,ensure_ascii=False).encode())
    return dest

def allowed(lib,p):
    return ((p.parent==lib.engines.home and p.name in ('cache','judge-cpu-v1','asr-cpu-v1','tts-cpu-v1','emotion-cpu-v1'))
            or (p.parent==lib.store and re.fullmatch(r'\.linshu-import-[A-Za-z0-9_-]+',p.name)))
def archive(lib,specs,row,cancel):
    if lib.error:raise ValueError(lib.error)
    p=real(row['path'])
    if not allowed(lib,p) or referenced(p,specs) or not p.is_dir():raise ValueError('不属于可隔离目录或仍在使用。')
    if p.parent==lib.store and time.time()-p.stat().st_mtime<7*DAY:raise ValueError('近期的临时文件不可隔离。')
    if any(p.name==r.mode(v)+'-cpu-v1' for v in lib.entries.values() if v.get('engine')):raise ValueError('模型仍需此环境。')
    files=manifest(p,cancel,True)
    if fingerprint(files)!=row['sign']:raise ValueError('内容有变化，请重新扫描。')
    dest=real(p.parent/'.linshu-vault'/uuid.uuid4().hex)
    dest.parent.mkdir(exist_ok=True)
    if dest.exists():raise ValueError('隔离目录重复')
    r.check(cancel)
    record=write(lib,dict(kind='archive',source=str(p),backup=str(dest),sign=row['sign']))
    p.rename(dest)
    return record

def migration_plan(lib):
    if lib.error:raise ValueError(lib.error)
    return {k:managed_dir(lib,k,it) for k,it in lib.entries.items() if managed_dir(lib,k,it)}
def migrate(lib,where,cancel,report):
    eligible=migration_plan(lib)
    if not eligible:raise ValueError('没有可迁移的林枢自管模型。')
    target=real(where)
    if not target.is_dir() or any(target.is_relative_to(p) for p in (lib.store,lib.engines.home)):
        raise ValueError('请选择现有模型目录和运行目录以外的位置。')
    target=real(target/('LinShu-Models-'+uuid.uuid4().hex[:10]))
    if target.exists():raise ValueError('目标重名')
    before=lib.raw
    allfiles={};need=0
    for k,src in eligible.items():
        real(src)
        files=manifest(src,cancel,True)
        if not files or any(Path(p).name not in files for p in lib.entries[k]['files']):raise ValueError(src.name+' 文件缺失')
        allfiles[k]=files;need+=size(files)
    if shutil.disk_usage(target.parent).free<need+100*r.SIZE:raise ValueError('目标磁盘空间不足。')
    entries=lib.entries.copy();n=0
    temp=target.with_name('.linshu-move-'+uuid.uuid4().hex)
    temp.mkdir();hashes={}
    try:
        for k,files in allfiles.items():
            src=eligible[k];dest=temp/src.name;dest.mkdir()
            for name in files:
                r.check(cancel)
                path=real(src/r.safe(name));out=dest/r.safe(name)
                out.parent.mkdir(parents=True,exist_ok=True)
                report('复制与校验 · '+path.name,n,need)
                with out.open('xb') as f:
                    h=digest(path,cancel,f)
                    f.flush();os.fsync(f.fileno())
                if digest(out,cancel)!=h:raise ValueError('复制后校验失败')
                hashes[(Path(src.name)/name).as_posix()]=h
                n+=files[name][0]
            if manifest(src,cancel,True)!=files:raise ValueError('复制期间源目录发生变化')
            old=entries[k];final=target/src.name
            entries[k]=dict(old,path=str(final/Path(old['path']).name),files=[str(final/Path(f).name) for f in old['files']])
        r.check(cancel)
        if not before or lib.raw!=before or lib.file.read_bytes()!=before:raise ValueError('模型库已变化')
        expected=json.dumps(dict(version=1,store=str(target),items=entries),indent=2,ensure_ascii=False).encode()
        record=write(lib,dict(kind='move',source=str(lib.store),target=str(target),hashes=hashes,
            before=before.decode(),after=hashlib.sha256(expected).hexdigest()))
        temp.rename(target)
        lib.commit(entries,target)
        return record
    finally:
        if temp.exists() and real(temp)==temp and temp.parent==target.parent and temp.name.startswith('.linshu-move-'):
            shutil.rmtree(temp,ignore_errors=True)

def pending(lib):
    j=journal(lib)
    for path in sorted(j.glob('*.json'),reverse=True):
        if not regular(path) or path.stat().st_size>64*r.SIZE:continue
        try:
            item=json.loads(path.read_bytes())
            if item['kind']=='archive' and Path(item['backup']).is_dir():yield path,item
            if item['kind']=='move' and lib.store==Path(item['target']):yield path,item
        except (ValueError,OSError,KeyError,TypeError):continue
def undo(lib,path,cancel):
    if lib.error:raise ValueError(lib.error)
    if real(path).parent!=journal(lib) or not regular(path):raise ValueError('恢复记录不可用')
    record=json.loads(path.read_bytes())
    src=real(record['source'])
    if record['kind']=='archive':
        backup=real(record['backup'])
        if not allowed(lib,src) or backup.parent!=src.parent/'.linshu-vault' or not re.fullmatch('[0-9a-f]{32}',backup.name):raise ValueError('恢复目录无效')
        if src.exists():raise ValueError('原位置已被占用，不覆盖新文件。')
        if not backup.is_dir() or fingerprint(manifest(backup,cancel,True))!=record['sign']:raise ValueError('隔离内容发生变化')
        r.check(cancel);backup.rename(src)
    elif record['kind']=='move':
        if lib.store!=real(record['target']) or hashlib.sha256(lib.raw or b'').hexdigest()!=record['after']:raise ValueError('迁移后模型库已变化，未覆盖新配置。')
        previous=json.loads(record['before'])
        if Path(previous['store'])!=src or not src.is_dir():raise ValueError('原库不可用')
        for name,h in record['hashes'].items():
            if digest(real(src/r.safe(name)),cancel)!=h:raise ValueError('源文件发生变化')
        expected=lib.entries.copy()
        for k,it in expected.items():
            folder=managed_dir(lib,k,it)
            if folder:
                base=src/folder.name
                expected[k]=dict(it,path=str(base/Path(it['path']).name),files=[str(base/Path(p).name) for p in it['files']])
        if previous['items']!=expected:raise ValueError('备份记录不匹配')
        r.check(cancel);lib.commit(expected,src)
    else:raise ValueError('未知记录')
    path.rename(path.with_suffix('.restored'))
