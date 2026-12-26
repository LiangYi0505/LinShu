"""Use only compiled, extension-free branches in the isolated engine."""
from dataclasses import dataclass
from pathlib import Path

import os
import shutil
import tempfile
from toolbox import engine
import recognize as r
from . import atelier, resources, routes, assets

# UI presets use the ordinary SD 1.5 graph; no external nodes, no graph imports.
TEMPLATES = {
    'sd15': ('第一张风景画', '插画', '4:3', 20,
             'a small red cabin in a pine forest, mountain lake at sunset, warm lights, reflections, richly detailed'),
    'dream8': ('奇幻插画', '水彩', '3:4', 24,
               'a mountain village on floating islands, waterfalls above the clouds, golden hour, airy pastel colors'),
    'anything3': ('动漫场景', '自然', '16:9', 24,
                  'anime background, quiet seaside train station, blue sky, white clouds, summer afternoon, vivid colors'),
    'interior': ('室内设计', '摄影', '4:3', 22,
                 'sunlit reading room, oak bookshelves, linen sofa, potted plants, large window, interior design photo'),
}


def relative(item):
    folder, name = item.path.split('/', 1)
    return folder + '/' + item.file['sha256'][:16] + '-' + name


def inspect(store, index, token):
    found = {}
    for path, item in index.files.items():
        r.check(token)
        f = store.models / relative(item)
        try:
            if f.is_file():
                st = f.stat()
                stamp = (st.st_size, st.st_mtime_ns, st.st_ino, item.file['sha256'])
                if st.st_size != item.size:
                    found[path] = '同名异常'
                elif assets.VERIFY_CACHE.get(f) == stamp:
                    found[path] = '已校验'
                else:
                    found[path] = '本地已有'
        except OSError:
            found[path] = '读取失败'
    return resources.Scan(found, {})


def styles(index,key):
    return tuple(index.files[e.key] for e in index.entries.values()
                 if e.group=='风格 LoRA' and key in e.family and key in ('sdxl','moss'))


def import_weights(storage, directory, items, token, report):
    """Exact catalog paths only. Read the external copy once, verify before publishing."""
    root=engine.locate(directory)
    if not assets.LOCK.acquire(False):
        raise ValueError('另一个绘图任务正在准备资源。')
    try:
        storage.models.mkdir(parents=True,exist_ok=True)
        library=storage.models.resolve(strict=True)
        if r.linked(storage.models) or library.is_relative_to(root):
            raise ValueError('请选择独立于外部 ComfyUI 的绘图模型库。')
        found=0
        for item in items:
            r.check(token)
            dest=atelier.check_target(library,relative(item))
            if os.path.lexists(dest):
                if not assets.valid(dest,item.size,item.file['sha256'],token):
                    raise ValueError('已有文件校验失败，未覆盖：'+dest.name)
                found+=1
                continue
            src=resources.location(root,item.path)
            atelier.check_target(root,src.relative_to(root).as_posix())
            if not src.is_file() or src.stat().st_size!=item.size:
                continue
            if shutil.disk_usage(library).free<item.size+128*r.SIZE:
                raise ValueError('独立库空间不足，外部文件未改动。')
            dest.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=dest.parent,prefix='.linshu-import-') as stage:
                tmp=Path(stage)/'copy'
                with src.open('rb') as inp,tmp.open('xb') as out:
                    while block:=inp.read(4*r.SIZE):
                        r.check(token)
                        if out.tell()+len(block)>item.size:
                            raise ValueError('来源文件发生变化，请重新选择。')
                        out.write(block)
                        report('复制 · '+src.name,out.tell(),item.size)
                report('核对摘要 · '+src.name,0,0)
                if not assets.valid(tmp,item.size,item.file['sha256'],token):
                    raise ValueError('同名文件内容与目录不一致，已跳过：'+src.name)
                r.check(token)
                if os.path.lexists(dest):
                    raise ValueError('目标已存在，未覆盖。')
                tmp.rename(dest)
                found+=1
        if not found:
            raise ValueError('没有匹配的权重。请核对模型版本，或从「连接 ComfyUI」使用原目录。')
        return found
    finally:
        assets.LOCK.release()


@dataclass(frozen=True)
class Workflow:
    no: str
    high: bool
    key: str
    items: tuple
    extras: tuple

    @classmethod
    def create(cls, index, no, high=False):
        if no not in atelier.DIRECT:
            raise ValueError('这套方案需要 ComfyUI 画布。')
        plan = index.plans[no, False]
        if plan.plugins:
            raise ValueError('独立引擎不加载第三方扩展。')
        items = tuple(index.files[k] for k in plan.required)
        base = set(index.main[plan.model].paths)
        extras = tuple(i for i in items if i.path not in base)
        if not base <= set(plan.required) or any(i.path.split('/')[0] not in ('loras','upscale_models') for i in extras):
            raise ValueError('工作流与模型清单不符。')
        return cls(no, high, plan.model, items, extras)

    def jobs(self, nodes, overrides, source):
        choices = dict(overrides)
        result = []
        for item in self.extras:
            override = choices.get(item.path)
            if override is None and source in item.card['sources']:
                override = source
            result.append((relative(item), item, routes.resolve(nodes, item.card, override)))
        return tuple(result)

    def build(self, params):
        graph, output = atelier.api_graph(self.no, params, self.high)
        names = {i.path: Path(relative(i)).name for i in self.items}
        used = set()
        for node in graph.values():
            folder = atelier.LOADERS.get(node['class_type'])
            if not folder:
                continue
            for k, val in node['inputs'].items():
                if isinstance(val, str) and val.endswith(('.safetensors', '.gguf', '.onnx')):
                    key = folder + '/' + val
                    if key not in names:
                        raise ValueError('工作流引用了未登记的文件：' + val)
                    node['inputs'][k] = names[key]
                    used.add(key)
        if used != names.keys():
            raise ValueError('工作流缺少必需的加载节点。')
        return graph, output
