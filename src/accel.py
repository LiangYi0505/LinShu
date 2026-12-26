"""Compute placement without changing a user's persisted command or endpoint."""
import os,sys,re,subprocess,winreg,platform,hashlib,json,threading,tempfile,math
from pathlib import Path
from functools import lru_cache
import psutil,links,recognize as rec

ROOT=Path(__file__).resolve().parent
MB=1024**2
MARGIN=900
MODES={'auto':'智能分配','gpu':'GPU 优先','cpu':'仅 CPU'}
def gb(n):return f'{n/1024:.2f} GB'
def weight(s):
    if not s.command or Path(s.command[0]).name.lower()!='llama-server.exe':return
    paths=links.options(s.command,'-m','--model')
    if len(paths)==1 and paths[0].lower().endswith('.gguf'):return Path(s.cwd or '.')/paths[0]
def read_mode(root):
    try:
        value=json.loads((Path(root)/'linshu_compute.json').read_bytes())['mode']
        if value in MODES:return value
    except Exception:pass
    return 'auto'
def save_mode(root,mode):
    if mode not in MODES:raise ValueError(mode)
    p=Path(root)/'linshu_compute.json'
    with tempfile.NamedTemporaryFile(dir=root,delete=False) as f:
        tmp=Path(f.name)
        f.write(json.dumps({'mode':mode}).encode())
    try:tmp.replace(p)
    finally:tmp.unlink(missing_ok=True)

@lru_cache(256)
def info(path,size,mtime):
    d=rec.metadata(path)
    arch=d['general.architecture']
    def val(k,default):return int(d.get(arch+'.'+k,default))
    n=max(1,val('block_count',32))
    heads=max(1,val('attention.head_count',32))
    kv=val('attention.head_count_kv',heads)
    key=val('attention.key_length',val('embedding_length',4096)//heads)
    v=val('attention.value_length',key)
    attention=math.ceil(n/max(1,val('full_attention_interval',1)))
    quant={0:'F32',1:'F16',2:'Q4_0',3:'Q4_1',7:'Q8_0',8:'Q5_0',9:'Q5_1',14:'Q4_K_S',15:'Q4_K_M',16:'Q5_K_S',17:'Q5_K_M',18:'Q6_K',32:'BF16'}.get(d.get('general.file_type'),'GGUF')
    return n,attention*kv*(key+v)*2,quant,arch,val('context_length',0)

def estimate(s):
    p=weight(s)
    if not p:return
    st=p.stat()
    n,per_tok,quant,arch,limit=info(p,st.st_size,st.st_mtime_ns)
    size=st.st_size
    match=re.search(r'-\d{5}-of-(\d{5})\.gguf$',p.name,re.I)
    if match:
        parts=list(p.parent.glob(p.name[:match.start()]+'-?????-of-'+match[1]+'.gguf'))
        if len(parts)!=int(match[1]):raise ValueError('缺少权重分片')
        size=sum(x.stat().st_size for x in parts)
    ctx=int((links.options(s.command,'-c','--ctx-size') or ['4096'])[0])
    if ctx<=0:ctx=limit or 4096
    projection=links.options(s.command,'--mmproj','-mm')
    if projection:
        size+=(Path(s.cwd or '.')/projection[0]).stat().st_size
    size=math.ceil(size/MB)
    cache=0 if 'bert' in arch else math.ceil(ctx*per_tok/MB)
    return dict(size=size,ctx=ctx,cache=cache,n=n,quant=quant,arch=arch,need=size+cache+580)

def budget(est,gpu,mode):
    if mode=='cpu' or not gpu or not est:return 0
    room=gpu['free']-MARGIN
    if room>=est['need']:return est['n']+1
    return max(0,min(est['n']-1,int((room-640)*est['n']/max(1,est['need']-580))))
def parse_devices(raw,exe):
    result=[]
    for dev,name,total,free in re.findall(r'^\s*((?:CUDA|Vulkan)\d+): (.+?) \((\d+) MiB, (\d+) MiB free\)',raw,re.M):
        if any(s in name.lower() for s in ('llvmpipe','swiftshader','software renderer')):continue
        result.append(dict(id=dev,name=name.strip(),total=int(total),free=min(int(free),int(total)),exe=str(exe)))
    return result
def query(cmd):
    p=subprocess.run(list(map(str,cmd)),stdin=subprocess.DEVNULL,capture_output=True,timeout=9,creationflags=subprocess.CREATE_NO_WINDOW)
    if p.returncode:raise ValueError('驱动或运行库不可用')
    return (p.stdout+b'\n'+p.stderr).decode('utf8','replace')
@lru_cache(3)
def check_vulkan(folder,stamp):
    manifest=json.loads((ROOT/'vulkan.json').read_bytes())
    for path,sha in manifest.items():
        if hashlib.sha256((folder/path).read_bytes()).hexdigest()!=sha:raise ValueError('Vulkan 文件校验失败')
def devices(root,legacy):
    local=Path(root)/'bin'/'llama-cuda'/'llama-server.exe'
    vk=ROOT/'vulkan'/'llama-server.exe'
    why=[]
    for exe in ([local,vk] if legacy else [vk]):
        if not exe.is_file():continue
        try:
            if exe==vk:
                check_vulkan(exe.parent,tuple((f.name,f.stat().st_size,f.stat().st_mtime_ns) for f in exe.parent.iterdir()))
            found=parse_devices(query([exe,'--list-devices']),exe)
            if found:
                if exe==local:
                    try:
                        mem=query([Path(os.environ['SystemRoot'])/'System32'/'nvidia-smi.exe','--query-gpu=memory.free','--format=csv,noheader,nounits']).strip().splitlines()
                        for g in found:g['free']=min(g['free'],int(mem[int(g['id'][4:])]))
                    except Exception:pass
                return max(found,key=lambda g:g['free']),''
        except Exception as ex:why.append(exe.parent.name+'：'+str(ex))
    return None,'；'.join(why) or '未检测到兼容设备，请检查显卡驱动'
def snapshot(root,legacy):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as k:
            cpu=winreg.QueryValueEx(k,'ProcessorNameString')[0].strip()
    except Exception:cpu=platform.processor()
    gpu,why=devices(root,legacy)
    driver=''
    if gpu and gpu['id'].startswith('CUDA'):
        try:
            driver=query([Path(os.environ['SystemRoot'])/'System32'/'nvidia-smi.exe','--query-gpu=driver_version','--format=csv,noheader']).strip().splitlines()[0]
        except Exception:pass
    vm=psutil.virtual_memory()
    return dict(cpu=cpu,cores=psutil.cpu_count(False) or '?',threads=psutil.cpu_count(),ram=vm.total/MB,available=vm.available/MB,gpu=gpu,why=why,driver=driver)
def assess_all(root,legacy,specs):
    data=snapshot(root,legacy)
    rows=[]
    for k,s in specs.items():
        if weight(s):
            try:rows.append((k,estimate(s),''))
            except Exception as ex:rows.append((k,None,'找不到权重' if isinstance(ex,OSError) else '元数据不可用'))
    data['rows']=rows
    return data
def clean(cmd):
    out=[]
    skip=False
    for word in cmd:
        if skip:skip=False;continue
        k,eq,_=str(word).partition('=')
        if k in ('-ngl','--gpu-layers','--n-gpu-layers','-dev','--device','-fit','--fit','-fitt','--fit-target'):
            skip=not eq
        else:out.append(word)
    return out
def launch(root,legacy,s,force_cpu=False):
    mode='cpu' if force_cpu else read_mode(root)
    if not weight(s):return s.command,'',False
    cmd=clean(s.command)
    why=''
    try:est=estimate(s)
    except Exception:est=None
    if mode!='cpu':
        gpu,why=devices(root,legacy)
        n=budget(est,gpu,mode)
        if n:
            args=[gpu['exe'],*cmd[1:],'--device',gpu['id'],'-ngl',str(n),'--fit','off','-lv','4']
            return args,f"{gpu['id']} · 计划加载 {n}/{est['n']+1} 层",mode=='auto'
        why=why or ('无法确定权重大小' if not est else '可用显存不足')
        if mode=='gpu':raise ValueError(why+'，请切换为智能分配或仅 CPU。')
    if est and psutil.virtual_memory().available/MB < est['need']+512:
        raise ValueError('当前可用内存不足，预计需要 '+gb(est['need'])+'，请释放内存后重试。')
    return [*cmd,'-ngl','0'],'CPU'+(' · '+why if why else ''),False
def offload(line):
    m=re.search(r'offloaded\s+(\d+/\d+)\s+layers to GPU',line,re.I)
    return m[1] if m else ''
