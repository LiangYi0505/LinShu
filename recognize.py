"""Read metadata only; never import, deserialize or launch code from an input."""
from pathlib import Path
import hashlib,json,os,re,shutil,stat,struct,zipfile

CHAT,EMBED,RANK,TTS,ASR,IMAGE,JUDGE,OTHER=('对话模型','检索模型','排序模型','文字转语音','语音转文字','生图模型','判断模型','未分类')
KINDS=[CHAT,EMBED,RANK,TTS,ASR,IMAGE,JUDGE,OTHER]
SIZE=1024**2
def human(n):
    return f'{n/1024**3:.2f} GB' if n>=1024**3 else f'{n/SIZE:.1f} MB'
def check(event):
    if event.is_set():raise InterruptedError('已取消，原始文件未改变')
def data(path):
    if not path.is_file() or path.stat().st_size>4*SIZE:return {}
    try:
        obj=json.loads(path.read_text(encoding='utf-8-sig'))
        if isinstance(obj,dict):return obj
    except (ValueError,RecursionError):pass
    return {}

def metadata(path):
    """GGUF v2/v3: skip arrays (especially the tokenizer) without loading weights."""
    out={}
    end=min(path.stat().st_size,128*SIZE)
    with path.open('rb') as stream:
        def read(n):
            if n<0 or n>end-stream.tell():raise ValueError('GGUF 元数据不完整或过大')
            b=stream.read(n)
            if len(b)!=n:raise ValueError('文件不完整')
            return b
        def get(fmt):
            return struct.unpack('<'+fmt,read(struct.calcsize('<'+fmt)))[0]
        def text(maximum):
            n=get('Q')
            if n>maximum:
                if n>end-stream.tell():raise ValueError('GGUF 字段异常')
                stream.seek(n,1)
                return ''
            return read(n).decode('utf8','replace')
        codes='BbHhIif?--Qqd'
        if read(4)!=b'GGUF' or get('I') not in (2,3):raise ValueError('不是有效的 GGUF v2/v3')
        tensors,count=get('Q'),get('Q')
        if not 0<=tensors<=1000000 or not 0<count<=100000:raise ValueError('张量或字段数量异常')
        for _ in range(count):
            key=text(512)
            typ=get('I')
            if typ==8:value=text(2048)
            elif typ==9:
                sub,num=get('I'),get('Q')
                if num>2000000 or sub>=len(codes) or sub==9:raise ValueError('异常的数组')
                if sub==8:
                    for j in range(num):text(0)
                else:
                    length=num*struct.calcsize('<'+codes[sub])
                    if length>end-stream.tell():raise ValueError('文件不完整')
                    stream.seek(length,1)
                value=num
            elif typ<len(codes):value=get(codes[typ])
            else:raise ValueError('未知的 GGUF 类型')
            if key:out[key]=value
        if not tensors:
            # llama.cpp may put only metadata/tokenizer in the first shard.
            parts=out.get('split.count')
            total=out.get('split.tensors.count')
            if not (isinstance(parts,int) and 1<parts<=99999 and out.get('split.no')==0
                    and isinstance(total,int) and 0<total<=1000000
                    and path.name.lower().endswith(f'-00001-of-{parts:05d}.gguf')):
                raise ValueError('缺少权重')
        if path.stat().st_size-stream.tell()<tensors*24:raise ValueError('缺少权重')
        if not out.get('general.architecture'):raise ValueError('缺少架构信息')
    return out

def hint(name):
    s=re.sub('[^a-z0-9]+',' ',name.lower()).strip()
    for task,pattern in [
        (ASR,r'whisper|asr|speech to text|sensevoice|paraformer|wav2vec2|stt'),
        (TTS,r'tts|sovits|cosyvoice|vits|text to speech|bark|kokoro'),
        (RANK,r'rerank(?:er|ing)?|cross encoder|text ranking'),
        (EMBED,r'embeddings?|embed|bge m3|e5|gte|text2vec|sentence transformers'),
        (IMAGE,r'flux|sdxl|stable diffusion|text to image|diffusers'),
        (JUDGE,r'laya|judge|classifier|reward|guard'),
        (CHAT,r'chat|instruct|deepseek|llama|qwen[0-9]*|mistral|gemma|glm|llm')]:
        if re.search(r'\b(?:'+pattern+r')\b',s):return task
    return OTHER

def identify(p):
    folder=p.parent
    guess=hint(folder.name+' '+p.stem)
    if p.suffix.lower()=='.gguf':
        try:
            d=metadata(p)
            arch=str(d['general.architecture'])
            pool=d.get(arch+'.pooling_type')
            title=' '.join(str(d.get(k,'')) for k in ('general.name','general.basename'))
            kind=hint(title)
            if d.get('general.type') in ('adapter','projector') or arch in ('clip','mmproj') or 'mmproj' in p.name.lower():
                return OTHER,'','投影或适配文件，需要主模型'
            if pool==4 or arch+'.classifier.output_labels' in d or (guess==RANK and pool is None):kind=RANK
            elif pool in (1,2,3) and kind!=RANK:kind=EMBED
            elif kind not in (RANK,EMBED,TTS,ASR,IMAGE,JUDGE):
                if guess!=OTHER:kind=guess
                elif 'tokenizer.chat_template' in d:kind=CHAT
            source='GGUF · '+arch
            if pool is not None:source+=' · pooling='+str(pool)
            elif not title or hint(title) not in (EMBED,RANK):source+=' · '+('含聊天模板' if 'tokenizer.chat_template' in d else '用途参考文件名，请核对')
            if d.get('split.count',1)>1:source+=' · 分片 '+str(d['split.count'])
            return kind,'gguf',source
        except (ValueError,OSError,struct.error) as e:return guess,'','无法验证 GGUF：'+str(e)
    cfg=data(folder/'config.json')
    arch=str(cfg.get('model_type','')).lower()
    family=str(cfg.get('architectures','')).lower()
    if (folder/'adapter_config.json').is_file() or p.name=='adapter_model.safetensors':
        return OTHER,'','LoRA / 适配器，需要基础模型'
    if arch=='qwen3_tts' or 'qwen3tts' in family:
        if 'tokenizer' in family or 'tokenizer' in folder.name.lower():return OTHER,'','语音分词器组件，需搭配完整语音模型'
        voice=cfg.get('tts_model_type')
        if voice not in ('custom_voice','voice_design'):return TTS,'','Qwen3-TTS · 需要 CustomVoice 或 VoiceDesign 版'
        for f in ('model.safetensors','speech_tokenizer/config.json','speech_tokenizer/model.safetensors',
                  'speech_tokenizer/preprocessor_config.json','tokenizer_config.json','vocab.json','merges.txt','preprocessor_config.json'):
            if not (folder/f).is_file():return TTS,'','缺少 '+f
        return TTS,'tts','Qwen3-TTS · '+('VoiceDesign' if voice=='voice_design' else 'CustomVoice')+' 和语音分词器'
    if p.name=='model.bin' and ('suppress_ids' in cfg or 'alignment_heads' in cfg) and (folder/'tokenizer.json').is_file():
        return ASR,'asr','Whisper · CTranslate2 权重与分词器'
    if arch=='whisper' or 'whisper' in family:return ASR,'','Whisper · 需要 CTranslate2 格式'
    if (folder/'model_index.json').is_file() or 'diffusion' in family:return IMAGE,'','扩散模型 · 仅支持收录'
    if 'sequenceclassification' in family:guess=RANK if guess==RANK or cfg.get('num_labels')==1 else JUDGE
    elif (folder/'modules.json').is_file() and (folder/'1_Pooling').is_dir():guess=EMBED
    elif arch and hint(arch) not in (OTHER,CHAT):guess=hint(arch)
    elif 'causallm' in family and guess==OTHER:guess=CHAT
    if not cfg:return guess,'','未找到架构配置，请选择完整目录或手动归类'
    return guess,'',(arch or '已读 config.json')+' · 暂无兼容引擎，可先收录'

def linked(p):
    return p.is_symlink() or bool(getattr(p.lstat(),'st_file_attributes',0)&0x400)

def safe(name):
    parts=name.replace('\\','/').removesuffix('/').split('/')
    if len(parts)>30 or any(not t or t in ('.','..') or t.endswith((' ','.')) or
            re.search(r'[<>:"|?*\x00-\x1f]',t) or Path(t).is_reserved() for t in parts):
        raise ValueError('压缩包内含无效路径')
    return Path(*parts)

def unpack(src,target,cancel,report):
    with zipfile.ZipFile(src) as z:
        members=z.infolist()
        if len(members)>30000:raise ValueError('文件过多，请选择单个模型')
        seen=set()
        jobs=[]
        total=0
        for item in members:
            check(cancel)
            p=safe(item.filename)
            if str(p).casefold() in seen or stat.S_ISLNK(item.external_attr>>16) or item.flag_bits&1:
                raise ValueError('不支持加密、重复路径或符号链接')
            seen.add(str(p).casefold())
            if item.is_dir() or '__MACOSX' in p.parts:continue
            if p.suffix.lower() not in ('.gguf','.safetensors','.json','.txt','.model','.onnx','.bin','.pt','.pth','.ckpt','.yaml','.yml','.tiktoken','.vocab','.md','.spm','.jinja','.npz','.npy','.ot'):continue
            total+=item.file_size
            jobs.append((item,p))
        if not jobs:raise ValueError('没有可识别的模型文件，仅支持 ZIP 中的模型数据')
        if total+100*SIZE>shutil.disk_usage(target).free:raise ValueError('存储空间不足，需要 '+human(total))
        done=0
        for item,p in jobs:
            check(cancel)
            dst=target/p
            dst.parent.mkdir(parents=True,exist_ok=True)
            with z.open(item) as inp,dst.open('xb') as out:
                while chunk:=inp.read(2*SIZE):
                    check(cancel)
                    done+=len(chunk)
                    if done>total:raise ValueError('压缩包大小异常')
                    out.write(chunk)
                    report('解压模型数据',done,total)

WEIGHTS={'.safetensors','.bin','.pt','.pth','.ckpt','.onnx'}
def enumerate_files(src,cancel):
    if src.is_file():
        if re.search(r'-\d{5}-of-\d{5}\.',src.name):
            yield from src.parent.glob(re.sub(r'-\d{5}-of-', '-?????-of-',src.name))
        else:yield src
        return
    n=0
    for base,dirs,files in os.walk(src):
        check(cancel)
        dirs[:]=[d for d in dirs if not d.startswith('.linshu-') and d not in ('.git','.cache','__MACOSX','venv','node_modules','speech_tokenizer','__pycache__') and not linked(Path(base)/d)]
        for f in files:
            n+=1
            if n>50000:raise ValueError('目录过大，请指定模型所在的子文件夹')
            p=Path(base)/f
            if p.suffix.lower() in WEIGHTS|{'.gguf'} and not linked(p):yield p

def fingerprint(files):
    h=hashlib.sha256()
    for p in files:
        n=p.stat().st_size
        h.update(str(n).encode())
        with p.open('rb') as f:
            h.update(f.read(65536))
            if n>65536:
                f.seek(n-65536)
                h.update(f.read(65536))
    return h.hexdigest()

def scan(src,cancel):
    src=Path(src).resolve(strict=True)
    groups={}
    for f in sorted(enumerate_files(src,cancel)):
        if f.suffix.lower() not in WEIGHTS|{'.gguf'}:continue
        check(cancel)
        key=re.sub(r'-\d{5}-of-(\d{5})\.',r'-all-of-\1.',f.name)
        if f.suffix.lower()!='.gguf' and (f.parent/'config.json').is_file():key='model-directory'
        groups.setdefault((f.parent,key),[]).append(f)
        if len(groups)>200:raise ValueError('超过 200 组权重，请选择更小的目录')
    result=[]
    for (folder,key),files in groups.items():
        check(cancel)
        files.sort(key=lambda f:f.name.lower())
        p=next((f for f in files if f.name in ('model.safetensors','model.bin')),files[0])
        kind,engine,why=identify(p)
        if engine=='gguf' and ' · 分片 ' in why and int(why.split()[-1])!=len(files):
            engine,why='','缺少部分 GGUF 分片'
        for part in files:
            match=re.search(r'-(\d{5})-of-(\d{5})\.',part.name)
            if match and (int(match[2])!=len(files) or not 1<=int(match[1])<=len(files)):
                engine,why='','权重分片不完整，请选择全部分片所在的目录'
            with part.open('rb') as stream:
                if stream.read(40).startswith(b'version https://git-lfs.'):
                    engine,why='','这是 Git LFS 指针，请下载实际权重'
        for idx in folder.glob('*.index.json'):
            mapping=data(idx).get('weight_map',{})
            if isinstance(mapping,dict) and not set(mapping.values()).issubset({f.name for f in files}):
                engine,why='','索引中存在缺失的权重分片'
        name=folder.name if key=='model-directory' else p.stem
        if p.stem.lower() in ('model','pytorch_model') and src.is_dir():name=folder.name
        aux=folder/'speech_tokenizer'/'model.safetensors'
        extra=aux.stat().st_size if engine=='tts' and aux.is_file() else 0
        result.append(dict(path=str(p),name=name,kind=kind,engine=engine,why=why,voice_design=engine=='tts' and 'VoiceDesign' in why,fmt=p.suffix[1:].upper(),
                           size=sum(f.stat().st_size for f in files)+extra,files=[str(f) for f in files],
                           stamp=fingerprint(files),selected=True))
    if not result:raise ValueError('没有找到权重。请选择 GGUF、完整模型目录或包含权重的 ZIP。')
    return result

def mode(it):
    if it['engine']=='judge' and it['kind']==JUDGE and it.get('judge_mode') in ('choice','fixed'):
        if it.get('runtime')=='emotion':
            return 'emotion' if it.get('repo')=='Johnson8187/Chinese-Emotion-Small' and it['judge_mode']=='fixed' else ''
        return 'judge'
    if it['engine']=='gguf' and it['kind'] in (CHAT,EMBED,RANK):return 'llama'
    if it['engine']=='tts' and it['kind']==TTS:return 'tts'
    if it['engine']=='asr' and it['kind']==ASR:return 'asr'
    return ''

