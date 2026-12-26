"""Single catalog-bound multimodal pair. Never infer an attachment from a local filename."""
import base64
import io
from pathlib import Path

from PIL import Image,ImageOps

import recognize as r

REPO='unsloth/Qwen3-VL-2B-Instruct-GGUF'
MAIN='Qwen3-VL-2B-Instruct-Q4_K_M.gguf'
PROJECTION='mmproj-F16.gguf'
DIGESTS=('858fcf2a39dc73b26dd86592cb0a5f949b59d1edb365d1dea98e46b02e955e56',
         'cd5a851d3928697fa1bd76d459d2cc409b6cf40c9d9682b2f5c8e7c6a9f9630f')


def pair(recipe):
    files=recipe.get('files',())
    return (recipe.get('repo')==REPO and recipe.get('kind')==r.CHAT and
            tuple(f.get('local',f['name']) for f in files)==(MAIN,PROJECTION) and
            tuple(f['sha256'] for f in files)==DIGESTS)


def combine(items):
    lookup={Path(it['path']).name:it for it in items}
    if len(items)!=2 or set(lookup)!={MAIN,PROJECTION}:
        raise ValueError('看图模型需要主文件和对应的视觉组件。')
    main=lookup[MAIN]
    files=[Path(lookup[n]['path']) for n in (MAIN,PROJECTION)]
    if main['engine']!='gguf' or files[0].parent!=files[1].parent:
        raise ValueError('看图模型文件组合不匹配。')
    return [dict(main,vision=True,files=list(map(str,files)),stamp=r.fingerprint(files),
                 size=sum(f.stat().st_size for f in files),why='本机看图 · '+main['why'])]


def enabled(item):
    return item.get('vision') is True and item.get('repo')==REPO and item.get('engine')=='gguf' and item.get('kind')==r.CHAT


def content(path, text):
    """Only the resized RGB pixels are sent, not the local path, EXIF or original bytes."""
    path=Path(path)
    if path.stat().st_size>16*1024**2:
        raise ValueError('图片请控制在 16 MB 以内。')
    with Image.open(path) as im:
        if im.format not in ('JPEG','PNG','WEBP') or im.width*im.height>24_000_000:
            raise ValueError('请选择 2400 万像素以内的 JPG、PNG 或 WebP。')
        im.thumbnail((768,768))
        frame=ImageOps.exif_transpose(im).convert('RGB')
        frame.info.clear()
        buf=io.BytesIO()
        frame.save(buf,'JPEG',quality=86)
    url='data:image/jpeg;base64,'+base64.b64encode(buf.getvalue()).decode('ascii')
    return [dict(type='image_url',image_url=dict(url=url)),dict(type='text',text=text)]
