"""仅通过本次创建的进程句柄和私有进程组进行管理，匹配的外部服务只读。"""

from __future__ import annotations

import os
import subprocess
import threading
import time
import managed,accel,load_control
from typing import Optional

from .base import (
    BaseRunner,
    STATE_ERROR,
    STATE_RUNNING,
    STATE_STARTING,
    STATE_STOPPED,
    host,
    register,
)


@register()
class LocalProcessRunner(BaseRunner):
    """用 subprocess 起一个本地进程，并把它当成模型服务来管。"""

    runner_type = "local-process"

    def __init__(self, spec, emit_log, emit_state) -> None:
        super().__init__(spec, emit_log, emit_state)
        self.proc: Optional[subprocess.Popen] = None
        self.adopted = False          # True = 端口上本来就有服务，我们只是接管显示
        self.user_stopped = False
        self._reader: Optional[threading.Thread] = None
        self._stop_flag = threading.Event()
        self._gen = 0                 # 代次：停止后再启动，老读线程不许再写日志
        self._saw_ready = False
        self._started_at = 0.0
        self.job = None

    # ------------------------------------------------------------ 启动
    def start(self) -> None:
        H = host()
        # 自有进程还活着 → 直接认账，绝不重复 Popen（否则撞端口，弹 10048 模态框）
        if self.proc is not None and self.proc.poll() is None:
            self.log("info", "已经在运行了（面板自己拉起的实例），无需重复启动")
            self.set_state(STATE_RUNNING if self._saw_ready else STATE_STARTING, force=True)
            return
        reason = self.spec.missing_reason()
        if reason:
            self.log("err", f"配置不完整：{reason}")
            self.set_state(STATE_ERROR)
            return

        env = os.environ.copy()
        env.update({"PYTHONUNBUFFERED": "1",
                    "PYTHONIOENCODING": "utf-8",
                    "PYTHONUTF8": "1"})
        env.update({str(k): str(v) for k, v in (self.spec.env or {}).items()})

        cwd = self.spec.cwd or H.MODEL_ROOT
        try:
            self._gen += 1
            self._stop_flag.clear()
            self._saw_ready = False
            self._started_at = time.time()
            self.log("ok", "启动：" + self.spec.name)
            self.log("info", f"工作目录：{cwd}")
            flags = 0
            if getattr(self.spec, "hide_window", True):
                flags |= subprocess.CREATE_NO_WINDOW
            self.log("info", "运行时窗口：" + ("隐藏" if flags else "显示"))
            self.offloaded=''
            command=getattr(self,'next_command',None) or self.spec.command
            self.next_command=None
            self.proc = subprocess.Popen(
                command,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
                creationflags=flags,
            )
        except Exception as exc:
            self.log("err", f"启动失败：{exc}")
            self.set_state(STATE_ERROR)
            return

        try:
            self.job = managed.Job(self.proc)
        except OSError:
            self.job = None
        if self.job is None or not self.job.handle:
            self.log('warn','未分配进程组，仅管理本次创建的进程句柄')
        self.adopted = False
        self.user_stopped = False
        self._reader = threading.Thread(target=self._read_loop, args=(self._gen,self.proc.stdout),
                                        daemon=True, name=f"reader-{self.spec.key}")
        self._reader.start()
        self.set_state(STATE_STARTING)
        self._login_launched=False

    def _maybe_webui_login(self) -> None:
        """配了 WebUI 密码就后台登录一次，绝不占用调用线程。"""
        if not (self.spec.webui_password or "").strip():
            return
        threading.Thread(target=self._webui_login_worker,
                         daemon=True, name=f"login-{self.spec.key}").start()

    def _webui_login_worker(self) -> None:
        H = host()
        try:
            if managed.local_listener(H,self.proc,self.spec):
                H.webui_login(self.spec, self.log)
        except Exception as exc:
            self.log("warn", f"WebUI 登录异常：{exc}")

    def _read_loop(self, gen: int, stream) -> None:
        """按字节读，避免 readline 碰上半行 UTF-8 就报 UnicodeDecodeError。"""
        H = host()
        if stream is None:
            return
        while not self._stop_flag.is_set():
            try:
                raw = stream.readline()
            except (ValueError, OSError):
                break
            except Exception:
                break
            if not raw:
                break
            if gen != self._gen:          # 不是我这代的进程，立刻退
                return
            text = H.smart_decode(raw).rstrip("\r\n")
            if not text.strip():
                continue
            if any(k in text.lower() for k in ("listening", "model loaded",
                                               "server is listening", "running on")):
                self._saw_ready = True
            if 'offloaded' in text:
                self.offloaded=accel.offload(text) or getattr(self,'offloaded','')
            self.log(H.classify(text), text)

    # ------------------------------------------------------------ 停止（顺序很关键）
    def stop(self):
        """Stop only a live Popen created by this runner. Never kill the occupant of a port."""
        proc=self.proc
        if proc is None:
            self.log('info','非本次启动的进程，保持运行')
            return
        self.user_stopped=True
        self._stop_flag.set()
        self._gen+=1
        if self.job is not None:
            self.job.end()
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=8)
        if self.job is not None:
            self.job.close()
            self.job=None
        if self._reader is not None:
            self._reader.join(timeout=1)
        if proc.stdout and not (self._reader and self._reader.is_alive()):
            proc.stdout.close()
        self.proc=None
        self.adopted=False
        self.set_state(STATE_STOPPED)
        self.log('ok','已停止本次启动的服务')

    def is_alive(self):
        return managed.live(self)

    def compute_state(self):
        H=host()
        s=self.spec
        if not s.command:return STATE_STOPPED
        if self.is_alive():
            self.adopted=False
            if not s.port:return STATE_RUNNING
            if H.port_open(s.port,timeout=.10) and managed.local_listener(H,self.proc,s):
                if managed.ready(s):
                    if not getattr(self,'_login_launched',True):
                        self._login_launched=True
                        self._maybe_webui_login()
                    return STATE_RUNNING
            return STATE_STARTING
        if s.port and H.port_open(s.port,timeout=.1) and self.port_owner_matches():
            self.adopted=True
            return STATE_RUNNING if managed.ready(s) else STATE_STARTING
        self.adopted=False
        if self.proc is not None and not self.user_stopped:return STATE_ERROR
        return STATE_STOPPED

    def port_owner_matches(self):
        return managed.matches(host(),self.spec)


    def _pids(self):
        """归属本模型的 pid 列表（主进程 + 子孙）。拿不到返回 []。"""
        H = host()
        psutil = getattr(H, "psutil", None)
        if psutil is None:
            return []
        pid = None
        if self.proc and self.proc.poll() is None:
            pid = self.proc.pid
        elif self.spec.port and H.port_open(self.spec.port):
            pid = H.pid_listening_on(self.spec.port)
        if not pid:
            return []
        out = [pid]
        try:
            out += [c.pid for c in psutil.Process(pid).children(recursive=True)]
        except Exception:
            pass
        return out

    def usage(self):
        """RAM（进程树 RSS 求和）+ 显存（按 pid 查 PDH 后再求和）。"""
        H = host()
        pids = self._pids()
        if not pids:
            return None
        psutil = getattr(H, "psutil", None)
        ram = None
        if psutil is not None:
            try:
                ram = sum(psutil.Process(p).memory_info().rss for p in pids) / 1024 / 1024
            except Exception:
                ram = None
        vram = None
        gp = getattr(H, "gpu_probe", None)
        if gp is not None:
            try:
                table = gp.per_process_vram_mb()
                got = [table[p] for p in pids if p in table]
                vram = sum(got) if got else 0.0
            except Exception:
                vram = None
        details = {'pid':pids[0]}
        try:
            process=psutil.Process(pids[0])
            details.update(process=process.name(),created=process.create_time())
            parent=process.parent()
            if parent and parent.create_time()<=details['created']:
                details['parent']=parent.name()
        except (OSError,AttributeError,getattr(psutil,"Error",OSError)):
            pass
        return {**details,"ram_mb": ram, "vram_mb": vram, "procs": len(pids), "cpu":load_control.cpu_sample(self,pids,time.monotonic())}

    def memory_mb(self) -> Optional[float]:
        """当前内存占用（含子进程）；拿不到返回 None。"""
        u = self.usage()
        return None if not u else u.get("ram_mb")
