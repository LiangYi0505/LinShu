"""runners：模型运行时插件包（v4）。

对面板只暴露 `ModelRunner` 这一层抽象；具体是本地子进程、OpenAI 兼容外部引擎，
还是 HTTP 桥接，由 catalog 里 `spec.runner.type` 决定。

用法（面板侧）：
    import runners
    runners.set_host(sys.modules[__name__])          # 注入辅助函数
    rt = runners.create_runner(spec, emit_log, emit_state)
    rt.start(); rt.compute_state(); rt.stop()
"""

from __future__ import annotations

from .base import (  # noqa: F401
    DEFAULT_RUNNER,
    STATE_ERROR,
    STATE_RUNNING,
    STATE_STARTING,
    STATE_STOPPED,
    STATES,
    BaseRunner,
    RunnerError,
    create_runner,
    host,
    register,
    registry,
    set_host,
)
from . import local_process  # noqa: F401  导入即注册 "local-process"
from . import openai_compat  # noqa: F401  导入即注册 "openai-compat"
from . import http_bridge  # noqa: F401    导入即注册 "http-bridge"

__all__ = [
    "STATE_STOPPED", "STATE_STARTING", "STATE_RUNNING", "STATE_ERROR", "STATES",
    "DEFAULT_RUNNER", "BaseRunner", "RunnerError",
    "set_host", "host", "register", "registry", "create_runner",
    "local_process", "openai_compat", "http_bridge",
]
