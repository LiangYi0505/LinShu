"""Identify local Comfy services. Borrow external servers; own only explicitly started children."""
import http.client
import os
import re
import sys
import socket
import subprocess
import time
import threading
from pathlib import Path
from urllib.parse import urlsplit, quote

import psutil
from drawing import comfy

HOST = '127.0.0.1'


def local_port(text):
    raw = str(text).strip()
    if raw.isascii() and raw.isdecimal():
        raw = 'http://127.0.0.1:' + raw
    try:
        u = urlsplit(raw)
        if (u.scheme == 'http' and u.hostname in (HOST, 'localhost')
                and u.username is None and u.password is None and u.path in ('', '/')
                and not u.query and not u.fragment and u.port and 1024 <= u.port <= 65535):
            return u.port
    except ValueError:
        pass
    raise ValueError('只需本机端口号，例如 8188；不要填 AstrBot 的管理地址。')


def locate(directory):
    base = Path(directory)
    if not base.is_absolute() or base.drive.startswith('\\'):
        raise ValueError('请选择本机 ComfyUI 目录')
    for path in (base, base / 'ComfyUI', base / base.name / 'ComfyUI', base / 'ComfyUI_windows_portable/ComfyUI'):
        if (path/'main.py').is_file() and (path/'comfy').is_dir() and (path/'models').is_dir():
            return path.resolve(strict=True)
    raise ValueError('未找到 ComfyUI。请选择包含 main.py 和 models 的目录。')


def launcher(root):
    return next((p for p in (root.parent/'绘世启动器.exe', root/'绘世启动器.exe') if p.is_file()), None)


def interpreter(root):
    return next((p for p in (root.parent/'python/python.exe', root.parent/'python_embeded/python.exe',
                             root/'.venv/Scripts/python.exe', root/'venv/Scripts/python.exe') if p.is_file()), None)


def edition(root):
    if root is None:
        return '本机 API'
    if launcher(root) or 'comfyui-aki' in str(root).lower():
        return '绘世整合包'
    if (root.parent/'python_embeded/python.exe').is_file():
        return '便携版'
    return '已有安装'


def isolation(root):
    """Return the exact prerequisite preventing our isolated launcher."""
    if not interpreter(root):
        return '未找到随包 Python，请从原启动器启动，再点击「重新检测」。'
    path = root/'comfy/cli_args.py'
    try:
        options = path.read_text('utf8') if path.is_file() else ''
    except (ValueError, OSError):
        options = ''
    if not all(flag in options for flag in (
            '--models-directory','--disable-all-custom-nodes','--base-directory','--offline',
            '--disable-auto-launch','--disable-metadata','--preview-method','--lowvram','--reserve-vram')):
        return '此版本缺少隔离启动参数，请从原启动器启动，再点击「重新检测」。'
    return ''


def live():
    """Only use local process metadata of ComfyUI runtimes; don't scan a range of ports."""
    for proc in psutil.process_iter(['name']):
        if (proc.info.get('name') or '').lower() not in ('python.exe', 'pythonw.exe', 'comfyui.exe'):
            continue
        try:
            argv = proc.cmdline()
            entry = next((Path(a) for a in argv if a.lower().endswith('main.py')), None)
            if not entry:
                continue
            home = locate((Path(proc.cwd()) / entry).parent)
            if home/'main.py' != (Path(proc.cwd()) / entry).resolve():
                continue
            for c in proc.net_connections('tcp'):
                if c.status == 'LISTEN' and c.laddr.ip in (HOST, '0.0.0.0'):
                    yield home, c.laddr.port
        except (OSError, psutil.Error, ValueError, RuntimeError):
            continue


def candidates(saved, managed):
    roots = {}
    def add(folder, port=None):
        try:
            root = locate(folder)
            if root not in roots or port:
                roots[root] = port
        except (OSError, ValueError, RuntimeError):
            pass
    if saved:
        add(saved)
    for root, port in live():
        try:
            connect(port)
        except (OSError, ValueError, AttributeError, TypeError, http.client.HTTPException):
            continue
        add(root, port)
    for item in psutil.disk_partitions():
        if 'fixed' not in item.opts:
            continue
        base = Path(item.mountpoint)
        for pattern in ('ComfyUI*', 'AI/ComfyUI*', '01_AI/ComfyUI*', '绘世*'):
            try:
                for folder in base.glob(pattern):
                    add(folder)
            except OSError:
                pass
    if managed.ready() and managed.entry.parent not in roots:
        add(managed.entry.parent)
    return roots


def connect(port):
    cli = comfy.Client(local_port(port))
    stats = cli.request('/system_stats', timeout=3)
    if not (isinstance(stats,dict) and isinstance(stats.get('system'),dict) and isinstance(stats.get('devices'),list)):
        raise ValueError('服务没有返回 ComfyUI 环境信息。')
    q = queue_size(cli)
    return cli, str(stats['system'].get('comfyui_version') or '兼容服务')[:32], q


def queue_size(client):
    q = client.request('/queue', timeout=5)
    if not isinstance(q,dict) or not all(isinstance(q.get(k),list) for k in ('queue_running','queue_pending')):
        raise ValueError('队列接口不可用，请检查 ComfyUI 是否启动完成')
    return len(q['queue_running']) + len(q['queue_pending'])


def schema(cli, name):
    if not re.fullmatch(r'[\w .:()+-]{1,128}',name):
        return {}
    try:
        row = cli.request('/object_info/' + quote(name, safe=''), timeout=8).get(name)
        return row if isinstance(row,dict) else {}
    except (ValueError, AttributeError):
        return {}


def choices(definition):
    if not isinstance(definition,list) or not definition:
        return []
    if isinstance(definition[0],list):
        return definition[0]
    if definition[0]=='COMBO' and len(definition)>1 and isinstance(definition[1],dict):
        return definition[1].get('options',[])
    return []


LOADERS = dict(CheckpointLoaderSimple='ckpt_name', UNETLoader='unet_name',
               CLIPLoader='clip_name', VAELoader='vae_name', LoraLoaderModelOnly='lora_name',
               UnetLoaderGGUF='unet_name')


def inspect(cli):
    data, info = {}, {}
    for cls,field in LOADERS.items():
        definition = info[cls] = schema(cli,cls)
        options = choices(definition.get('input',{}).get('required',{}).get(field))
        data[cls] = [s for s in options if isinstance(s,str) and s.lower().endswith(('.safetensors','.gguf','.ckpt'))][:10000]
    return data, info


class Owner:
    """Isolated profile: existing weights are read in place; extensions stay with 绘世."""
    proc = None
    port = None
    root = None
    idle = 0

    def __init__(self, home):
        self.home = Path(home)/'engine'
        self._gate = threading.Lock()

    def _monitor(self, proc):
        while proc.poll() is None and self.proc is proc:
            try:
                proc.wait(20)
                return
            except subprocess.TimeoutExpired:
                pass
            with self._gate:
                if self.proc is not proc:
                    return
                try:
                    self.sweep(180)
                except (OSError, ValueError, LookupError, TypeError, AttributeError, http.client.HTTPException):
                    self.idle = 0

    def owns(self):
        if self.proc is None or self.proc.poll() is not None:
            return False
        try:
            return any(c.laddr.port == self.port and c.status == 'LISTEN' and c.laddr.ip == HOST
                       for c in psutil.Process(self.proc.pid).net_connections('tcp'))
        except psutil.Error:
            return False

    def start(self, root, preferred, cancel, report, models=None, low=True):
        if self.proc and self.proc.poll() is None:
            raise ValueError('已有托管实例，请先停止或重新连接。')
        root = locate(root)
        issue = isolation(root)
        if issue:
            raise ValueError(issue)
        exe = interpreter(root)
        # Keep model files in place, never execute a third-party launch script.
        port = local_port(preferred)
        with socket.socket() as sock:
            try:
                sock.bind((HOST, port))
            except OSError:
                port = comfy.free_port()
        self.home.mkdir(parents=True,exist_ok=True)
        cache = self.home/'cache'
        cache.mkdir(exist_ok=True)
        log = self.home/'engine.log'
        cmd = [str(exe),'-s','-B',str(root/'main.py'),'--listen',HOST,'--port',str(port),
               '--disable-auto-launch','--disable-all-custom-nodes','--offline','--disable-metadata',
               '--base-directory',str(self.home),'--models-directory',str(models or root/'models'),
               '--preview-method','none']
        if low:
            cmd += ['--lowvram','--reserve-vram','0.8']
        env = comfy.environment(cache)
        env.update(PYTHONIOENCODING='utf-8',PYTHONDONTWRITEBYTECODE='1')
        if getattr(sys,'frozen',False):
            env['PYINSTALLER_RESET_ENVIRONMENT']='1'
        with log.open('wb') as f:
            self.proc = subprocess.Popen(cmd, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                         stdout=f, stderr=f, creationflags=subprocess.CREATE_NO_WINDOW)
        self.port, self.root, self.idle = port, root, 0
        self._last_job = None
        try:
            start = time.monotonic()
            while not cancel.wait(.5):
                t = int(time.monotonic()-start)
                if self.proc.poll() is not None or t > 210:
                    raise ValueError('托管启动失败，请从原启动器启动。日志：'+str(log))
                report('启动隔离环境 · '+str(t)+' 秒')
                if self.owns():
                    try:
                        connect(port)
                        threading.Thread(target=self._monitor, args=(self.proc,),
                                         name='comfy-idle', daemon=True).start()
                        return port
                    except (OSError, ValueError, http.client.HTTPException):
                        pass
            raise InterruptedError()
        except BaseException:
            self._terminate()
            raise

    def _terminate(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(4)
        self.proc = self.port = self.root = None
        self.idle = 0

    def stop(self):
        with self._gate:
            self._stop_idle()

    def _stop_idle(self):
        if not self.owns():
            raise ValueError('仅能停止本次由林枢启动的引擎。')
        if queue_size(comfy.Client(self.port)):
            raise ValueError('绘画队列有任务，未停止引擎。')
        self._terminate()

    def sweep(self, delay):
        """Only unload our own instance, after two queue checks and an idle period."""
        if not delay or not self.owns():
            self.idle = 0
            return
        cli = comfy.Client(self.port)
        state = cli.request('/prompt',timeout=3)
        if state['exec_info']['queue_remaining'] or queue_size(cli):
            self.idle = 0
            return
        # A short job may start and finish between polls. Observe the latest ID too.
        latest = next(iter(cli.request('/history?max_items=1',timeout=4)), None)
        if latest != getattr(self, '_last_job', None):
            self._last_job = latest
            self.idle = 0
        now = time.monotonic()
        if not self.idle:
            self.idle = now
        elif self.idle > 0 and now-self.idle >= delay and self.owns() and not queue_size(cli):
            cli.request('/free',dict(unload_models=True,free_memory=True),raw=True,timeout=6)
            self.idle = -1
