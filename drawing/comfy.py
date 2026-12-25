"""Loopback transport and ownership boundary. Never clear a shared server's queue."""

import http.client
import os
import socket
import subprocess
import time
from contextlib import contextmanager

import psutil
from PIL import Image, ImageOps

from toolbox.portable import Client as Transport, HOST
import recognize as r


class Client(Transport):
    def checkpoints(self):
        self.check()
        doc = self.request('/object_info/CheckpointLoaderSimple')
        spec = doc['CheckpointLoaderSimple']['input']['required']['ckpt_name']
        items = spec[1].get('options') if spec[0] == 'COMBO' and len(spec) > 1 else spec[0]
        if not isinstance(items, list):
            raise ValueError('此版本没有提供可用的模型清单')
        return [
            s
            for s in items
            if isinstance(s, str) and s.lower().endswith('.safetensors') and len(s) < 512
        ][:500]


def free_port():
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def environment(folder):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(('PYTHON', 'VIRTUAL_ENV', 'CONDA_', 'HF_', 'PIP_'))
    }
    for k in (
        'TEMP',
        'TMP',
        'HF_HOME',
        'TORCH_HOME',
        'TORCHINDUCTOR_CACHE_DIR',
        'CUDA_CACHE_PATH',
        'TRITON_CACHE_DIR',
        'XDG_CACHE_HOME',
    ):
        env[k] = str(folder)
    env.update(
        HF_HUB_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1', TRANSFORMERS_OFFLINE='1', PYTHONUTF8='1'
    )
    return env


@contextmanager
def launch(store, folder, token, report, *, cpu=False):
    port = free_port()
    client = Client(port)
    log = store.home / 'last-run.log'
    cmd = [
        str(store.python),
        '-s',
        '-B',
        str(store.entry),
        '--listen',
        HOST,
        '--port',
        str(port),
        '--disable-auto-launch',
        '--disable-all-custom-nodes',
        '--offline',
        '--disable-metadata',
        '--base-directory',
        str(folder),
        '--models-directory',
        str(store.models),
        '--preview-method',
        'none',
        '--cpu' if cpu else '--lowvram',
    ]
    with log.open('wb') as f:
        proc = subprocess.Popen(
            cmd,
            cwd=store.engine,
            env=environment(folder),
            stdin=subprocess.DEVNULL,
            stdout=f,
            stderr=f,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            started = time.monotonic()
            while True:
                if token.wait(0.4):
                    r.check(token)
                elapsed = int(time.monotonic() - started)
                if proc.poll() is not None or elapsed > 210:
                    raise ValueError('绘画引擎启动失败，请检查显卡驱动。日志：' + str(log))
                report(('CPU 绘画' if cpu else 'GPU 绘画') + f' · 启动中 {elapsed} 秒', 0, 0)
                try:
                    client.check()
                except (OSError, http.client.HTTPException):
                    continue
                if not any(
                    c.laddr.port == port and c.status == 'LISTEN'
                    for c in psutil.Process(proc.pid).net_connections('tcp')
                ):
                    raise ValueError('端口已由其他程序使用，未发送提示词')
                break
            yield client
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=8)


def prepare_input(path, folder):
    if not path:
        return None
    dst = folder / 'input/reference.png'
    dst.parent.mkdir(exist_ok=True)
    with Image.open(path) as im:
        if im.format not in ('JPEG', 'PNG', 'WEBP') or im.width * im.height > 24_000_000:
            raise ValueError('请使用 2400 万像素以内的 JPG、PNG 或 WebP 图片')
        im.thumbnail((2048, 2048))
        frame = ImageOps.exif_transpose(im).convert('RGB')
        frame.info.clear()
        frame.save(dst)
    return dst.name
