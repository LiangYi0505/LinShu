"""Pinned, resumable assets. Staging and publication stay on the destination drive."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

import download_nodes as dn
import engines
import recognize as r

from .catalog import filenames

URL = 'https://github.com/Comfy-Org/ComfyUI/releases/download/v0.49.0/ComfyUI_windows_portable_nvidia_cu126.7z'
SIZE = 1953377203
SHA = '5ee30187506bd2414dc83d8cc5d48002aa91b93d04f2bba8a2a40df2339ffc9c'
VERIFY_CACHE = {}
LOCK = threading.Lock()


def valid(path, size, digest, cancel):
    if not path.is_file():
        return False
    st = path.stat()
    if st.st_size != size or r.linked(path) or st.st_nlink != 1:
        return False
    stamp = (st.st_size, st.st_mtime_ns, st.st_ino, digest)
    if VERIFY_CACHE.get(path) == stamp:
        return True
    h = hashlib.sha256()
    with path.open('rb') as stream:
        while block := stream.read(4 * r.SIZE):
            r.check(cancel)
            h.update(block)
    if h.hexdigest() != digest:
        return False
    if len(VERIFY_CACHE) > 256:
        VERIFY_CACHE.clear()
    VERIFY_CACHE[path] = stamp
    return True


def file_state(path, size):
    # A cheap snapshot, not a content hash. obtain() still verifies the full file.
    try:
        st = path.stat()
        if not path.is_file() or st.st_size != size or st.st_nlink != 1 or r.linked(path):
            return '文件异常'
    except FileNotFoundError:
        return '需下载'
    except OSError:
        return '读取失败'
    return '本机已有'


def occupied(dest, size):
    """Credit reusable bytes for disk planning only. Verification still runs in obtain."""
    for path in (dest, dest.with_name(dest.name + '.part')):
        if not path.is_file() or r.linked(path):
            continue
        st = path.stat()
        if st.st_nlink == 1 and (st.st_size == size or (path != dest and st.st_size < size)):
            return st.st_size
    return 0


def obtain(dest, urls, size, digest, token, progress):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if valid(dest, size, digest, token):
        return
    if dest.exists():
        raise ValueError('已有文件校验失败，未覆盖：' + str(dest))
    part = dest.with_name(dest.name + '.part')
    if part.is_symlink():
        raise ValueError('暂存路径是链接')
    for i, url in enumerate(urls):
        r.check(token)
        try:
            engines.transfer(
                url,
                part,
                token,
                progress,
                sha256=digest,
                size=size,
                resume=True,
                quick=i + 1 < len(urls),
            )
            r.check(token)
            # The network verifier has just checked every byte, including any resumed prefix.
            part.rename(dest)
            st = dest.stat()
            if len(VERIFY_CACHE) > 256:
                VERIFY_CACHE.clear()
            VERIFY_CACHE[dest] = (st.st_size, st.st_mtime_ns, st.st_ino, digest)
            return
        except InterruptedError:
            raise
        except (OSError, ValueError) as ex:
            if i + 1 == len(urls):
                raise ValueError('下载失败，可重试续传：' + str(ex)[:180]) from None


def unpack(archive, target, token):
    # Only the fixed vendor archive, verified immediately before extraction.
    if not valid(archive, SIZE, SHA, token):
        raise ValueError('ComfyUI 安装包校验失败')
    tar = Path(os.environ['SystemRoot']) / 'System32/tar.exe'
    if not tar.is_file():
        raise ValueError('系统缺少 tar.exe，可连接已有 ComfyUI')
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='.comfy-') as stage:
        with tempfile.TemporaryFile(dir=target.parent) as err:
            p = subprocess.Popen(
                [str(tar), '-xf', str(archive)],
                cwd=stage,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=err,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            try:
                while p.poll() is None:
                    if token.wait(0.25):
                        r.check(token)
                if p.returncode:
                    err.seek(0)
                    raise ValueError(
                        '解压失败，检查剩余空间和路径长度：' + err.read(210).decode('utf8', 'replace')
                    )
            finally:
                if p.poll() is None:
                    p.terminate()
                    p.wait(timeout=12)
        root = Path(stage) / 'ComfyUI_windows_portable'
        if not all((root / k).is_file() for k in ('python_embeded/python.exe', 'ComfyUI/main.py')):
            raise ValueError('未找到完整的 ComfyUI 运行环境')
        r.check(token)
        root.rename(target)


@dataclass(frozen=True)
class Storage:
    home: Path
    models: Path

    install_dir: Path | None = None

    @classmethod
    def from_library(cls, lib):
        home = lib.engines.home / 'draw'
        config = home / 'portable-location.json'
        path = None
        try:
            if config.stat().st_size > 8192 or r.linked(config):
                raise ValueError('无效的安装位置')
            path = cls._location(json.loads(config.read_bytes())['directory'])
        except (OSError, ValueError, TypeError, KeyError):
            pass
        return cls(home, lib.store / 'LinShu-Art', path)

    @staticmethod
    def _location(directory):
        p = Path(directory)
        if not p.is_absolute() or p.drive.startswith(chr(92)) or '..' in p.parts:
            raise ValueError('请选择本机磁盘上的安装目录。')
        if len(str(p)) > 500 or chr(0) in str(p):
            raise ValueError('安装路径无效或过长。')
        return p

    @classmethod
    def set_install_dir(cls, lib, directory):
        # Only a versioned subfolder is reserved. Existing installations,
        # artwork and profiles never move when the download location changes.
        base = cls._location(directory)
        if not base.is_dir() or r.linked(base):
            raise ValueError('请选择已有的本机文件夹，不支持链接目录。')
        base = base.resolve(strict=True)
        home = lib.engines.home / 'draw'
        store = cls(home, lib.store / 'LinShu-Art', base)
        if store.engine.is_symlink() or (store.engine.exists() and not store.ready()):
            raise ValueError('该目录下存在不完整的同名安装，未覆盖，请换一个位置。')
        if base.name == store.engine.name or (base / 'ComfyUI/main.py').is_file():
            raise ValueError('已有 ComfyUI 请使用「选择目录」接入，不必重复安装。')
        if not LOCK.acquire(False):
            raise ValueError('请等待当前下载结束后再修改安装位置。')
        try:
            with tempfile.TemporaryFile(dir=base):
                pass
            home.mkdir(parents=True, exist_ok=True)
            if r.linked(home):
                raise ValueError('不支持链接目录。')
            with tempfile.NamedTemporaryFile(dir=home,delete=False) as f:
                tmp = Path(f.name)
            try:
                tmp.write_text(json.dumps({'directory':str(base)}),encoding='utf8')
                tmp.replace(home/'portable-location.json')
            finally:
                tmp.unlink(missing_ok=True)
            return store
        finally:
            LOCK.release()

    @property
    def engine(self):
        return (self.install_dir or self.home) / 'comfy-0.49.0-cu126'

    @property
    def python(self):
        return self.engine / 'python_embeded/python.exe'

    @property
    def entry(self):
        return self.engine / 'ComfyUI/main.py'

    @property
    def outputs(self):
        return self.home.parent.parent / 'Artworks'

    @property
    def archive(self):
        return self.engine.parent / 'comfy-0.49.0.7z'

    def ready(self):
        return (
            self.python.is_file()
            and self.entry.is_file()
            and not any(
                r.linked(p)
                for p in (self.engine.parent, self.engine, self.entry.parent, self.python.parent, self.entry, self.python)
            )
        )

    def assets(self, card):
        for (folder, name), source in zip(filenames(card), card['files']):
            yield self.models / folder / name, source

    def missing(self, card):
        return sum(
            f['size'] for p, f in self.assets(card) if file_state(p, f['size']) != '本机已有'
        )

    def ensure_engine(self, token, report):
        self._prepare(None, (), token, report)

    def ensure(self, card, routes, token, report, *, extras=()):
        if not routes or not all(k in dn.DOMAINS and dn.supports(card,k) for k in routes):
            raise ValueError('该绘画模型缺少匹配的下载来源')
        self._prepare(card, routes, token, report, extras)

    def _prepare(self, card, routes, token, report, extras=()):
        if not LOCK.acquire(False):
            raise ValueError('正在准备另一套绘画资源')
        try:
            r.check(token)
            self.home.mkdir(parents=True, exist_ok=True)
            if r.linked(self.home):
                raise ValueError('不支持链接目录')
            base = self.engine.parent
            if not base.is_dir() or r.linked(base):
                raise ValueError('引擎安装位置不可用，请重新选择目录。')
            extra = 0 if self.ready() else 10 * 1024**3 - occupied(self.archive, SIZE)
            # The model, runtime and portable package may be on three volumes.
            budgets = {}
            def reserve(path, amount):
                if amount:
                    dev=path.stat().st_dev
                    budgets[dev]=(path,amount+budgets.get(dev,(None,0))[1])
            reserve(self.home,128*r.SIZE)
            reserve(base,extra)
            if card:
                self.models.mkdir(parents=True, exist_ok=True)
                if r.linked(self.models):
                    raise ValueError('不支持链接目录')
                files = [(p, f, card, routes) for p, f in self.assets(card)]
                for rel, item, keys in extras:
                    path = r.safe(rel)
                    if len(path.parts)!=2 or path.parts[0] not in ('loras','upscale_models') or not keys:
                        raise ValueError('无效的工作流配件。')
                    files.append((self.models / path, item.file, item.card, keys))
                reserve(self.models,sum(f['size']-occupied(p,f['size']) for p,f,_,_ in files))
            for path, needed in budgets.values():
                if shutil.disk_usage(path).free < needed:
                    raise ValueError('空间不足：'+str(path)+'。首次安装请为引擎另留 10 GiB。')
            if extra:
                if self.engine.exists():
                    raise ValueError('绘画引擎目录不完整，未覆盖：' + str(self.engine))
                obtain(
                    self.archive,
                    [URL],
                    SIZE,
                    SHA,
                    token,
                    lambda n: report('下载 ComfyUI · 断点续传', n, SIZE),
                )
                report('校验并解压绘画引擎，请稍候', 0, 0)
                unpack(self.archive, self.engine, token)
                self.archive.unlink(missing_ok=True)
            if card is None:
                return
            done = 0
            total = sum(f['size'] for _,f,_,_ in files)
            for path, f, source, keys in files:
                r.check(token)
                if path.parent.resolve() != self.models.resolve() / path.parent.name:
                    raise ValueError('权重子目录为链接')
                urls = [dn.link(source, k, f) for k in keys]
                title = '下载与校验 · ' + Path(f['name']).name
                report(title, done, total)
                obtain(
                    path,
                    urls,
                    f['size'],
                    f['sha256'],
                    token,
                    lambda n: report(title, done + n, total),
                )
                done += f['size']
            r.check(token)
        finally:
            LOCK.release()
