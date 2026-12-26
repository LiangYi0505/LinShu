"""Opt-in third-party packages for a selected external ComfyUI. Never run installers."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import hashlib
import os
import re
import shutil
import stat

import engines
import recognize as r
from toolbox import engine
from . import atelier, assets

# Registry snapshots, not GitHub branch archives. The digest pins the complete ZIP.
PACKS = {
    'ComfyUI-GGUF': ('city96/ComfyUI-GGUF/1.1.10', 36013,
                     '20bf8136b42a970242e0ee7069f0ba70350184da1305c212882fd89534dd328b'),
    'ComfyUI-KJNodes': ('kijai/comfyui-kjnodes/1.5.0', 1102873,
                        'a7a41da994ecd1fa4327a6a41f0df54c743132d2db21f620890ff6570982a39e'),
    'ComfyUI-Impact-Pack': ('drltdata/comfyui-impact-pack/9.6.1', 2664077,
                            '0fcc2264e73b5b8bc7725e362e2880453804a253f82736a45420fd935862430d'),
}


def dependencies(root,name,token,report):
    """Read-only hint: never run external Python, evaluate markers or display raw requirements."""
    root=engine.locate(root)
    if name not in PACKS:
        raise ValueError('此节点请在原管理器检查。')
    path=atelier.check_target(root,'custom_nodes/'+name+'/requirements.txt')
    if not path.is_file() or path.stat().st_size>65536:
        return '没有可读取的依赖清单，请在原管理器检查。'
    python=engine.interpreter(root)
    if not python:
        return '没有识别到对应的 Python 环境，请从原启动器检查依赖。'
    base=python.parent.parent if python.parent.name.lower()=='scripts' else python.parent
    packages=base/'Lib/site-packages'
    if not packages.is_dir():
        return '未找到当前环境的包目录，请从原启动器检查依赖。'
    def norm(s):
        return re.sub(r'[-_.]+','-',s).lower()
    installed=set()
    for dist in packages.glob('*.dist-info'):
        r.check(token)
        installed.add(norm(dist.name[:-len('.dist-info')].rsplit('-',1)[0]))
    missing=[]
    count=0
    for raw in path.read_text('utf-8-sig',errors='replace').splitlines():
        r.check(token)
        line=raw.partition('#')[0].strip()
        match=re.fullmatch(r'([a-zA-Z0-9][a-zA-Z0-9._-]{0,79})(?:\[[a-zA-Z0-9_,-]+\])?\s*(?:[=<>!~][a-zA-Z0-9=<>!~.,* +_-]+)?',line)
        if not match:
            continue
        count+=1
        if norm(match[1]) not in installed:
            missing.append(match[1])
    if missing:
        return '可能缺少：'+', '.join(missing[:15])+'。请在原管理器补装后重启。'
    return ('已找到 '+str(count)+' 项基础依赖的安装记录。' if count else '未发现可直接核对的条目。')+'未检查版本和条件依赖，以原启动器加载结果为准。'


def extract(source, dest, name, token):
    _, size, digest = PACKS[name]
    if source.stat().st_size!=size or hashlib.sha256(source.read_bytes()).hexdigest()!=digest:
        raise ValueError('节点包校验失败，未安装：'+name)
    with ZipFile(source) as archive:
        if '__init__.py' not in archive.namelist() or sum(f.file_size for f in archive.infolist())>32*r.SIZE:
            raise ValueError('节点包结构异常：'+name)
        for member in archive.infolist():
            r.check(token)
            path=dest / r.safe(member.filename)
            if stat.S_ISLNK(member.external_attr>>16) or not path.resolve().is_relative_to(dest.resolve()):
                raise ValueError('节点包路径异常。')
            if not member.is_dir():
                path.parent.mkdir(parents=True,exist_ok=True)
                with archive.open(member) as src, path.open('xb') as out:
                    shutil.copyfileobj(src,out)


def install(root, names, token, report):
    root=engine.locate(root)
    if not names or not set(names)<=PACKS.keys() or len(names)!=len(set(names)):
        raise ValueError('节点不在内置清单。')
    if not assets.LOCK.acquire(False):
        raise ValueError('其他绘图任务正在准备资源。')
    try:
        dest=atelier.check_target(root,'custom_nodes')
        for name in names:
            path=atelier.check_target(root,'custom_nodes/'+name)
            if os.path.lexists(path) or any(os.path.lexists(dest/(name+s)) for s in ('.disabled','-main','-master')):
                raise ValueError('已有节点目录，未覆盖：'+name)
        # Stage outside custom_nodes so a reload cannot import a partial package.
        with TemporaryDirectory(dir=root,prefix='.linshu-nodes-') as temp:
            for name in names:
                spec,size,sha=PACKS[name]
                r.check(token)
                archive=Path(temp)/(name+'.zip')
                engines.transfer('https://cdn.comfy.org/'+spec+'/node.zip', archive, token,
                                 lambda n:report('获取节点 · '+name,n,size),sha256=sha,size=size)
                extract(archive,Path(temp)/name,name,token)
            r.check(token)
            dest.mkdir(exist_ok=True)
            for name in names:
                target=atelier.check_target(root,'custom_nodes/'+name)
                if os.path.lexists(target):
                    raise ValueError('已有节点，保留原目录：'+name)
                (Path(temp)/name).rename(target)
    finally:
        assets.LOCK.release()


def deploy(root, batch, names, canvas, token, report):
    from . import resources
    if batch:
        resources.install(root,batch,token,report)
    # Canvas deployment is repeatable. Publish node directories last so that
    # cancelling a canvas import never makes the resumed node install collide.
    if canvas:
        atelier.deploy(root,(canvas,),token,report)
    if names:
        install(root,names,token,report)
    return len(batch),len(names),bool(canvas)
