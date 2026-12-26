"""Convert just the pinned Real-ESRGAN archive. No pickle, torch or ZIP extraction."""
import hashlib
import io
import json
import math
import os
import struct
import tempfile
import zipfile
from pathlib import Path

import recognize as r
from . import assets
from .anime_layout import SOURCE, TENSORS

PATH='upscale_models/RealESRGAN_x4plus_anime_6B.safetensors'
SIZE=17938799

def convert(data):
    if len(data)!=SIZE or hashlib.sha256(data).hexdigest()!=SOURCE['source_sha256']:
        raise ValueError('动漫放大模型来源文件不匹配。')
    header={'__metadata__':SOURCE}
    body=bytearray()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name,shape,storage in TENSORS:
            start=len(body)
            if z.getinfo(storage).file_size!=4*math.prod(shape):
                raise ValueError('模型张量大小不匹配。')
            body.extend(z.read(storage))
            header[name]=dict(dtype='F32',shape=shape,data_offsets=[start,len(body)])
    block=json.dumps(header,separators=(',',':')).encode()
    block+=b' '*(-len(block)%8)
    return struct.pack('<Q',len(block))+block+body

def obtain(dest,urls,size,digest,token,progress):
    if assets.valid(dest,size,digest,token):return
    if dest.exists():raise ValueError('同名文件未通过校验，已保留：'+dest.name)
    dest.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(prefix='.linshu-6b-',dir=dest.parent) as tmp:
        raw=Path(tmp)/'tensor-source.data'
        assets.obtain(raw,urls,SIZE,SOURCE['source_sha256'],token,lambda n:progress(n*size//SIZE))
        r.check(token)
        converted=convert(raw.read_bytes())
        if len(converted)!=size or hashlib.sha256(converted).hexdigest()!=digest:
            raise ValueError('安全张量转换结果不匹配，未安装。')
        out=Path(tmp)/'new.bin'
        out.write_bytes(converted)
        r.check(token)
        if os.name=='nt':out.rename(dest)
        else:os.link(out,dest)

