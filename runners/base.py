"""模型运行时抽象层（v4 Step 2）。

面板只认这里定义的 Runner 接口，不关心底下是「本地子进程」还是「外部 HTTP 引擎」。
这样以后接 Ollama / vLLM / LM Studio 时，只要新增一个 Runner 实现，
面板的分类、卡片、看门狗、日志全都不用动。

依赖方向：runners 不 import 面板；面板通过 `set_host()` 把自己的辅助函数注入进来，
避免 `import ai_model_center` 与 `import runners` 互相循环。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional, Type

__all__ = [
    "STATE_STOPPED", "STATE_STARTING", "STATE_RUNNING", "STATE_ERROR", "STATES",
    "RunnerError", "BaseRunner", "set_host", "host",
    "register", "registry", "create_runner", "DEFAULT_RUNNER",
]

# 与面板里的 STATE_* 保持一致（小写，用于 state 队列消息）
STATE_STOPPED = "stopped"
STATE_STARTING = "starting"
STATE_RUNNING = "running"
STATE_ERROR = "error"
STATES = (STATE_STOPPED, STATE_STARTING, STATE_RUNNING, STATE_ERROR)

DEFAULT_RUNNER = "local-process"


class RunnerError(RuntimeError):
    """Runner 层的显式错误（配置不完整、宿主未注入等）。"""


# ---------------------------------------------------------------- 宿主注入
_HOST: Any = None


def set_host(module: Any) -> None:
    """由面板调用，把 `ai_model_center` 模块本身注入进来。

    Runner 需要用到面板里的纯函数：smart_decode / classify / port_open /
    pid_listening_on / webui_login，以及 MODEL_ROOT、psutil 等常量。
    """
    global _HOST
    _HOST = module


def host() -> Any:
    if _HOST is None:
        raise RunnerError(
            "runner host 未注入：面板启动时应调用 runners.set_host(sys.modules[__name__])"
        )
    return _HOST


# ---------------------------------------------------------------- Runner 基类
class BaseRunner:
    """所有 Runner 的公共部分：状态机 + 日志/状态回调。"""

    runner_type = "base"

    def __init__(self,
                 spec: Any,
                 emit_log: Callable[[str, str], None],
                 emit_state: Callable[[str], None]) -> None:
        self.spec = spec
        self._emit_log = emit_log
        self._emit_state = emit_state
        self.state = STATE_STOPPED

    # -- 回调便捷封装 -------------------------------------------------
    def log(self, level: str, text: str) -> None:
        try:
            self._emit_log(level, text)
        except Exception:
            pass

    def set_state(self, state: str, force: bool = False) -> None:
        if force or state != self.state:
            self.state = state
            try:
                self._emit_state(state)
            except Exception:
                pass

    # -- 子类必须实现 ------------------------------------------------
    def start(self) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    # -- 子类可选覆写 ------------------------------------------------
    def is_alive(self) -> bool:
        return False

    def compute_state(self) -> str:
        """返回当前状态；外部引擎的 Runner 会在这里做健康检查。"""
        return self.state

    def memory_mb(self) -> Optional[float]:
        return None

    def usage(self) -> Optional[dict]:
        """当前资源占用：{ram_mb, vram_mb, procs}。

        面板每秒调一次画卡片微条；返回 None 表示"这一路没有数据"
        （例如外部引擎查不到 pid），卡片显示 —。
        """
        return None

    def port_owner_matches(self) -> bool:
        """端口上跑的是不是「我这个模型」（用于接管别人的进程）。"""
        return False


# ---------------------------------------------------------------- 注册表
_REGISTRY: Dict[str, Type[BaseRunner]] = {}


def register(name: Optional[str] = None):
    """类装饰器：`@register()` 或 `@register("openai-compat")`。"""

    def deco(cls: Type[BaseRunner]) -> Type[BaseRunner]:
        key = (name or getattr(cls, "runner_type", "") or cls.__name__).strip()
        cls.runner_type = key
        _REGISTRY[key] = cls
        return cls

    return deco


def registry() -> Dict[str, Type[BaseRunner]]:
    return dict(_REGISTRY)


def create_runner(spec: Any,
                  emit_log: Callable[[str, str], None],
                  emit_state: Callable[[str], None]) -> BaseRunner:
    """按 spec.runner 选出实现；未知类型不静默降级成"什么都不做"，而是记一条并回落本地进程。"""
    want = str(getattr(spec, "runner", "") or "").strip() or DEFAULT_RUNNER
    cls = _REGISTRY.get(want)
    if cls is None:
        emit_log("warn", f"未知 runner 类型 {want!r}，按 {DEFAULT_RUNNER} 处理")
        cls = _REGISTRY[DEFAULT_RUNNER]
    return cls(spec, emit_log, emit_state)
