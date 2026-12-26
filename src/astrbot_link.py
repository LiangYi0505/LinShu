"""Offline AstrBot v4 integration. Inspect destinations, then update only the two provider rows."""
from pathlib import Path
from dataclasses import dataclass,field
from urllib.parse import urlsplit
import hashlib,json,os,tempfile,time,uuid,re
import psutil
from engines import HOST

TYPES={'embedding':('openai_embedding','openai'),'rerank':('vllm_rerank','vllm')}
def checksum(data):return hashlib.sha256(data).hexdigest()
def encode(obj):return (json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf8')
def unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise ValueError('AstrBot 配置中存在重名字段，已停止。')
        d[k]=v
    return d

def candidate(folder):
    path=Path(folder).absolute()
    for suffix in ('','cmd_config.json','data/cmd_config.json','core/data/cmd_config.json'):
        p=path/suffix if suffix else path
        if p.name=='cmd_config.json' and p.parent.name=='data' and p.is_file():
            if p.drive.startswith('\\\\'):raise ValueError('只支持本机目录。')
            return p.resolve(strict=True)
    raise ValueError('请选择包含 data/cmd_config.json 的 AstrBot 目录或实例目录。')

def read(p):
    if p.name!='cmd_config.json' or p.parent.name!='data' or p.stat().st_size>8*1024**2:
        raise ValueError('配置路径或大小不受支持。')
    if p.stat().st_nlink!=1 or p.resolve()!=p:raise ValueError('配置是链接或已移动，已停止。')
    raw=p.read_bytes()
    try:d=json.loads(raw,object_pairs_hook=unique)
    except (ValueError,UnicodeError):raise ValueError('AstrBot 配置格式异常，已保留原文件。') from None
    if not isinstance(d,dict) or d.get('config_version')!=6 or not isinstance(d.get('provider'),list) or not isinstance(d.get('provider_settings'),dict):
        raise ValueError('仅支持已验证的 AstrBot v4 配置格式（config_version = 6）。')
    sources=d.get('provider_sources',[])
    if not isinstance(sources,list) or not all(isinstance(x,dict) for x in sources):raise ValueError('提供商来源格式不兼容。')
    ids=set()
    for item in d['provider']:
        if not isinstance(item,dict) or not isinstance(item.get('id'),str) or not item['id'] or item['id'] in ids or len(item['id'])>256 or not item['id'].isprintable():
            raise ValueError('提供商 ID 缺失或重复，请在 AstrBot 面板中检查。')
        ids.add(item['id'])
    return raw,d

def launcher_roots():
    """Launcher supports a user-selected data directory independent of its executable."""
    appdata=os.environ.get('APPDATA')
    if appdata:
        override=Path(appdata)/'com.github.raven95676.astrbot-launcher'/'.data-dir.json'
        try:
            if override.stat().st_size<=16384:
                value=json.loads(override.read_bytes())['data_dir']
                if isinstance(value,str):
                    root=Path(value.strip())
                    if root.is_absolute() and not root.drive.startswith('\\') and root!=Path(root.anchor) and '\x00' not in value:
                        yield root
        except (OSError,ValueError,TypeError,KeyError,RecursionError):pass
    yield Path.home()/'.astrbot_launcher'
    for proc in psutil.process_iter(['name']):
        if (proc.info.get('name') or '').lower()!='astrbot-launcher.exe':continue
        try:
            exe=Path(proc.exe())
            if exe.is_absolute() and not exe.drive.startswith('\\'):yield exe.parent/'DCIM'
        except (OSError,psutil.Error):pass

def instance_folder(folder):
    """Resolve only known layouts; never walk an entire drive."""
    base=Path(folder).absolute()
    if base.drive.startswith('\\'):return None
    for directory in (base/'instances',base/'DCIM'/'instances',base):
        if directory.name.lower()=='instances' and directory.is_dir():return directory.resolve()
    return None

def pending_path(folder):
    """A just-created Launcher instance may contain neither core nor data yet."""
    folder=Path(folder).absolute()
    if folder.drive.startswith('\\'):return None
    if folder.name.lower()=='data':folder=folder.parent
    if folder.name.lower()=='core':folder=folder.parent
    if folder.parent.name.lower()!='instances':return None
    try:
        if str(uuid.UUID(folder.name))!=folder.name.lower() or not folder.is_dir():return None
        target=folder/'core/data/cmd_config.json'
        if not target.exists() and target.resolve()==target:return target
    except (ValueError,OSError,RuntimeError):pass
    return None

def discover_folder(directory,*,pending=False):
    found=[]
    for folder in sorted(directory.iterdir()):
        if not folder.is_dir():continue
        try:found.append(candidate(folder))
        except (ValueError,OSError,RuntimeError):
            path=pending_path(folder) if pending else None
            if path:found.append(path)
    return found

def discover(last=None,*,pending=False,extra=()):
    choices={}
    visited=set()
    def add(folder,allow_pending=False):
        try:choices[candidate(folder)]=None
        except (ValueError,RuntimeError,OSError):
            if pending and allow_pending:
                path=pending_path(folder)
                if path:choices[path]=None
    def collect(directory):
        if directory in visited:return
        visited.add(directory)
        try:
            for path in discover_folder(directory,pending=pending):choices[path]=None
        except (OSError,RuntimeError,ValueError):pass
    if last:
        add(last)
        path=Path(last)
        if len(path.parents)>3 and path.parents[3].name=='instances' and not path.drive.startswith('\\'):
            collect(path.parents[3])
    for base in launcher_roots():collect(base/'instances')
    for root in map(Path,[d.mountpoint for d in psutil.disk_partitions() if 'fixed' in d.opts]):
        for dirname in ('AstrBot','AstrBot Launcher','Program Files/AstrBot Launcher'):
            base=root/dirname
            add(base)
            collect(base/'DCIM'/'instances')
    add(Path.home()/'.astrbot')
    add(Path.home()/'AstrBot')
    for location in extra:
        base=Path(location)
        if base.name.lower()=='instances':collect(base)
        else:add(base.parent if base.name=='cmd_config.json' else base,True)
    return list(choices)

def running(path):
    core=path.parent.parent
    for proc in psutil.process_iter(['name','pid']):
        if proc.pid==os.getpid():continue
        name=(proc.info['name'] or '').lower()
        if not name.startswith(('python','astrbot','uv.exe','uvicorn')) or 'launcher' in name:continue
        try:
            args=[str(x).replace('/','\\').casefold() for x in proc.cmdline()]
            if any(str(core).replace('/','\\').casefold()+'\\' in x for x in args):return True
            cwd=Path(proc.cwd()).resolve()
            if cwd==core or core in cwd.parents or (cwd==core.parent and any('astrbot' in x or 'main.py' in x for x in args)):return True
        except (psutil.Error,OSError,ValueError):pass
    return False

def local(item,kind,ports):
    try:
        u=urlsplit(item.get(kind+'_api_base',''))
        return (u.scheme=='http' and u.hostname in (HOST,'localhost') and not u.username and not u.password
            and u.port in ports and u.path.rstrip('/') in ('','/v1') and not u.query and not u.fragment)
    except (ValueError,TypeError,AttributeError):return False

def hints(path,gateway_port):
    """Match only unambiguous local providers, never infer from a cloud model name."""
    _,d=read(path)
    out={}
    for kind,(tp,_) in TYPES.items():
        items=[i for i in d['provider'] if i.get('type')==tp and i.get('enable') is True and i.get('provider_type')==kind]
        ports=(gateway_port,8891 if kind=='embedding' else 8890)
        ids={i[kind+'_model'] for i in items if local(i,kind,ports) and isinstance(i.get(kind+'_model'),str)}
        if len(ids)==1:out[kind]=ids.pop()
    return out

def launcher_name(path,*,locked=None):
    """Display hint only. Never locate or select a target by a launcher name."""
    core=path.parent.parent
    instance=core.parent
    if core.name!='core' or instance.parent.name!='instances':return ''
    try:
        uid=str(uuid.UUID(instance.name))
        db=instance.parent.parent/'data.redb'
        if db.resolve()!=db or db.stat().st_size>4*1024*1024:return ''
        # Some Launcher versions embed a JSON instance map. Ignore stale,
        # conflicting or incomplete records; never open the database for writing.
        with db.open('rb') as f:blob=f.read(4*1024*1024)
        marker=b'"instances":{'
        if not 1<=blob.count(marker)<=12:return ''
        names=set()
        for part in blob.split(marker)[1:]:
            try:
                records,_=json.JSONDecoder(object_pairs_hook=unique).raw_decode('{'+part[:131072].decode('utf8','replace'))
                entry=records.get(uid)
                if not isinstance(entry,dict):continue
                name=entry.get('name')
                if isinstance(name,str) and name.strip() and name.isprintable() and len(name)<=64 and '\ufffd' not in name:
                    names.add(name.strip())
            except (ValueError,RecursionError):continue
        return names.pop() if len(names)==1 else ''
    except PermissionError:
        if locked is not None:locked.add(path)
        return ''
    except (OSError,ValueError,RuntimeError):return ''

def core_version(core):
    try:
        with (core/'pyproject.toml').open('rb') as f:
            match=re.search(rb'(?m)^version\s*=\s*["\'](\d+\.\d+\.\d+)["\']',f.read(8192))
        return 'v'+match[1].decode('ascii') if match else ''
    except OSError:return ''

def instance_stamp(path):
    if path.parents[1].name!='core' or path.parents[2].parent.name!='instances':return None
    try:return path.parents[3].stat().st_mtime_ns
    except OSError:return None

def needs_refresh(details):
    # Cheap directory signals while the picker is open, not repeated full config reads.
    checked=set()
    for path,d in details.items():
        if d['stamp']!=instance_stamp(path) or (d['pending'] and path.is_file()):return True
        if not d['locked']:continue
        db=path.parents[3]/'data.redb'
        if db in checked:continue
        checked.add(db)
        try:
            with db.open('rb'):return True
        except OSError:pass
    return False

def inspect_many(paths,port,cache):
    # Names are display-only. Keep no config contents, credentials or absolute paths.
    try:
        old=json.loads(cache.read_bytes()) if cache.stat().st_size<131072 else {}
        if not isinstance(old,dict):old={}
    except (OSError,ValueError,RecursionError):old={}
    updated=dict(old)
    details={}
    for path in paths:
        data=details[path]=instance_info(path,port)
        if path.parents[1].name!='core' or path.parents[2].parent.name!='instances':continue
        key=checksum(str(path).casefold().encode())
        name=old.get(key)
        if data['locked']:
            if isinstance(name,str) and name.strip() and name.isprintable() and len(name)<=64:
                data.update(name=name,cached=True)
        elif data['named']:updated[key]=data['name']
        else:updated.pop(key,None)
    if updated!=old:
        try:atomic(cache,encode(dict(list(updated.items())[-256:])))
        except OSError:pass
    return details

def instance_info(path,port):
    core=path.parent.parent
    short=core.parent.name[:8] if core.name=='core' else core.name
    locked=set()
    name=launcher_name(path,locked=locked)
    info=dict(name=name or 'AstrBot',short=short,running=None,version=core_version(core),
              locked=bool(locked),named=bool(name),cached=False,pending=False,stamp=instance_stamp(path),
              problem='',hints={},direct=None,backup=False)
    if pending_path(core)==path:
        info.update(pending=True,problem='请在启动器里启动一次这个实例，等面板打开后再停止。林枢会自动检测。')
        return info
    try:
        raw,doc=read(path)
        info['hash']=checksum(raw)
        info['running']=running(path)
        info['hints']=hints(path,port)
        info['backup']=any(journal(path).glob('*.meta'))
        rows=[]
        for kind,(tp,_) in TYPES.items():
            items=[row for row in doc['provider'] if row.get('enable') is True
                   and row.get('type')==tp and row.get('provider_type')==kind
                   and local(row,kind,(8891 if kind=='embedding' else 8890,))]
            if len(items)!=1 or not info['hints'].get(kind) or items[0].get('proxy'):break
            rows.append(items[0])
        if len(rows)==2 and rows[1].get('rerank_api_suffix','/v1/rerank')=='/v1/rerank' and rows[1]['rerank_api_base'].rstrip('/').endswith(':8890'):
            dim=str(rows[0].get('embedding_dimensions',''))
            if dim.isdecimal() and 0<int(dim)<=131072:
                info['direct']=(int(dim),tuple(row['id'] for row in rows))
    except (OSError,ValueError,RuntimeError) as ex:
        info['problem']=str(ex) if isinstance(ex,ValueError) else '配置不可读，请重新选择文件夹。'
    return info

def label(path):
    core=path.parent.parent
    inst=core.parent.name[:8] if core.name=='core' else core.name
    try:
        _,d=read(path)
        names=[str(i.get('embedding_model',''))[:36] for i in d['provider'] if i.get('type')=='openai_embedding' and i.get('enable',True) and local(i,'embedding',range(1024,65536)) and str(i.get('embedding_model','')).isprintable()]
        return (launcher_name(path) or inst)+'    ·    '+(names[0] if names else '无本地向量配置')
    except (OSError,ValueError):return inst+'    ·    需检查配置'

@dataclass
class Plan:
    path:Path
    original:bytes=field(repr=False)
    result:dict=field(repr=False)
    actions:list
    changed:bool
    dimension:int

def plan(path,port,models,dimension):
    path=candidate(path)
    if type(port)!=int or not 1024<=port<=65535:raise ValueError('无效的网关端口。')
    if type(dimension)!=int or not 1<=dimension<=131072:raise ValueError('未取得有效的向量维度。')
    raw,d=read(path)
    rows=d['provider']
    old=encode(d)
    actions=[]
    base=f'http://{HOST}:{port}'
    if set(models) not in ({'embedding'},set(TYPES)):raise ValueError('请先选择向量模型。')
    for kind,(tp,provider) in TYPES.items():
        if kind not in models:continue
        model,original_port=models[kind]
        if not isinstance(model,str) or not model or len(model)>256 or not model.isprintable():raise ValueError('模型 ID 无效。')
        mid=kind+'_model'
        api=kind+'_api_base'
        url=base+('/v1' if kind=='embedding' else '')
        # Never change an unrelated provider, its keys, or existing knowledge-base references.
        matches=[x for x in rows if x.get('type')==tp and x.get('provider_type')==kind and x.get(mid)==model
                 and local(x,kind,(original_port,port)) and x.get('enable') is True and not x.get('proxy')
                 and not x.get('api_key') and not x.get('key') and not x.get('request_headers') and not x.get('custom_headers')
                 and str(x.get(kind+'_api_key','')).lower() in ('','local','dummy','none','not-needed')
                 and (kind!='embedding' or str(x.get('embedding_dimensions'))==str(dimension))]
        dest=next((x for x in matches if x.get(api,'').rstrip('/')==url),None)
        if dest is None and len(matches)==1:dest=matches[0]
        if dest is None:
            suffix=checksum((kind+'\0'+model+'\0'+str(dimension if kind=='embedding' else '')+'\0'+str(port)).encode())[:10]
            ident='linshu_'+kind+'_'+suffix
            if any(x.get('id')==ident for x in rows+d.get('provider_sources',[])):
                raise ValueError('林枢提供商已被手动修改或停用，已保留原配置。')
            dest=dict(id=ident,type=tp,provider=provider,provider_type=kind,enable=True,timeout=300)
            dest[mid]=model
            dest[kind+'_api_key']='local'
            rows.append(dest)
            action='新增'
        else:
            action='沿用'
        dest[api]=url
        if kind=='embedding':
            dest.update(embedding_dimensions=dimension,embedding_dimensions_mode='never')
        else:dest['rerank_api_suffix']='/v1/rerank'
        if not isinstance(dest.get('timeout'),(int,float)) or dest['timeout']<300:dest['timeout']=300
        actions.append((action,dest['id'],url,model))
    return Plan(path,raw,d,actions,encode(d)!=old,dimension)

def safe_dir(p):
    p.mkdir(exist_ok=True)
    if p.resolve()!=p or not p.is_dir():raise ValueError('备份目录不受支持。')
    return p

def atomic(p,body,expected=None):
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False,suffix='.linshu-tmp') as f:
        tmp=Path(f.name)
        try:
            f.write(body);f.flush();os.fsync(f.fileno())
        except Exception:
            f.close();tmp.unlink(missing_ok=True);raise
    try:
        if expected is not None:
            if running(p):raise ValueError('请先停止所选 AstrBot 实例，保留启动器即可。')
            if p.resolve()!=p or p.stat().st_nlink!=1 or p.read_bytes()!=expected:raise ValueError('配置已被改动，未覆盖；请重新检测。')
        tmp.replace(p)
    finally:tmp.unlink(missing_ok=True)

def journal(p):return p.parent/'.linshu-backups'
def apply(change):
    p=change.path
    if running(p):raise ValueError('请先停止所选 AstrBot 实例，保留启动器即可。')
    if p.read_bytes()!=change.original:raise ValueError('配置已变化，请重新预览。')
    if not change.changed:return False
    body=encode(change.result)
    d=safe_dir(journal(p))
    label=time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]
    saved=d/(label+'.bak')
    with saved.open('xb') as f:
        f.write(change.original);f.flush();os.fsync(f.fileno())
    if saved.read_bytes()!=change.original:raise ValueError('备份校验失败，未写入。')
    # A per-operation record remains usable even after an interrupted write.
    atomic(d/(label+'.meta'),encode(dict(before=checksum(change.original),after=checksum(body))))
    atomic(p,body,change.original)
    if p.read_bytes()!=body:raise ValueError('写入后配置发生变化，请检查 AstrBot。')
    return True

def restore(path):
    p=candidate(path)
    current,_=read(p)
    d=journal(p)
    if d.resolve()!=d or not d.exists():raise ValueError('当前实例没有林枢备份。')
    for record in sorted(d.glob('*.meta'),reverse=True):
        saved=record.with_suffix('.bak')
        if record.resolve()!=record or saved.resolve()!=saved or record.stat().st_size>1024:continue
        meta=json.loads(record.read_bytes())
        if meta.get('after')!=checksum(current):continue
        body=saved.read_bytes()
        if checksum(body)!=meta.get('before'):raise ValueError('备份校验失败。')
        atomic(p,body,current)
        return True
    raise ValueError('配置已变动或已撤销，未覆盖后续修改。')
