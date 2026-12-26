"""Local endpoint contracts.  Neither provider secrets nor access to AstrBot are needed at runtime."""
import os
import re
import json
import shutil
import time
import tempfile
from urllib.parse import urlsplit
from pathlib import Path

QRE='qwen3_reranker_0_6b'
BIG='qwen3_embedding_4b_w4a16'
BR='snowluma_2_4_2'
SHIM='shim-8896'
PORTS={QRE:8890,'reranker':8890,BIG:8891,'embedding':8891,'tts':8892,'tts_06b':8892,
       'laya':8000,'qwen35':8894,SHIM:8896,BR:5100,'snowluma':5099,'ollama-qwen25':11434}
PREFERRED={'rerank':QRE,'embedding':BIG,'tts':'tts_06b','snowluma':BR}
COMMON=(QRE,BIG,'tts_06b','laya')
LEGACY=('reranker','embedding','tts_06b','qwen35',SHIM)
ROUTES={8890:'/v1/rerank',8891:'/v1/embeddings',8892:'/v1/audio/speech',
        8000:'/v1/systemone',8894:'/v1/chat/completions',8896:'/v1/chat/completions'}
LABEL={QRE:'Qwen3 重排 0.6B','reranker':'BGE 重排 v2-m3',BIG:'Qwen3 嵌入 4B',
       'embedding':'Qwen3 嵌入 0.6B','tts_06b':'Qwen3 语音 0.6B','tts':'Qwen3 语音 1.7B',
       'qwen35':'Qwen3.5 对话 4B',SHIM:'OpenAI 接口适配器','laya':'Laya 多语言判断',
       BR:'SnowLuma 2.4.2','snowluma':'SnowLuma 2.3.2'}
PROVIDER_IDS={QRE:'qwen3-reranker-0.6b',BIG:'qwen3-embedding-4b','reranker':'bge-reranker-v2-m3',
              'embedding':'qwen3-embedding-0.6b'}
DEFAULTS={QRE:'排序模型 · Qwen3-0.6B（质量优先）',BIG:'检索模型 · 4B（质量优先）',
          'laya':'判断模型 · Laya 多语言', 'ollama-qwen25':'Ollama · qwen2.5',
          'snowluma':'QQ 桥接 · SnowLuma 2.3.2（旧版）',BR:'QQ 桥接 · SnowLuma 2.4.2（新版）',
          SHIM:'模型垫片 · 8896'}

def options(args,*flags):
    out=[]
    for i,arg in enumerate(args):
        word,sep,rest=str(arg).partition('=')
        if word in flags:
            out.append(rest if sep else str(args[i+1]) if i+1<len(args) else '')
    return out

def validate(s, specs, check_files=True):
    args=s.command or []
    if not args: return '未配置启动命令'
    key=s.key
    expected=PORTS.get(key)
    if expected and s.port!=expected:
        return f'固定端口为 {expected}，请检查林枢配置。'
    if s.port and not expected and s.port in PORTS.values():
        return f'端口 {s.port} 已为现有服务保留。'
    if s.port and any(other.key!=key and other.port==s.port and not (s.group and other.group==s.group)
                      for other in specs.values()):
        return f'端口 {s.port} 与另一项服务重复。'
    flags=options(args,'--port','--listen')
    if key=='ollama-qwen25':
        address=(s.env or {}).get('OLLAMA_HOST',os.environ.get('OLLAMA_HOST',''))
        if address:
            try:
                endpoint=urlsplit(address if '://' in address else '//'+address)
                if endpoint.port not in (None,11434):return 'OLLAMA_HOST 与固定端口 11434 不一致。'
            except ValueError:return '请检查 OLLAMA_HOST 地址。'
    if os.path.basename(str(args[0])).lower() in ('llama-server','llama-server.exe'):
        flags+=options(args,'-p')
    if key=='laya': flags+=[str((s.env or {}).get('LAYA_PORT',os.environ.get('LAYA_PORT','8000')))]
    if flags and (len(flags)!=1 or flags[0]!=str(s.port)):
        return f'命令与监听端口不一致，请核对端口 {s.port or "未设置"}。'
    if key in (QRE,BIG,'reranker','embedding','tts','tts_06b','qwen35',SHIM) and not flags:
        return '启动命令缺少固定的监听端口参数。'
    if key==SHIM and (options(args,'--target')!=['8894'] or options(args,'--model-id')!=['qwen35-4b']):
        return '适配器应指向 8894，模型 ID 应为 qwen35-4b。'
    if key in ('tts','tts_06b'):
        names=options(args,'--model') or ['Qwen3-TTS-12Hz-1.7B-CustomVoice']
        if len(names)!=1 or os.path.basename(names[0]).casefold()!=s.serves.casefold():
            return 'TTS 权重与当前卡片不一致。'
        if check_files:
            root=(s.env or {}).get('MODEL_ROOT',os.environ.get('MODEL_ROOT',r'E:\model'))
            if not os.path.isdir(os.path.join(root,'models',names[0])):return '找不到语音模型目录。'
    if key in (QRE,'reranker','embedding',BIG,'qwen35'):
        models=options(args,'--model','-m')
        if len(models)!=1 or (s.serves and s.serves.casefold() not in models[0].casefold()):
            return '权重与当前卡片不一致，请确认 -m 指向的模型。'
        if key=='qwen35' and os.path.normcase(models[0])!=os.path.normcase(
                r'E:\model\models\qwen3.5-4b-uncensored\Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf'):
            return '本地对话的模型 ID 是完整权重路径，请保持原路径。'
        aliases=options(args,'--alias','-a')
        if aliases and aliases!=[PROVIDER_IDS.get(key,models[0])]:
            return '启动命令里的模型别名与该方案不符。'
        mode='--rerank' if s.group=='rerank' else '--embedding' if s.group=='embedding' else ''
        if mode and mode not in args:return '缺少必要参数 '+mode
        if check_files and not os.path.isfile(os.path.join(s.cwd,models[0])):
            return '找不到模型权重：'+os.path.basename(models[0])
    if check_files:
        why=s.missing_reason()
        if why:return why
        for arg in args[1:]:
            if str(arg).lower().endswith(('.py','.mjs')) and not os.path.isfile(os.path.join(s.cwd,arg)):
                return '找不到启动脚本：'+os.path.basename(arg)
    return ''

def match_cmd(s,cmd):
    """Don't guess identity from a port, python.exe or node.exe alone."""
    if not cmd:return False
    name=os.path.basename(str(cmd[0])).lower()
    words=[str(x).lower() for x in cmd]
    if s.key in ('tts','tts_06b'):
        if not any(os.path.basename(w)=='tts_server.py' for w in words):return False
        model=options(words,'--model') or ['qwen3-tts-12hz-1.7b-customvoice']
        return os.path.basename(model[-1])==s.serves.lower()
    if s.key==SHIM:
        return (any(os.path.basename(w)=='llama_models_shim.py' for w in words)
                and options(words,'--target')==['8894'] and options(words,'--model-id')==['qwen35-4b'])
    if s.key=='laya':return any(os.path.basename(w)=='laya_serve_local.py' for w in words)
    if s.key=='ollama-qwen25':return name in ('ollama.exe','ollama')
    if s.group=='snowluma':
        return os.path.normcase(words[0])==os.path.normcase(s.command[0]) and 'index.mjs' in ' '.join(words)
    if name in ('llama-server.exe','llama-server'):
        files=options(words,'-m','--model')
        expect=options(s.command,'-m','--model')
        return bool(files and expect and os.path.normcase(files[-1])==os.path.normcase(expect[-1])
                    and all(flag in words for flag in ('--rerank','--embedding') if flag in s.command)
                    and options(words,'--alias','-a')==options([str(x).lower() for x in s.command],'--alias','-a'))
    return len(words)>1 and words==[str(x).lower() for x in s.command]

def collision(a,b):
    return a.key!=b.key and bool((a.group and a.group==b.group) or (a.port and a.port==b.port))

def incompatible(a,b):
    return ({a.key,b.key}=={BIG,'tts'} or b.key in (a.conflicts or []) or a.key in (b.conflicts or []))

def plan_error(keys,specs):
    seen=[]
    if not keys:return '请至少选择一项服务。'
    for k in keys:
        if k not in specs:return f'找不到配置：{k}'
        s=specs[k]
        for t in seen:
            if collision(s,t) or incompatible(s,t):
                return f'{LABEL.get(k,k)} 与 {LABEL.get(t.key,t.name)} 不能同时启动。'
        seen.append(s)
    return ''

UNCHECKED=object()
def atomic_config(path,models,root,expected=UNCHECKED):
    """Back up the exact old bytes and never silently overwrite malformed JSON."""
    path=Path(path)
    old=path.read_bytes() if path.exists() else None
    if expected is not UNCHECKED and expected!=old:
        raise ValueError('配置已在外部改变，请重新打开林枢再编辑。')
    payload=json.loads(old.decode('utf-8-sig')) if old is not None else {}
    if not isinstance(payload,dict) or not isinstance(payload.get('models',{}),dict):
        raise ValueError('原配置格式异常，未写入')
    payload.setdefault('version',3)
    payload.setdefault('root',root)
    previous=payload.get('models',{})
    payload['models']={k:{**(previous[k] if isinstance(previous.get(k),dict) else {}),**v}
                       for k,v in models.items()}
    new=json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False).encode('utf8')
    if old==new:return old
    if old is not None:
        folder=path.parent/'backups'/'configs'
        folder.mkdir(parents=True,exist_ok=True)
        with (folder/f'{path.stem}-{time.time_ns()}.json').open('xb') as fp:fp.write(old)
    temp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,prefix='linshu-',suffix='.tmp',delete=False) as f:
            temp=Path(f.name)
            f.write(new)
            f.flush()
            os.fsync(f.fileno())
        if (path.read_bytes() if path.exists() else None)!=old:raise ValueError('配置已在外部改变，请重新加载')
        os.replace(temp,path)
        return new
    finally:
        if temp is not None:temp.unlink(missing_ok=True)

def import_commit(src,target,commit):
    """One import at a time per private staging folder. Never remove a user's model."""
    if os.path.exists(target):raise FileExistsError('该目录已存在')
    os.rename(src,target)
    try:
        commit()
    except Exception:
        os.rename(target,src)
        raise

