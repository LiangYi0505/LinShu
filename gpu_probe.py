"""按进程读显存（Windows / WDDM）+ 整卡容量与已用。

为什么不用 `nvidia-smi --query-compute-apps=pid,used_memory`：
    实测本机（RTX 4060 Laptop，WDDM 驱动）返回的所有进程 used_gpu_memory 都是
    **[N/A]** —— 这是 WDDM 模式的硬限制（只有 TCC 模式才给每进程精确值）。
    所以「按 PID 查显存」不能依赖 nvidia-smi。

可行途径：Windows 性能计数器
    \\GPU Process Memory(pid_<pid>_luid_<LUID>_phys_<n>)\\Dedicated Usage
    - 每个进程在**每块适配器（LUID）**上各有一个实例；
    - 同一 pid 常见多个实例（独显 + 核显）→ 这里取 **max** 而不是 sum，
      否则会把两块的用量重复相加（实测 sum 会明显超过整卡 used）。

对外接口（都不抛异常，失败即返回空/None，面板据此显示 —）：
    per_process_vram_mb()  -> {pid: MB}         全系统一次采集（内部缓存 1s）
    gpu_total_mb()         -> float | None      整卡容量（nvidia-smi，缓存 30s）
    gpu_used_mb()          -> float | None      整卡已用（nvidia-smi，缓存 2s）
"""

from __future__ import annotations

import ctypes
import subprocess
import threading
import time
from ctypes import wintypes as wt
from typing import Optional

__all__ = ["per_process_vram_mb", "gpu_total_mb", "gpu_used_mb", "vram_supported"]

_PDH_FMT_DOUBLE = 0x00000200
_PDH_MORE_DATA = 0x800007D2
_COUNTER = r"\GPU Process Memory(*)\Dedicated Usage"

_lock = threading.Lock()
_cache_at = 0.0
_cache_val: dict[int, float] = {}
_CACHE_TTL = 1.0


class _PDH_FMT_COUNTERVALUE(ctypes.Structure):
    _fields_ = [("CStatus", wt.DWORD), ("doubleValue", ctypes.c_double)]


class _PDH_FMT_COUNTERVALUE_ITEM_W(ctypes.Structure):
    _fields_ = [("szName", wt.LPWSTR), ("FmtValue", _PDH_FMT_COUNTERVALUE)]


class _PdhQuery:
    """一条常开的 PDH 查询；PdhCollectQueryData 每次取值。"""

    def __init__(self) -> None:
        self._pdh = ctypes.WinDLL("pdh")
        self._q = wt.HANDLE()
        self._c = wt.HANDLE()
        self._ok = False
        try:
            if self._pdh.PdhOpenQueryW(None, 0, ctypes.byref(self._q)) != 0:
                return
            # 用 English 版计数器名，避免中文系统本地化后路径对不上
            st = self._pdh.PdhAddEnglishCounterW(
                self._q, _COUNTER, 0, ctypes.byref(self._c))
            if st != 0:
                return
            self._pdh.PdhCollectQueryData(self._q)   # 首采只建基线
            self._ok = True
        except Exception:
            self._ok = False

    @property
    def ok(self) -> bool:
        return self._ok

    def sample(self) -> dict[int, float]:
        """采一次，返回 {pid: 该 pid 在所有 LUID 上的最大值(MB)}。"""
        if not self._ok:
            return {}
        out: dict[int, float] = {}
        try:
            self._pdh.PdhCollectQueryData(self._q)
            size = wt.DWORD(0)
            cnt = wt.DWORD(0)
            st = self._pdh.PdhGetFormattedCounterArrayW(
                self._c, _PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(cnt), None)
            if (st & 0xFFFFFFFF) != _PDH_MORE_DATA or size.value == 0:
                return {}
            buf = ctypes.create_string_buffer(size.value)
            st = self._pdh.PdhGetFormattedCounterArrayW(
                self._c, _PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(cnt), buf)
            if st != 0:
                return {}
            items = ctypes.cast(buf, ctypes.POINTER(_PDH_FMT_COUNTERVALUE_ITEM_W))
            for i in range(cnt.value):
                it = items[i]
                name = it.szName or ""
                if "pid_" not in name:
                    continue
                try:
                    pid = int(name.split("pid_", 1)[1].split("_", 1)[0])
                except Exception:
                    continue
                mb = it.FmtValue.doubleValue / (1024.0 * 1024.0)
                if mb <= 0:
                    continue
                if mb > out.get(pid, 0.0):
                    out[pid] = mb          # 多 LUID 取 max，不求和
        except Exception:
            return {}
        return out


_query: Optional[_PdhQuery] = None
_query_tried = False


def _get_query() -> Optional[_PdhQuery]:
    global _query, _query_tried
    if not _query_tried:
        _query_tried = True
        q = _PdhQuery()
        _query = q if q.ok else None
    return _query


def per_process_vram_mb(force: bool = False) -> dict[int, float]:
    """{pid: 显存 MB}。无 NVIDIA 卡 / 计数器不可用时返回 {}。"""
    global _cache_at, _cache_val
    now = time.time()
    with _lock:
        if not force and now - _cache_at < _CACHE_TTL:
            return dict(_cache_val)
        q = _get_query()
        val = q.sample() if q is not None else {}
        _cache_at = time.time()
        _cache_val = val
        return dict(val)


def vram_supported() -> bool:
    """本机有没有可用的按进程显存数据。"""
    if _get_query() is None:
        return False
    return bool(per_process_vram_mb())


# ------------------------------------------------------------------ 整卡
_gpu_at = 0.0
_gpu_total: Optional[float] = None
_used_at = 0.0
_used_val: Optional[float] = None


def _nvidia_smi(field: str) -> Optional[float]:
    try:
        out = subprocess.run(
            ["nvidia-smi", f"--query-gpu={field}", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=4,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        )
        if out.returncode != 0 or not out.stdout.strip():
            return None
        first = out.stdout.strip().splitlines()[0].strip()
        return float(first)
    except Exception:
        return None


def gpu_total_mb() -> Optional[float]:
    """整卡总显存 MB（缓存 30s）。"""
    global _gpu_at, _gpu_total
    now = time.time()
    if now - _gpu_at > 30 or _gpu_total is None:
        _gpu_at = now
        _gpu_total = _nvidia_smi("memory.total")
    return _gpu_total


def gpu_used_mb() -> Optional[float]:
    """整卡已用显存 MB（缓存 2s，给看板用）。"""
    global _used_at, _used_val
    now = time.time()
    if now - _used_at > 2 or _used_val is None:
        _used_at = now
        _used_val = _nvidia_smi("memory.used")
    return _used_val


if __name__ == "__main__":   # 手工体检：python gpu_probe.py
    import psutil
    d = per_process_vram_mb(force=True)
    print("supported:", vram_supported(), "| procs:", len(d),
          "| total:", gpu_total_mb(), "MB | used:", gpu_used_mb(), "MB")
    for pid, mb in sorted(d.items(), key=lambda kv: -kv[1])[:8]:
        try:
            nm = psutil.Process(pid).name()
        except Exception:
            nm = "?"
        print(f"  pid {pid:>6}  {mb:8.1f} MB  {nm}")
