"""SnowLuma Windows x64 import. Only copy files pinned by the packaged manifest."""
from contextlib import contextmanager
from pathlib import Path
import hashlib,json,zipfile,os,stat,tempfile,shutil
import recognize as r,downloads,links,engines

PREFIX='component_snow_'
PIN='ffd29b44eae60514cf3eb284b34b6f67b9d28a9c82d60ba3ef5ec12d950d17c8'

def pins():
    raw=Path(__file__).with_name('snowluma_files.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=PIN:raise ValueError('程序内置校验清单损坏，请重新安装林枢。')
    return json.loads(raw)

# The verified file manifest is the only source of supported versions.
def version_order(version):
    try:return tuple(map(int,version.split('.')))
    except (ValueError,AttributeError):return ()

try:
    VERSIONS=tuple(sorted(pins(),key=version_order,reverse=True))
except (OSError,ValueError):
    VERSIONS=()  # Keep unrelated features usable if component data is missing.
VERSION_TEXT=' / '.join(VERSIONS) or '校验清单不可用'

def local(path):
    p=Path(path)
    if not p.is_absolute() or str(p).startswith('\\\\') or '..' in p.parts or p.resolve()!=p or (p.exists() and r.linked(p)):
        raise ValueError('请使用本机真实路径，不要选择链接、联接或网络盘。')
    return p

def plain(path):
    p=local(path)
    if not p.is_file() or p.stat().st_nlink!=1:raise ValueError('文件缺失或不是独立文件：'+p.name)
    return p
def package_info(path):
    try:
        f=path/'package.json'
        if not f.is_file() or r.linked(f) or f.stat().st_size>16384:return ''
        d=json.loads(f.read_bytes())
        if d['name']=='@snowluma/runtime' and d['main']=='index.mjs' and isinstance(d['version'],str):return d['version']
    except (OSError,ValueError,TypeError,KeyError,RecursionError):pass
    return ''

def roots(folder,token):
    # Look only at the supplied folder and shallow wrappers, never read account data.
    stack=[(folder,0)];count=0
    while stack:
        if token is not None:r.check(token)
        cur,level=stack.pop()
        if (cur/'package.json').is_file() and (cur/'index.mjs').is_file():
            if package_info(cur):yield cur
            continue
        if level>=3:continue
        for p in cur.iterdir():
            count+=1
            if count>1500:raise ValueError('目录过大，请直接选择包含 index.mjs 的子目录。')
            if p.name.casefold() in ('data','config','logs','tmp','node_modules','__macosx','.git'):continue
            if not r.linked(p) and p.is_dir():stack.append((p,level+1))

@contextmanager
def source(path,token):
    src=local(path)
    if src.is_dir():
        if not src.name:raise ValueError('请选择组件目录，不要选择整个磁盘。')
        found=list(roots(src,token))
        if len(found)!=1:raise ValueError('未找到唯一的 SnowLuma，请直接选择含 node.exe 和 index.mjs 的目录。')
        folder=found[0]
        def read(name):
            f=plain(folder/r.safe(name))
            return f.open('rb')
        yield read
        return
    plain(src)
    if src.suffix.lower()!='.zip':raise ValueError('请选择 ZIP，其他格式请先解压再选择目录。')
    if src.stat().st_size>1024*r.SIZE:raise ValueError('ZIP 超过 1 GB，请解压后选择程序目录。')
    if not zipfile.is_zipfile(src):raise ValueError('文件不是完整的 ZIP，请等待下载完成。')
    with zipfile.ZipFile(src) as z:
        if len(z.infolist())>12000:raise ValueError('文件过多，请单独选择一个版本。')
        members={}
        for f in z.infolist():
            r.check(token)
            if f.is_dir():continue
            name=r.safe(f.filename).as_posix().casefold()
            if name.startswith('__macosx/'):continue
            if name in members or stat.S_ISLNK(f.external_attr>>16) or f.flag_bits&1:
                raise ValueError('不支持加密、重名文件或链接，请确认安装包。')
            members[name]=f
        bases=[n[:-len('index.mjs')] for n in members if n.split('/')[-1]=='index.mjs' and n[:-len('index.mjs')]+'package.json' in members and n[:-len('index.mjs')]+'node.exe' in members]
        if not bases and any(n.endswith('index.mjs') and n[:-len('index.mjs')]+'package.json' in members for n in members):
            raise ValueError('缺少 node.exe，请下载 Windows x64 完整版 ZIP，不要选 Lite 或源码包。')
        if len(bases)!=1:raise ValueError('ZIP 中找不到唯一的 SnowLuma 程序。多版本或嵌套压缩包请先解压并选择单个目录。')
        def read(name):
            item=members.get(bases[0]+name.casefold())
            if not item or item.file_size>220*r.SIZE:raise ValueError('安装包缺少文件或尺寸异常：'+name)
            if item.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED):raise ValueError('不支持此压缩方式，请先解压后选择目录。')
            return z.open(item)
        yield read

def check_files(read,version,token,report,dest=None):
    files=pins()[version]
    total=sum(n for n,h in files.values())
    saved={};done=0
    for name,(size,digest) in files.items():
        r.check(token)
        out=None;buf=bytearray() if name in ('EULA.md','PRIVACY.md') else None
        try:
            if dest:
                path=dest/r.safe(name);path.parent.mkdir(exist_ok=True,parents=True)
                out=path.open('xb')
            with read(name) as stream:
                h=hashlib.sha256();n=0
                while block:=stream.read(r.SIZE):
                    r.check(token);n+=len(block)
                    if n>size:raise ValueError('文件大小异常：'+name)
                    h.update(block)
                    if out:out.write(block)
                    if buf is not None:buf.extend(block)
                    done+=len(block);report(name,done,total)
                if n!=size or h.hexdigest()!=digest:raise ValueError('文件校验不一致：'+name+'，未安装。')
        finally:
            if out:out.close()
        if buf is not None:saved[name]=buf.decode('utf-8-sig')
    return dict(version=version,size=total,count=len(files),docs=saved)

def inspect(path,token,report):
    with source(path,token) as read:
        try:
            with read('package.json') as f:meta=json.loads(f.read(16385))
            with read('release.json') as f:rel=json.loads(f.read(16385))
            v=meta['version']
            if meta['name']!='@snowluma/runtime' or meta['main']!='index.mjs' or rel['target']!='win32-x64' or rel['version']!=v or type(v) is not str:raise ValueError()
        except (ValueError,KeyError,TypeError):raise ValueError('不是匹配的 SnowLuma Windows x64 程序包。') from None
        if not VERSIONS:raise ValueError('SnowLuma 校验清单不可用，请修复林枢。')
        if v not in VERSIONS:
            detected=v if len(v)<=24 and version_order(v) and all(a.isdecimal() for a in v.split('.')) else '未知版本'
            raise ValueError(f'尚未收录 SnowLuma {detected}。支持 Windows x64：{VERSION_TEXT}。请先更新林枢。')
        return dict(check_files(read,v,token,report),path=Path(path))

def find(specs):
    return {k:(s,package_info(Path(s.cwd)) if s.cwd else '') for k,s in specs.items()
            if s.group=='snowluma' or k in ('snowluma',links.BR)}

def existing(folder):
    # An unpacked ZIP without a runtime config is not an initialized instance.
    folder=local(folder)
    version=package_info(folder)
    if not isinstance(version,str) or not version_order(version) or len(version)>24:
        return None
    for name in ('node.exe','index.mjs','config/runtime.json'):
        plain(folder/name)
    return version


def remembered(root):
    path=Path(root)/'linshu_snow_paths.json'
    if not path.exists():return []
    if plain(path).stat().st_size>65536:raise ValueError('已有目录列表异常，未覆盖。')
    rows=json.loads(path.read_bytes())
    if not isinstance(rows,list) or len(rows)>32 or not all(isinstance(x,str) for x in rows):
        raise ValueError('已有目录列表异常，未覆盖。')
    return [Path(x) for x in rows]


def remember(root,path):
    path=local(path)
    if not existing(path):raise ValueError('未找到已初始化的 SnowLuma。')
    paths=remembered(root)
    if path in paths:return
    paths.append(path)
    raw=json.dumps([str(x) for x in paths],ensure_ascii=False).encode()
    if len(paths)>32 or len(raw)>65536:raise ValueError('已有目录列表已满。')
    downloads.atomic(Path(root)/'linshu_snow_paths.json',raw)


def discover(root,base,specs):
    # Bounded, shallow probes only. No account files or arbitrary process launches.
    root=Path(root)
    candidates=set(remembered(root))
    bases={root,Path(base),root/'Components'}
    if (root.parent/'LinShu.install').is_file():
        bases.update((root.parent,root.parent/'Components'))
    for parent in bases:
        if not parent.name:continue
        try:
            parent=local(parent)
            if parent.name.casefold().startswith('snowluma'):
                candidates.update((parent,parent/'app'))
            with os.scandir(parent) as entries:
                for i,f in enumerate(entries):
                    if i>=256:break
                    if not f.name.casefold().startswith('snowluma'):continue
                    folder=Path(f.path)
                    candidates.update((folder,folder/'app'))
            for v in VERSIONS:candidates.add(parent/'SnowLuma'/v)
        except (OSError,ValueError,RuntimeError):continue
    for spec,_ in find(specs).values():
        if spec.cwd:
            try:candidates.discard(Path(spec.cwd).resolve())
            except (OSError,RuntimeError):pass
    result={}
    for path in sorted(candidates):
        try:
            if not path.is_absolute() or path.drive.startswith(chr(92)) or not path.is_dir():continue
            version=existing(path)
            if version:result[path]=version
        except (ValueError,OSError,RuntimeError):continue
    return result


def external_url(folder,host):
    # Re-check both the listening executable and its entry point before opening WebUI.
    folder=local(folder)
    if not existing(folder):raise ValueError('目录已变化，请重新选择。')
    file=plain(folder/'config/runtime.json')
    if file.stat().st_size>128*1024:raise ValueError('运行设置异常。')
    doc=json.loads(file.read_bytes())
    port=doc.get('webuiPort') if isinstance(doc,dict) else None
    if type(port)!=int or not 1024<=port<=65535 or doc.get('webuiHost') not in (engines.HOST,'localhost'):
        raise ValueError('仅能打开回环地址的 WebUI，请在原程序检查本机设置。')
    pid=host.pid_listening_on(port)
    if not pid:raise ValueError('请先在原启动器中启动这份 SnowLuma，再打开 WebUI。')
    try:
        proc=host.psutil.Process(pid)
        args=proc.cmdline()
        ok=(Path(proc.exe())==folder/'node.exe' and len(args)>1 and
            any(Path(a)==folder/'index.mjs' or (a=='index.mjs' and Path(proc.cwd())==folder) for a in args[1:]))
    except Exception:ok=False
    if not ok or host.pid_listening_on(port)!=pid:
        raise ValueError('端口与所选目录不匹配，未打开其他程序。')
    tls=doc.get('webuiTls',{})
    scheme='https' if isinstance(tls,dict) and tls.get('enabled') else 'http'
    return f'{scheme}://{engines.HOST}:{port}/'


def choose_port(specs,gateway,bind):
    reserved={s.port for s in specs.values()}|set(links.PORTS.values())|{gateway}
    for port in range(5101,5201):
        if port not in reserved and bind(port)[0]:return port
    raise ValueError('5101–5200 没有可用端口。')

def key(v):return PREFIX+v.replace('.','_')
def target(base,v):
    base=local(base)
    if not (base.is_dir() if base.exists() else base.parent.is_dir()):raise ValueError('组件安装位置不可用。')
    return local(base/'SnowLuma'/v)

def make_spec(v,folder,port,factory):
    return factory(key=key(v),name='SnowLuma '+v,group='snowluma',category='桥接协议',is_bridge=True,
                   cwd=str(folder),command=[str(folder/'node.exe'),'index.mjs'],port=port,
                   display_name='QQ 消息桥接 · 组件中心',runner='local-process',
                   env={'SNOWLUMA_ACCEPT_EULA':'1','SNOWLUMA_ACCEPT_PRIVACY':'1','SNOWLUMA_UPDATE_CHECK':'0',
                        'SNOWLUMA_DEV_MODE':'0','SNOWLUMA_HOOK_AUTOLOAD':'0','SNOWLUMA_HOOK_AUTOLOAD_ALL':'0'})

def verify(spec,token,report=lambda *a:None):
    v=next((v for v in VERSIONS if key(v)==spec.key),None)
    folder=local(spec.cwd)
    if not v or folder.name!=v or folder.parent.name!='SnowLuma' or spec.command!=[str(folder/'node.exe'),'index.mjs']:
        raise ValueError('组件登记与实际启动路径不匹配。')
    info=check_files(lambda n:plain(folder/r.safe(n)).open('rb'),v,token,report)
    config=plain(folder/'config'/'runtime.json')
    if config.stat().st_size>128*1024:raise ValueError('运行设置异常。')
    doc=json.loads(config.read_bytes())
    if not isinstance(doc,dict) or doc.get('webuiPort')!=spec.port or doc.get('webuiHost')!=engines.HOST:
        raise ValueError('WebUI 端口或本机地址已变更，请检查组件配置。')
    return info

class Store:
    def __init__(self,root):
        self.root=Path(root).resolve()
        self.path=self.root/'linshu_components.json'
        self.raw=None;self.items={};self.error=''
        if self.path.exists():
            try:
                if plain(self.path).stat().st_size>32768:raise ValueError()
                self.raw=self.path.read_bytes()
                doc=json.loads(self.raw)
                if doc['schema']!=1 or not isinstance(doc['snowluma'],dict):raise ValueError()
                for v,item in doc['snowluma'].items():
                    if v not in VERSIONS or item['accepted'] is not True or type(item['port']) is not int or not 5101<=item['port']<=5200:raise ValueError()
                    path=Path(item['base'])
                    if not path.is_absolute() or str(path).startswith('\\\\') or '..' in path.parts:raise ValueError()
                self.items=doc['snowluma']
            except Exception:self.error='组件登记异常，原文件已保留。请检查 linshu_components.json。'
    def specs(self,factory):
        return {key(v):make_spec(v,Path(it['base'])/'SnowLuma'/v,it['port'],factory) for v,it in self.items.items()}
    def check(self):
        if self.error:raise ValueError(self.error)
        if (plain(self.path).read_bytes() if self.path.exists() else None)!=self.raw:raise ValueError('组件登记已变化，请重启林枢。')
    def plan(self,info,base,specs,gateway,bind):
        self.check()
        v=info['version']
        if v not in VERSIONS:raise ValueError('版本不受支持。')
        if v in self.items or key(v) in specs or any(version==v for s,version in find(specs).values()):
            raise ValueError('已登记相同版本，保留原配置，无需重复安装。')
        for path,version in discover(self.root,base,specs).items():
            if version==v:raise ValueError('本机已有同版本，未重复安装。请返回使用已有目录：'+str(path))
        if info['path'].is_dir():
            matches=list(roots(info['path'],None))
            if any((path/'config/runtime.json').is_file() for path in matches):
                raise ValueError('这是已经使用的目录，请使用「连接已有」，不用再安装。')
        folder=target(base,v)
        if folder.exists():raise ValueError('目标目录已存在，请换一个位置，不覆盖已有文件。')
        if any(folder.is_relative_to(Path(s.cwd).resolve()) for s,_ in find(specs).values() if s.cwd):
            raise ValueError('请选择现有桥接目录以外的位置。')
        if info['path'].is_dir() and folder.is_relative_to(info['path'].resolve()):
            raise ValueError('安装位置不能位于来源目录内。')
        if shutil.disk_usage(base if base.exists() else base.parent).free<info['size']+64*r.SIZE:raise ValueError('可用空间不足，额外预留 64 MB。')
        return folder,choose_port(specs,gateway,bind)
    def install(self,info,base,port,specs,gateway,bind,token,report,*,accepted=False):
        if accepted is not True:raise ValueError('需要确认 SnowLuma 许可和隐私说明。')
        folder,chosen=self.plan(info,base,specs,gateway,bind)
        if chosen!=port:raise ValueError('端口可用性变化，请重新预览。')
        v=info['version']
        folder.parent.mkdir(exist_ok=True,parents=True)
        local(folder.parent)
        temp=Path(tempfile.mkdtemp(prefix='.linshu-stage-',dir=folder.parent))
        try:
            with source(info['path'],token) as read:
                checked=check_files(read,v,token,report,temp)
            if checked['docs']!=info.get('docs'):raise ValueError('协议内容变化，请重新预览。')
            cfg=dict(webuiPort=port,webuiHost=engines.HOST,webuiTls={'enabled':False},hookAutoLoad=False,trustProxy=False)
            downloads.atomic(temp/'config'/'runtime.json',json.dumps(cfg).encode())
            new={**self.items,v:dict(base=str(base),port=port,accepted=True)}
            raw=json.dumps(dict(schema=1,snowluma=new),ensure_ascii=False,indent=2).encode()
            self.check();r.check(token)
            if local(folder).exists() or not bind(port)[0]:raise ValueError('目标或端口已被占用，未覆盖。')
            temp.rename(folder)
            try:
                self.check()
                downloads.atomic(self.path,raw)
            except Exception:
                if not temp.exists() and local(folder)==folder:folder.rename(temp)
                raise
            self.raw=raw;self.items=new
            return key(v)
        finally:
            if temp.exists() and temp.parent==folder.parent and temp.name.startswith('.linshu-stage-') and local(temp)==temp:
                shutil.rmtree(temp,ignore_errors=True)

    def change_port(self,spec,port,specs,gateway,bind):
        """Keep the managed runtime and its registration in sync while stopped."""
        self.check()
        version=next((v for v in self.items if key(v)==spec.key),None)
        if not version or type(port)!=int or not 5101<=port<=5200:
            raise ValueError('自管版 WebUI 端口请填 5101 至 5200。')
        item=self.items[version]
        folder=target(item['base'],version)
        if folder!=Path(spec.cwd) or spec.port!=item['port']:
            raise ValueError('组件登记已变动，请重新打开林枢。')
        if port in {gateway,*links.PORTS.values()} or any(s.port==port for k,s in specs.items() if k!=spec.key):
            raise ValueError('这个端口已分配给其他服务。')
        config=plain(folder/'config'/'runtime.json')
        if config.stat().st_size>128*1024:
            raise ValueError('运行设置异常，未改动。')
        old=config.read_bytes()
        doc=json.loads(old)
        if not isinstance(doc,dict) or doc.get('webuiHost')!=engines.HOST or doc.get('webuiPort')!=spec.port:
            raise ValueError('运行设置与登记不一致，未覆盖。')
        if port==spec.port:return
        if not bind(spec.port)[0] or not bind(port)[0]:
            raise ValueError('旧端口仍在使用或新端口被占用，请先停止服务再试。')
        doc['webuiPort']=port
        updated=json.dumps(doc,ensure_ascii=False,indent=2).encode()
        saved=json.loads(self.raw)
        saved['snowluma'][version]['port']=port
        raw=json.dumps(saved,ensure_ascii=False,indent=2).encode()
        if max(len(updated),len(old))>128*1024 or len(raw)>32768:
            raise ValueError('设置过大，未保存。')
        self.check()
        if plain(config).read_bytes()!=old:
            raise ValueError('设置已被其他程序修改，请重新打开。')
        downloads.atomic(config,updated)
        try:
            self.check()
            downloads.atomic(self.path,raw)
        except Exception:
            if plain(config).read_bytes()==updated:
                downloads.atomic(config,old)
            raise
        self.raw=raw
        self.items=saved['snowluma']

