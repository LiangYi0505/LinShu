"""Data-only workflow adapters; no Python, command or node installation from a document."""
import copy
import hashlib
import json
import re
from pathlib import Path, PureWindowsPath

from drawing import catalog, graphs
from .engine import choices, schema

TYPES = set('''CheckpointLoaderSimple UNETLoader CLIPLoader VAELoader CLIPTextEncode
EmptyLatentImage EmptySD3LatentImage EmptyFlux2LatentImage KSampler VAEDecode
VAEDecodeTiled PreviewImage SaveImage ModelSamplingAuraFlow ConditioningZeroOut
LoraLoaderModelOnly LoraLoader CFGNorm KSamplerSelect ManualSigmas RandomNoise
SamplerCustomAdvanced CFGGuider Flux2Scheduler TextEncodeQwenImage21
MiniMaxH3ImageConditioning UnetLoaderGGUF FluxGuidance ModelSamplingFlux
CLIPSetLastLayer'''.split())
WEIGHTS = ('.safetensors','.gguf','.ckpt','.pt','.pth','.onnx','.bin')
DEFAULT = 'A small orange cabin beside a lake, pine forest, mist, sunrise, watercolor illustration'
PRESETS = {'zimage':'Z-Image Turbo', 'sd15':'SD 1.5', 'sdxl':'SDXL', 'turbo':'SDXL Turbo',
           'klein':'FLUX.2 Klein', 'moss':'MOSS SFT', 'moss_base':'MOSS Base',
           'minimax':'MiniMax H3 Image','qwen':'Qwen Image'}
VIDEO = re.compile('SaveVideo|CreateVideo|VideoCombine|VideoOutput|SaveAnimated|VideoSampler|LTXV|WanVideo|VideoLatent', re.I)
SKIP = {'Note','MarkdownNote','Label (rgthree)','Reroute','Fast Groups Bypasser (rgthree)'}


def parse(path):
    if path.stat().st_size>4*1024**2:
        raise ValueError('工作流超过 4 MiB，请导出不含素材的 API JSON')
    def unique(items):
        obj = dict(items)
        if len(obj) != len(items):
            raise ValueError('JSON 有重复字段')
        return obj
    data = json.loads(path.read_bytes(),object_pairs_hook=unique)
    if not isinstance(data,dict):
        raise ValueError('请选择工作流 JSON')
    return data


def unwrap(doc):
    for k in ('workflow','prompt'):
        if isinstance(doc.get(k),dict) and 'class_type' not in doc[k]:
            return doc[k]
    return doc


def analyze(doc):
    graph = unwrap(doc)
    canvas = isinstance(graph.get('nodes'),list)
    cells = graph['nodes'] if canvas else list(graph.values())
    if not 0<len(cells)<=2000:
        raise ValueError('工作流为空或节点超过 2000 个')
    kinds, names = set(), set()
    for n in cells:
        if not isinstance(n,dict):
            raise ValueError('节点格式不正确')
        name = n.get('type' if canvas else 'class_type')
        if not isinstance(name,str) or not name or len(name)>150:
            raise ValueError('缺少节点类型')
        if n.get('mode',0) in (2,4) or name in SKIP:
            continue
        kinds.add(name)
        vals=n.get('widgets_values' if canvas else 'inputs',[])
        if isinstance(vals,dict):
            vals=vals.values()
        if vals:
            names.update(x for x in vals if isinstance(x,str) and x.lower().endswith(WEIGHTS))
    kind = ('视频' if any(VIDEO.search(k) for k in kinds) else '改图' if any(
        k.startswith(('LoadImage','ETN_Load','VAEEncode','TextEncodeQwenImageEdit','LoadMask')) for k in kinds)
        else '文生图' if kinds.intersection({'PreviewImage','SaveImage'}) else '其他')
    return dict(kind=kind,canvas=canvas,classes=sorted(kinds),models=sorted(names))


def convert(doc):
    graph=unwrap(doc)
    if 'nodes' not in graph:
        return copy.deepcopy(graph)
    links={}
    for link in graph.get('links',[]):
        if not isinstance(link,list) or len(link)<5:
            raise ValueError('特殊连线，请在ComfyUI导出 API 工作流')
        links[link[0]]=[str(link[1]),link[2]]
    out={}
    for n in graph['nodes']:
        name=n['type']
        if name in SKIP or n.get('mode')==2:
            continue
        if n.get('mode')==4 or str(n['id']) in out:
            raise ValueError('存在旁路或重复节点，请在ComfyUI导出 API 工作流')
        args={}
        vals=n.get('widgets_values',[])
        if not isinstance(vals,list):
            raise ValueError('需要 API 格式或标准节点画布')
        it=iter(vals)
        named=n.get('widgets_values_named',{})
        for item in n.get('inputs',[]):
            key=item['name']
            if item.get('link') is not None:
                args[key]=links[item['link']]
            elif 'widget' in item:
                if named:
                    if key not in named:
                        raise ValueError('画布参数缺失：'+key)
                    args[key]=named[key]
                else:
                    try:
                        args[key]=next(it)
                        if key in ('seed','noise_seed') and name in ('KSampler','RandomNoise'):
                            if next(it) not in ('fixed','randomize','increment','decrement'):
                                raise ValueError('无法判断随机种子位置')
                    except StopIteration:
                        raise ValueError('画布参数不完整，请导出 API 格式') from None
        if not named and list(it):
            raise ValueError('画布参数位置不明确，请导出 API 格式')
        out[str(n['id'])]={'class_type':name,'inputs':args}
    return out


def ancestors(g, key):
    found=set()
    todo=[key]
    while todo:
        key=todo.pop()
        if key in found:
            continue
        if key not in g:
            raise ValueError('节点连线不完整')
        found.add(key)
        todo.extend(v[0] for v in g[key]['inputs'].values() if isinstance(v,list))
    return found


def route(doc, low=True):
    info=analyze(doc)
    if info['kind']!='文生图':
        raise ValueError(info['kind']+'工作流仅作依赖检查，不能绑定到文生图。')
    other=set(info['classes'])-TYPES
    if other:
        raise ValueError('非内置节点，仅支持检查：'+', '.join(sorted(other)[:3]))
    try:
        g=convert(doc)
    except (KeyError,TypeError,IndexError):
        raise ValueError('请在ComfyUI中导出 API 格式的 JSON') from None
    if not 0<len(g)<=100:
        raise ValueError('接入只支持 1–100 个标准节点')
    output=[]
    for key,n in g.items():
        cls=n.get('class_type')
        if cls not in TYPES or not re.fullmatch(r'[A-Za-z0-9_:.-]{1,80}',key) or type(n.get('inputs')) is not dict:
            raise ValueError('非法节点或参数')
        n.pop('_meta',None)
        if set(n)!={'class_type','inputs'}:
            raise ValueError('请导出标准 API JSON')
        a=n['inputs']
        if cls in ('SaveImage','PreviewImage'):
            output.append(key)
            n['class_type']='PreviewImage'
            n['inputs']=a={'images':a.get('images')}
        for field,v in a.items():
            if isinstance(v,list):
                if len(v)!=2 or not isinstance(v[0],str) or v[0] not in g or type(v[1])!=int or not 0<=v[1]<=64:
                    raise ValueError('无效连线：'+key)
            elif type(v) not in (int,float,bool,str) or len(str(v))>5000:
                raise ValueError('不支持的输入内容')
            elif isinstance(v,str) and (field.endswith('_name') or v.lower().endswith(WEIGHTS)):
                path=PureWindowsPath(v)
                if path.drive or path.root or '..' in path.parts or ':' in v or v.lower().endswith(('.pt','.pth','.ckpt','.bin')):
                    raise ValueError('请使用模型目录内的 safetensors 或 GGUF 文件')
            if field in ('width','height','resolution','steps','batch_size'):
                cap={'steps':60,'batch_size':4}.get(field,2048)
                if type(v)!=int or not 1<=v<=cap:
                    raise ValueError('尺寸、步数或批次超出自动接入范围：'+field)
        if low and 'width' in a and 'height' in a:
            scale=min(1,768/max(a['width'],a['height']))
            for tag in ['width','height']:
                a[tag]=max(64,int(a[tag]*scale)//16*16)
            if 'batch_size' in a:
                a['batch_size']=1
    if len(output)!=1:
        raise ValueError('请仅保留一个最终图片输出节点')
    active=ancestors(g,output[0])
    g={k:n for k,n in g.items() if k in active}
    for key,n in g.items():
        if any(isinstance(v,list) and key in ancestors(g,v[0]) for v in n['inputs'].values()):
            raise ValueError('工作流存在循环连线')
    fields={}
    def add(name,key,field,kind='prompt',mode='replace'):
        if name in fields and fields[name]['node_id']!=key:
            raise ValueError('存在多个'+name+'，请在ComfyUI中简化为单一输入')
        fields[name]=dict(node_id=key,input_name=field,kind=kind,mode=mode)
    for k,n in g.items():
        a=n['inputs']
        if n['class_type'] in ('KSampler','CFGGuider'):
            for role in ('positive','negative'):
                if not isinstance(a.get(role),list):
                    raise ValueError('找不到采样条件：'+role)
                nodes=ancestors(g,a[role][0])
                if role=='negative' and any(g[j]['class_type']=='ConditioningZeroOut' for j in nodes):
                    continue
                for j in nodes:
                    if g[j]['class_type']=='CLIPTextEncode' and isinstance(g[j]['inputs'].get('text'),str):
                        add(role+'_prompt',j,'text')
                    elif g[j]['class_type'] in ('TextEncodeQwenImage21','MiniMaxH3ImageConditioning'):
                        field='prompt' if role=='positive' else 'negative_prompt'
                        if isinstance(g[j]['inputs'].get(field),str):
                            add(role+'_prompt',j,field)
        for f in ('seed','noise_seed','width','height'):
            if type(a.get(f))==int:
                # A bot should not override the 8GB canvas size.
                if f in ('width','height') and f in fields:
                    if g[fields[f]['node_id']]['inputs'][f]!=a[f]:
                        raise ValueError('多组画布尺寸不一致')
                    continue
                add('seed' if 'seed' in f else f,k,f,'number','replace' if 'seed' in f else 'preserve')
    if 'positive_prompt' in fields and fields['positive_prompt']==fields.get('negative_prompt'):
        raise ValueError('正反提示词共用同一输入，请拆分后再接入')
    if 'positive_prompt' not in fields:
        raise ValueError('未能唯一确定正向提示词，请导出标准文生图工作流')
    for key,n in g.items():
        for field in ('text','prompt','negative_prompt'):
            if field in n['inputs'] and not any(f['node_id']==key and f['input_name']==field for f in fields.values()):
                raise ValueError('无法确定文本节点的用途')
    for name,item in fields.items():
        a=g[item['node_id']]['inputs']
        if item['kind']=='prompt':
            a[item['input_name']]=DEFAULT if name=='positive_prompt' else ''
        if name=='seed':
            a[item['input_name']]=42
    json.dumps(g,allow_nan=False)
    return dict(workflow=g,mapping=dict(fields=fields,output_node=output[0]))


def basename(s):
    return PureWindowsPath(s).name.casefold()


def presets(models):
    result={}
    for key in ('zimage','klein','moss','moss_base','qwen','minimax','sd15','sdxl','turbo'):
        card=catalog.IMAGES[key]
        cls=['CheckpointLoaderSimple'] if key in catalog.CHECKPOINTS else ['UNETLoader','CLIPLoader','VAELoader']
        found=[]
        for loader,(folder,stamped),source in zip(cls,catalog.filenames(card),card['files']):
            match=[v for v in models.get(loader,[]) if basename(v) in (basename(stamped),basename(source['name']))]
            if len(match)!=1:
                break
            found.append(match[0])
        if len(found)==len(cls):
            g=graphs.build(card,DEFAULT,42)
            for i,(name,field) in enumerate(zip(found,['ckpt_name'] if key in catalog.CHECKPOINTS else ['unet_name','clip_name','vae_name'])):
                g[str(i+1)]['inputs'][field]=name
            result[PRESETS[key]]=g
    included={g['1']['inputs'].get('ckpt_name') for g in result.values()}
    for name in models.get('CheckpointLoaderSimple',[]):
        if name in included or not name.lower().endswith('.safetensors'):
            continue
        key='sdxl' if 'xl' in basename(name) else 'sd15'
        result[PRESETS[key]+' · '+name]=graphs.build(catalog.IMAGES[key],DEFAULT,42,checkpoint=name)
    return result


def inspect(doc,cli,cache,low=True):
    info=analyze(doc)
    if len(info['classes'])>80:
        raise ValueError('节点类型太多，请精简后再检查')
    problems=[]
    for cls in info['classes']:
        if cls not in cache:
            cache[cls]=schema(cli,cls)
        if not cache[cls]:
            problems.append('未提供节点：'+cls)
    try:
        data=route(doc,low)
        g=data['workflow']
    except ValueError as ex:
        data=None
        g={}
        problems.append(str(ex))
    if not g:
        available={basename(s) for cls in info['classes'] for group in ('required','optional')
                   for v in cache[cls].get('input',{}).get(group,{}).values()
                   for s in choices(v) if isinstance(s,str) and s.lower().endswith(WEIGHTS)}
        problems.extend('未匹配权重：'+s for s in info['models'] if basename(s) not in available)
    for cls in {node['class_type'] for node in g.values()}:
        if cls not in cache:
            cache[cls]=schema(cli,cls)
    for k,n in g.items():
        cls=n['class_type']
        row=cache[cls]
        if not row:
            problems.append('未提供节点：'+cls)
            continue
        definition=row.get('input',{})
        a=n['inputs']
        required=definition.get('required',{})
        fields={**required,**definition.get('optional',{})}
        for s in required.keys()-a.keys():
            problems.append(f'缺少参数：{cls}.{s}')
        for field,v in a.items():
            if field not in fields:
                problems.append(f'版本不符：{cls}.{field}')
                continue
            spec=fields[field]
            if isinstance(v,list):
                parent=cache.get(g[v[0]]['class_type'],{})
                outputs=parent.get('output',[])
                if v[1]>=len(outputs) or (isinstance(spec[0],str) and spec[0] not in ('*',outputs[v[1]])):
                    problems.append(f'连线不兼容：{cls}.{field}')
            else:
                opts=choices(spec)
                if (opts or isinstance(spec[0],list) or spec[0]=='COMBO') and v not in opts:
                    problems.append('缺少模型或选项：'+str(v)[:130])
                elif spec[0] in ('INT','FLOAT'):
                    limits=spec[1] if len(spec)>1 and isinstance(spec[1],dict) else {}
                    if (type(v) not in (int,float) or (spec[0]=='INT' and type(v)!=int)
                        or v < limits.get('min',v) or v > limits.get('max',v)):
                        problems.append(f'数值异常：{cls}.{field}')
                elif spec[0]=='STRING' and type(v)!=str:
                    problems.append(f'文本异常：{cls}.{field}')
    return info, (None if problems else data), list(dict.fromkeys(problems))


def digest(doc):
    return hashlib.sha256(json.dumps(doc,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()).hexdigest()
