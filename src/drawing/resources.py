"""Curated drawing resources. One local identity per file, even across multiple recipes."""
from __future__ import annotations

import http.client
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import download_nodes as dn
import recognize as r
from toolbox import engine
from . import assets, atelier as art, catalog, routes, anime

GROUPS = ('全部','主模型','加速器','风格 LoRA','控制模型','放大修复','编码器 / VAE','扩展节点')
FOLDERS = ('diffusion_models','checkpoints','text_encoders','vae','upscale_models','loras','controlnet','onnx')
NODES = {
    'ComfyUI-GGUF': ('city96/ComfyUI-GGUF','UnetLoaderGGUF','加载 Krea、Qwen 等 GGUF 量化权重'),
    'ComfyUI-Impact-Pack': ('ltdrdata/ComfyUI-Impact-Pack','ImpactInt','画布分支选择、局部检测与修复'),
    'ComfyUI-KJNodes': ('kijai/ComfyUI-KJNodes','ModelMemoryUsageFactorOverride','显存管理与画布辅助工具'),
    'rgthree-comfy': ('rgthree/rgthree-comfy','','画布标签和排版 · 不影响林枢直接生成'),
}
ABBR = {'sd15':'SD 1.5','moss':'MOSS SFT','moss_base':'MOSS Base','zimage':'Z-Image',
        'sdxl':'SDXL Base','turbo':'SDXL Turbo','qwen':'Qwen 2.1','klein':'FLUX.2',
        'minimax':'MiniMax H3','krea':'Krea 2','edit':'Qwen Edit 2511','editq':'Edit Q4'}
FLOW = {'00':'zimage','01':'moss','02':'moss','03':'moss','04':'zimage','05':'zimage','06':'edit','07':'edit'}
ALT = {'01':'krea','02':'krea','06':'editq','07':'editq'}
NICK = {'主模型':'底模 checkpoint 文生图','加速器':'lightning lora 加速 低步数',
        '放大修复':'超分 高清 细节','扩展节点':'custom_nodes 插件 节点包','控制模型':'control 控制',
        '编码器 / VAE':'clip 编码 解码'}
HERE = Path(__file__).parent

@dataclass(frozen=True)
class Entry:
    key: str
    group: str
    name: str
    desc: str
    family: tuple = ()
    paths: tuple = ()
    date: str = ''
    vram: int = 0

@dataclass(frozen=True)
class Item:
    path: str
    card: dict
    file: dict
    @property
    def size(self):
        return self.file['size']

@dataclass(frozen=True)
class Plan:
    no: str
    model: str
    required: tuple
    extra: tuple
    plugins: tuple
    optional_plugins: tuple

def _extra(row):
    folder,name = row['folder'],row['filename']
    if (folder not in FOLDERS or row['group'] not in GROUPS[1:-1]
            or not re.fullmatch(r'[\w.-]+\.(?:onnx|gguf|safetensors)',name,re.ASCII)
            or not re.fullmatch(catalog.REPO,row['repo']) or not re.fullmatch('[0-9a-f]{40}',row['rev'])
            or not re.fullmatch('[0-9a-f]{64}',row['sha256']) or not 0<row['size']<128*1024**3):
        raise ValueError('内置配套资源清单有误：'+name)
    r.safe(name)
    r.safe(row['name'])
    f = {k:row[k] for k in ('name','size','sha256')}
    key = folder+'/'+name
    card = dict(key=key,repo=row['repo'],rev=row['rev'],license=row['license'],files=[f],
                sources=['hf','mirror'],size=f['size'],name=row['title'])
    if key==anime.PATH:
        card['github']=anime.SOURCE['source'].rsplit('/',1)[0]+'/'
        card['sources'].append('gh')
    if row.get('ms'):
        card['source_files']={'ms':dict(repo=card['repo'],rev=row['ms'],files=[dict(f,local=f['name'])])}
        card['sources'].append('ms')
    return Item(key,card,f)

class Index:
    def __init__(self,cards):
        self.files,self.entries,self.main,self.labels,self.search = {},{},{},{},{}
        self.cards = {c['key']:c for c in cards}
        family = {}
        def put(item,title):
            prev=self.files.setdefault(item.path,item)
            if prev.file['sha256']!=item.file['sha256']:
                raise ValueError('同名资源内容不同：'+item.path)
            self.labels[item.path]=title
        def entry(e):
            self.entries[e.key]=e
            if e.group=='主模型':
                self.main[e.key]=e
        for c in cards:
            paths=[]
            for (folder,_),f in zip(catalog.filenames(c),c['files']):
                name=PurePosixPath(f['name']).name
                path=folder+'/'+name
                put(Item(path,c,f),c['name'] if not paths else Path(name).stem)
                if paths:
                    family.setdefault(path,[]).append(c['key'])
                paths.append(path)
            entry(Entry(c['key'],'主模型',c['name'],c['description'],(c['key'],),tuple(paths),c['model_date'],c['vram']))
        for path,ids in family.items():
            title=' · '.join((('VAE' if path.startswith('vae/') else '文本编码器'),ABBR.get(ids[0],ids[0])))
            self.labels[path]=title
            entry(Entry(path,'编码器 / VAE',title,Path(path).name,tuple(ids),(path,),self.main[ids[0]].date))
        add_ons = json.loads((HERE/'resource_index.json').read_bytes())
        for row in add_ons:
            part = _extra(row)
            put(part,row['title'])
            ids = tuple(row['family'])
            if row['group']=='主模型':
                k, = ids
                paths = (part.path,)+tuple(e.key for e in self.entries.values() if e.group=='编码器 / VAE' and k in e.family)
                entry(Entry(k,'主模型',row['title'],row['desc'],ids,paths,row['date'],{'krea':8,'editq':12,'edit':24}[k]))
            else:
                entry(Entry(part.path,row['group'],row['title'],row['desc'],ids,(part.path,),row['date']))
        for k,(_,_,desc) in NODES.items():
            entry(Entry(k,'扩展节点',k,desc))
        self.plans={}
        for no in art.NAMES:
            for alt in ([False,True] if no in ALT else [False]):
                self.plans[no,alt]=self._plan(no,alt)
        for k,e in self.entries.items():
            tags=' '.join(no+' '+art.NAMES[no][0] for no in art.NAMES
                          if k in art.manifest(no)[3] or set(e.paths)&self.all_paths(no))
            self.search[k]=_norm(' '.join([k,e.group,e.name,e.desc,NICK.get(e.group,''),tags,
                              *e.paths,*e.family,*(ABBR.get(i,i) for i in e.family)]))

    @staticmethod
    def all_paths(no):
        return {d+'/'+f for d,f in art.manifest(no)[2]}

    def _plan(self,no,alt):
        k=ALT[no] if alt else FLOW[no]
        full=self.all_paths(no)
        extensions=set(art.manifest(no)[3])
        if no in art.DIRECT:
            base=art.direct_files(no,alt)
            plugins={'ComfyUI-GGUF','ComfyUI-KJNodes'} if alt else set()
        else:
            base=set(self.main[k].paths)
            if no=='03':
                base.add('upscale_models/RealESRGAN_x4plus.safetensors')
            if no in ('06','07'):
                base.update(p for p in full if p.startswith('loras/'))
            plugins=extensions-{'rgthree-comfy'}
            if not alt:
                plugins.discard('ComfyUI-GGUF')
        if not base<=full or not base<=self.files.keys():
            raise ValueError('默认方案与资源清单不匹配：'+no)
        return Plan(no,k,tuple(sorted(base)),tuple(sorted(full-base)),tuple(sorted(plugins)),tuple(sorted(extensions-plugins)))

    def related(self,key):
        return [e for e in self.entries.values() if key in e.family and e.key!=key and e.group!='编码器 / VAE']

    def results(self,scan,hardware,group='全部',q='',sort='本机优先',missing=False,fit=False):
        words=[_norm(w) for w in q[:140].split() if _norm(w)]
        seen={k for k,e in self.main.items() if scan.has(e.paths[0])}
        best=self.recommend(scan,hardware)
        suggested=FLOW.get(best,best)
        def allows(e):
            if group!='全部' and e.group!=group:return False
            if not all(w in self.search[e.key] for w in words):return False
            if missing and scan.ready(e):return False
            if not fit:return True
            if e.group=='主模型':
                return self.level(e,hardware)[0]==0
            return not e.family or bool(seen.intersection(e.family))
        def rank(e):
            if sort=='最新优先':
                return -int((e.date or '0').replace('-',''))
            family=bool(seen.intersection(e.family))
            pref=self.level(e,hardware)[0] if e.group=='主模型' else (0 if family or not e.family else 1)
            return GROUPS.index(e.group),e.key!=suggested,not scan.ready(e),pref,not family,e.vram
        return sorted(filter(allows,self.entries.values()),key=rank)

    def level(self,e,hardware):
        if e.group!='主模型':return 0,''
        # Vulkan may reserve part of an 8 GiB board. Do not round up available memory.
        gpu=hardware.get('gpu') or {}
        total=gpu.get('total') or 0
        if total and total<e.vram*1024<=total+320:
            hardware=dict(hardware,gpu=dict(gpu,total=e.vram*1024))
        if e.key in self.cards:
            return catalog.level(self.cards[e.key],hardware)
        return catalog.level(dict(size=sum(self.files[p].size for p in e.paths),vram=e.vram,
                                  ram={'krea':16,'editq':24,'edit':32}[e.key]),hardware)

    def recommend(self,scan,hardware):
        gpu=hardware.get('gpu') or {}
        total=gpu.get('total') or 0
        if 'nvidia' not in gpu.get('name','').lower() or hardware.get('mode')=='cpu':return 'sd15'
        free=gpu.get('free')
        if free is not None and free<6*1024:
            return 'sd15'
        choices=['00','01']
        for no in choices:
            plan=self.plans[no,False]
            if all(scan.has(k) for k in plan.required) and total>=8*1024-320 and (hardware.get('ram') or 0)>=16*1024-512:
                return no
        if (free is None or free>=9*1024) and total>=12*1024-128 and (hardware.get('ram') or 0)>=24*1024-512:
            return '01'
        if (free is None or free>=7680) and total>=10*1024-128 and (hardware.get('ram') or 0)>=20*1024-512:
            return '00'
        return 'sd15'

def _norm(t):
    return re.sub(r'[\W_]+','',t.casefold()).replace('四步','4步').replace('八步','8步').replace('三步','3步')

@dataclass
class Scan:
    files: dict
    nodes: dict
    def has(self,path):
        return self.files.get(path) in ('本地已有','已校验','服务可见')
    def ready(self,e):
        if e.key in NODES:return self.nodes.get(e.key) in ('已加载','目录已有')
        return all(self.has(path) for path in e.paths)
    def pending(self,paths):
        return [p for p in dict.fromkeys(paths) if not self.has(p)]

    def concerns(self, plan):
        files = self.pending(plan.required)
        nodes = [n+'（'+self.nodes.get(n,'未检测到')+'）' for n in plan.plugins
                 if self.nodes.get(n)!='已加载']
        return '；'.join(filter(None, (
            '节点：'+'、'.join(nodes) if nodes else '',
            '待检查文件：'+'、'.join(f.split('/')[-1] for f in files) if files else '')))

def location(root,path):
    files=list(art.paths(root,*path.split('/',1)))
    return next((p for p in files if os.path.lexists(p)),files[0])

def inspect(root,port,index,token):
    """Bounded background scan. No recursive walk, no hashing a model while painting."""
    files,nodes={},{}
    if not root:return Scan(files,nodes)
    for path,item in index.files.items():
        r.check(token)
        f=location(root,path)
        if not os.path.lexists(f):continue
        try:
            st=f.stat()
            stamp=(st.st_size,st.st_mtime_ns,st.st_ino,item.file['sha256'])
            if not f.is_file() or st.st_size!=item.size:files[path]='同名异常'
            elif assets.VERIFY_CACHE.get(f)==stamp:files[path]='已校验'
            else:files[path]='本地已有'
        except OSError:files[path]='读取失败'
    for name in NODES:
        if (root/'custom_nodes'/name).is_dir():nodes[name]='目录已有'
    if port:
        try:
            from .comfy import Client
            cli=Client(engine.local_port(port))
            def info(kind):
                try:return cli.request('/object_info/'+kind,timeout=2)
                except ValueError:return {}
            for name,(_,kind,_) in NODES.items():
                r.check(token)
                if not kind:continue
                row=info(kind)
                if isinstance(row,dict) and kind in row:nodes[name]='已加载'
                elif name in nodes:nodes[name]='未加载'
            for folder,kind,field in [('diffusion_models','UNETLoader','unet_name'),('diffusion_models','UnetLoaderGGUF','unet_name'),
                    ('vae','VAELoader','vae_name'),('text_encoders','CLIPLoader','clip_name'),('loras','LoraLoaderModelOnly','lora_name'),
                    ('upscale_models','UpscaleModelLoader','model_name'),('checkpoints','CheckpointLoaderSimple','ckpt_name')]:
                r.check(token)
                schema=info(kind).get(kind,{})
                for f in engine.choices(schema.get('input',{}).get('required',{}).get(field)):
                    path=folder+'/'+str(f)
                    if path in index.files:files.setdefault(path,'服务可见')
        except InterruptedError:raise
        except (ValueError,OSError,RuntimeError,AttributeError,TypeError,KeyError,http.client.HTTPException):
            pass
    return Scan(files,nodes)

def jobs(index,paths,nodes,choices):
    result=[]
    for path in dict.fromkeys(paths):
        item=index.files[path]
        card=item.card
        keys=routes.resolve(nodes,card,choices.get(path,choices.get(card['key'])))
        urls=[dn.link(card,key,item.file) for key in keys]
        if not urls:raise ValueError('没有匹配的下载来源：'+path)
        result.append((item,urls))
    return result

def install(root,batch,token,report):
    root=engine.locate(root)
    if not assets.LOCK.acquire(False):raise ValueError('另一个绘图任务正在准备资源。')
    try:
        targets=[]
        for item,urls in batch:
            r.check(token)
            dest=location(root,item.path)
            for p in (dest,dest.with_name(dest.name+'.part')):
                art.check_target(root,p.relative_to(root).as_posix())
                if p.exists() and (not p.is_file() or p.stat().st_nlink!=1):
                    raise ValueError('文件不可独立写入：'+str(p))
            if dest.exists() and dest.stat().st_size!=item.size:
                raise ValueError('同名文件大小不同，已保留：'+dest.name)
            targets.append((dest,item,urls))
        need=sum(i.size-assets.occupied(p,i.size) for p,i,_ in targets)
        if any(i.path==anime.PATH and not p.exists() for p,i,_ in targets):need+=anime.SIZE
        if need and shutil.disk_usage(root/'models').free<need+128*r.SIZE:
            raise ValueError('模型盘空间不足，请另留 128 MB。')
        total=sum(i.size for _,i,_ in targets)
        done=0
        for i,(dest,item,urls) in enumerate(targets,1):
            r.check(token)
            text=f'{i}/{len(targets)} · '+('校验 ' if dest.exists() else '下载 ')+dest.name
            report(text,done,total)
            fetch=anime.obtain if item.path==anime.PATH else assets.obtain
            fetch(dest,urls,item.size,item.file['sha256'],token,lambda n:report(text,done+n,total))
            done+=item.size
            report(text,done,total)
        return len(targets)
    finally:
        assets.LOCK.release()

