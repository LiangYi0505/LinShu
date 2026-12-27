"""Curated offline search. Order by creation of original model repositories, not re-quantizations."""
import re,unicodedata
from functools import lru_cache
import recognize as r

JUDGE_HINTS={
 '意图识别':'从候选意图中选出最符合的一项，例如「查天气」或「写文章」。',
 '模型路由':'判断请求的处理方向或难度，供你选择模型。不会自动转发请求。',
 '文本分类':'按自定义标签给文本归类，不需要事先训练。',
 '情绪识别':'输入一条评论，判断正面、中性或负面等情绪倾向。',
 '内容审核':'识别文本中的风险类别，结果供人工复核。'}
JUDGE_FAMILIES=tuple(JUDGE_HINTS)
# Beginner-facing groups keep the market compact. Legacy kind/family identifiers
# remain the source of truth for imports and existing preferences.
MARKET_GROUPS={
 '对话与编程':frozenset(('日常对话','角色扮演','代码编程','推理问答','文本翻译')),
 '检索与排序':frozenset(('语义检索','结果重排')),
 '判断与分类':frozenset(JUDGE_FAMILIES),
 '语音':frozenset(('语音合成','语音识别')),
 '绘图':frozenset(('图像生成',)),
}
WORDS={
 '图像生成':'绘画 AI绘画 生图 图片 文生图 图生图 画图 海报 image diffusion comfyui',
 '角色扮演':'中文 角色扮演 中文角色扮演 角色对话 陪聊 角色聊天 扮演 角色卡 剧情互动 roleplay RP',
 '意图识别':'意图分类 决策模型 决策 判断决策 回复方向 intent nli 零样本 判断',
 '模型路由':'分流 请求分配 router routing 难度分级',
 '文本分类':'分类器 classification 零样本 zeroshot nli',
 '情绪识别':'情感情绪 感情情绪 情绪识别模型 判断感情 感情判断 情绪判断 判断情绪 语气 情感分析 情绪分析 情感分类 情绪判断 sentiment 正负面',
 '内容审核':'内容安全 moderation 安全分类 审核 风控',
 '日常对话':'聊天 对话生成 写作 chat 对话 问答',
 '语义检索':'检索 向量检索模型 检索模型 知识库 嵌入 向量 文本向量 embedding rag 搜索',
 '结果重排':'知识库 重排序模型 排序 重排序 rerank reranker rag',
 '语音合成':'语音生成 音色 朗读 配音 文字转语音 文本转语音 tts',
 '语音识别':'听写 转录 语音转文字 音频转文字 asr stt',
 '文本翻译':'翻译 translate','推理问答':'深度思考 reasoning 推理','代码编程':'编程 写代码 code coder'}
# These require their own runtime. Never pass these entries to an installer.
REFERENCES=[
 ('Qwen/Qwen3-ASR-0.6B','Qwen3 ASR · 0.6B','2026-01-28','qwen-asr'),
 ('Qwen/Qwen3-ASR-1.7B','Qwen3 ASR · 1.7B','2026-01-28','qwen-asr'),
 ('FunAudioLLM/Fun-ASR-Nano-2512','Fun ASR Nano · 2512','2025-12-15','FunASR'),
 ('FunAudioLLM/Fun-CosyVoice3-0.5B-2512','CosyVoice 3 · 0.5B','2025-12-11','CosyVoice')]
OFFICIAL=[dict(repo=k,original=k,name=n,model_date=d,special=engine,
               kind=r.TTS if 'Voice' in k else r.ASR,family='语音合成' if 'Voice' in k else '语音识别')
          for k,n,d,engine in REFERENCES]

for repo,name,date,family,engine,nodes in [
    ('convaiinnovations/laya-multilingual','Laya · 多语意图','2026-09-19','意图识别','Laya',['hf','ms']),
    ('convaiinnovations/laya-typed-decisions','Laya · 结构化判断','2026-09-18','文本分类','Laya',['hf']),
    ('adaptive-classifier/llm-router','LLM Router · 大小模型分流','2025-01-21','模型路由','Adaptive Classifier',['hf'])]:
    OFFICIAL.append(dict(repo=repo,original=repo,name=name,model_date=date,special=engine,
                         kind=r.JUDGE,family=family,sources=nodes))

# External documentation only. Never turn an API identifier into a download URL.
KIMI_DOC='https://platform.kimi.com/docs/guide/kimi-k3-2-flash-quickstart'
OFFICIAL.append(dict(repo='moonshotai/kimi-k3.2-flash',original='moonshotai/kimi-k3.2-flash',
    name='Kimi K3.2 Flash',family='日常对话',kind=r.CHAT,model_date='',special='云端 API',
    sources=[],description='Kimi 3.2 Flash · 月之暗面 · 云端 API，需单独申请密钥'))
for model,date in [('Kimi-K3.1-Pro','2026-11-02'),('Kimi-K3','2026-06-13')]:
    repo='moonshotai/'+model
    OFFICIAL.append(dict(repo=repo,original=repo,name=model.replace('-',' '),family='日常对话',
        kind=r.CHAT,model_date=date,special='专用推理环境',sources=['hf'],
        description='月之暗面 · 超大模型，需专用推理环境'))

HORIZON='Horizon-Labs/multilingual-emotions-small'
HORIZON_BASE='Horizon-Labs/multilingual-emotions-base'
INTENT='onnx-community/multilingual-MiniLMv2-L6-mnli-xnli-ONNX'
TIPS={
    HORIZON:'中文情绪 · 可同时识别喜欢、紧张等多种语气',
    HORIZON_BASE:'中文情绪 · 标准版，可同时识别多种语气',
    INTENT:'中文决策 · 在你给的选项里选一个，不自动回复',
    'Johnson8187/Chinese-Emotion-Small':'中文情绪 · 选出最可能的一类，需 PyTorch',
}

def fold(s):
    s=unicodedata.normalize('NFKC',s).casefold().replace('通义千问','qwen').replace('千问','qwen')
    s=re.sub(r'qwen[ -]*4\.0(?!\d)','qwen4',s)
    return re.sub(r'[^a-z0-9.\u3400-\u9fff]+','',s)

@lru_cache(512)
def index(name,repo,base,family,kind,fmt):
    return tuple(map(fold,[name,repo,base,family,kind,fmt,('中文 英文' if '多语' in name else ''),('路由判断 judge' if kind==r.JUDGE else ''),*WORDS.get(family,'').split(),
        '音色设计' if 'VoiceDesign' in name else '', '阿里' if base.startswith('Qwen/') else '']))

@lru_cache(16)
def terms_for(query):
    return tuple(filter(None,map(fold,re.split(r'[\s,，、]+',query))))

def matches(v,query):
    if not query.strip():return True
    fmt='官方 专用环境' if v.get('special') else 'Safetensors PyTorch Transformers 中文情绪 中文情感 中文八分类 八种情绪 8类情绪 八类情感 语气识别' if v.get('runtime')=='emotion' else 'ONNX' if v.get('judge_mode') else 'GGUF' if v.get('layers') else 'CTranslate2' if v['kind']==r.ASR else 'Safetensors'
    fmt+=' '+' '.join(file_traits(v))
    if v.get('layers') and file_traits(v)[1]!='未标明':fmt+=' 量化'
    if v.get('repo') in TIPS:fmt+=' '+TIPS[v['repo']]
    if v.get('repo') in (HORIZON,HORIZON_BASE,INTENT,'Johnson8187/Chinese-Emotion-Small'):
        fmt+=' 角色扮演辅助 中文角色扮演辅助 陪聊辅助'
    if v.get('repo') in (HORIZON,HORIZON_BASE):fmt+=' 中文情感 多标签 混合情绪 28类情绪'
    if v.get('original','').startswith(('Qwen/Qwen3-Embedding','Qwen/Qwen3-Reranker','deepseek-ai/DeepSeek-R1')):fmt+=' 中文'
    if v.get('special')=='云端 API':fmt+=' kimi3.2flash'
    if v.get('description'):fmt+=' '+v['description']
    if v.get('key'):fmt+=' '+v['key']+' '+v['license']
    words=index(v['name'],v['repo'],v.get('original',''),v['family'],v['kind'],fmt)
    terms=terms_for(query)
    return bool(terms) and all(any(t in word for word in words) for t in terms)

def newest(row):
    return row[0].get('model_date','')

def in_market_group(v,group):
    """Match a beginner group without changing the model's stored kind."""
    if group not in MARKET_GROUPS:return False
    return v.get('family') in MARKET_GROUPS[group]

def group_for(kind):
    if kind in MARKET_GROUPS or kind is None:return kind
    return {r.JUDGE:'判断与分类',r.IMAGE:'绘图',r.TTS:'语音',r.ASR:'语音',
            r.EMBED:'检索与排序',r.RANK:'检索与排序'}.get(kind,'对话与编程')

def file_traits(v):
    file_names=' '.join(f.get('name','') for f in v.get('files',()))
    return _file_traits(v['name'],file_names, v.get('kind',''),bool(v.get('layers')),
                        bool(v.get('judge_mode')),v.get('runtime',''),bool(v.get('special')))

@lru_cache(512)
def _file_traits(name,files,kind,layers,judge,runtime,special):
    text=(name+' '+files).lower()
    # Use a model's own name or weights, not a mention in a description.
    if layers or 'gguf' in text:fmt='GGUF'
    elif kind==r.ASR and not special:fmt='CTranslate2'
    elif '.onnx' in files or judge and runtime!='emotion':fmt='ONNX'
    elif '.safetensors' in files:fmt='Safetensors'
    else:fmt='未标明'
    m=re.search(r'(?<![a-z0-9])(?:i?q|int|b?fp|float)(3|4|5|8|16)(?!\d)',text)
    return fmt, (m.group(1)+' 位' if m else '未标明')

def vram_budget(v):
    """Approximate full GPU footprint, not minimum capability or download size."""
    if type(v.get('vram')) is int:return v['vram']
    if v.get('layers') and 'kv_per_token' in v and 'size' in v:
        from machine_fit import CONTEXT
        return (v['size']+v['kv_per_token']*v.get('context',CONTEXT)+580*1024**2)/1024**3
    return None

# Each group exposes only attributes that make sense for its models.
FACETS={
    'scale':('参数规模',('≤ 3B','3–8B','8–14B','> 14B')),
    'language':('语言特点',('中文优化','多语言','英文')),
    'labels':('判断方式',('自定义选项','固定标签')),
    'voice':('声音能力',('预设音色','音色设计','声音克隆')),
    'series':('模型系列',('SD 1.5','SDXL','MOSS','FLUX.2','Z-Image','MiniMax','Qwen Image')),
    'workflow':('绘图功能',('内置工作流','支持参考图','需额外环境')),
    'format':('文件格式',('GGUF','Safetensors','ONNX','CTranslate2')),
    'quant':('量化精度',('3 位','4 位','5 位','8 位','16 位')),
    'vram':('显存预算',('4 GB','6 GB','8 GB','12 GB','16 GB','24 GB','32 GB')),
}
GROUP_FILTERS={
    None:('format','quant','vram'),
    '对话与编程':('scale','quant','vram'),
    '检索与排序':('language','quant'),
    '判断与分类':('language','labels','format'),
    '语音':('language','voice'),
    '绘图':('series','workflow','format','quant','vram'),
}
SERIES={'sd15':'SD 1.5','sdxl':'SDXL','turbo':'SDXL','moss':'MOSS','moss_base':'MOSS',
        'klein':'FLUX.2','zimage':'Z-Image','minimax':'MiniMax','qwen':'Qwen Image'}
# Do not infer language support from a translated title or publisher.
MULTILINGUAL=frozenset((
    'BAAI/bge-m3','BAAI/bge-reranker-v2-m3','BAAI/bge-reranker-base',
    'sentence-transformers/LaBSE','sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2',
    'intfloat/multilingual-e5-small','google/embeddinggemma-300m','google/embeddinggemma-2',
    'jinaai/jina-embeddings-v5-text-nano-retrieval','jinaai/jina-embeddings-v5-text-small-retrieval',
    'nomic-ai/nomic-embed-text-v2-moe','convaiinnovations/laya-multilingual',
    'FunAudioLLM/Fun-ASR-Nano-2512','FunAudioLLM/Fun-CosyVoice3-0.5B-2512',
))

def language(v):
    lang=v.get('judge_lang')
    if lang:return {'zh':'中文优化','multi':'多语言','en_label':'多语言','en':'英文'}.get(lang)
    repo=v.get('original','')
    if repo in ('BAAI/bge-base-zh-v1.5','BAAI/bge-large-zh-v1.5','BAAI/bge-small-zh-v1.5','BELLE-2/Belle-whisper-large-v3-turbo-zh'):return '中文优化'
    if repo=='distil-whisper/distil-large-v3' or (repo.startswith('openai/whisper-') and repo.endswith('.en')):return '英文'
    if repo in MULTILINGUAL or repo.startswith(('openai/whisper-','Qwen/Qwen3-TTS-','Qwen/Qwen3-ASR-',
              'Qwen/Qwen3-Embedding-','Qwen/Qwen3-Reranker-','Qwen/Qwen3-VL-Embedding-','Qwen/Qwen3-VL-Reranker-')):
        return '多语言'

def traits(v):
    """Positive labels only. Missing metadata never qualifies for an explicit limit."""
    fmt,quant=file_traits(v)
    info={'format':fmt,'quant':quant,'vram':vram_budget(v)}
    kind=v.get('kind')
    if kind==r.CHAT and v.get('scale'):
        # Whisper's scale is an ordinal, not a parameter count.
        info['scale']=FACETS['scale'][1][sum(v['scale']>n for n in (3,8,14))]
    if kind in (r.EMBED,r.RANK,r.JUDGE,r.TTS,r.ASR):
        info['language']=language(v)
    if kind==r.JUDGE:
        info['labels']={'choice':'自定义选项','fixed':'固定标签'}.get(v.get('judge_mode'))
    if kind==r.TTS:
        repo=v.get('original','')
        if repo=='FunAudioLLM/Fun-CosyVoice3-0.5B-2512':info['voice']='声音克隆'
        elif repo.startswith('Qwen/Qwen3-TTS-'):
            if repo.endswith('-VoiceDesign'):info['voice']='音色设计'
            elif repo.endswith('-CustomVoice'):info['voice']='预设音色'
    if kind==r.IMAGE:
        from drawing.catalog import CHECKPOINTS
        graph=v.get('graph')
        info['series']=SERIES.get(graph)
        if graph:
            info['workflow']=('内置工作流','支持参考图') if graph in CHECKPOINTS else ('内置工作流',)
        elif v.get('special'):
            if v['name'].startswith('MOSS Image'):info['series']='MOSS'
            info['workflow']=('需额外环境',)
    return info

def _includes(info,key,option):
    value=info.get(key)
    if key=='vram':
        if option=='未标明':return value is None
        return value is not None and value<=int(option.split()[0])
    return option in value if isinstance(value,tuple) else value==option

def accepts(v,facets=None):
    if not facets:return True
    info=traits(v)
    return all(_includes(info,k,opt) for k,opt in facets.items())

def options_for(kind,models,active):
    """Ignore the row's own selection, so choices remain switchable. Always allow removal."""
    data=[traits(v) for v in models]
    groups=[]
    for key in GROUP_FILTERS[group_for(kind)]:
        pool=[info for info in data if all(k==key or _includes(info,k,val) for k,val in active.items())]
        options=[]
        for option in FACETS[key][1]:
            n=sum(_includes(info,key,option) for info in pool)
            if 0<n<len(pool) or active.get(key)==option:
                options.append(option)
        # One known value and a few unknowns do not justify a format/precision selector.
        if key in active or len(options)>1 or (key in ('vram','workflow') and options):
            groups.append((key,tuple(options)))
    return tuple(groups)
