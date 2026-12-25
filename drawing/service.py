"""Task-level orchestration. A render owns a temporary workspace, not the user's other services."""

import tempfile
import time
import uuid
from pathlib import Path

from PIL import Image

import recognize as r

from . import comfy, graphs


def history(folder):
    if not folder.is_dir():
        return []
    import heapq

    return heapq.nlargest(24, (p for p in folder.glob('LS-*.png') if p.is_file() and not p.is_symlink()))


def thumbnail(path):
    with Image.open(path) as im:
        if im.format != 'PNG' or im.width * im.height > 4096**2:
            raise ValueError('无法预览此文件')
        im.thumbnail((1024, 1024))
        return im.convert('RGB')


def publish(frame, folder, token):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (time.strftime('LS-%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:10] + '.png')
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        tmp = Path(f.name)
    try:
        frame.save(tmp, 'PNG')
        r.check(token)
        tmp.rename(path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def render(store, card, routes, params, token, report, *, reference=None, external=None, cpu=False):
    if external:
        if reference:
            raise ValueError('参考图仅用于林枢独立引擎')
        if hasattr(external, 'render'):
            picture = external.render(params, token, report)
            r.check(token)
            return publish(picture, store.outputs, token), picture
        port, name = external
        client = comfy.Client(port)
        if name not in client.checkpoints():
            raise ValueError('请重新连接并选择模型')
        picture = client.generate(graphs.build(card, **params, checkpoint=name), token, report)
    else:
        store.ensure(card, routes, token, report)
        if not cpu:
            import gpu_probe

            cpu = not gpu_probe.gpu_total_mb()
        with tempfile.TemporaryDirectory(dir=store.home, prefix='render-') as tmp:
            folder = Path(tmp)
            source = comfy.prepare_input(reference, folder)
            graph = graphs.build(card, **params, image=source)
            with comfy.launch(store, folder, token, report, cpu=cpu) as client:
                picture = client.generate(graph, token, report)
    r.check(token)
    path = publish(picture, store.outputs, token)
    return path, picture
