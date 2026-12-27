"""Local catalog estimates. All capacities in MiB. No network or launch mutations."""
from dataclasses import dataclass
import math,shutil
import accel,recognize as r

MB=1024**2
CONTEXT=2048
def gb(n):return f'{n/1024:.1f} GB' if n is not None else '未知'

def volume(path):
    try:
        p=next(f for f in (path,*path.parents) if f.exists())
        return p.stat().st_dev,shutil.disk_usage(p).free/MB
    except (OSError,StopIteration):return None,None

def resources(lib,mode,profile,cpu):
    data=dict(cpu)
    try:
        mem=accel.psutil.virtual_memory()
        data.update(available=mem.available/MB,ram=mem.total/MB)
    except Exception:pass
    a,store=volume(lib.store)
    b,runtime=volume(lib.engines.home)
    data.update(store=store,runtime=runtime,same=a is not None and a==b,
                ready={k for k in ('tts','asr','llama','judge','emotion') if lib.engines.ready(k)},
                mode=mode,profile=profile)
    return data

@dataclass(frozen=True)
class Fit:
    level:int
    label:str
    route:str
    reason:str
    memory:str
    disk:str
    full:bool
    need:int
    ready:bool

def evaluate(v,d):
    """Use the same 2048-token context and GPU budget as the local GGUF runner."""
    size=math.ceil(v['size']/MB)
    cores=d.get('cores')
    cores=cores if isinstance(cores,int) and cores>0 else 2
    free=d.get('available')
    ram=d.get('ram')
    gpu=d.get('gpu')
    mode=d['mode']
    voice=v['kind'] in (r.TTS,r.ASR)
    judge=v['kind']==r.JUDGE
    engine={r.JUDGE:v.get('runtime','judge'),r.TTS:'tts',r.ASR:'asr'}.get(v['kind'],'llama')
    ready=engine in d['ready']
    extra=0 if ready else {'tts':8192,'asr':3072,'judge':3072,'emotion':4096,'llama':64}[engine]
    disk_need=size+100+(extra if d['same'] else 0)
    disk=f'模型盘需 {gb(disk_need)}（含余量）'
    if extra:disk+=('，已含' if d['same'] else '，运行盘另需')+gb(extra)+' 引擎空间'
    if voice and not ready:disk+=' · 待安装语音环境'
    level,label,reason=0,'适合本机','预计有运行余量'
    full=False
    strict=False
    if judge:
        backend='PyTorch' if engine=='emotion' else 'ONNX'
        route=backend+' · CPU' if ready else '需装 '+backend+' 环境'
        need=max(700,math.ceil(size*2.5+400))
        memory='判断模型 · CPU 推理，运行内存粗估 '+gb(need)
        budget=need+512
    elif voice:
        route='语音引擎' if ready else '需装语音环境'
        if engine=='tts':need=max(6144,math.ceil(size*2.6))
        else:need=max(1024,math.ceil(size*1.8+640))
        memory='语音运行内存粗估 '+gb(need)+'，不按 GGUF 显存计算'
        budget=need+768
    else:
        ctx=v.get('context',CONTEXT)
        kv=math.ceil(v['kv_per_token']*ctx/MB)
        need=size+kv+580
        n=v['layers']
        fit=accel.budget(dict(n=n,need=need),gpu,mode)
        full=fit==n+1
        strict=mode=='gpu' and not fit
        route='GPU 全层' if full else 'CPU + GPU' if fit else 'CPU 推理'
        if strict:route='GPU 不可用'
        # Never count shared graphics memory a second time as extra RAM.
        dedicated=gpu and (gpu['id'].startswith('CUDA') or any(tag in gpu['name'].lower() for tag in ('geforce','radeon rx ','nvidia rtx','intel arc a')))
        budget=need+512
        if dedicated and fit:
            budget=max(1536,math.ceil((need-580)*(1-min(fit,n)/n))+1152)
        memory=f'权重 {gb(size)} + 缓存 {kv} MB + 运行开销 580 MB（上下文 {ctx}）'
        if fit:memory+=f' · 预计 GPU {fit}/{n+1} 层'
    if ram and d.get('profile')!='off':
        # Match the resident pool's system reserve and pre-load checks.
        slack=max(768,min(3072,ram*.105))
        pool_need=4600 if engine=='tts' else 1200 if engine=='asr' else need
        if engine=='llama' and gpu and mode!='cpu':
            pool_need=max(800,need-max(0,gpu['free']-accel.MARGIN-512))
        budget=max(budget,math.ceil(pool_need+slack))
    memory+=' · 建议空闲内存 ≥ '+gb(budget)
    # Distinguish a hard shortage from a model which may only be slow.
    if (d['store'] is not None and d['store']<disk_need) or (not d['same'] and extra and d['runtime'] is not None and d['runtime']<extra):
        level,label,reason=3,'空间不足','更换目录或释放磁盘空间'
    elif strict:
        level,label,reason=2,'需调设置','GPU 优先不可用，建议改智能分配'
    elif d.get('failed') or free is None or not ram or d['store'] is None or (extra and d['runtime'] is None):
        level,label,reason=2,'信息不全','请重新检测资源'
    elif free<budget:
        level,label,reason=2,'内存不足','建议空闲内存 ≥ '+gb(budget)
    elif free<budget+max(384,budget*.15):
        level,label,reason=1,'余量偏小','建议单独运行或先释放内存'
    elif full and gpu['free']<need+accel.MARGIN+256:
        level,label,reason=1,'显存较紧','建议先减少显存占用'
    elif not full and ram+256<v['ram']*1024:
        level,label,reason=1,'配置偏低','建议总内存 ≥ '+str(v['ram'])+' GB'
    elif not full:
        eco=d.get('profile')=='eco'
        limit=800 if cores<=2 else 1650 if cores<=4 or eco else 3400 if cores<=8 else 5500
        if judge:slow=cores<=2 and size>300
        elif voice:
            slow=(engine=='tts' and (cores<4 or (v['scale']>1 and cores<8))) or (engine=='asr' and v['scale']>(1 if cores<=2 else 2 if cores<=4 else 4))
        else:slow=size*(1-fit/(n+1))>limit
        if slow:level,label,reason=1,'可能较慢','建议较小模型或低位量化'
    if level==0 and voice and not ready:reason='硬件合适，需先准备语音环境'
    if level==0 and judge and not ready:reason='硬件合适，需先准备 '+backend+' 环境'
    return Fit(level,label,route,reason,memory,disk,full,need,ready)

def ranked(recipes,d,sort='smart',installed=()):
    """One best fit per purpose; visible list stays complete unless explicitly filtered."""
    rows=[(v,evaluate(v,d)) for v in recipes]
    def rank(pair):
        v,t=pair
        q8='Q8_0' in v['name'] and d.get('profile')!='eco'
        return (t.level,not t.full,'#' in v['repo'] and v['kind']==r.CHAT,-v['scale'] if not t.level else 0,not q8 if not t.level else False,'ms' not in v.get('sources',()) if v['kind']==r.CHAT else False,-int((v.get('model_date') or '0').replace('-','')),t.need)
    first={}
    for v,t in sorted(rows,key=rank):
        if not t.level and v['repo'] not in installed:first.setdefault(v['family'],v['repo'])
    leaders=set(first.values())
    if sort=='fit':rows=[pair for pair in rows if pair[1].level==0]
    if sort!='all':
        roles=['日常对话','角色扮演','推理问答','代码编程','语义检索','结果重排','语音识别','语音合成','文本翻译','意图识别','模型路由','文本分类','情绪识别','内容审核']
        def order(pair):
            v,t=pair
            leader=v['repo'] in leaders
            return (t.level,not leader,roles.index(v['family']) if leader and v['family'] in roles else 99,rank(pair))
        rows.sort(key=order)
    return [(v,t,v['repo'] in leaders) for v,t in rows]
