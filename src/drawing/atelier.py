"""Pinned local drawing templates. No arbitrary graph loading, startup or remote writes."""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

import download_nodes as dn
import recognize as r
from toolbox import engine
from . import assets, catalog, graphs

DIGEST = '898e498aa152c700a1159f22a50d6d07f2aba747fd1afbd9202aa5bdad182f6c'
LIBRARY = Path('user/default/workflows/林枢工作台')
NAMES = {
    '00': ('一句话出图', 'Z-Image Turbo', '第一次用，改一句描述就能画。'),
    '01': ('轻绘', '480P / 720P', '先看构图，默认 MOSS，支持切换 Krea 2。'),
    '02': ('精绘二采', '1080P / 2K', '先画再放大。默认不修脸、不修手。'),
    '03': ('旧图修复', '放大 / 手涂', '拖入原图。只改一处就涂遮罩，力度选 2。'),
    '04': ('快速文生图', 'Z-Image Turbo', '八步试画，可调画幅与高清模式。'),
    '05': ('选图重绘', '三选一', '填 1、2 或 3 选图。幅度越大，变化越多。'),
    '06': ('单图编辑', 'Qwen Edit', '写清哪里变、哪里不变。默认 FP8 四步。'),
    '07': ('多图融合', 'Qwen Edit', '图 1 作底图，图 2、3 提供想借用的元素。'),
}
DIRECT = ('00','01','02','04')
SIZES = {'00':('标准','高清'), '01':('480P','720P'), '02':('1080P','2K'), '04':('标准','高清')}
LOADERS = {
    'UNETLoader':'diffusion_models', 'CLIPLoader':'text_encoders', 'VAELoader':'vae',
    'LoraLoaderModelOnly':'loras', 'UpscaleModelLoader':'upscale_models',
    'UnetLoaderGGUF':'diffusion_models', 'ONNXDetectorProvider':'onnx',
}
ALIASES = {'diffusion_models':'unet', 'text_encoders':'clip'}
PACKS = {'comfyui-gguf':'ComfyUI-GGUF', 'comfyui-kjnodes':'ComfyUI-KJNodes',
         'comfyui-impact-pack':'ComfyUI-Impact-Pack'}


@lru_cache(maxsize=1)
def bundle():
    blob = Path(__file__).with_name('studio.zip').read_bytes()
    if hashlib.sha256(blob).hexdigest() != DIGEST:
        raise ValueError('内置工作流校验失败，请重新安装林枢。')
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        return {n:z.read(n) for n in z.namelist()}


@lru_cache(maxsize=16)
def cover(no, thumb=False):
    with Image.open(io.BytesIO(bundle()['covers/'+no+'.jpg'])) as im:
        if not thumb:
            return im.convert('RGB')
        img = ImageOps.fit(im,(112,88),method=Image.Resampling.LANCZOS).convert('RGBA')
        mask = Image.new('L',img.size)
        ImageDraw.Draw(mask).rounded_rectangle((0,0,111,87),10,fill=255)
        img.putalpha(mask)
        return img


@lru_cache(maxsize=8)
def manifest(no):
    if no not in NAMES:
        raise ValueError('请选择内置工作流。')
    entries = bundle()
    key, = [n for n in entries if n.startswith('flows/'+no+' ')]
    doc = json.loads(entries[key])
    models, packs, inputs = set(), set(), set()
    for g in [doc]+doc['definitions']['subgraphs']:
        for n in g['nodes']:
            kind = n['type']
            package = n.get('properties',{}).get('cnr_id','').lower()
            if package in PACKS:
                packs.add(PACKS[package])
            if kind == 'Label (rgthree)':
                packs.add('rgthree-comfy')
            if kind in LOADERS:
                models.add((LOADERS[kind],n['widgets_values'][0]))
            if kind == 'LoadImage':
                inputs.add('input/'+n['widgets_values'][0])
    return key, sorted(inputs), sorted(models), sorted(packs)


def paths(root, folder, name):
    yield root/'models'/folder/name
    if folder in ALIASES:
        yield root/'models'/ALIASES[folder]/name


def check_target(root, rel):
    dest = root/r.safe(rel)
    if dest.resolve()!=dest or not dest.is_relative_to(root):
        raise ValueError('目录或文件是链接，已跳过：'+str(dest))
    for p in (dest,*dest.parents):
        if p==root:
            break
        if os.path.lexists(p) and (r.linked(p) or (p!=dest and not p.is_dir())):
            raise ValueError('目录或文件不可用：'+str(p))
    return dest


def targets(root, numbers):
    result = {}
    for no in numbers:
        key, inputs, _, _ = manifest(no)
        for k in inputs:
            result[check_target(root,k)] = bundle()[k]
        result[check_target(root,(LIBRARY/Path(key).name).as_posix())] = bundle()[key]
    return result


def same(p, content):
    return p.is_file() and p.stat().st_size==len(content) and p.read_bytes()==content


def deploy(root, numbers, token, report):
    root = engine.locate(root)
    entries = targets(root,numbers)
    new, skipped = [], []
    for path, content in entries.items():
        if path.exists():
            if same(path,content):
                continue
            if path.parent==root/'input':
                raise ValueError('同名示例内容不同，已保留原件。请先另存：'+path.name)
            skipped.append(path.name)
        else:
            new.append((path,content))
    created = []
    try:
        for i,(path,content) in enumerate(new):
            r.check(token)
            report('写入 '+path.name,i,len(new))
            check_target(root,path.relative_to(root).as_posix())
            path.parent.mkdir(parents=True,exist_ok=True)
            check_target(root,path.relative_to(root).as_posix())
            with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as stream:
                temp = Path(stream.name)
                try:
                    stream.write(content)
                except BaseException:
                    stream.close()
                    temp.unlink(missing_ok=True)
                    raise
            try:
                # Publish without replacing user files, including files created after preflight.
                if os.name=='nt':
                    temp.rename(path)
                else:
                    os.link(temp,path)
                created.append((path,content))
            finally:
                temp.unlink(missing_ok=True)
        r.check(token)
    except BaseException:
        for path,content in reversed(created):
            if same(path,content):
                path.unlink()
        raise
    return len(created),skipped


def missing(root,no):
    _,_,models,packs = manifest(no)
    absent = [folder+'/'+name for folder,name in models
              if not any(p.is_file() and p.stat().st_size for p in paths(root,folder,name))]
    plugins = [k for k in packs if not (root/'custom_nodes'/k).is_dir()]
    return absent,plugins


def components(root,card):
    for (folder,_),item in zip(catalog.filenames(card),card['files']):
        name = Path(item['name']).name
        candidates = list(paths(root,folder,name))
        dest = next((x for x in candidates if x.exists()),candidates[0])
        yield dest,item


def install_models(root,card,routes,token,report):
    root = engine.locate(root)
    if not routes or not all(k in dn.DOMAINS and dn.supports(card,k) for k in routes):
        raise ValueError('此模型没有匹配的下载渠道。')
    if not assets.LOCK.acquire(False):
        raise ValueError('请稍候，另一个绘图任务正在准备资源。')
    try:
        items = list(components(root,card))
        for path,f in items:
            for probe in (path,path.with_name(path.name+'.part')):
                check_target(root,probe.relative_to(root).as_posix())
                if probe.exists() and (not probe.is_file() or probe.stat().st_nlink!=1):
                    raise ValueError('目标不是独立文件，未改动：'+str(probe))
        need = sum(f['size']-assets.occupied(p,f['size']) for p,f in items)
        if shutil.disk_usage(root/'models').free < need + 128*r.SIZE:
            raise ValueError('模型盘空间不足，请再留出 128 MB。')
        done = 0
        for path,f in items:
            r.check(token)
            title = '校验与下载 · '+path.name
            report(title,done,card['size'])
            assets.obtain(path,[dn.link(card,k,f) for k in routes],f['size'],f['sha256'],token,
                          lambda n:report(title,done+n,card['size']))
            done += f['size']
    finally:
        assets.LOCK.release()


def summarize(root,store,rows,token,report):
    result = {}
    for card in rows:
        r.check(token)
        entries = components(root,card) if root else store.assets(card)
        result[card['key']] = sum(f['size'] for p,f in entries
                                  if not p.is_file() or p.stat().st_size!=f['size'])
    flows = {}
    for no in NAMES:
        r.check(token)
        key,inputs,_,_ = manifest(no)
        if not root:
            flows[no] = ('未选目录',[],[])
            continue
        f = root/LIBRARY/Path(key).name
        state = '未导入'
        if f.exists():
            state = '已导入' if same(f,bundle()[key]) else '已有自定义版'
        if state=='已导入' and any(not same(root/k,bundle()[k]) for k in inputs):
            state = '检查示例图'
        flows[no] = (state,*missing(root,no))
    return result,flows


def api_graph(no,params,high=False,krea=False):
    if no not in DIRECT:
        raise ValueError('请在 ComfyUI 画布上使用这套工作流。')
    g = json.loads(bundle()['graphs/'+no+'.json'])
    prompt = params['prompt'].strip()
    if not prompt or len(prompt)>3000:
        raise ValueError('请填写 1 至 3000 字的画面描述。')
    g['1']['inputs']['value'] = ', '.join(filter(None,(prompt,graphs.STYLES[params['style']])))
    seed,aspect,scale = ('50:30','50:31','50:32') if no=='00' else ('2','3','4')
    if type(params['seed']) is not int or not 0 <= params['seed'] < 2**63:
        raise ValueError('种子请填 0 至 9223372036854775807 的整数，或留空。')
    if params['ratio'] not in ('16:9','9:16','1:1'):
        raise ValueError('请选择横图、竖图或方图。')
    g[seed]['inputs']['value'] = params['seed']
    g[aspect]['inputs']['value'] = {'16:9':1,'9:16':2,'1:1':3}[params['ratio']]
    g[scale]['inputs']['value'] = high
    if no in ('01','02'):
        g['5']['inputs']['value'] = krea
    out, = [k for k,n in g.items() if n['class_type']=='PreviewImage']
    # Direct mode submits just the selected branch. UI-only labels, optional
    # detectors and the other model family must not become prerequisites.
    # Shared engines must keep control of their own VRAM and model cache.
    if no in ('01','02'):
        for node in g.values():
            if node['class_type']=='ImpactInt':
                node['class_type']='PrimitiveInt'
        active = {}
        def walk(edge):
            key, slot = edge
            node = g[key]
            inputs = node['inputs']
            if node['class_type']=='VRAM_Debug' and slot==1:
                return walk(inputs['image_pass'])
            if node['class_type']=='ComfySwitchNode':
                toggle = g[inputs['switch'][0]]
                if toggle['class_type']=='PrimitiveBoolean':
                    return walk(inputs['on_true' if toggle['inputs']['value'] else 'on_false'])
            if key not in active:
                active[key] = node
                for name, value in inputs.items():
                    if isinstance(value,list) and len(value)==2 and value[0] in g:
                        inputs[name] = walk(value)
            return edge
        walk([out,0])
        g = active
    if no=='04':
        g['3']['class_type']='PrimitiveInt'
    return g,out


def direct_files(no,krea=False):
    g,_ = api_graph(no,dict(prompt='示例',style='自然',seed=0,ratio='16:9'),krea=krea)
    return {LOADERS[n['class_type']]+'/'+v for n in g.values() if n['class_type'] in LOADERS
            for v in n['inputs'].values() if isinstance(v,str) and v.endswith(('.safetensors','.gguf','.onnx'))}


@dataclass(frozen=True)
class Recipe:
    no: str
    port: int
    high: bool = False
    krea: bool = False

    def render(self,params,token,report):
        graph,out = api_graph(self.no,params,self.high,self.krea)
        client,_,_ = engine.connect(self.port)
        report('正在核对工作流节点与模型')
        schema = {}
        absent = set()
        for node in graph.values():
            r.check(token)
            kind = node['class_type']
            if kind not in schema:
                schema[kind] = engine.schema(client,kind)
            if not schema[kind]:
                absent.add(kind)
            elif kind in LOADERS:
                required = schema[kind].get('input',{}).get('required',{})
                for key,value in node['inputs'].items():
                    if not isinstance(value,str) or not value.endswith(('.safetensors','.gguf','.onnx')):
                        continue
                    options = engine.choices(required.get(key))
                    if options and value not in options:
                        absent.add(value)
        if absent:
            raise ValueError('当前服务缺少：'+'、'.join(sorted(absent))+'。在内置工作流点「依赖」查看。')
        r.check(token)
        return client.generate(graph,token,report,output=out)
