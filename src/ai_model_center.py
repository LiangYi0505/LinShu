"""林枢 · 松间 | 复用本地模型配置、控制逻辑与运行时。"""

import links, managed, tempfile, shutil, log_views as lv
import ctypes
import json
import math
import os
import queue
import re
import shlex
import socket
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field, asdict
from typing import Optional

# Windowed builds have no console; some Tk extensions write font warnings on import.
if sys.stderr is None:
    sys.stderr=open(os.devnull,'w',encoding='utf8')
if sys.stdout is None:
    sys.stdout=open(os.devnull,'w',encoding='utf8')
import customtkinter as ctk
import tkinter as tk
from tkinter import messagebox, filedialog
from window_style import PanelDialog, install_frame, paint_frame
import themes
import browser_links
from pathlib import Path
import simple_ui as lite, model_search
import inventory, studio, scheduling_ui, help_center, components, component_panel, quick_start, companion_ui
import environment_doctor
import ui_lifetime, updates, gateway, downloads, housekeeping, model_feed
from hub_ui import HubPage,attach_drop,DnDWrapper
from themes import palette as P
from motion import ease, smooth_text

# 运行时抽象层（runners 包）：本地子进程 / 外部引擎都走同一接口。
# 缺这个包也能跑（退化成“只显示卡片、点了报错”），不至于整个面板打不开。
try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
except Exception:
    pass
try:
    import runners as _runners
    _HAS_RUNNERS = True
except Exception as _exc:               # pragma: no cover
    _runners = None
    _HAS_RUNNERS = False
    print(f"[panel] runners 包不可用（{_exc}），模型启动/停止将不可用")

# Pillow：用来现画应用图标（窗口图标 + 托盘图标共用同一张图）
try:
    from PIL import Image, ImageDraw, ImageFont, ImageTk, ImageFilter
    _HAS_PIL = True
except Exception:                       # 没装 Pillow 也能跑，只是没有图标
    _HAS_PIL = False

# pystray：系统托盘（Windows 下走 win32 后端，不需要额外依赖）
try:
    import pystray as _pystray
    _HAS_TRAY = True
except Exception:
    _pystray = None
    _HAS_TRAY = False

try:
    import psutil
except Exception:  # 没装 psutil 也能跑，只是没有 RAM 和进程树杀
    psutil = None

try:
    import gpu_probe          # 按进程显存（PDH，WDDM 下唯一可行途径）
except Exception:             # 没有 pdh/无 NVIDIA 卡：卡片就不显示显存那一条
    gpu_probe = None


# ---------------------------------------------------------------- 资源数字

_RAM_TOTAL_MB = None


def _ram_total_mb() -> float:
    """整机内存 MB（只查一次）。"""
    global _RAM_TOTAL_MB
    if _RAM_TOTAL_MB is None:
        try:
            _RAM_TOTAL_MB = psutil.virtual_memory().total / 1024 / 1024 if psutil else 0.0
        except Exception:
            _RAM_TOTAL_MB = 0.0
    return _RAM_TOTAL_MB or 0.0


def _vram_total_mb():
    """整卡显存 MB；没有 NVIDIA 卡返回 None。"""
    if gpu_probe is None:
        return None
    try:
        return gpu_probe.gpu_total_mb()
    except Exception:
        return None


def _fmt_mb(mb) -> str:
    if mb is None:
        return "—"
    try:
        v = float(mb)
    except Exception:
        return "—"
    return f"{v / 1024:.2f} G" if v >= 1024 else f"{v:.0f} M"


# ---------------------------------------------------------------- 基础路径

_data_dir,PERSONAL=inventory.location()
MODEL_ROOT=str(_data_dir)
MODELS_DIR = os.path.join(MODEL_ROOT, "models")
CONFIG_FILE = os.path.join(MODEL_ROOT, "manager_config.json")
APPEARANCE_FILE = os.path.join(MODEL_ROOT,"linshu_appearance.json")

# 嵌入 / 重排共用 llama.cpp：优先用 E:\model\bin\llama 里的自带副本，
# 找不到才回退到 SurfCore 安装目录（老路径，只为兼容旧环境）
LLAMA_SERVER_LOCAL = os.path.join(MODEL_ROOT, "bin", "llama", "llama-server.exe")
LLAMA_SERVER_FALLBACK = os.path.join(os.path.expanduser('~'),'.dsh','surfcore','embedding-packs','runtime','lib','ollama','llama-server.exe')
LLAMA_SERVER = (LLAMA_SERVER_LOCAL if os.path.isfile(LLAMA_SERVER_LOCAL)
                else LLAMA_SERVER_FALLBACK)
# 语音走 tts-venv（里面有 torch + qwen_tts）
TTS_PYTHON = os.path.join(MODEL_ROOT, "venv", "tts-venv", "Scripts", "python.exe")
TTS_SERVER = os.path.join(MODEL_ROOT, "scripts", "tts_server.py")
# 桥接程序（SnowLuma）自带的 node
SNOWLUMA_NODE = os.path.join(MODEL_ROOT, "SnowLuma2", "app", "node.exe")
# 自动登录 WebUI 拿到的会话，写给桥接插件读
TOKEN_FILE = os.path.join(MODEL_ROOT, "webui_tokens.json")
# 导入模型时的临时解压目录
IMPORT_TMP = os.path.join(MODEL_ROOT, "logs", "import-tmp")


# ---------------------------------------------------------------- 分类 / 别名

UNCATEGORIZED = "未分类"
BRIDGE = "桥接协议"
ADAPTER = "接口适配"
# Keep legacy category IDs usable by the catalog, import and existing user overrides.
MODEL_CATS = ['对话模型','检索模型','排序模型','判断模型','文字转语音','语音转文字','生图模型',UNCATEGORIZED]
SERVICE_CATS = [BRIDGE,ADAPTER]
CATEGORIES = MODEL_CATS + SERVICE_CATS
LABELS = {
    '对话模型': ('对话生成','聊天、问答与写作'),
    '检索模型': ('语义检索','把文本转成向量'),
    '排序模型': ('结果重排','按相关性重排结果'),
    '判断模型': ('路由判断','判断请求如何处理'),
    '文字转语音': ('语音合成','文字转语音'),
    '语音转文字': ('语音识别','语音转文字'),
    '生图模型': ('图像生成','根据描述生成图片'),
    UNCATEGORIZED: ('未分类','尚未指定模型用途'),
    BRIDGE: ('消息桥接','连接 QQ 与机器人'),
    ADAPTER: ('接口适配','转换模型接口格式'),
}
def display_cat(category):
    return LABELS[category][0] if category in LABELS else category

def import_choice(category):
    return ('辅助服务  /  ' if category in SERVICE_CATS else '模型  /  ')+display_cat(category)

IMPORT_CHOICES = {import_choice(cat):cat for cat in CATEGORIES}

# 猜分类/别名的关键字表：顺序即优先级（rerank 要在 embed 前面判，tts 要在通用词前面判）
_KEYWORD_RULES = [
    (("llama_models_shim","llama-models-shim"), ADAPTER),
    (("snowluma",), BRIDGE),
    (("laya-multilingual",), "判断模型"),
    (("reranker", "rerank", "bge-reranker", "jina-reranker", "cross-encoder"), "排序模型"),
    (("embedding", "embed", "bge-m3", "gte-"), "检索模型"),
    (("tts", "voice", "audio", "cosyvoice", "sovits", "genie"), "文字转语音"),
    (("whisper", "asr", "speech-to-text", "stt"), "语音转文字"),
    (("llm", "chat", "instruct", "qwen2", "deepseek", "llama-3"), "对话模型"),
    (("stable-diffusion", "sdxl", "flux", "kolors", "sd15", "image-gen"), "生图模型"),
    (("judge", "classifier", "reward", "guard"), "判断模型"),
]


def _guess(name: str) -> str:
    low = (name or "").lower()
    for words, cat in _KEYWORD_RULES:
        if any(w in low for w in words):
            return cat
    return ""


def guess_category(name: str) -> str:
    """按模型名猜分类，猜不到归「未分类」。"""
    return _guess(name) or UNCATEGORIZED


def guess_alias(name: str) -> str:
    """按模型名猜中文别名，猜不到给「未命名模型」。"""
    return _guess(name) or "未命名模型"


# ---------------------------------------------------------------- 数据模型


@dataclass
class ModelSpec:
    key: str
    name: str
    command: list
    cwd: str = ""
    port: Optional[int] = None
    env: dict = field(default_factory=dict)
    display_name: str = ""       # 中文别名
    category: str = ""           # 所属页签
    group: str = ""              # 互斥组：同组只能有一个在跑
    serves: str = ""             # 该卡「应该」服务的模型目录名（用于判定接管归属）
    hide_window: bool = True     # 启动时是否隐藏控制台黑框
    webui_password: str = ""     # 配了就在启动后自动登录 WebUI（令牌存 webui_tokens.json）
    is_bridge: bool = False      # 桥接程序：卡片多一个「🔄 重启桥接」按钮
    runner: str = ""             # 运行时类型（runners 包）；空 = local-process（本地子进程）
    conflicts: list = field(default_factory=list)  # 不能同时运行的其他卡片 key（资源冲突，如 4B 检索 ↔ 1.7B TTS）

    def final_category(self) -> str:
        cat = self.category or guess_category(self.name)
        # Old catalog versions put the llama.cpp adapter under the bridge label.
        if cat in (BRIDGE,UNCATEGORIZED) and self.is_model_shim():
            return ADAPTER
        return cat if cat in CATEGORIES else UNCATEGORIZED

    def is_model_shim(self):
        return (self.key=='shim-8896' or self.name.lower().replace('-','_')=='llama_models_shim'
                or any(os.path.basename(str(item)).lower()=='llama_models_shim.py' for item in self.command))

    def target_port(self):
        if not self.is_model_shim():
            return None
        try:
            for i,arg in enumerate(self.command):
                if arg=='--target':
                    return int(self.command[i+1])
                if str(arg).startswith('--target='):
                    return int(arg.split('=',1)[1])
        except (ValueError,IndexError,TypeError):
            return None
        return 8894

    def ui_name(self):
        cat=self.final_category()
        if cat==ADAPTER and self.is_model_shim():
            return 'llama.cpp · OpenAI 接口适配器'
        if cat==BRIDGE and self.key in ('snowluma','snowluma_2_4_2'):
            return 'SnowLuma 2.4.2' if self.key=='snowluma_2_4_2' else 'SnowLuma 2.3.2'
        return self.name

    def purpose(self):
        if self.display_name and self.display_name!=links.DEFAULTS.get(self.key):
            return self.display_name
        cat=self.final_category()
        if cat==ADAPTER and self.is_model_shim():
            target=self.target_port()
            return '转换模型列表格式'+(f'  ·  转发到 :{target}' if target else '')
        if cat==BRIDGE and self.key in ('snowluma','snowluma_2_4_2'):
            return 'QQ 消息收发  ·  '+('新版' if self.key=='snowluma_2_4_2' else '旧版')
        if cat=='判断模型' and self.key=='laya':
            return 'Laya 多语言  ·  判断请求如何处理'
        if self.key=='ollama-qwen25' and cat=='对话模型':
            return 'Ollama  ·  外部推理引擎'
        return self.final_alias()

    def final_alias(self) -> str:
        return self.display_name or guess_alias(self.name)

    def base_url(self) -> str:
        """把端口拼成可直接复制粘贴的地址（没端口返回空串）。"""
        return f"http://127.0.0.1:{self.port}" if self.port else ""

    def subtitle_text(self) -> str:
        """副标题：别名 | http://127.0.0.1:端口（网址形态，方便直接复制）。"""
        parts = []
        alias = self.display_name or guess_alias(self.name)
        if alias:
            parts.append(alias)
        url = self.base_url()
        if url:
            parts.append(url)
        return " | ".join(parts) if parts else "未配置端口"

    def missing_reason(self) -> str:
        """返回缺失原因（空字符串=配置完整）。"""
        if not self.command:
            return "未配置启动命令"
        if self.key.startswith('ls_') and self.serves and not os.path.isfile(self.serves):
            return '模型文件缺失，请补选完整目录'
        exe = self.command[0]
        if not os.path.dirname(exe) and self.key=='ollama-qwen25' and not shutil.which(exe):
            return "未找到 Ollama，请检查安装路径"
        if exe.lower().endswith(".exe") and not os.path.isfile(exe):
            return f"找不到可执行文件：{exe}"
        if exe.lower().endswith(".py") and not os.path.isfile(exe):
            return f"找不到脚本：{exe}"
        if self.cwd and not os.path.isdir(self.cwd):
            return f"工作目录不存在：{self.cwd}"
        return ""


def default_specs() -> dict:
    """出厂配置：4 张卡（语音两张共用 8892，靠 group 互斥）。"""
    return {
        "embedding": ModelSpec(
            key="embedding",
            name="qwen3-embedding-0.6b",
            command=[LLAMA_SERVER, "-m",
                     os.path.join(MODELS_DIR, "qwen3-embedding-0.6b",
                                  "qwen3-embedding-0.6b-Q8_0.gguf"),
                     "--embedding", "--pooling", "last",
                     "--host", "127.0.0.1", "--port", "8891",
                     "-c", "8192", "-t", "6", "--no-warmup"],
            cwd=os.path.join(MODELS_DIR, "qwen3-embedding-0.6b"),
            port=8891,
            display_name="检索模型",
            category="检索模型",
        ),
        "reranker": ModelSpec(
            key="reranker",
            name="bge-reranker-v2-m3",
            command=[LLAMA_SERVER, "-m",
                     os.path.join(MODELS_DIR, "bge-reranker-v2-m3",
                                  "bge-reranker-v2-m3-Q8_0.gguf"),
                     "--rerank", "--pooling", "rank",
                     "--host", "127.0.0.1", "--port", "8890",
                     "-c", "8192", "-t", "6", "--no-warmup"],
            cwd=os.path.join(MODELS_DIR, "bge-reranker-v2-m3"),
            port=8890,
            display_name="排序模型",
            category="排序模型",
        ),
        "tts": ModelSpec(
            key="tts",
            name="Qwen3-TTS-12Hz-1.7B",
            command=[TTS_PYTHON, "-u", TTS_SERVER, "--port", "8892",
                     "--model", "Qwen3-TTS-12Hz-1.7B-CustomVoice"],
            cwd=os.path.join(MODEL_ROOT, "scripts"),
            port=8892,
            display_name="文字转语音 · 1.7B",
            category="文字转语音",
            group="tts",
            serves="Qwen3-TTS-12Hz-1.7B-CustomVoice",
        ),
        "tts_06b": ModelSpec(
            key="tts_06b",
            name="Qwen3-TTS-12Hz-0.6B",
            command=[TTS_PYTHON, "-u", TTS_SERVER, "--port", "8892",
                     "--model", "Qwen3-TTS-12Hz-0.6B-CustomVoice"],
            cwd=os.path.join(MODEL_ROOT, "scripts"),
            port=8892,
            display_name="文字转语音 · 0.6B",
            category="文字转语音",
            group="tts",
            serves="Qwen3-TTS-12Hz-0.6B-CustomVoice",
        ),
        "snowluma": ModelSpec(
            key="snowluma",
            name="SnowLuma2",
            command=[SNOWLUMA_NODE, "index.mjs"],
            cwd=os.path.join(MODEL_ROOT, "SnowLuma2", "app"),
            port=5099,
            display_name="QQ 桥接 · SnowLuma",
            category=BRIDGE,
            is_bridge=True,
            hide_window=True,
        ),
    }


# ---------------------------------------------------------------- 配置读写

_SPEC_FIELDS = ("name", "command", "cwd", "port", "env",
                "display_name", "category", "group", "serves",
                "hide_window", "webui_password", "is_bridge", "runner",
                "conflicts")


def normalize_conflicts(value) -> list:
    """把配置里的 conflicts 归一化成去重后的 key 列表。"""
    if isinstance(value, str):
        raw = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        return []
    out = []
    for item in raw:
        key = str(item).strip()
        if key and key not in out:
            out.append(key)
    return out


def specs_conflict(a: "ModelSpec", b: "ModelSpec") -> bool:
    """双向判断两张卡片是否存在跨组资源冲突。"""
    if a is None or b is None or a.key == b.key:
        return False
    return links.incompatible(a,b)


def specs_from_catalog() -> dict:
    """v4 Step 1：优先用 catalog/*.yaml|*.json 当「出厂定义」。

    读不到（目录不存在 / 没有 pyyaml / 全部解析失败）就返回空 dict，
    由 load_config() 回落到代码内置的 default_specs()——这就是双写兼容：
    老机器没 catalog 目录时行为与 v3 完全一致，不会因为这次改动启动不起来。
    """
    try:
        import catalog_loader  # 与主程序同目录，PyInstaller 下同样可 import
    except Exception as exc:  # 理论上不会发生，防御性兜底
        print(f"[catalog] 加载模块失败：{exc}")
        return {}

    try:
        if not PERSONAL:return {}
        raw = catalog_loader.load_catalog(MODEL_ROOT)
    except Exception as exc:
        print(f"[catalog] 读取失败：{exc}")
        return {}

    specs = {}
    for key, fields in raw.items():
        try:
            specs[key] = ModelSpec(key=key, **fields)
        except TypeError as exc:
            print(f"[catalog] 跳过 {key}：字段不匹配（{exc}）")
    return specs


_previous_file=None
def load_config() -> dict:
    """读出配置；老配置缺 category/display_name 的自动补猜。

    出厂定义的来源（按优先级）：catalog/*.yaml|*.json → default_specs()。
    manager_config.json 永远只是「用户覆盖层」，写回目标也不变。
    """
    global _previous_file
    _previous_file=None
    specs = specs_from_catalog()
    if not specs and PERSONAL:
        specs = default_specs()
    if not os.path.isfile(CONFIG_FILE):
        return specs
    try:
        with open(CONFIG_FILE, "rb") as f:
            _previous_file=f.read()
        raw=json.loads(_previous_file.decode("utf-8-sig"))
        if not isinstance(raw,dict) or not isinstance(raw.get('models',{}),dict):
            raise ValueError('配置格式错误')
    except Exception:
        return specs

    saved = raw.get("models") or {}
    for key, item in saved.items():
        if not isinstance(item, dict):
            continue
        spec = specs.get(key) or ModelSpec(key=key, name=item.get("name", key), command=[])
        for f_name in _SPEC_FIELDS:
            if f_name in item and (item[f_name] not in (None,"") or f_name in ("port","cwd","webui_password")):
                value = item[f_name]
                if f_name in ('cwd','webui_password') and value is None:value=''
                if f_name=='port' and value=='':value=None
                if f_name == "conflicts":
                    value = normalize_conflicts(value)
                setattr(spec, f_name, value)
        # 老配置没有 category → 按名字猜
        if not spec.category:
            spec.category = guess_category(spec.name)
        if not spec.display_name:
            spec.display_name = guess_alias(spec.name)
        specs[key] = spec

    # 老配置里 command[0] 存的是当时那台机器的绝对路径（可能指向 SurfCore）。
    # 这里统一改写成「当前可用的 llama-server」，换机器/换目录都不会失效。
    for spec in specs.values():
        cmd = list(spec.command or [])
        if cmd and os.path.basename(str(cmd[0])).lower() == "llama-server.exe":
            if str(cmd[0]) != LLAMA_SERVER:
                cmd[0] = LLAMA_SERVER
                spec.command = cmd
        # 桥接程序在旧版本里被归到「未分类」，现在有独立页签了，自动迁过去
        if getattr(spec, "is_bridge", False) and spec.category == UNCATEGORIZED:
            spec.category = BRIDGE
        # 「桥接」只由分类决定，读到老数据时也对齐一次，避免卡片出现不该有的按钮
        spec.is_bridge = (spec.final_category() in SERVICE_CATS)
    return specs


def save_config(specs: dict) -> None:
    global _previous_file
    specs={k:v for k,v in specs.items() if not k.startswith(('ls_',components.PREFIX))}
    models={key:{k:v for k,v in asdict(spec).items() if k!='key'} for key,spec in specs.items()}
    _previous_file=links.atomic_config(CONFIG_FILE,models,MODELS_DIR,_previous_file)


# ---------------------------------------------------------------- 小工具

STATE_STOPPED = "stopped"
STATE_STARTING = "starting"
STATE_RUNNING = "running"
STATE_ERROR = "error"

STATE_TEXT = {
    STATE_STOPPED: "未启动",
    STATE_STARTING: "启动中",
    STATE_RUNNING: "运行中",
    STATE_ERROR: "异常",
}
ERROR_KEYS = ("error", "exception", "traceback", "failed", "失败", "错误",
              "cannot", "not found", "找不到", "拒绝访问", "no such file")
WARN_KEYS = ("warn", "warning", "警告", "deprecated", "retry")


def classify(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ERROR_KEYS):
        return "err"
    if any(k in low for k in WARN_KEYS):
        return "warn"
    return "info"


def smart_decode(raw: bytes) -> str:
    """Windows 上的日志可能是 utf-8 / gbk / cp936（祖传 OEM 代码页）。"""
    for enc in ("utf-8", "gbk", "cp936", "cp1252"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", errors="replace")


def port_open(port: Optional[int], host: str = "127.0.0.1", timeout: float = 0.3) -> bool:
    """能连上就当在监听。
    注意：别用 settimeout + connect_ex ——Windows 下非阻塞 connect 会返回
    WSAEWOULDBLOCK(10035)，明明通了也会被判成 False。create_connection 才靠谱。"""
    if not port:
        return False
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False
    except Exception:
        return False


def port_bindable(port: Optional[int]) -> tuple:
    """真正 bind 一次。
    坑：这里绝对不要设 SO_REUSEADDR ——Windows 上带它就能「抢绑」一个已被占用的
    端口，检测永远返回成功。不带它时被占会报 10048（Address already in use）。"""
    if not port:
        return True, ""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", int(port)))
        return True, ""
    except OSError as exc:
        return False, str(exc)
    finally:
        s.close()


def pid_listening_on(port: Optional[int]) -> Optional[int]:
    """按端口反查监听进程（外部接管时才用得上）。"""
    if not port or psutil is None:
        return None
    try:
        for conn in psutil.net_connections(kind="inet"):
            if conn.status == getattr(psutil, "CONN_LISTEN", "LISTEN")\
                    and conn.laddr and conn.laddr.port == int(port) and conn.pid:
                return conn.pid
    except Exception:
        return None
    return None


def _http_json(url: str, payload: dict, timeout: float = 5.0) -> tuple:
    """POST JSON，返回 (status, 响应文本)。优先 requests，没有就退 urllib。"""
    import json as _json
    body = _json.dumps(payload).encode("utf-8")
    try:
        import requests  # type: ignore
        resp = requests.post(url, json=payload, timeout=timeout)
        return resp.status_code, resp.text[:2000]
    except Exception:
        pass
    import urllib.request
    import urllib.error
    req = urllib.request.Request(url, data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")[:2000]
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")[:2000]
    except Exception as exc:
        return 0, str(exc)


def _save_token_record(key: str, record: dict) -> None:
    """把某个程序拿到的会话写进 webui_tokens.json（给桥接插件读）。"""
    data = {}
    if os.path.isfile(TOKEN_FILE):
        try:
            with open(TOKEN_FILE, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
        except Exception:
            data = {}
    data[key] = record
    try:
        tmp = TOKEN_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, TOKEN_FILE)
    except Exception:
        pass


def webui_login(spec: ModelSpec, log) -> dict:
    """尝试登录 WebUI；返回写盘的那条记录。log 是 runtime._push_log 风格的函数。"""
    port = spec.port
    password = (spec.webui_password or "").strip()
    record = {"key": spec.key, "name": spec.name, "port": port,
              "url": f"http://127.0.0.1:{port}", "ok": False,
              "method": "", "detail": "", "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
    if not password or not port:
        return record

    base = f"http://127.0.0.1:{port}"
    # 等页面起来（桥接程序启动后要几百毫秒才 bind）
    for _ in range(30):
        if port_open(port):
            break
        time.sleep(0.4)

    attempts = []
    for path in WEBUI_LOGIN_PATHS:
        attempts.append((path, {"password": password}))
        attempts.append((path, {"username": "admin", "password": password}))
        attempts.append((path, {"token": password}))

    import json as _json
    for path, payload in attempts:
        status, text = _http_json(base + path, payload)
        if status == 200:
            token = ""
            message = ""
            try:
                obj = _json.loads(text)
                token = (obj.get("token") or obj.get("access_token")
                         or (obj.get("data") or {}).get("token") or "")
                message = str(obj.get("message") or "")
                if obj.get("success") is False:
                    # 接口通了但登录没成（比如密码错），记下来就收手
                    record["detail"] = f"{path} → {message or '登录被拒绝'}"
                    break
            except Exception:
                token = text.strip()[:200]
            record.update({"ok": True, "method": f"POST {path}",
                           "token": token, "cookies": {},
                           # 只记"用了哪种 body 形状"，绝不落盘明文密码
                           "payload_keys": sorted(payload.keys())})
            log("ok", f"WebUI 登录成功：{path}（令牌已写入 webui_tokens.json）")
            _save_token_record(spec.key, record)
            return record
        # 401/403 说明路径存在但密码错；其余多为 404，继续换
        if status in (401, 403):
            reason = ""
            try:
                reason = str(_json.loads(text).get("message") or "")
            except Exception:
                reason = ""
            record["detail"] = f"{path} → HTTP {status}" + (f"（{reason}）" if reason else "")
            break

    if not record["detail"]:
        record["detail"] = "没有命中已知登录接口，已记录端口与 URL，等桥接插件手动接"
    log("warn", f"WebUI 自动登录没成功：{record['detail']}")
    _save_token_record(spec.key, record)
    return record


# ---------------------------------------------------------------- 导入模型

IMPORT_HINTS = [
    (ADAPTER, ("llama_models_shim","llama-models-shim")),
    (BRIDGE, ("snowluma",)),
    ("判断模型", ("laya-multilingual",)),
    ("检索模型", ("embedding", "bge-m3", "gte", "e5", "m3e", "text2vec")),
    ("排序模型", ("reranker", "rerank", "bce-reranker", "cross-encoder")),
    ("文字转语音", ("tts", "vits", "sovits", "cosyvoice", "qwen3-tts", "speech")),
    ("语音转文字", ("whisper", "asr", "sensevoice", "paraformer")),
    ("对话模型", ("llm", "qwen", "chatglm", "llama", "mistral", "deepseek")),
    ("生图模型", ("sd", "stable-diffusion", "flux", "sdxl", "kolors", "checkpoint")),
]


def sniff_model_category(paths: list) -> tuple:
    """按文件名/所在目录名猜分类与端口；返回 (category, port, 命中的关键字)。"""
    # 目录名也算进去：很多包是 model/xxx.safetensors，特征在父目录上
    parts = []
    for p in paths[:400]:
        low = str(p).lower().replace("\\", "/")
        parts.append(os.path.basename(low))
        parts.append(os.path.basename(os.path.dirname(low)))
    joined = " ".join(parts)
    for category, keys in IMPORT_HINTS:
        for kw in keys:
            if kw in joined:
                port = {"检索模型": 8891, "排序模型": 8890,
                        "文字转语音": 8892, "语音转文字": 8893,
                        "对话模型": 8900, "生图模型": 8901}.get(category)
                return category, port, kw
    return UNCATEGORIZED, None, ""


def sniff_entry_files(root: str) -> list:
    """在解压目录里找可能的入口：exe / bat / 顶层 py / index.mjs。"""
    found = []
    for base, _dirs, files in os.walk(root):
        depth = base[len(root):].count(os.sep)
        if depth > 1:
            continue
        for f in files:
            low = f.lower()
            if low.endswith((".exe", ".bat", ".cmd")) or low in ("index.mjs", "main.py"):
                found.append(os.path.join(base, f))
    return found[:20]


# ---------------------------------------------------------------- 运行时


class ModelRuntime:
    """面板侧的薄壳：把动作转给 runners 包里的实现。

    v4 Step 2 之后，这里不再自己 Popen/读日志/判状态，只做三件事：
      1. 把 log_queue 适配成 runner 需要的两个回调；
      2. 把 runner 的 state 暴露成面板习惯的属性（proc/adopted/user_stopped）；
      3. 老代码里直接写的 `runtime._port_owner_matches()` / `runtime._push_state()`
         继续可用（转发给 runner），这样 App 那边的接管逻辑一行都不用改。
    """

    def __init__(self, spec: ModelSpec, log_queue: "queue.Queue"):
        self.spec = spec
        self.log_queue = log_queue
        self._runner = None
        if not _HAS_RUNNERS:
            self._init_failed = "runners 包缺失"
            return
        try:
            _runners.set_host(sys.modules[__name__])
            self._runner = _runners.create_runner(spec, self._emit_log, self._emit_state)
        except Exception as exc:
            self._init_failed = str(exc)
            print(f"[panel] 创建 runner 失败（{spec.key}）：{exc}")

    # ---------------------------------------------------------- 回调
    def _emit_log(self, level: str, text: str) -> None:
        self.log_queue.put(("log", self.spec.key, level, text))

    def _emit_state(self, state: str) -> None:
        self.log_queue.put(("state", self.spec.key, state, ""))

    # 老的内部接口（App 里还在用，保持名字与语义）
    def _push_log(self, level: str, text: str) -> None:
        self._emit_log(level, text)

    def _push_state(self, state: str) -> None:
        if self._runner is not None:
            try:
                self._runner.set_state(state, force=True)
                return
            except Exception:
                pass
        self._emit_state(state)

    # ---------------------------------------------------------- 属性转发
    @property
    def state(self) -> str:
        return getattr(self._runner, "state", STATE_STOPPED)

    @property
    def proc(self):
        return getattr(self._runner, "proc", None)

    @proc.setter
    def proc(self, value) -> None:
        if self._runner is not None:
            self._runner.proc = value

    @property
    def adopted(self) -> bool:
        return bool(getattr(self._runner, "adopted", False))

    @adopted.setter
    def adopted(self, value) -> None:
        if self._runner is not None:
            self._runner.adopted = bool(value)

    @property
    def user_stopped(self) -> bool:
        return bool(getattr(self._runner, "user_stopped", False))

    @user_stopped.setter
    def user_stopped(self, value) -> None:
        if self._runner is not None:
            self._runner.user_stopped = bool(value)

    # ---------------------------------------------------------- 动作转发
    def usage(self):
        """资源占用（RAM/VRAM）转发给 runner；runner 不支持则 None。"""
        if self._runner is None:
            return None
        try:
            gate=getattr(self,'gate',None)
            if gate:return gate.backend.usage() if gate.ready and gate.alive() else None
            return self._runner.usage()
        except Exception:
            return None

    def _require(self) -> bool:
        if self._runner is None:
            reason = getattr(self, "_init_failed", "runner 未就绪")
            self._emit_log("err", f"无法启动：{reason}")
            self._emit_state(STATE_ERROR)
            return False
        return True

    def start(self) -> None:
        if self._require():
            try:
                self._runner.start()
            except Exception as exc:
                self._emit_log("err", f"启动异常：{exc}")
                self._emit_state(STATE_ERROR)

    def stop(self) -> None:
        if getattr(self,'gate',None):return self.gate.close()
        if self._require():
            try:
                self._runner.stop()
            except Exception as exc:
                self._emit_log("err", f"停止异常：{exc}")

    def compute_state(self) -> str:
        if self._runner is None:
            return STATE_STOPPED
        try:
            if getattr(self,'gate',None):return STATE_RUNNING
            return self._runner.compute_state()
        except Exception as exc:
            self._emit_log("err", f"状态判定异常：{exc}")
            return STATE_ERROR

    def memory_mb(self):
        if self._runner is None:
            return None
        try:
            return self._runner.memory_mb()
        except Exception:
            return None

    def _port_owner_matches(self) -> bool:
        if self._runner is None:
            return False
        try:
            return self._runner.port_owner_matches()
        except Exception:
            return False



class WorkspacePage(tk.Frame):
    """Ordinary child of the root, never a Toplevel and never an input grab."""
    def __init__(self, app, title):
        super().__init__(app, bg=P.BASE, borderwidth=0, highlightthickness=0)
        self.app=app
        self.heading=title
        self._timers=set()
        self._disposed=False

    @property
    def pad(self):
        return 22 if self.app.winfo_width()<1170 else 30

    def later(self,delay,fn):
        def run():
            self._timers.discard(ident)
            if not self._disposed:fn()
        ident=self.after(delay,run)
        self._timers.add(ident)
        return ident

    def destroy(self):
        if self._disposed:return
        self._disposed=True
        for token in self._timers:self.after_cancel(token)
        self._timers.clear()
        super().destroy()

    def hint(self,*args):self.app.hint(*args)
    def hide_hint(self):self.app.hide_hint()
    def can_leave(self):return True

    def back(self,*_):
        self.app.back_to_dashboard()
        return 'break'

    def header(self,c,height):
        mid=height//2
        pad=self.pad
        used=c.label(pad,mid,self.heading,25 if height>=70 else 22,P.MAIN,True)
        origin='运行日志' if self.app.logs_full else display_cat(self.app.current_cat)
        if isinstance(self,ConfigPage):
            c.rect(pad+used+19,mid-8,1,16,0,P.EDGE)
            c.label(pad+used+37,mid,origin,14,P.SUB)
        self.app.guide.button(c,c.w-pad,mid)
        c.button(c.w-pad-220,mid-18,120,36,'back',self.back,'back',
                 '返回日志' if self.app.logs_full else '返回控制台',
                 tip='返回原来的页面  ·  Esc',bg=P.PANEL,edge=P.EDGE,col=P.MAIN,n=16)

class ConfigPage(WorkspacePage):
    """Model editor. Keep the draft local until every tab validates and the write succeeds."""
    def __init__(self, app, spec):
        super().__init__(app,'服务配置' if spec.final_category() in SERVICE_CATS else '模型配置')
        self.spec=spec
        self.page = 0
        self.expanded = False
        self.picker = None
        self.message = ''
        self.invalid = None
        self.hero_size = None
        self.feedback = None
        self.reveal = False
        self.hero_icon = Image.open(os.path.join(os.path.dirname(__file__),'linshu.ico')).convert('RGBA')
        self.canvas = Surface(self,P.BASE,self.render)
        self.canvas.pack(expand=True,fill='both')
        self.alias = tk.StringVar(self,spec.final_alias())
        self.v_category = tk.StringVar(self,spec.final_category())
        self.cwd = tk.StringVar(self,spec.cwd or '')
        self.port = tk.StringVar(self,str(spec.port or ''))
        self.secret = tk.StringVar(self,spec.webui_password or '')
        self.v_hide = tk.BooleanVar(self,spec.hide_window)
        self.variables = (self.alias,self.v_category,self.cwd,self.port,self.v_hide,self.secret)
        self.cmd_default = subprocess.list2cmdline(spec.command)
        self.e_alias = self.entry(self.alias)
        self.e_port = self.entry(self.port,True)
        if spec.key in links.PORTS:
            self.e_port.configure(state='readonly',readonlybackground=P.FIELD)
        self.e_cwd = self.entry(self.cwd,True)
        self.e_cmd = self.editor(self.cmd_default)
        self.e_pwd = self.entry(self.secret,True)
        self.e_pwd.configure(show='●')
        self.t_env = self.editor(json.dumps(spec.env or {},indent=2,ensure_ascii=False))
        self.controls = [self.e_alias,self.e_port,self.e_cwd,self.e_cmd,self.e_pwd,self.t_env]
        self.baseline = self.snapshot()
        for var in self.variables:
            var.trace_add('write',self.changed)
        self.bind('<Configure>',self.reposition,add='+')

    def can_leave(self):
        self.dismiss()
        if self.snapshot()==self.baseline:return True
        return messagebox.askyesno('放弃更改','当前配置有未保存的更改。放弃这些更改并离开？',
                                   default='no',parent=self.app)

    def hide_hint(self):
        pass  # Surface hover text is drawn directly inside this window.

    def hint(self,*args):
        self.canvas.schedule()

    def entry(self,var,mono=False):
        widget = tk.Entry(self,bd=0,relief='flat',highlightthickness=0,fg=P.MAIN,
                          textvariable=var,insertbackground=P.ACCENT,selectbackground=P.SELECT,
                          selectforeground='white',bg=P.FIELD,
                          font=font(MONO if mono else CJK,15 if mono else 14,False))
        self.attach(widget)
        return widget

    def editor(self,value):
        widget = tk.Text(self,bd=0,padx=0,pady=0,highlightthickness=0,wrap='word',
                         spacing1=2,spacing2=4,spacing3=2,undo=True,autoseparators=True,
                         bg=P.FIELD,fg=P.MAIN,selectforeground='white',selectbackground=P.SELECT,
                         insertbackground=P.ACCENT,font=font(MONO,15,False),maxundo=75)
        widget.insert('1.0',value)
        widget.edit_reset()
        widget.edit_modified(False)
        widget.bind('<<Modified>>',self.edited)
        widget.bind('<Control-a>',lambda e:self.select_all(widget))
        widget.bind('<Tab>',lambda e:self.next_widget(widget))
        smooth_text(widget)
        widget.tag_configure('option',foreground=P.ACCENT)
        widget.tag_configure('literal',foreground=P.BLUE)
        self.attach(widget)
        return widget

    def attach(self,widget):
        for event in ('<FocusIn>','<FocusOut>'):
            widget.bind(event,self.canvas.schedule)
        widget.bind('<Control-Tab>',self.flip)
        widget.bind('<Control-s>',self._save)
        widget.bind('<Control-e>',self.expand)
        widget.bind('<Button-3>',self.edit_menu)

    def edit_menu(self,e):
        w = e.widget
        w.focus_set()
        pop = tk.Menu(self,tearoff=False,font=font(CJK,13,False))
        for name,action in [('剪切','Cut'),('复制','Copy'),('粘贴','Paste')]:
            pop.add_command(label=name,command=partial(w.event_generate,'<<'+action+'>>'))
        pop.add_separator()
        pop.add_command(label='全选',command=partial(self.select_all,w))
        try:
            pop.tk_popup(e.x_root,e.y_root)
        finally:
            pop.grab_release()
            pop.destroy()

    def select_all(self,w):
        if isinstance(w,tk.Text):
            w.tag_add('sel','1.0','end-1c')
        else:
            w.selection_range(0,'end')
        return 'break'

    def next_widget(self,w):
        w.tk_focusNext().focus_set()
        return 'break'

    def snapshot(self):
        return tuple(v.get() for v in self.variables)+(self.e_cmd.get('1.0','end-1c'),self.t_env.get('1.0','end-1c'))

    def edited(self,e):
        if e.widget.edit_modified():
            e.widget.edit_modified(False)
            self.changed()

    def changed(self,*_):
        self.message = ''
        self.invalid = None
        self.canvas.schedule()

    def switch(self,page):
        self.dismiss()
        self.expanded = False
        self.page = page
        self.reveal = False
        self.e_pwd.configure(show='●')
        self.canvas.focus_set()
        self.canvas.schedule()

    def flip(self,e):
        self.switch(1-self.page)
        return 'break'

    def close(self,*_):
        if self.picker:
            self.dismiss()
            return 'break'
        if self.expanded:
            return self.expand()
        return self.back()

    def reset(self):
        if not messagebox.askyesno('还原更改','将两个页面恢复到打开时的配置？',parent=self.app):
            return
        for v,value in zip(self.variables,self.baseline):
            v.set(value)
        for widget,value in zip((self.e_cmd,self.t_env),self.baseline[-2:]):
            widget.replace('1.0','end-1c',value)
            widget.edit_reset()
        self.changed()

    def notice(self,msg,color=None):
        if color is None:color=P.ACCENT
        if self.feedback:
            self.after_cancel(self.feedback)
            self._timers.discard(self.feedback)
        self.message,self.message_color = msg,color
        self.feedback = self.later(2200,self.clear_feedback)
        self.canvas.schedule()

    def clear_feedback(self):
        self.feedback = None
        if self.invalid is None:
            self.message = ''
        self.canvas.schedule()

    def error(self,msg,widget,page):
        self.switch(page)
        self.invalid = widget
        self.message,self.message_color = msg,P.RED
        if widget is not None:
            self.later(30,widget.focus_set)
        return 'break'

    def expand(self,*_):
        if self.page==0:
            self.dismiss()
            self.expanded = not self.expanded
            self.e_cmd.place_forget()
            self.canvas.schedule()
            self.later(35,self.e_cmd.focus_set)
            self.later(65,self.canvas.schedule)
        return 'break'

    def outside(self,event):
        if self.picker and event.widget!=self.picker:
            if event.widget is self.canvas and self.canvas.pressed=='category':
                self.canvas.pressed = None
            self.dismiss()

    def reposition(self,event):
        if event.widget is self and self.picker:
            self.dismiss()

    def dismiss(self):
        if self.picker:
            if self.picker.pending:
                self.picker.after_cancel(self.picker.pending)
            self.picker.destroy()
            self.picker = None
            self.canvas.focus_set()

    def choose(self,x,y,width):
        self.dismiss()
        row = min(35,max(23,(self.winfo_height()-y-18)//len(CATEGORIES)))
        self.picker = Surface(self,P.PANEL,self.draw_choices)
        self.choice_row = row
        self.choice_cursor = CATEGORIES.index(self.v_category.get())
        self.picker.place(x=x,y=y+3,width=width,height=row*len(CATEGORIES)+10)
        self.tk.call('raise',self.picker._w)
        self.picker.focus_set()
        self.picker.bind('<Down>',lambda e:self.step_choice(1))
        self.picker.bind('<Up>',lambda e:self.step_choice(-1))
        self.picker.bind('<Return>',lambda e:self.pick(CATEGORIES[self.choice_cursor]))

    def step_choice(self,direction):
        self.choice_cursor = (self.choice_cursor+direction)%len(CATEGORIES)
        self.picker.active = None
        self.picker.schedule()
        return 'break'

    def pick(self,value):
        self.v_category.set(value)
        self.dismiss()
        return 'break'

    def draw_choices(self,c):
        c.create_rectangle(0,0,c.w-1,c.h-1,outline=P.EDGE)
        for i,value in enumerate(CATEGORIES):
            y = 5+i*self.choice_row
            selected = value==self.v_category.get()
            if value==c.active or (c.active is None and self.choice_cursor==i):
                c.rect(5,y,c.w-10,self.choice_row,6,P.TINT)
            c.hit(5,y,c.w-10,self.choice_row,value,partial(self.pick,value))
            cy = y+self.choice_row//2
            c.icon(23,cy,ART[value][0],ART[value][1],17)
            c.label(42,cy,display_cat(value),13,P.ACCENT if selected else P.MAIN)
            hint='辅助服务' if value in SERVICE_CATS else LABELS[value][1]
            c.label(c.w-43,cy,hint,11,P.DIM,False,'e',limit=c.w-148)
            if selected:
                c.icon(c.w-24,cy,'check',P.ACCENT,16)

    def browse(self):
        directory = self.cwd.get().strip()
        selected = filedialog.askdirectory(parent=self.app,title='选择工作目录',mustexist=True,
                                            initialdir=directory if os.path.isdir(directory) else MODEL_ROOT)
        if selected:
            self.cwd.set(os.path.normpath(selected))
            self.e_cwd.xview_moveto(1)

    def port_number(self):
        s = self.port.get().strip()
        if re.fullmatch('[0-9]{1,5}',s) and 1<=int(s)<=65535:
            return int(s)
        return None

    def address(self):
        from dataclasses import replace
        return replace(self.spec,port=self.port_number()).base_url()

    def copy(self,value,name):
        if not value:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(value)
            self.notice(name+'已复制')
        except tk.TclError:
            self.notice('剪贴板暂时不可用',P.SUN)

    def toggle_password(self):
        self.reveal = not self.reveal
        self.e_pwd.configure(show='' if self.reveal else '●')
        self.canvas.schedule()

    def parse_env(self):
        raw = self.t_env.get('1.0','end-1c').strip() or '{}'
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as exc:
            self.t_env.mark_set('insert',f'{exc.lineno}.{exc.colno-1}')
            self.t_env.see('insert')
            raise ValueError(f'JSON 格式错误：第 {exc.lineno} 行，第 {exc.colno} 列。') from exc
        if not isinstance(obj,dict):
            raise ValueError('环境变量应为 JSON 对象，例如 {"LANG": "zh_CN"}。')
        return obj

    def prettify(self):
        try:
            value = json.dumps(self.parse_env(),ensure_ascii=False,indent=2)
        except ValueError as exc:
            return self.error(str(exc),self.t_env,1)
        self.t_env.replace('1.0','end-1c',value)
        self.later(1,lambda:self.notice('已格式化 JSON'))

    @staticmethod
    def parse_command(command):
        # Use the Windows quoting rules, including quoted paths and escaped quotes.
        if not command or '\x00' in command:
            raise ValueError('请填写有效的启动命令。')
        in_quote = False
        escapes = 0
        for ch in command:
            if ch=='"' and escapes%2==0:
                in_quote = not in_quote
            escapes = escapes+1 if ch=='\\' else 0
        if in_quote:
            raise ValueError('启动命令中有未闭合的双引号。')
        split = ctypes.windll.shell32.CommandLineToArgvW
        split.argtypes = (ctypes.c_wchar_p,ctypes.POINTER(ctypes.c_int))
        split.restype = ctypes.POINTER(ctypes.c_wchar_p)
        count = ctypes.c_int()
        args = split(command.replace('\r',' ').replace('\n',' '),ctypes.byref(count))
        if not args:
            raise ValueError('无法解析启动命令。')
        try:
            values = list(args[:count.value])
        finally:
            ctypes.windll.kernel32.LocalFree(ctypes.cast(args,ctypes.c_void_p))
        if not values or not values[0]:
            raise ValueError('请填写启动程序的路径。')
        return values

    def _save(self,*_):
        from dataclasses import replace
        if self.snapshot()==self.baseline:
            self.app.back_to_dashboard(force=True)
            return 'break'
        port = self.port_number()
        if self.port.get().strip() and not port:
            return self.error('端口应为 1 至 65535 的整数，也可以留空。',self.e_port,0)
        raw = self.e_cmd.get('1.0','end-1c').strip()
        try:
            command = list(self.spec.command) if raw==self.cmd_default else self.parse_command(raw)
        except ValueError as exc:
            return self.error(str(exc),self.e_cmd,0)
        try:
            env = self.parse_env()
        except ValueError as exc:
            return self.error(str(exc),self.t_env,1)
        cat = self.v_category.get()
        if cat!=BRIDGE and self.spec.webui_password:
            if not messagebox.askyesno('更改分类','改为非桥接分类后，将清除已保存的 WebUI 凭据。确认保存？',parent=self.app):
                return 'break'
        changed = replace(self.spec,display_name=self.alias.get().strip() or guess_alias(self.spec.name),
                          category=cat,port=port,cwd=self.cwd.get().strip(),command=command,env=env,
                          hide_window=self.v_hide.get(),is_bridge=cat in SERVICE_CATS,
                          webui_password=self.secret.get().strip() if cat==BRIDGE else '')
        if self.app.manager.busy:
            return self.error('操作尚未完成，请稍后保存。',None,self.page)
        rt=self.app.runtimes[changed.key]
        if self.app.manager.active(rt) and any(getattr(changed,f)!=getattr(self.spec,f)
                for f in ('port','env','cwd','command','webui_password','hide_window')):
            return self.error('服务运行期间仅可修改名称和分类，请先停止服务。',None,self.page)
        reason=links.validate(changed,self.app.specs,False)
        if reason:
            return self.error(reason,self.e_cmd,0)
        try:
            save_config({**self.app.specs,changed.key:changed})
        except Exception as exc:
            return self.error('未保存：'+str(exc),None,self.page)
        self.app.rebuild()
        self.app.log('ok',f'配置已保存：{changed.name}（{cat}）',changed.key)
        self.app.back_to_dashboard(force=True)
        self.app.toast('已保存  ·  '+changed.name)
        return 'break'

    def highlight(self,widget):
        text = widget.get('1.0','end-1c')
        if getattr(widget,'highlight_cache',None)==text:
            return
        widget.highlight_cache = text
        for tag in ['option','literal']:
            widget.tag_remove(tag,'1.0','end')
        if widget is self.e_cmd:
            pattern = r'(?P<option>(?<!\S)--?[A-Za-z][\w-]*)|(?P<literal>(?<!\S)[0-9][.0-9]*\b)'
        else:
            pattern = r'(?P<option>"(?:\\.|[^"\\])*"\s*(?=:))|(?P<literal>"(?:\\.|[^"\\])*")'
        for part in re.finditer(pattern,text[:24000]):
            widget.tag_add(part.lastgroup,f'1.0+{part.start()}c',f'1.0+{part.end()}c')
        widget.tag_raise('sel')

    def field(self,c,widget,x,y,w,h,indent=12,reserve=12):
        focus = self.focus_get()==widget
        edge = P.RED if self.invalid is widget else P.ACCENT if focus else P.EDGE
        c.rect(x,y,w,h,9,P.FIELD,edge)
        c.hit(x,y,w,h,str(widget),widget.focus_set)
        if isinstance(widget,tk.Text):
            self.highlight(widget)
            pad = 10 if h>75 else 5
            widget.place(x=x+indent,y=y+pad,width=w-indent-reserve,height=h-2*pad)
        else:
            widget.place(x=x+indent,y=y+(h-25)//2,width=w-indent-reserve,height=25)
        self.shown.add(widget)

    def section(self,c,x,y,title,icon,color=None):
        if color is None:color=P.ACCENT
        c.icon(x+10,y,icon,color,20)
        c.label(x+30,y,title,16,P.MAIN,True)

    def render(self,c):
        w,h = c.w,c.h
        self.shown = set()
        short = h<765
        pad = self.pad
        top=56 if h<680 else 64 if short else 79
        self.header(c,top)
        banner=max(64,min(116,round((h-610)*.19+64)))
        hero=top+banner
        if self.hero_size!=(w-2*pad,banner,short):
            self.hero_size = (w-2*pad,banner,short)
            self.background = fit_bg(self.app._art,w-2*pad,banner,15)
            self.logo = ui_lifetime.Photo(self.hero_icon.resize((44,44) if short else (58,58),Image.Resampling.LANCZOS))
        c.pic(pad,top,self.background,'nw')
        cy = top+banner//2
        x=pad+(17 if short else 24)
        c.pic(x+self.logo.width()//2,cy,self.logo)
        tx = x+self.logo.width()+16
        cat = self.v_category.get()
        self.display_state = self.app.runtimes[self.spec.key].state
        status,color,_ = STYLES.get(self.display_state,STYLES[STATE_STOPPED])
        engine = {'openai-compat':'OpenAI 兼容','http-bridge':'HTTP 桥接'}.get(self.spec.runner,'本地进程')
        c.label(tx,cy-13,self.spec.name,21 if short else 24,P.MAIN,False,'w',SB,w-pad-tx-min(315,w*.27))
        c.icon(tx+8,cy+16,ART[cat][0],ART[cat][1],16)
        a = c.label(tx+22,cy+16,display_cat(cat),13,P.SUB)
        b = c.label(tx+22+a,cy+16,'    /    '+engine,13,P.SUB)
        sx = tx+22+a+b+22
        c.create_oval(sx-3,cy+13,sx+3,cy+19,fill=color,width=0)
        c.label(sx+9,cy+16,status,13,color if self.display_state!=STATE_STOPPED else P.SUB)
        dirty = self.snapshot()!=self.baseline
        ty = hero+(21 if short else 26)
        line_y = ty+(20 if short else 24)
        c.rect(pad,line_y,w-2*pad,1,0,P.LINE)
        for i,(name,icon) in enumerate([('常规配置','edit'),('高级选项','chip')]):
            left = pad+i*128
            col = P.ACCENT if i==self.page else P.MAIN if c.active==name else P.SUB
            c.icon(left+12,ty,icon,col,18)
            c.label(left+31,ty,name,14,col,i==self.page)
            c.hit(left,hero,100,line_y-hero,name,partial(self.switch,i))
            if i==self.page:
                c.rect(left,line_y-1,94,3,1,P.ACCENT)
        if dirty:
            c.button(w-pad-102,ty-15,102,30,'reset',self.reset,'restart','还原更改',n=15)
        start = line_y+(11 if short else 17)
        foot = h-(59 if short else 74)
        stop = foot-(10 if short else 16)
        if self.page:
            self.advanced(c,pad,start,w-pad,stop,short)
        else:
            self.general(c,pad,start,w-pad,stop,short)
        for widget in self.controls:
            if widget not in self.shown:
                widget.place_forget()
        c.rect(pad,foot,w-2*pad,1,0,P.LINE)
        fy = (foot+h)//2
        if self.message:
            c.label(pad,fy,self.message,13,self.message_color,limit=w-2*pad-246)
        else:
            if dirty:
                c.create_oval(pad,fy-3,pad+7,fy+4,fill=P.SUN,width=0)
                c.label(pad+16,fy,'有未保存的更改',13,P.SUN)
            else:
                c.icon(pad+8,fy,'shield',P.DIM,17)
                c.label(pad+24,fy,'保存配置不会重启当前服务',13,P.DIM)
        c.button(w-pad-228,fy-19,94,38,'cancel',self.back,None,'取消',bg=P.PANEL,edge=P.EDGE,col=P.MAIN,sz=14)
        c.button(w-pad-122,fy-19,122,38,'save',self._save,'check','保存配置',
                 bg=P.ACCENT,hover=P.ACTIVE,col=P.INK,bold=True,sz=14)

    def general(self,c,left,start,right,bottom,short):
        width = right-left
        x,end = left+20,right-20
        margin = 12 if short else 16
        height = bottom-start
        # Two panels share the available height. The command editor takes extra space.
        compact = height<479
        fh = 33 if compact else 40
        first = 181 if compact else 211
        y = start
        if self.expanded:
            c.rect(left,y,width,height,14,P.PANEL,P.LINE)
            self.section(c,x,y+29,'启动命令','log',P.BLUE)
            c.button(end-197,y+14,94,30,'copycmd',lambda:self.copy(self.e_cmd.get('1.0','end-1c'),'命令'),
                     'copy','复制命令',n=15,sz=12)
            c.button(end-99,y+14,99,30,'expand',self.expand,'up','收起编辑',n=16,sz=13,bg=P.TINT,col=P.ACCENT)
            self.field(c,self.e_cmd,x,y+57,end-x,height-107,14)
            c.label(x,bottom-25,'自动折行不会改动实际命令。按 Esc 返回常规配置。',13,P.DIM)
            return
        c.rect(left,y,width,first,14,P.PANEL,P.LINE)
        self.section(c,x,y+(21 if compact else 26),'基本信息','cube')
        mid = x+int((end-x)*.57)
        gap = 18
        lab = y+(48 if compact else 55)
        box = lab+(15 if compact else 19)
        c.label(x,lab,'中文别名',13,P.SUB)
        c.label(mid,lab,'服务分类' if self.v_category.get() in SERVICE_CATS else '模型分类',13,P.SUB)
        self.field(c,self.e_alias,x,box,mid-x-gap,fh)
        c.rect(mid,box,end-mid,fh,9,P.FIELD,P.ACCENT_EDGE if c.active=='category' else P.EDGE)
        cat = self.v_category.get()
        c.icon(mid+23,box+fh//2,ART[cat][0],ART[cat][1],18)
        c.label(mid+40,box+fh//2,display_cat(cat),14,P.MAIN)
        c.icon(end-21,box+fh//2,'down',P.SUB,17)
        c.hit(mid,box,end-mid,fh,'category',partial(self.choose,mid,box+fh,end-mid))
        lab = box+fh+(19 if compact else 23)
        box = lab+(15 if compact else 19)
        split = x+int((end-x)*.30)
        c.label(x,lab,'监听端口',13,P.SUB)
        c.label(x+66,lab,'已锁定' if self.spec.key in links.PORTS else '留空不监听',12,P.ACCENT if self.spec.key in links.PORTS else P.DIM)
        c.label(split,lab,'服务地址',13,P.SUB)
        self.field(c,self.e_port,x,box,split-x-gap,fh)
        url = self.address()
        bad = not url and self.port.get().strip()
        c.rect(split,box,end-split,fh,9,P.TINT if url else P.FIELD,P.ACCENT_EDGE if url else P.EDGE)
        c.icon(split+23,box+fh//2,'link',P.ACCENT if url else P.DIM,18)
        c.label(split+42,box+fh//2,url or ('端口范围为 1–65535' if bad else '未设置监听端口'),15 if url else 13,
                P.ACCENT if url else P.RED if bad else P.DIM,False,'w',MONO if url else CJK)
        if url:
            c.hit(split,box,end-split,fh,'address',partial(self.copy,url,'地址'))
            c.button(end-83,box+(fh-28)//2,76,28,'copyurl',partial(self.copy,url,'地址'),'copy','复制',col=P.ACCENT,hover=P.TINT_HOVER,n=16)
        y += first+margin
        c.rect(left,y,width,bottom-y,14,P.PANEL,P.LINE)
        cy = y+(21 if compact else 26)
        self.section(c,x,cy,'启动设置','log',P.BLUE)
        c.label(end-52,cy,'隐藏命令行窗口',13,P.SUB,False,'e')
        enabled = self.v_hide.get()
        c.rect(end-40,cy-11,40,22,11,P.ACCENT if enabled else P.TOGGLE)
        knob = end-12 if enabled else end-28
        c.rect(knob-8,cy-8,16,16,8,P.INK if enabled else P.MAIN)
        c.hit(end-162,cy-16,162,32,'toggle',lambda:self.v_hide.set(not self.v_hide.get()))
        lab = cy+(26 if compact else 32)
        box = lab+(15 if compact else 19)
        c.label(x,lab,'工作目录',13,P.SUB)
        self.field(c,self.e_cwd,x,box,end-x-100,fh)
        c.button(end-90,box,90,fh,'browse',self.browse,'folder','浏览',bg=P.NEUTRAL,hover=P.HOVER,edge=P.EDGE,col=P.MAIN)
        lab = box+fh+(19 if compact else 24)
        c.label(x,lab,'启动命令',13,P.SUB)
        c.button(end-195,lab-13,94,26,'copycmd',lambda:self.copy(self.e_cmd.get('1.0','end-1c'),'命令'),
                 'copy','复制命令',n=15,sz=12)
        c.button(end-96,lab-13,96,26,'expand',self.expand,'down','展开编辑',n=16,sz=12,col=P.ACCENT,hover=P.TINT)
        top = lab+(15 if compact else 19)
        self.field(c,self.e_cmd,x,top,end-x,max(35,bottom-top-(11 if compact else 17)),14)

    def advanced(self,c,left,start,right,bottom,short):
        x,end = left+20,right-20
        if self.v_category.get()==BRIDGE:
            c.rect(left,start,right-left,116,14,P.PANEL,P.LINE)
            self.section(c,x,start+26,'桥接验证','shield')
            c.label(x+120,start+26,'WebUI 密码或令牌，留空不自动登录',13,P.DIM)
            self.field(c,self.e_pwd,x,start+54,end-x-95,41)
            c.button(end-84,start+54,84,41,'reveal',self.toggle_password,None,'隐藏' if self.reveal else '显示',bg=P.HOVER,col=P.MAIN)
            start += 130
        c.rect(left,start,right-left,bottom-start,14,P.PANEL,P.LINE)
        self.section(c,x,start+28,'环境变量','chip')
        c.rect(x+110,start+17,52,23,6,P.TINT)
        c.label(x+136,start+28,'JSON',12,P.ACCENT,False,'center',SB)
        c.button(end-124,start+12,124,32,'format',self.prettify,'list','格式化 JSON',bg=P.HOVER,col=P.MAIN,n=16)
        c.label(x,start+63,'仅对该服务启动的进程生效。无需额外变量时保留空对象 {}。',13,P.SUB)
        self.field(c,self.t_env,x,start+89,end-x,bottom-start-108,14)




def exit_on_close(root):
    path=Path(root)/'linshu_window.json'
    try:
        if path.stat().st_size>4096:return False
        return json.loads(path.read_bytes()).get('exit_on_close') is True
    except (OSError,ValueError,AttributeError,RecursionError):
        return False


class SettingsPage(WorkspacePage):
    """Appearance persists separately; view mode and log autoscroll remain session-only."""
    def __init__(self,app):
        super().__init__(app,'设置')
        self.updates=updates.Updates(self)
        self.browser_picker=browser_links.Picker(self)
        self.transition=None
        self.frame_colors=(P.BASE,P.MAIN,P.LINE)
        self.previews={}
        self.top=Sheet(self,P.BASE,self.draw_title)
        self.canvas=Sheet(self,P.BASE,self.render)
        self.canvas.unit=72
        self.top.bind('<MouseWheel>',self.canvas.wheel)
        self.bind('<Configure>',self.arrange)
        self.locations=[
            ('数据根目录',MODEL_ROOT,'模型、运行环境和输出文件的总目录'),
            ('模型存储目录',str(app.library.store),'新下载或解压的模型及权重'),
            ('运行环境目录',str(app.library.engines.home),'智能导入的独立推理环境'),
            ('作品保存位置',os.path.join(MODEL_ROOT,'out'),'合成语音、样音和其他输出文件'),
        ]

    def transition_to(self,accent_only):
        """Retarget a single animation, even on fast consecutive selections."""
        if self.transition:
            self.after_cancel(self.transition)
        surfaces=(self.app.nav,self.top,self.canvas)
        for surface in surfaces:
            surface.draw(fade=True)
        source=self.frame_colors
        target=P.BASE,P.MAIN,P.LINE
        duration=.145 if accent_only else .215
        start=time.perf_counter()
        def paint():
            tick=time.perf_counter()
            t=ease(min(1.,(tick-start)/duration))
            for surface in surfaces:
                surface.blend(t)
            if source!=target:
                self.frame_colors=tuple(mix(a,b,t) for a,b in zip(source,target))
                paint_frame(self.app,self.frame_colors)
            if t<1:
                # Allow Tk to present this frame; drop late frames instead of queuing them.
                remaining=round(1000*(.016-(time.perf_counter()-tick)))
                self.transition=self.after(max(1,remaining),paint)
            else:
                self.transition=None
                self.app.sync_hidden_theme()
        self.transition=self.after(8,paint)

    def destroy(self):
        self.updates.cancel.set()
        if self.transition:
            self.after_cancel(self.transition)
            self.transition=None
            if self.app.nav.winfo_exists():
                self.app.nav.blend(1.)
                paint_frame(self.app)
                self.app.sync_hidden_theme()
        super().destroy()

    def arrange(self,e):
        short=e.height<740
        height=82 if short else 102
        self.top.place(x=0,y=0,width=e.width,height=height)
        self.canvas.place(x=0,y=height,width=e.width,height=max(1,e.height-height))
        self.top.schedule()
        self.canvas.schedule()

    def draw_title(self,c):
        self.header(c,60 if c.h<100 else 76)
        c.button(c.w-self.pad-472,(60 if c.h<100 else 76)//2-16,116,32,'diagnostics',
                 self.app.open_diagnostics,'shield','环境诊断',tip='检查路径、服务和磁盘空间',
                 bg=P.TINT,col=P.ACCENT,n=15)
        lite.mode_button(self.app,c,c.w-self.pad-348,(60 if c.h<100 else 76)//2-16,116)
        c.label(self.pad,c.h-25,'外观、浏览器、软件更新、存储位置与界面偏好。',13,P.SUB)

    def preview_image(self,key,w,h):
        stamp=(key,w,h)
        if stamp not in self.previews:
            if len(self.previews)>=32:self.previews.clear()
            img=themes.preview(self.app._sample,key,w,h)
            mask=Image.new('L',(w*3,h*3))
            draw=ImageDraw.Draw(mask)
            draw.rounded_rectangle((0,0,w*3-1,h*3+36),radius=26,fill=255)
            img.putalpha(mask.resize((w,h),Image.Resampling.LANCZOS))
            self.previews[stamp]=img
        return self.previews[stamp]

    def draw_appearance(self,c,left,y,width,head,card_h,gap,box_h):
        right=left+width
        x,end=left+24,right-24
        c.rect(left,y,width,box_h,15,P.PANEL,P.LINE)
        cy=y+head//2
        self.section(c,x,cy,'外观主题','palette',P.ACCENT,P.TINT)
        c.label(x+135,cy,'仅本次生效，点击重试' if self.app.appearance_error else '切换后自动保存',
                12,P.SUN if self.app.appearance_error else P.DIM)
        c.button(end-105,cy-16,105,32,'theme-reset',partial(self.app.apply_appearance,themes.DEFAULT,'auto'),
                 'restart','恢复默认',tip='恢复松间绿和配套强调色',col=P.SUB,n=15)
        inside=end-x
        label_h=39 if card_h>=108 else 34
        for i,(key,s) in enumerate(themes.THEMES.items()):
            row,col=divmod(i,4)
            tx=x+(inside+gap)*col//4
            tw=x+(inside+gap)*(col+1)//4-gap-tx
            ty=y+head+row*(card_h+gap)
            target='theme-'+key
            selected=P.key==key
            hover=c.active==target
            border=P.ACCENT if selected else P.ACCENT_EDGE if hover else P.EDGE
            c.rect(tx,ty,tw,card_h,11,border)
            # Keep the illustration still as the selection ring crossfades.
            c.rect(tx+1,ty+1,tw-2,card_h-2,10,border if selected else s.base)
            c.rect(tx+2,ty+2,tw-4,card_h-4,9,s.base)
            c.pic(tx+2,ty+2,self.preview_image(key,tw-4,card_h-label_h-2),'nw')
            mid=ty+card_h-label_h//2-1
            c.icon(tx+21,mid,'sun' if s.light else 'moon',s.accent,16)
            c.label(tx+37,mid,s.label,14,s.main,True)
            if selected:
                c.rect(tx+tw-34,mid-10,20,20,10,P.ACCENT)
                c.icon(tx+tw-24,mid,'check',P.INK,15)
            else:
                c.rect(tx+tw-31,mid-8,16,16,8,s.accent if hover else s.base,s.accent if hover else s.dim)
                if hover:c.rect(tx+tw-26,mid-3,6,6,3,s.base)
            c.hit(tx,ty,tw,card_h,target,partial(self.app.apply_appearance,key,P.accent_key))
        divider=y+head+2*(card_h+gap)
        c.rect(x,divider,inside,1,0,P.LINE)
        cy=(divider+y+box_h)//2
        c.label(x,cy-10,'强调色',14,P.MAIN,True)
        c.label(x,cy+13,'用于按钮、开关和选中项',12,P.DIM)
        spacing=43 if inside>850 else 38
        swatches_x=end-8*spacing
        follow=P.accent_key=='auto'
        c.button(swatches_x-122,cy-17,104,34,'accent-auto',partial(self.app.apply_appearance,P.key,'auto'),
                 'check' if follow else None,'跟随主题',bg=P.TINT if follow else P.FIELD,
                 hover=P.TINT_HOVER,edge=P.ACCENT_EDGE if follow else P.LINE,
                 col=P.ACCENT if follow else P.SUB,bold=follow,n=15)
        for j,(key,(label,_,_)) in enumerate(themes.ACCENTS.items()):
            cx=swatches_x+j*spacing+spacing//2
            target='accent-'+key
            color=themes.accent_color(key,P.light)
            chosen=P.accent_key==key
            if chosen or c.active==target:
                c.rect(cx-17,cy-17,34,34,17,P.PANEL,color)
            c.rect(cx-13,cy-13,26,26,13,color)
            if chosen:c.icon(cx,cy,'check',P.INK,17)
            c.hit(cx-18,cy-18,36,36,target,partial(self.app.apply_appearance,P.key,key),label)

    def change_view(self,rows):
        if rows!=self.app.is_list:self.app.view(rows)
        self.canvas.schedule()

    def set_close(self,value):
        path=Path(MODEL_ROOT)/'linshu_window.json'
        try:
            downloads.atomic(path,json.dumps({'exit_on_close':value}).encode())
        except OSError:
            return self.app.toast('关闭方式保存失败，保留原设置。','error')
        self.app.exit_on_close=value
        self.canvas.schedule()
        self.app.toast('点 × 将直接退出林枢' if value else '点 × 将收起到托盘')

    def toggle_follow(self):
        self.app.autoscroll()
        self.canvas.schedule()

    def copy_path(self,path):
        try:
            self.clipboard_clear()
            self.clipboard_append(path)
            self.app.toast('已复制路径  ·  '+path,ms=1600)
        except tk.TclError:
            self.app.toast('剪贴板暂时不可用','error')

    def section(self,c,x,y,title,icon,fg,tint):
        c.rect(x,y-17,34,34,10,tint)
        c.icon(x+17,y,icon,fg,19)
        c.label(x+47,y,title,17,P.MAIN,True)

    def start_compatible(self):
        if self.app.back_to_dashboard():self.app.start_all()

    def render(self,c):
        w,h=c.w,c.h
        pad=self.pad
        left=pad
        right=w-pad
        width=right-left
        x,end=left+24,right-24
        tight=h<730
        row=70 if tight else 78
        gap=14 if tight else 18
        head=63 if tight else 72
        first=head+4*row+5
        second=head+2*row+5
        third=84 if tight else 94
        card_h=99 if tight else 112
        swatch_gap=12 if tight else 14
        appearance_h=head+2*(card_h+swatch_gap)+(66 if tight else 74)
        browser_h=self.browser_picker.height(width)
        total=appearance_h+browser_h+86+110+first+second+third+gap*6+52
        extra=64 if self.app.simple else 0
        c.extent(total+extra)
        y=-c.offset
        if extra:
            actions=[('performance','性能调度','pulse',self.app.open_scheduler),('hardware','检测电脑','chip',self.app.open_hardware),
                     ('logs','全屏日志','log',self.app.full_log),('maintenance','模型管家','stack',partial(self.app.open_hub,'tools','care'))]
            step=(width+8)//4
            for i,(k,title,ic,fn) in enumerate(actions):
                c.button(left+i*step,y+6,step-8,38,k,fn,ic,title,bg=P.PANEL,col=P.ACCENT,edge=P.LINE,sz=14)
            y+=extra
        self.draw_appearance(c,left,y,width,head,card_h,swatch_gap,appearance_h)
        y+=appearance_h+gap
        self.browser_picker.draw(c,left,y,width)
        y+=browser_h+gap
        c.rect(left,y,width,86,15,P.PANEL,P.LINE)
        c.label(x,y+29,'点击右上角 × 时',16,P.MAIN,True)
        hint='退出会停止林枢启动的服务，不关闭外部程序。' if self.app.exit_on_close else '窗口隐藏后服务继续运行。右键托盘图标可退出。'
        c.label(x,y+56,hint,13,P.SUB,limit=end-x-260)
        for i,title in enumerate(('收起到托盘','直接退出')):
            on=self.app.exit_on_close==bool(i)
            c.button(end-236+i*122,y+24,114,38,'on-close-'+str(i),partial(self.set_close,bool(i)),
                     'check' if on else None,title,bg=P.TINT if on else P.FIELD,hover=P.TINT_HOVER,
                     edge=P.ACCENT_EDGE if on else P.LINE,col=P.ACCENT if on else P.SUB,bold=on,n=15)
        y+=86+gap
        self.updates.draw(c,left,y,width)
        y+=110+gap
        c.rect(left,y,width,first,15,P.PANEL,P.LINE)
        self.section(c,x,y+head//2,'存储位置','folder',P.ACCENT,P.TINT)
        c.button(end-138,y+head//2-17,138,34,'configfile',lambda:self.app.open_hub('env'),
                 'edit','管理存储位置',bg=P.NEUTRAL,hover=P.HOVER,edge=P.EDGE,col=P.MAIN,n=16)
        split=x+max(278,min(400,round((end-x)*.4)))
        for i,(name,path,info) in enumerate(self.locations):
            top=y+head+i*row
            cy=top+row//2
            c.rect(x,top,end-x,1,0,P.LINE)
            c.label(x,cy-11,name,14,P.MAIN,True)
            c.label(x,cy+13,info,12,P.DIM,limit=split-x-16)
            edge=P.ACCENT_EDGE if c.active=='path'+str(i) else P.EDGE
            c.rect(split,cy-19,end-split-104,38,8,P.FIELD,edge)
            c.label(split+13,cy,path,14,P.SUB,False,'w',MONO,end-split-157)
            c.icon(end-124,cy,'copy',P.ACCENT if c.active=='path'+str(i) else P.SUB,16)
            c.hit(split,cy-19,end-split-104,38,'path'+str(i),partial(self.copy_path,path),'复制路径  ·  '+path)
            c.button(end-92,cy-19,92,38,'open'+str(i),partial(self._open_path,name,path),
                     'folder','打开',bg=P.TINT,hover=P.TINT_HOVER,edge=P.ACCENT_EDGE,col=P.ACCENT,n=16)

        y+=first+gap
        c.rect(left,y,width,second,15,P.PANEL,P.LINE)
        self.section(c,x,y+head//2,'界面偏好','display',P.LILAC,P.LILAC_BG)
        c.label(end,y+head//2,'仅在本次运行期间生效',12,P.DIM,False,'e')
        for i,(label,hint) in enumerate((('模型视图','控制台中的模型和辅助服务共用此布局'),
                                           ('日志自动滚动','当前分栏：'+self.app.streams[self.app.log_kind].name+' · 仅在底部跟随新消息' if len(self.app.streams)>1 else '日志位于底部时，自动跟随新消息'))):
            top=y+head+row*i
            cy=top+row//2
            c.rect(x,top,end-x,1,0,P.LINE)
            c.label(x,cy-11,label,14,P.MAIN,True)
            c.label(x,cy+13,hint,12,P.DIM)
            if i==0:
                c.rect(end-188,cy-20,188,40,10,P.BASE,P.LINE)
                for j,(key,title) in enumerate((('grid','卡片'),('list','列表'))):
                    on=self.app.is_list==bool(j)
                    c.button(end-184+91*j,cy-16,89,32,key,partial(self.change_view,bool(j)),key,title,
                             bg=P.TINT if on else P.BASE,hover=P.TINT_HOVER if on else P.HOVER,
                             col=P.ACCENT if on else P.SUB,bold=on,n=16)
            else:
                enabled=self.app.var_autoscroll.get()
                c.rect(end-44,cy-12,44,24,12,P.ACCENT if enabled else P.TOGGLE)
                knob=end-12 if enabled else end-32
                c.rect(knob-9,cy-9,18,18,9,P.INK if enabled else P.MAIN)
                c.hit(end-57,cy-19,62,38,'follow',self.toggle_follow)

        y+=second+gap
        c.rect(left,y,width,third,15,P.PANEL,P.LINE)
        cy=y+third//2
        c.rect(x,cy-17,34,34,10,P.BLUE_BG)
        c.icon(x+17,cy,'start',P.BLUE,18)
        c.label(x+47,cy-12,'批量启动',16,P.MAIN,True)
        c.label(x+47,cy+13,'先预览兼容的服务，再确认启动。不会停止已运行的服务。',12,P.SUB,limit=end-x-262)
        c.button(end-176,cy-19,176,38,'batch',self.start_compatible,'start','启动全部兼容服务',
                 bg=P.NEUTRAL,hover=P.HOVER,edge=P.EDGE,col=P.MAIN,n=16)
        y+=third+26
        c.icon(x-14,y,'shield',P.DIM,15)
        c.label(x+1,y,'本地单用户',12,P.DIM)
        c.label(right,y,'简体中文',12,P.DIM,False,'e')
        c.scrollbar(5,17,36,4)

    def _open_path(self, label: str, target: str) -> None:
        if not target or not os.path.exists(target):
            messagebox.showwarning("路径不存在", f"{label} 不存在：\n{target}", parent=self)
            return
        try:
            os.startfile(target)
            self.app.log("info", f"已打开{label}：{target}")
        except Exception as exc:
            messagebox.showwarning("打不开", f"无法打开{label}：\n{target}\n\n{exc}", parent=self)


class EnvironmentPage(WorkspacePage):
    """Fast, read only health view for paths and registered services."""

    def __init__(self, app):
        super().__init__(app, '环境诊断')
        self.report = {}
        self.report_path = os.path.join(MODEL_ROOT, 'reports', 'linshu-environment-latest.txt')
        self.top = Surface(self, P.BASE, self.draw_title)
        self.canvas = Sheet(self, P.BASE, self.render)
        self.canvas.unit = 88
        self.top.bind('<MouseWheel>', self.canvas.wheel)
        self.bind('<Configure>', self.arrange)
        self.rescan(False)

    def arrange(self, e):
        height = 82 if e.height < 740 else 102
        self.top.place(x=0, y=0, width=e.width, height=height)
        self.canvas.place(x=0, y=height, width=e.width, height=max(1, e.height-height))
        self.top.schedule()
        self.canvas.schedule()

    def draw_title(self, c):
        self.header(c, 60 if c.h < 100 else 76)
        c.button(c.w-self.pad-348, (60 if c.h < 100 else 76)//2-16, 116, 32,
                 'rescan-top', self.rescan, 'restart', '重新扫描',
                 tip='只读取当前配置路径，不会启动或停止服务', bg=P.TINT, col=P.ACCENT, n=15)
        c.label(self.pad, c.h-25, '检查数据目录、模型路径、运行环境和磁盘空间。', 13, P.SUB)

    def rescan(self, notify=True):
        try:
            self.report = environment_doctor.scan(MODEL_ROOT, self.app.specs, self.app.library)
            self.report_path = str(environment_doctor.save_report(MODEL_ROOT, self.report))
        except Exception as exc:
            self.report = {'checked_at': '', 'root': MODEL_ROOT, 'findings': [
                {'key': 'doctor', 'title': '诊断模块', 'status': 'error', 'detail': str(exc)}
            ], 'summary': {'errors': 1, 'warnings': 0, 'ok': 0}}
            self.app.log('err', '环境诊断失败：' + str(exc))
        if notify:
            self.app.toast('环境诊断已更新', ms=1600)
        if self.winfo_exists():
            self.canvas._wheel.reset()
            self.canvas.offset = 0
            self.canvas.schedule()

    def copy_report(self):
        try:
            self.clipboard_clear()
            self.clipboard_append(environment_doctor.report_text(self.report))
            self.app.toast('诊断报告已复制', ms=1600)
        except tk.TclError:
            self.app.toast('剪贴板暂时不可用', 'error')

    def open_report(self):
        folder = os.path.dirname(self.report_path)
        try:
            os.makedirs(folder, exist_ok=True)
            os.startfile(folder)
        except Exception as exc:
            messagebox.showwarning('打不开报告目录', f'{folder}\n\n{exc}', parent=self.app)

    def render(self, c):
        w, h = c.w, c.h
        pad = self.pad
        left, right = pad, w-pad
        width = right-left
        findings = self.report.get('findings', [])
        summary = self.report.get('summary', {})
        card_h = 78
        row_h = 72
        gap = 14
        total = 170 + len(findings)*row_h + 80
        c.extent(total)
        y = -c.offset
        c.rect(left, y, width, 142, 15, P.PANEL, P.LINE)
        errors, warns = summary.get('errors', 0), summary.get('warnings', 0)
        if errors:
            icon, color, title = 'shield', P.RED, '发现需要处理的问题'
            subtitle = f'{errors} 个问题，{warns} 个提醒。先处理红色项目，再重新扫描。'
        elif warns:
            icon, color, title = 'shield', P.SUN, '环境基本可用，还有提醒'
            subtitle = f'没有阻断性问题，发现 {warns} 个提醒。'
        else:
            icon, color, title = 'check', P.GREEN, '环境检查通过'
            subtitle = '当前配置路径完整，可以继续使用模型与服务。'
        c.rect(left+24, y+25, 44, 44, 12, P.TINT, P.ACCENT_EDGE)
        c.icon(left+46, y+47, icon, color, 23)
        c.label(left+86, y+39, title, 18, P.MAIN, True)
        c.label(left+86, y+67, subtitle, 13, P.SUB, limit=width-360)
        c.button(right-286, y+33, 128, 36, 'copy-report', self.copy_report, 'copy', '复制报告',
                 bg=P.NEUTRAL, hover=P.HOVER, edge=P.EDGE, col=P.MAIN, n=15)
        c.button(right-146, y+33, 122, 36, 'open-report', self.open_report, 'folder', '打开报告',
                 bg=P.TINT, hover=P.TINT_HOVER, edge=P.ACCENT_EDGE, col=P.ACCENT, n=15)
        y += 142 + gap
        c.label(left, y+5, '检查项', 16, P.MAIN, True)
        c.label(right, y+7, '只读检查 · 不扫描权重', 12, P.DIM, False, 'e')
        y += 30
        for item in findings:
            status = item.get('status', 'info')
            color = {'ok': P.GREEN, 'warn': P.SUN, 'error': P.RED, 'info': P.BLUE}.get(status, P.SUB)
            fill = {'ok': P.GREEN_BG, 'warn': P.SUN_BG, 'error': P.RED_BG, 'info': P.BLUE_BG}.get(status, P.FIELD)
            c.rect(left, y, width, row_h, 12, P.PANEL, P.LINE)
            c.rect(left+17, y+17, 38, 38, 10, fill)
            c.icon(left+36, y+36, 'check' if status == 'ok' else 'shield', color, 20)
            c.label(left+75, y+27, item.get('title', item.get('key', '检查项')), 14, P.MAIN, True)
            c.label(left+75, y+50, item.get('detail', ''), 12, P.SUB, limit=width-100)
            c.label(right-22, y+36, {'ok': '正常', 'warn': '提醒', 'error': '问题', 'info': '信息'}.get(status, '信息'),
                    12, color, True, 'e')
            y += row_h + 10
        c.label(left, y+24, '报告保存位置：' + self.report_path, 12, P.DIM, False, 'w', MONO, width)
        c.scrollbar(5, 17, 36, 4)


# ---------------------------------------------------------------- 导入弹窗


def cleanup_import(staging):
    if not staging:return
    root=os.path.realpath(IMPORT_TMP)
    path=os.path.realpath(staging)
    if (os.path.normcase(os.path.dirname(path))==os.path.normcase(root)
            and os.path.basename(path).startswith('linshu-') and not os.path.islink(staging)):
        shutil.rmtree(path,ignore_errors=True)
class ImportDialog(PanelDialog):
    """📦 导入模型：确认名字 / 分类 / 端口 / 启动命令，然后落地。"""

    def __init__(self, master, name: str, tmp_root: str, category: str,
                 port: Optional[int], entries: list, staging: str):
        super().__init__(master)
        self.app = master
        self.tmp_root = tmp_root
        self.staging=staging
        self.protocol("WM_DELETE_WINDOW",self._cancel)
        self.title("📦 导入模型")
        self.geometry("820x720")
        self.minsize(680, 520)
        self.resizable(True, True)
        self.configure(fg_color=P.SIDE)

        self.grid_columnconfigure(0, weight=1)
        wrap = ctk.CTkFrame(self, fg_color="transparent")
        wrap.grid(row=0, column=0, sticky="nsew", padx=18, pady=(16, 0))
        wrap.grid_columnconfigure(1, weight=1)
        self._row = 0

        ctk.CTkLabel(wrap, text=f"解压到：{tmp_root}",
                     font=("Microsoft YaHei UI", 11), text_color=P.DIM,
                     anchor="w").grid(row=self._row, column=0, columnspan=2,
                                      sticky="w", pady=(0, 10))
        self._row += 1

        self.e_name = self._entry(wrap, "模型名（目录名）", name,
                                  "会放进 models\\ 下，改名要注意")
        self.v_cat = ctk.StringVar(value=import_choice(category if category in CATEGORIES else UNCATEGORIZED))
        ctk.CTkLabel(wrap, text="分类", anchor="w",
                     font=("Microsoft YaHei UI", 13), text_color=P.MAIN
                     ).grid(row=self._row, column=0, sticky="w", pady=6)
        ctk.CTkOptionMenu(wrap, values=list(IMPORT_CHOICES), variable=self.v_cat,
                          width=220, height=32, fg_color=P.FIELD, text_color=P.MAIN,
                          dropdown_fg_color=P.PANEL,dropdown_text_color=P.MAIN,dropdown_hover_color=P.TINT,
                          button_color=P.NEUTRAL, button_hover_color=P.HOVER,
                          font=("Microsoft YaHei UI", 12)
                          ).grid(row=self._row, column=1, sticky="w", pady=6)
        self._row += 1

        self.e_alias = self._entry(wrap, "中文别名", guess_alias(name),
                                   "卡片副标题显示这个（可留空）")
        self.e_port = self._entry(wrap, "端口", "" if port is None else str(port),
                                  "留空表示不监听端口")

        default_cmd = ""
        if entries:
            default_cmd = subprocess.list2cmdline([entries[0]])
        self.e_cmd = self._entry(wrap, "启动命令", default_cmd,
                                 "先按嗅探到的入口填好，可直接改成真正的启动参数", height=64)
        if entries:
            preview = "、".join(os.path.basename(p) for p in entries[:5])
            ctk.CTkLabel(wrap, text=f"嗅探到的入口：{preview}",
                         font=("Microsoft YaHei UI", 11), text_color=P.DIM,
                         anchor="w").grid(row=self._row, column=1, sticky="w",
                                          pady=(0, 6))
            self._row += 1

        self.v_hide = ctk.BooleanVar(value=True)
        sw = ctk.CTkFrame(wrap, fg_color="transparent")
        sw.grid(row=self._row, column=1, sticky="w", pady=6)
        ctk.CTkCheckBox(sw, text="隐藏黑框", variable=self.v_hide, height=24,
                        font=("Microsoft YaHei UI", 12), fg_color=P.ACCENT,checkmark_color=P.INK,border_color=P.SCROLL,
                        hover_color=P.ACTIVE, text_color=P.MAIN
                        ).pack(side="left")
        self._row += 1

        self.lbl_hint = ctk.CTkLabel(wrap, text="", anchor="w",
                                     font=("Microsoft YaHei UI", 12),
                                     text_color=P.RED)
        self.lbl_hint.grid(row=self._row, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self._row += 1

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.grid(row=1, column=0, sticky="e", padx=18, pady=14)
        ctk.CTkButton(btns, text="取消", width=90, height=32, fg_color=P.NEUTRAL,text_color=P.MAIN,
                      hover_color=P.HOVER, command=self._cancel,
                      font=("Microsoft YaHei UI", 12)).pack(side="left", padx=(0, 8))
        ctk.CTkButton(btns, text="确认导入", width=104, height=32, fg_color=P.ACCENT,text_color=P.INK,
                      hover_color=P.ACTIVE, command=self._confirm,
                      font=("Microsoft YaHei UI", 12)).pack(side="left")

        self.after(150, self.grab_set)
        self.after(200, self.focus_force)

    def _entry(self, master, label: str, value: str, hint: str = "", height: int = 32):
        ctk.CTkLabel(master, text=label, anchor="w",
                     font=("Microsoft YaHei UI", 13), text_color=P.MAIN
                     ).grid(row=self._row, column=0, sticky="nw", pady=6)
        box = ctk.CTkFrame(master, fg_color="transparent")
        box.grid(row=self._row, column=1, sticky="ew", pady=6)
        box.grid_columnconfigure(0, weight=1)
        entry = ctk.CTkEntry(box, height=height, fg_color=P.FIELD,
                             border_color=P.EDGE, border_width=1,text_color=P.MAIN,
                             font=("Microsoft YaHei UI", 12))
        entry.grid(row=0, column=0, sticky="ew")
        entry.insert(0, value or "")
        if hint:
            ctk.CTkLabel(box, text=hint, font=("Microsoft YaHei UI", 11),
                         text_color=P.DIM, anchor="w"
                         ).grid(row=1, column=0, sticky="w", pady=(2, 0))
        self._row += 1
        return entry

    def _cancel(self) -> None:
        cleanup_import(self.staging)
        self.destroy()

    def _confirm(self) -> None:
        name = self.e_name.get().strip()
        if not name:
            return self.lbl_hint.configure(text="模型名不能为空")
        if any(ch in name for ch in '\\/:*?"<>|'):
            return self.lbl_hint.configure(text="模型名不能包含 \\ / : * ? \" < > |")
        cmd_text = self.e_cmd.get().strip()
        if not cmd_text:
            return self.lbl_hint.configure(text="启动命令不能为空")
        try:
            command = ConfigPage.parse_command(cmd_text)
        except ValueError as exc:
            return self.lbl_hint.configure(text=f"命令解析失败：{exc}")
        port_text = self.e_port.get().strip()
        port = None
        if port_text:
            try:
                port = int(port_text)
            except ValueError:
                return self.lbl_hint.configure(text="端口必须是数字")
            if not (1 <= port <= 65535):
                return self.lbl_hint.configure(text="端口范围 1-65535")

        if self.app.finish_import(
            name=name, tmp_root=self.tmp_root, category=IMPORT_CHOICES[self.v_cat.get()],
            port=port, command=command, alias=self.e_alias.get().strip(),
            is_bridge=(IMPORT_CHOICES[self.v_cat.get()] in SERVICE_CATS),
            hide_window=bool(self.v_hide.get())):
            self._cancel()


# ---------------------------------------------------------------- 卡片


from ink import *
from PIL import ImageOps
from functools import partial
from collections import Counter
ALL='全部模型'
SERVICES='辅助服务'
OVERVIEW='全部服务'
LIVE='运行中'
def refresh_colors():
    global ART,STYLES,LOG_COLORS
    ART={
        '检索模型':('stack',P.ACCENT,P.TINT),
        '排序模型':('rank',P.BLUE,P.BLUE_BG),
        '文字转语音':('wave',P.LILAC,P.LILAC_BG),
        '语音转文字':('mic',P.CYAN,P.CYAN_BG),
        '对话模型':('chat',P.SUN,P.SUN_BG),
        '生图模型':('photo',P.PINK,P.PINK_BG),
        '判断模型':('shield',P.CYAN,P.CYAN_BG),
        '桥接协议':('link',P.BLUE,P.BLUE_BG),
        ADAPTER:('adapter',P.ORANGE,P.ORANGE_BG),
        '未分类':('cube',P.SUB,P.NEUTRAL)
    }
    STYLES={STATE_STOPPED:('未启动',P.DIM,P.NEUTRAL),STATE_RUNNING:('运行中',P.GREEN,P.GREEN_BG),
            STATE_STARTING:('启动中',P.SUN,P.SUN_BG),STATE_ERROR:('异常',P.RED,P.RED_BG)}
    LOG_COLORS={'info':P.MAIN,'ok':P.GREEN,'warn':P.SUN,'err':P.RED,'time':P.DIM,'model':P.ACCENT}

refresh_colors()

def fit_bg(source,w,h,r):
    # Keep the sun round as the window changes; only stretch the blank left margin.
    end=min(round(h*4.07),round(w*.58))
    part=source.crop((source.width-1935,0,source.width,source.height))
    img=Image.new('RGB',(w,h))
    img.paste(source.crop((0,0,source.width-1935,source.height)).resize((w-end,h),Image.Resampling.BILINEAR))
    img.paste(part.resize((end,h),Image.Resampling.BILINEAR),(w-end,0))
    img=themes.landscape(img,P.key)
    mask=Image.new('L',(w*2,h*2))
    ImageDraw.Draw(mask).rounded_rectangle((0,0,w*2-1,h*2-1),r*2,fill=255)
    img.putalpha(mask.resize(img.size,Image.Resampling.LANCZOS))
    return ui_lifetime.Photo(img)

def size_text(v):
    if v is None:return '—'
    return f'{v/1024:.1f} GB' if v>=1024 else f'{v:.0f} MB'

class PlanDialog(PanelDialog):
    """An explicit selection of existing services. No edits to AstrBot or the manager config."""
    def __init__(self,app):
        super().__init__(app,fg_color=P.BASE)
        self.app=app
        self.title('林枢  ·  AstrBot 启动方案')
        w=min(888,self.winfo_screenwidth()-32)
        h=min(754,self.winfo_screenheight()-88)
        x=max(0,min(self.winfo_screenwidth()-w-10,app.winfo_rootx()+(app.winfo_width()-w)//2))
        y=max(30,min(self.winfo_screenheight()-h-55,app.winfo_rooty()+(app.winfo_height()-h)//2))
        self.geometry(f'{w}x{h}+{x}+{y}')
        self.minsize(min(w,710),min(h,555))
        self.hero=None
        self.hero_size=None
        self.badge=ui_lifetime.Photo(app._icon_img.resize((50,50),Image.Resampling.LANCZOS))
        self.canvas=Surface(self,P.BASE,self.draw)
        self.canvas.pack(expand=True,fill='both')
        self.profile=app.plan_index
        self.drafts=[set(x) for x in app.plan_drafts]
        self.bind('<Escape>',lambda e:self.destroy())
        self.after(100,self.show)
    def show(self):
        self.grab_set()
        self.focus_force()
        self.canvas.schedule()
    def hint(self,*_):pass
    def hide_hint(self):pass
    def choose(self,index):
        self.profile=index
        self.canvas.schedule()
    def reset(self):
        self.drafts[self.profile]=set(links.COMMON if self.profile==0 else links.LEGACY)
        self.canvas.schedule()
    def rows(self):
        primary=self.profile==0
        return [(links.QRE if primary else 'reranker','结果重排'),
                (links.BIG if primary else 'embedding','语义检索'),
                ('tts_06b','语音合成'),('laya','路由判断'),('qwen35','本地对话'),
                (links.SHIM,'接口适配'),(links.BR,'消息桥接')]
    def toggle(self,k):
        selected=self.drafts[self.profile]
        if k in selected:
            selected.remove(k)
            if k=='qwen35':selected.discard(links.SHIM)
        else:
            selected.add(k)
            if k==links.SHIM:selected.add('qwen35')
        self.canvas.schedule()
    def keys(self):
        return [k for k,_ in self.rows() if k in self.drafts[self.profile]]
    def start(self):
        keys=self.keys()
        if not keys:return
        self.app.plan_index=self.profile
        self.app.plan_drafts=self.drafts
        self.destroy()
        self.app.start_plan(keys)
    def draw(self,c):
        w,h=c.w,c.h
        gap=24
        compact=h<670
        banner=70 if compact else 94
        if self.hero_size!=(w,banner):
            self.hero_size=w,banner
            self.hero=fit_bg(self.app._art,w,banner,0)
        c.pic(0,0,self.hero,'nw')
        c.pic(gap+25,banner//2,self.badge)
        c.label(gap+65,banner//2-12,'AstrBot 启动方案',21,P.MAIN,True)
        c.label(gap+65,banner//2+17,'保留现有端口和接口路径，仅启动勾选的服务。',13,P.SUB)
        y=banner+13
        for i,label in enumerate(('Qwen3 主用方案','BGE 备用方案')):
            selected=i==self.profile
            c.button(gap+i*171,y,162,36,'preset'+str(i),partial(self.choose,i),'check' if selected else None,
                     label,bg=P.TINT if selected else P.PANEL,hover=P.TINT_HOVER,col=P.ACCENT if selected else P.SUB,bold=selected)
        c.button(w-gap-115,y,115,36,'reset',self.reset,'restart','恢复默认',n=15)
        top=y+50
        footer=h-(65 if compact else 76)
        bottom=footer-(45 if compact else 64)
        width=w-2*gap
        c.rect(gap,top,width,bottom-top,14,P.PANEL,P.LINE)
        cx=gap+48
        mx=gap+int(width*.23)
        px=gap+int(width*.54)
        rx=gap+int(width*.65)
        header=32 if compact else 39
        for left,text in [(cx,'服务'),(mx,'林枢配置'),(px,'端口'),(rx,'调用路径 / 用途')]:
            c.label(left,top+header//2,text,12,P.DIM)
        step=(bottom-top-header)/7
        chosen=self.keys()
        for i,(key,title) in enumerate(self.rows()):
            s=self.app.specs.get(key)
            enabled=key in chosen
            top_y=int(top+header+i*step)
            cy=top_y+int(step/2)
            color=P.MAIN if enabled else P.DIM
            if c.active==key:c.rect(gap+5,top_y,width-10,int(step),7,P.HOVER)
            c.rect(gap+16,top_y,width-32,1,0,P.LINE)
            c.rect(gap+16,cy-9,18,18,5,P.ACCENT if enabled else P.BASE,None if enabled else P.EDGE)
            if enabled:c.icon(gap+25,cy,'check',P.INK,14)
            c.label(cx,cy,title,13,color)
            model_id=links.PROVIDER_IDS.get(key)
            if key=='tts_06b':model_id='Qwen3-TTS-12Hz' if not self.profile else 'tts-1'
            if key==links.SHIM:model_id='qwen35-4b'
            extra=bool(model_id and step>=49)
            c.label(mx,cy-9 if extra else cy,links.LABEL[key],14,color,False,'w',CJK,px-mx-8)
            if extra:c.label(mx,cy+11,model_id,12,P.SUB if enabled else P.DIM,False,'w',MONO,px-mx-8)
            c.label(px,cy,links.PORTS[key],15,P.ACCENT if enabled else P.DIM,False,'w',MONO)
            path=links.ROUTES.get(links.PORTS[key],'QQ 消息收发')
            if key==links.SHIM:path='8896  →  8894'
            if not s:path='缺少配置'
            elif s.port!=links.PORTS[key]:path='端口不一致'
            c.label(rx,cy,path,14,color,False,'w',MONO if path.startswith('/') else CJK,w-rx-gap-10)
            c.hit(gap+3,top_y,width-6,int(step),key,partial(self.toggle,key))
        text=('两套方案共用 8890 和 8891。遇到其他模型占用时，林枢不会自动停掉它们或换端口。')
        c.icon(gap+10,bottom+21,'shield',P.ACCENT,17)
        c.label(gap+28,bottom+21,text,13,P.SUB,limit=width-30)
        if not compact:
            c.label(gap+28,bottom+42,'小字为对应方案的模型 ID。勾选接口适配会同时选中上游对话模型。',12,P.DIM)
        c.rect(0,footer,w,1,0,P.LINE)
        mid=(footer+h)//2
        c.label(gap,mid,f'已选 {len(chosen)} 项   ·   不修改 AstrBot 配置',13,P.SUB,limit=w-320)
        c.button(w-gap-238,mid-19,90,38,'cancel',self.destroy,None,'取消',bg=P.PANEL,edge=P.LINE)
        c.button(w-gap-136,mid-19,136,38,'apply',self.start if chosen else None,'play','启动已选',
                 bg=P.ACCENT if chosen else P.LINE,hover=P.ACTIVE if chosen else P.LINE,col=P.INK if chosen else P.DIM,bold=True,n=16)
class App(ctk.CTk,DnDWrapper):
    # window_style applies the final DWM colors without CTk's withdraw/restore cycle.
    _deactivate_windows_window_header_manipulation=True

    def __init__(self):
        _data_dir.mkdir(exist_ok=True,parents=True)
        themes.activate(*(themes.read(APPEARANCE_FILE) if PERSONAL or os.path.exists(APPEARANCE_FILE) else ('sky','auto')))
        refresh_colors()
        ctk.set_appearance_mode(P.mode)
        super().__init__(fg_color=P.BASE)
        self._lifetime=ui_lifetime.TkLifetime(self)
        self._visible=True
        self.title('林枢')
        sw,sh=self.winfo_screenwidth(),self.winfo_screenheight()
        w,h=min(sw-32,1340),min(sh-88,906)
        self.geometry(f'{w}x{h}+{max(0,(sw-w)//2)}+{max(0,(sh-h-48)//2)}')
        self.minsize(min(880,w),min(610,h))
        self._icon_img=Image.open(os.path.join(os.path.dirname(__file__),'linshu.ico')).convert('RGBA')
        self._icon_photo=ui_lifetime.Photo(self._icon_img)
        self.iconphoto(True,self._icon_photo)
        self.iconbitmap(os.path.join(os.path.dirname(__file__),"linshu.ico"))
        install_frame(self)
        self._dialogs={}
        self.content_page=None
        # A model download/import must survive ordinary navigation.  When a
        # HubPage is busy, _leave_page hides it here instead of destroying it;
        # its worker and UI queue keep running until the result is committed.
        self._background_hub_page=None
        self.appearance_error=False
        self._tray=None
        self.tray_ready=False
        self._closing=False
        self.log_queue=queue.Queue()
        self.ui_queue=queue.Queue()
        self.link_browser=browser_links.Browser(MODEL_ROOT)
        self.exit_on_close=exit_on_close(MODEL_ROOT)
        self.library=inventory.Library(MODEL_ROOT,PERSONAL)
        self.history=housekeeping.History(MODEL_ROOT)
        self.catalog=model_feed.Catalog(MODEL_ROOT)
        from drawing.background import Transfer
        self.art_transfer=Transfer()
        self.transfers=downloads.Queue(self.library,downloads.e.RECIPES)
        self.components=components.Store(MODEL_ROOT)
        self.specs=self.combined_specs()
        self._path_issues={}
        self._probe_paths()
        self.runtimes={k:ModelRuntime(s,self.log_queue) for k,s in self.specs.items()}
        self.manager=managed.Manager(self,sys.modules[__name__])
        self.gateway=gateway.Gateway(self)
        self.plan_index=0
        self.plan_drafts=[set(links.COMMON),set(links.LEGACY)]
        self._last_state={}
        self.usage={}
        self.simple=lite.read_mode(MODEL_ROOT)
        self.current_cat=ALL
        self.folded=False
        self.is_list=False
        self.opened=False
        self.logs_full=False
        self.notice=None
        self.tip_timer=None
        self.log_kind=lv.MAIN
        self.vmem=(None,None)
        self.ram=(None,None)
        self.hardware=''
        self._art=Image.open(os.path.join(os.path.dirname(__file__),'ridge.png')).convert('RGB')
        self._sample=self._art.crop((self._art.width-1935,0,self._art.width,self._art.height)).resize(
            (774,190),Image.Resampling.LANCZOS)
        self.banner_size=None
        self.nav=Sheet(self,P.SIDE,self.paint_nav)
        self.top=Surface(self,P.BASE,self.paint_top)
        self.body=Sheet(self,P.BASE,self.paint_body)
        self.foot=Surface(self,P.BASE,self.paint_foot)
        self.streams={lv.MAIN:lv.Stream(self,lv.MAIN,LOG_COLORS)}
        self._sync_log_views()
        self.q=tk.StringVar(self,'')
        self.search=tk.Entry(self,font=(CJK,-13),bg=P.PANEL,fg=P.MAIN,insertbackground=P.ACCENT,relief='flat',bd=0,
            selectbackground=P.SELECT,selectforeground="#ffffff",highlightthickness=0,textvariable=self.q)
        self.search.bind('<FocusIn>',self.show_entry)
        self.search.bind('<FocusOut>',self.show_entry)
        self.search.bind('<Return>',lambda e:self.body.focus_set())
        self.q.trace_add('write',self.query_changed)
        self.tip=tk.Label(self,bg=P.TIP,fg=P.MAIN,padx=10,pady=6,font=(CJK,-12),justify='left',wraplength=435)
        self.note=tk.Label(self,bg=P.TINT,fg=P.ACCENT,padx=18,pady=10,font=(CJK,-13,'bold'),wraplength=620)
        self.bind('<Configure>',self.resized,add='+')
        self.bind('<Control-f>',self.find)
        self.bind('<Control-l>',lambda e:self.toggle_logs())
        self.bind('<Escape>',self.escape)
        self.bind('<Prior>',lambda e:self._page_scroll(e,-1))
        self.bind('<Next>',lambda e:self._page_scroll(e,1))
        self.bind('<Control-s>',lambda e:self._editor_key(e,'_save'))
        self.bind('<Control-Tab>',lambda e:self._editor_key(e,'flip'))
        self.bind('<Control-e>',lambda e:self._editor_key(e,'expand'))
        self.bind('<ButtonPress-1>',self._outside,add='+')
        self.protocol('WM_DELETE_WINDOW',self._on_close)
        self.guide=help_center.Guide(self,MODEL_ROOT)
        self.dnd=attach_drop(self)
        snow_zip=next((v.partition('=')[2] for v in sys.argv if v.startswith('--snowluma-zip=')),None)
        if snow_zip is not None and not any(v.startswith('--check') for v in sys.argv):
            self.open_components().preview_zip(snow_zip)
        elif '--comfy' in sys.argv and not any(v.startswith('--check') for v in sys.argv):
            requested=next((x.partition('=')[2] for x in sys.argv if x.startswith('--start-comfy=')),None)
            self.open_drawing().modules.open(requested)
        elif '--browser-settings' in sys.argv and not any(v.startswith('--check') for v in sys.argv):
            self.open_settings()
        elif '--art-library' in sys.argv and not any(v.startswith('--check') for v in sys.argv):self.open_drawing().shelf.show('models')
        elif '--art-studio' in sys.argv and not any(v.startswith('--check') for v in sys.argv):self.open_art_studio()
        elif '--drawing' in sys.argv and not any(v.startswith('--check') for v in sys.argv):self.open_drawing()
        elif not self.specs or ('--quick-start' in sys.argv and '--check-ui' not in sys.argv):self.open_quick_start()
        elif '--astrbot-setup' in sys.argv and '--check-ui' not in sys.argv:self.open_hub('starter','astrbot')
        elif self.simple and not any(s.startswith('--check') for s in sys.argv):self.open_quick_start()
        self.log('info',f'已载入 {len(self.specs)} 项服务配置   ·   {self.library.store}')
        if '--check-library' not in sys.argv:self._build_tray()
        self.after(60,self._drain_queue)
        self.after(100,self.layout)
        if not os.environ.get('LINSHU_TEST_ROOT') and not any(a.startswith('--check') for a in sys.argv):
            # One-shot restart after a local upgrade. Only known on-demand listeners, no supplied commands or paths.
            prior=next((a.partition('=')[2].split(',') for a in sys.argv if a.startswith('--restore-listeners=')),[]) if PERSONAL else []
            self.after(950,self.gateway.restore,prior)
            import service_origin
            self.after(1400,service_origin.resume,self)
        if '--check-library' not in sys.argv:self.after(200,self.start_watch)
    def apply_appearance(self,key,accent='auto',*,persist=True):
        """Only Settings changes the palette. Model commands, flags and runtimes are untouched."""
        page=self.content_page
        if not isinstance(page,SettingsPage):return
        if (key,accent)==(P.key,P.accent_key) and not self.appearance_error:return
        self.hide_hint()
        self.note.place_forget()
        self.appearance_error=False
        accent_only=key==P.key
        themes.activate(key,accent)
        refresh_colors()
        ctk.set_appearance_mode(P.mode)
        self.nav.configure(bg=P.SIDE)
        for surface in (self.top,self.body,self.foot,page.top,page.canvas):
            surface.configure(bg=P.BASE)
        page.configure(bg=P.BASE)
        self.search.configure(bg=P.PANEL,fg=P.MAIN,insertbackground=P.ACCENT,
                              selectbackground=P.SELECT,selectforeground='#ffffff')
        self.tip.configure(bg=P.TIP,fg=P.MAIN)
        self.note.configure(bg=P.TINT,fg=P.ACCENT)
        if not accent_only:self.banner_size=None
        if persist:
            try:
                themes.save(APPEARANCE_FILE,key,accent)
                label='跟随主题' if accent=='auto' else themes.ACCENTS[accent][0]
                self.log('info',f'外观已保存：{P.label}  ·  强调色：{label}')
            except (OSError,ValueError) as error:
                self.appearance_error=True
                self.log('warn','外观设置仅在本次生效：'+str(error))
                self.toast('已切换配色，但外观偏好未能保存。可再次点击重试。','error',4200)
        page.transition_to(accent_only)

    def sync_hidden_theme(self):
        # CTk's scrollbar.configure flushes idle paints. Keep it off the animation path.
        if self.cget('fg_color')!=P.BASE:self.configure(fg_color=P.BASE)
        for stream in self.streams.values():stream.theme(LOG_COLORS)

    def tray_main(self):
        def ready(icon):
            try:
                icon.visible=True
                self.tray_ready=True
                self.log('ok','控制台已就绪，系统托盘可用。')
            except Exception as exc:
                self.log('warn',f'系统托盘不可用：{exc}')
        try:
            self._tray.run(setup=ready)
        except Exception as exc:
            self.log('warn',f'系统托盘不可用，关闭前将询问是否退出。  {exc}')
        finally:
            self.tray_ready=False
            self._tray=None
            if not self._closing:self.ui_queue.put('tray_off')
    def _probe_paths(self):
        # Display hints only. Start/plan checks still validate the real files.
        specs=self.specs
        snapshot=tuple(specs.items())
        self._paths_pending=True
        def probe():
            issues={k:msg for k,spec in snapshot if (msg:=spec.missing_reason())}
            self.log_queue.put(('path-hints',specs,issues))
        threading.Thread(target=probe,daemon=True,name='path-hints').start()

    def destroy(self):
        self._closing=True
        if hasattr(self,'art_transfer'):self.art_transfer.close()
        if hasattr(self,'transfers'):self.transfers.close()
        if hasattr(self,'gateway'):self.gateway.close()
        try:super().destroy()
        finally:
            if hasattr(self,'_lifetime'):self._lifetime.stop()

    def start_watch(self):
        if '--check-ui' not in sys.argv:
            threading.Thread(target=self._watchdog_loop,daemon=True,name='watchdog').start()
        threading.Thread(target=self.monitor,daemon=True,name='monitor').start()
    def monitor(self):
        next_paths=time.monotonic()+15
        while not self._closing:
            try:
                if self._visible or (self.manager.pool and any(s.ready for s in self.manager.pool.slots.copy().values())):
                    vm=psutil.virtual_memory() if psutil else None
                    ram=((vm.total-vm.available)/2**20,vm.total/2**20) if vm else (None,None)
                    vmem=(None,None)
                    gpu=''
                    if gpu_probe:
                        try:
                            import shutil
                            smi=shutil.which('nvidia-smi')
                            if smi:
                                p=subprocess.run([smi,'--query-gpu=name,memory.used,memory.total','--format=csv,noheader,nounits'],
                                   capture_output=True,text=True,timeout=4,creationflags=subprocess.CREATE_NO_WINDOW)
                                gpu,used,total=p.stdout.splitlines()[0].rsplit(',',2)
                                vmem=(float(used),float(total))
                        except Exception:pass
                    self.log_queue.put(('meter',ram,vmem,gpu))
                    if time.monotonic()>=next_paths:
                        next_paths=time.monotonic()+15
                        self._probe_paths()
            except Exception:pass
            time.sleep(3)
    def resized(self,e):
        if e.widget is self and (e.width,e.height)!=getattr(self,'_dims',None):
            self._dims=e.width,e.height
            self.layout()
    def layout(self):
        w,h=self.winfo_width(),self.winfo_height()
        if w<100:return
        self.small=h<770
        self.compact=self.folded or w<1080
        nw=72 if self.compact else 226
        pad=22 if w<1170 else 30
        left=nw+pad
        width=w-left-pad
        self.logh=(h-137 if self.logs_full else min(215,int(h*.25)) if self.opened else 0)
        self.head=80 if self.logs_full else 190 if self.simple else (231 if self.small else 267)
        self.nav.place(x=0,y=0,width=nw,height=h)
        if hasattr(self,"guide"):self.guide.layout()
        if self.content_page is not None:
            self.streams[self.log_kind].hide()
            for control in (self.top,self.body,self.foot,self.search):
                control.place_forget()
            self.content_page.place(x=nw,y=0,width=w-nw,height=h)
            self.content_page.canvas.schedule()
            self.nav.schedule()
            if self.note.winfo_ismapped():self.note.lift()
            return
        self.top.place(x=left,y=0,width=width,height=self.head)
        self.body.place(x=left,y=self.head,width=width,height=max(1,h-self.head-60-self.logh))
        self.foot.place(x=left,y=h-58-self.logh,width=width,height=58)
        stream=self.streams[self.log_kind]
        if self.opened:stream.show(left,h-self.logh,width,self.logh-14)
        else:stream.hide()
        self.search_pos=(left+41,self.head-47,width-222 if self.simple else max(164,min(264,width-520))-70)
        self.show_entry()
        self.redraw()
    def show_entry(self,*_):
        if self.content_page is not None or self.logs_full or not hasattr(self,'search_pos'):return self.search.place_forget()
        if self.q.get() or self.focus_get()==self.search:
            x,y,w=self.search_pos
            self.search.place(x=x,y=y,width=w,height=26)
            if not self.guide.panel:self.search.lift()
        else:self.search.place_forget()
        self.top.schedule()
    def find(self,*_):
        if self.guide.panel:return self.guide.panel.focus_search()
        shelf=getattr(self.content_page,'shelf',None)
        if shelf and shelf.tab=='models' and not self.content_page.modules.visible:return shelf.library.focus()
        if isinstance(self.content_page,HubPage) and self.content_page.screen=='market':return self.content_page.market_focus()
        if self.content_page is not None:return 'break'
        if self.logs_full:self.full_log()
        self.search.place(x=self.search_pos[0],y=self.search_pos[1],width=self.search_pos[2],height=26)
        self.search.focus_set()
        self.search.selection_range(0,'end')
        return 'break'
    def escape(self,e):
        if self.guide.panel:return self.guide.panel.back()
        if isinstance(self.content_page,HubPage):
            self.content_page.back()
            return 'break'
        if isinstance(self.content_page,ConfigPage):return self.content_page.close()
        if self.content_page is not None:return self.content_page.back()
        if self.focus_get()==self.search or self.q.get():
            self.q.set('')
            self.body.focus_set()
        elif self.opened:self.toggle_logs()
    def query_changed(self,*_):
        self.body.scroll(0)
        self.show_entry()
        self.body.schedule()
        self.top.schedule()
    def redraw(self):
        if self.content_page is not None:
            self.nav.schedule()
            self.content_page.canvas.schedule()
            return
        for s in (self.nav,self.top,self.body,self.foot):s.schedule()
    def fold(self):
        self.folded=not self.folded
        self.layout()
    def select_cat(self,cat):
        if not self.simple and not self.specs and cat in (ALL,OVERVIEW):
            self.open_hub()
            return
        returning=self.content_page is not None
        if returning and not self._leave_page():return
        self.current_cat=cat
        self.body.scroll(0)
        self.q.set('')
        if self.logs_full:
            self.logs_full=self.opened=False
            returning=True
        if returning:self.layout()
        self.redraw()
    def view(self,rows):
        self.is_list=rows
        self.body.scroll(0)
        self.redraw()
    def toggle_logs(self):
        # Ctrl+L is global. Never discard an editor or drawing draft to reveal the dashboard.
        if self.content_page is not None:
            self.toast('在模型库或辅助服务页底部展开日志，当前页面已保留。')
            return 'break'
        self.guide.close()
        self.opened=not self.opened
        self.logs_full=False
        self.layout()
    def full_log(self):
        returning=self.content_page is not None
        if not self._leave_page():return
        self.logs_full=True if returning else not self.logs_full
        self.opened=True
        self.layout()
    def autoscroll(self):
        self.streams[self.log_kind].toggle()
        self.foot.schedule()
    def confirm_stop(self):
        tip='取消排队操作，并停止本次由林枢启动的服务？外部进程不受影响。'
        if self.gateway.enabled:tip+='\n统一网关也会关闭并取消自动恢复。'
        if messagebox.askyesno('全部停止',tip,parent=self):
            self.stop_all()
    def hint(self,msg,x,y):
        def show():
            self.tip.configure(text=msg)
            self.tip.update_idletasks()
            x0=min(x-self.winfo_rootx()+8,self.winfo_width()-self.tip.winfo_reqwidth()-10)
            y0=y-self.winfo_rooty()+20
            if y0+self.tip.winfo_reqheight()>self.winfo_height()-6:y0-=self.tip.winfo_reqheight()+36
            self.tip.place(x=max(4,x0),y=y0)
            self.tip.lift()
        self.tip_timer=self.after(430,show)
    def hide_hint(self):
        if self.tip_timer:self.after_cancel(self.tip_timer)
        self.tip_timer=None
        self.tip.place_forget()
    def toast(self,text,level='ok',ms=2800):
        if self.notice:self.after_cancel(self.notice)
        self.note.configure(text=text,fg=P.RED if level=='error' else P.ACCENT,bg=P.RED_BG if level=='error' else P.TINT)
        self.note.place(relx=.55,rely=1,y=-66,anchor='s')
        self.note.lift()
        self.notice=self.after(ms,self.note.place_forget)
    def copy_url(self,s):
        self.clipboard_clear()
        self.clipboard_append(s.base_url())
        self.toast('已复制  '+s.base_url(),ms=1550)
    def visible_keys(self):
        q=self.q.get().strip().casefold()
        selected=self.current_cat
        keys=[]
        for key,s in self.specs.items():
            state=self.runtimes[key].state
            cat=s.final_category()
            if selected==LIVE and state not in (STATE_RUNNING,STATE_STARTING):
                continue
            if selected==ALL and cat not in MODEL_CATS:
                continue
            if selected==SERVICES and cat not in SERVICE_CATS:
                continue
            if selected not in (ALL,LIVE,OVERVIEW,SERVICES) and cat!=selected:
                continue
            terms=[s.name,s.display_name,cat,display_cat(cat),LABELS[cat][1],str(s.port or ''),s.ui_name(),s.purpose()]
            if key in links.PROVIDER_IDS:terms.append(links.PROVIDER_IDS[key])
            if s.is_model_shim():
                terms.extend(['AstrBot','shim','模型垫片','OpenAI','llama.cpp'])
            if q and not all(model_search.fold(t) in model_search.fold(' '.join(terms)) for t in q.split()):
                continue
            keys.append(key)
        def order(key):
            cat=self.specs[key].final_category()
            return (cat in SERVICE_CATS,
                    self.runtimes[key].state not in (STATE_RUNNING,STATE_STARTING,STATE_ERROR),
                    CATEGORIES.index(cat),key not in links.COMMON+('qwen35',links.BR),key=='snowluma')
        return sorted(keys,key=order)

    def nav_counts(self):
        count=Counter(s.final_category() for s in self.specs.values())
        count[ALL]=sum(count[k] for k in MODEL_CATS)
        count[SERVICES]=sum(count[k] for k in SERVICE_CATS)
        count[OVERVIEW]=len(self.specs)
        count[LIVE]=sum(rt.state in (STATE_RUNNING,STATE_STARTING) for rt in self.runtimes.values())
        return count

    def paint_nav(self,c):
        w,h=c.w,c.h
        c.rect(w-1,0,1,h,0,P.LINE)
        mini=self.compact
        fold_button=mini and self.winfo_width()>=1080
        # Both modes share one anchor and hit box, even when the rail is collapsed.
        if not mini:
            c.icon(36,38,'logo',P.ACCENT,34)
            c.label(63,36,'林枢',23,P.MAIN,True)
        lite.mode_button(self,c,14 if mini else w-109,21,44 if mini else 95,mini)
        # Small, non-intrusive badge: users can leave the deployment page and
        # still have a visible way back to the running task. In simple mode it
        # belongs beside “下载中心”, not beside “快速开始”; the latter is a
        # navigation row and used to cover the badge at y=65.
        task=self.content_page if isinstance(self.content_page,HubPage) else getattr(self,'_background_hub_page',None)
        transfer_busy=False
        try:
            transfer_busy=any(j.get('state') in downloads.ACTIVE or j.get('state') in (downloads.READY,'失败','版本已变')
                              for j in self.transfers.snapshots()+self.art_transfer.snapshots())
        except Exception:
            pass
        task_badge=(task is not None and getattr(task,'busy',False)) or transfer_busy
        def task_badge_draw():
            if not task_badge:return
            bx=w-16 if mini else w-24
            if self.simple:
                by=lite.rail(self,h)[2]
            else:
                by=70
            c.rect(bx-11,by-11,22,22,11,P.ACCENT,P.ACCENT)
            c.icon(bx,by,'down',P.INK,13)
            c.hit(bx-14,by-14,28,28,'background-task',self.open_task_center,
                  '有正在进行或需要处理的任务，点击查看')
        if self.simple:
            lite.nav(self,c,sys.modules[__name__])
            # Draw after the nav rows so the status hitbox is on top of the
            # download row, while remaining far away from “快速开始”.
            task_badge_draw()
            return self.paint_fold(c)
        task_badge_draw()
        count=self.nav_counts()
        # Hide empty types, not their definitions. The picker still contains all types.
        models=[cat for cat in MODEL_CATS if count[cat] or self.current_cat==cat]
        tools=[cat for cat in SERVICE_CATS if count[cat] or self.current_cat==cat]
        bottom=h-(161 if fold_button else 108)
        rows=len(models)+len(tools)
        separator=13 if h<750 else 23
        head_h=37 if h<750 else 44
        start=65
        main_tabs=[('模型中心','stack',self.open_hub),('组件中心','tools',self.open_components),('模型体验','chat',self.open_lab),('AI 绘图','photo',self.open_art_studio),('硬件评估','gpu',self.open_hardware),('资源调度','pulse',self.open_scheduler)]
        hub_h=34 if h<750 else 41
        hub_h=30 if h<690 else hub_h
        if h<715:hub_h=28
        start+=hub_h*len(main_tabs)+3
        room=bottom-start-separator*2-4*head_h-5
        step=min(54 if not mini else 43,room//max(1,rows))
        if step<31:
            head_h=max(27,head_h-7)
            hub_h=min(hub_h,max(25,(bottom-61-2*9-4*head_h-4-rows*25)//len(main_tabs)))
            start=61+hub_h*len(main_tabs)
            separator=9
            step=(bottom-start-separator*2-4*head_h-4)//max(1,rows)
        two_lines=step>=44 and not mini
        def item(key,icon,cy,height,child=False,cmd=None):
            label=display_cat(key)
            subtitle=LABELS[key][1] if child else ''
            if getattr(self.content_page,'navtitle',None)=='快速开始':
                current=key=='快速开始'
            elif isinstance(self.content_page,studio.Page):
                current=key==self.content_page.navtitle
            elif isinstance(self.content_page,HubPage):
                current=key==({'market':'推荐模型','env':'运行环境','connect':'已有服务'}.get(self.content_page.screen,'模型中心') if not self.specs else '模型中心')
            elif isinstance(self.content_page,SettingsPage):
                current=(key=='设置')
            elif isinstance(self.content_page,ConfigPage):
                current=self.current_cat==key
            else:
                current=(self.current_cat==key and not self.logs_full) or (key=='运行日志' and self.logs_full)
            emph=P.ACCENT if current else P.MAIN if not child or key==c.active else P.MAIN
            box_h=min(height-3,51 if child else 40)
            if current or key==c.active:
                c.rect(12,cy-box_h//2,w-24,box_h,9,P.TINT if current else P.HOVER)
            ix=36 if mini or not child else 44
            tx=ix+21
            c.icon(ix,cy,icon,ART[key][1] if child else emph,18 if child else 19)
            if not mini:
                if child and two_lines:
                    c.label(tx,cy-9,label,14,emph,current)
                    c.label(tx,cy+10,subtitle,12,P.SUB if current else P.DIM,limit=w-tx-37)
                else:
                    c.label(tx,cy,label,14,emph,current or (not child and cmd is None))
                if cmd is None:
                    c.label(w-27,cy,count[key],14,P.ACCENT if current else P.DIM,False,'e',SB)
            tip=(label+'  ·  '+subtitle if child else label) if mini or (child and not two_lines) else ''
            c.hit(12,cy-box_h//2,w-24,box_h,key,cmd or partial(self.select_cat,key),tip)
        for i,(name,ic,fn) in enumerate(main_tabs):
            item(name,ic,start-(len(main_tabs)-1-i)*hub_h-hub_h//2-1,hub_h,cmd=fn)
        y=start
        if not self.specs:
            if not mini:
                c.rect(21,y+12,w-42,1,0,P.LINE)
                c.label(26,y+39,'入门与工具',12,P.DIM)
            entries=[('快速开始','book',self.open_quick_start),('推荐模型','cube',partial(self.open_hub,'market')),
                     ('运行环境','chip',partial(self.open_hub,'env')),('已有服务','link',partial(self.open_hub,'connect'))]
            for j,(label,ic,fn) in enumerate(entries):
                item(label,ic,y+(21 if mini else 72)+46*j,44,cmd=fn)
            c.rect(20,h-105,w-40,1,0,P.LINE)
            item('运行日志','log',h-77,42,cmd=self.full_log)
            item('设置','settings',h-33,42,cmd=self.open_settings)
            return self.paint_fold(c)
        for key,icon in [(OVERVIEW,'grid'),(LIVE,'pulse')]:
            item(key,icon,y+head_h//2,head_h)
            y+=head_h
        for title,icon,children in [(ALL,'cube',models),(SERVICES,'tools',tools)]:
            if not PERSONAL and title==SERVICES and not children:continue
            c.rect(21,y+separator//2,w-42,1,0,P.LINE)
            y+=separator
            item(title,icon,y+head_h//2,head_h)
            y+=head_h
            for cat in children:
                item(cat,ART[cat][0],y+step//2,step,True)
                y+=step
        c.rect(20,h-105,w-40,1,0,P.LINE)
        item('运行日志','log',h-77,42,cmd=self.full_log)
        item('设置','settings',h-33,42,cmd=self.open_settings)
        self.paint_fold(c)

    def paint_fold(self,c):
        if self.winfo_width()<1080:return
        if self.compact:c.button(17,c.h-146,38,34,'fold',self.fold,'fold',tip='展开侧栏')
        else:c.button(c.w-60,c.h-49,34,32,'fold',self.fold,'fold',tip='收起侧栏')

    def search_across(self):
        search=self.q.get()
        self.select_cat(OVERVIEW)
        self.q.set(search)

    def find_target(self,port):
        self.select_cat(ALL)
        self.q.set(str(port))

    def draw_link(self,c,x,y,width,s):
        target=s.target_port()
        endpoints=[k for k,v in self.specs.items() if v.final_category() in MODEL_CATS and v.port==target] if target else []
        linked=self.specs[endpoints[0]] if len(endpoints)==1 else None
        c.rect(x,y,width,151,14,P.CYAN_BG,P.LINE)
        c.icon(x+30,y+29,'adapter',P.ACCENT,20)
        c.label(x+51,y+29,'接口转发路径',15,P.MAIN,True)
        c.label(x+175,y+29,'仅转换接口格式，不负责模型推理。',13,P.SUB)
        if endpoints:
            c.button(x+width-148,y+13,130,32,'related',partial(self.find_target,target),'search','查看关联模型',
                     bg=P.TINT,hover=P.TINT_HOVER,col=P.ACCENT,n=15)
        pad=20
        unit=(width-2*pad-88)//3
        flow=[
            ('chat',P.SUB,'应用端','AstrBot 等客户端'),
            ('adapter',P.ORANGE,'OpenAI 格式适配',f'监听端口  :{s.port}' if s.port else '未配置监听端口'),
            ('cube',P.ACCENT,linked.name if linked else '上游模型',
             (f'目标端口  :{target}' if target else '请核对启动参数')+
             ('   ·   '+STATE_TEXT.get(self.runtimes[linked.key].state,'') if linked else ''))]
        for i,(icon,col,label,description) in enumerate(flow):
            ux=x+pad+i*(unit+44)
            c.rect(ux,y+59,unit,70,9,P.FIELD,P.LINE)
            c.icon(ux+25,y+94,icon,col,20)
            c.label(ux+46,y+83,label,13,P.MAIN,True,limit=unit-54)
            c.label(ux+46,y+105,description,12,P.SUB,limit=unit-54)
            if i:
                mx=ux-22
                c.create_line(mx-11,y+94,mx+10,y+94,arrow='last',fill=P.ACCENT,width=2)


    def paint_top(self,c):
        w,h=c.w,c.h
        if self.simple and not self.logs_full:return lite.top(self,c,sys.modules[__name__])
        heading=('辅助服务' if self.current_cat in [SERVICES]+SERVICE_CATS else
                 '服务总览' if self.current_cat in (LIVE,OVERVIEW) else '模型控制台')
        c.label(0,38,heading if not self.logs_full else '运行日志',25,P.MAIN,True)
        self.guide.button(c,w,38)
        if self.logs_full:
            c.button(w-212,21,112,36,'back',self.full_log,'down','返回控制台',bg=P.PANEL,edge=P.LINE)
            return
        if w>=900:c.button(w-708,20,112,36,'quick-start',self.open_quick_start,'book','快速开始',
                           tip='按目标逐步完成接入、下载或组件安装',bg=P.TINT,col=P.ACCENT,n=15)
        if w<900:c.button(w-582,20,117,36,'quick-start',self.open_quick_start,'book','快速开始',bg=P.TINT,col=P.ACCENT,n=15)
        else:c.button(w-582,20,117,36,'astrbot',lambda:self.open_hub('starter','astrbot'),'book','AstrBot 知识库',tip='只接入知识库检索，排序可选；收发 QQ 消息请到组件中心',bg=P.TINT,col=P.ACCENT,n=16)
        c.button(w-455,20,110,36,'go',self.open_plan,'start','启动方案' if PERSONAL else '批量启动',tip='预览启动方案',bg=P.PANEL,edge=P.EDGE,col=P.MAIN,n=16)
        c.button(w-335,20,110,36,'halt',self.confirm_stop,'stopall','全部停止',tip='仅停止本次由林枢启动的服务，不影响外部进程',bg=P.PANEL,edge=P.EDGE,col=P.MAIN,n=16)
        c.button(w-211,20,111,36,'import',self.import_model,'plus','导入模型',bg=P.ACCENT,hover=P.ACTIVE,col=P.INK,bold=True,n=18)
        by=72 if self.small else 79
        bh=h-by-70
        if self.banner_size!=(w,bh):
            self.banner_size=(w,bh)
            self.banner=fit_bg(self._art,w,bh,16)
        c.pic(0,by,self.banner,'nw')
        run=sum(r.state==STATE_RUNNING for r in self.runtimes.values())
        iw=min(202,max(143,int(w*.181)))
        x=24
        for idx,(title,icon,value,unit,ratio,clr,tip) in enumerate([
                ('运行服务','pulse',str(run),f'/  {len(self.specs)}',run/max(1,len(self.specs)),P.ACCENT,'运行中的服务 / 全部配置'),
                self.metric('系统内存','ram',self.ram,P.BLUE,'全机内存'),
                self.metric('显卡显存','gpu',self.vmem,P.LILAC,self.hardware or '显存数据不可用')]):
            cy=by+bh//2
            c.icon(x+9,cy-24,icon,clr,18)
            c.label(x+26,cy-24,title,13,P.SUB)
            adv=c.label(x,cy+5,value,27,P.MAIN,False,'w',SB)
            c.label(x+adv+9,cy+10,unit,14,P.SUB,False,'w',UI)
            track=iw-41
            c.rect(x,cy+29,track,4,2,P.HERO_LINE)
            if ratio>0:c.rect(x,cy+29,max(4,int(track*min(1,ratio))),4,2,clr)
            c.hit(x-5,cy-39,iw-20,82,title,None,tip)
            x+=iw
        self.guide.hint_card(c,w,by+(bh-64)//2)
        width=self.search_pos[2]+70
        y=h-34
        focus=self.focus_get()==self.search
        c.rect(0,y-18,width,36,9,P.PANEL,P.ACCENT if focus else P.LINE)
        c.icon(20,y,'search',P.DIM,17)
        c.hit(0,y-18,width,36,'find',self.find,'按 Ctrl + F 搜索')
        if not self.q.get() and not focus:c.label(38,y,'搜索名称、端口',13,P.DIM)
        if self.q.get():c.button(width-31,y-14,28,28,'clear',lambda:self.q.set(''),'close')
        left=width+18
        if w>880:
            c.label(left,y,'共 '+str(len(self.visible_keys()))+' 项',13,P.DIM)
        scope=display_cat(self.current_cat)
        if self.current_cat in LABELS:
            scope+='    /    '+LABELS[self.current_cat][1]
        elif self.current_cat in (ALL,SERVICES,OVERVIEW):
            counts=self.nav_counts()
            if self.current_cat==OVERVIEW:
                scope=f'模型 {counts[ALL]}    /    辅助服务 {counts[SERVICES]}'
            elif self.current_cat==SERVICES:
                scope='辅助服务    /    消息桥接与接口适配'
            else:
                scope='全部模型    /    按用途分类'
        c.label(w-105,y,scope,14,P.SUB,False,'e',limit=w-width-223)
        c.rect(w-88,y-18,88,36,9,P.PANEL,P.LINE)
        for i,icon in enumerate(('grid','list')):
            selected=self.is_list==bool(i)
            c.button(w-85+i*42,y-15,40,30,icon,partial(self.view,bool(i)),icon,tip=('卡片视图','列表视图')[i],
                     bg=P.TINT if selected else None,hover=P.HOVER,col=P.ACCENT if selected else P.DIM)
    @staticmethod
    def metric(title,icon,data,col,tip):
        used,total=data
        if not total or used is None:return title,icon,'—','',0,col,tip
        return (title,icon,f'{used/1024:.1f}',f'/  {total/1024:g} GB' if total%1024==0 else f'/  {total/1024:.1f} GB',
                used/total,col,f'{tip}   ·   {used/total:.0%}')
    def paint_body(self,c):
        if self.logs_full:
            c.limit=0
            return
        keys=self.visible_keys()
        w,h=c.w,c.h
        gap=14
        rows=self.is_list or self.simple
        cols=1 if rows else min(5,max(2,(w+gap)//330))
        ch=98 if self.simple else 82 if rows else (163 if self.small else 180)
        c.unit=ch+gap if rows else (ch+gap)//2
        if not keys:
            c.offset=c.limit=0
            cy=h//2
            filtered=bool(self.q.get().strip())
            if self.simple and not filtered and self.current_cat==ALL:
                c.icon(w//2,cy-77,'cube',P.ACCENT,42)
                c.label(w//2,cy-24,'还没有模型',19,P.MAIN,True,'center')
                c.label(w//2,cy+9,'从推荐中选择，或添加已下载的文件。',14,P.SUB,False,'center')
                c.button(w//2-132,cy+41,126,38,'recommend',self.open_market,'stack','浏览推荐',bg=P.ACCENT,hover=P.ACTIVE,col=P.INK)
                c.button(w//2+6,cy+41,126,38,'add-local',self.import_model,'plus','添加模型',bg=P.PANEL,edge=P.LINE,col=P.MAIN)
                return
            if self.simple and not filtered and self.current_cat in [SERVICES]+SERVICE_CATS:
                c.label(w//2,cy-40,'暂无'+display_cat(self.current_cat),18,P.MAIN,True,'center')
                c.label(w//2,cy-7,'可以连接已有服务，也可以去组件中心添加。',14,P.SUB,False,'center')
                c.button(w//2-130,cy+24,124,36,'connect-service',partial(self.open_hub,'connect'),'link','已有服务',bg=P.PANEL,edge=P.LINE)
                c.button(w//2+6,cy+24,124,36,'get-service',self.open_components,'tools','组件中心',bg=P.TINT,col=P.ACCENT)
                return
            title=('没有匹配的服务' if filtered else '暂时没有运行中的服务' if self.current_cat==LIVE
                   else '此分类还没有服务')
            if h>195:c.icon(w//2,cy-67,'search' if filtered else 'cube',P.ACCENT,42)
            c.label(w//2,cy-14,title,18,P.MAIN,True,'center')
            c.button(w//2-134,cy+18,120,36,'all',partial(self.select_cat,ALL),'grid','全部模型',bg=P.PANEL,edge=P.LINE)
            if filtered and self.current_cat!=OVERVIEW:
                c.button(w//2-3,cy+18,142,36,'global',self.search_across,'search','搜索全部服务',bg=P.TINT,col=P.ACCENT)
            elif filtered:
                c.button(w//2-3,cy+18,142,36,'clear',lambda:self.q.set(''),'close','清空搜索',bg=P.TINT,col=P.ACCENT)
            elif self.current_cat in MODEL_CATS or self.current_cat==ALL:
                c.button(w//2-3,cy+18,142,36,'store',self.open_market,'search','模型市场',bg=P.TINT,col=P.ACCENT)
            else:
                c.button(w//2-3,cy+18,142,36,'overview',partial(self.select_cat,OVERVIEW),'grid','全部服务',bg=P.TINT,col=P.ACCENT)
            return
        groups=[]
        pos=0
        segmented=self.current_cat in (OVERVIEW,LIVE)
        for title,cats in ((ALL,MODEL_CATS),(SERVICES,SERVICE_CATS)):
            items=[key for key in keys if self.specs[key].final_category() in cats]
            if not items:continue
            if segmented:pos+=39
            groups.append((title,items,pos))
            pos+=((len(items)+cols-1)//cols)*(ch+gap)
        adapter=next((self.specs[k] for k in keys if self.specs[k].is_model_shim()
                      and self.specs[k].final_category()==ADAPTER),None)
        explain=adapter is not None and self.current_cat in (SERVICES,ADAPTER)
        full=pos+(151 if explain else -gap)+5
        first,last=c.extent(full,max(min(700,h),2*c.unit))
        area=w-(9 if c.limit else 0)
        for title,items,base in groups:
            if segmented:
                sy=base-24-c.offset
                if first-20<=sy<=last+20:
                    c.icon(11,sy,'cube' if title==ALL else 'tools',P.ACCENT if title==ALL else P.BLUE,19)
                    n=c.label(32,sy,('模型服务' if title==ALL else title)+'  ·  '+str(len(items)),15,P.MAIN,True)
                    c.rect(49+n,sy,area-49-n,1,0,P.LINE)
            for i,k in enumerate(items):
                row,col=divmod(i,cols)
                y=base+row*(ch+gap)-c.offset
                if y+ch<=first or y>=last:continue
                x=(area+gap)*col//cols
                cw=(area+gap)*(col+1)//cols-x-gap
                self.card(c,x,y,cw,ch,k,rows)
        if explain and pos-c.offset<last:
            self.draw_link(c,0,pos-c.offset,area,adapter)
        c.scrollbar(4,8,32)


    def card(self,c,x,y,w,h,key,rows):
        s=self.specs[key]
        cat=s.final_category()
        icon,color,tint=ART[cat]
        state=self.runtimes[key].state
        active=state in (STATE_RUNNING,STATE_STARTING)
        status,fg,fill=STYLES.get(state,STYLES[STATE_STOPPED])
        others=[r.spec for k,r in self.runtimes.items() if k!=key and r.state in (STATE_RUNNING,STATE_STARTING)]
        blocker=next((a for a in others if specs_conflict(a,s)),None)
        swap=next((a for a in others if s.group and a.group==s.group),None)
        why=''
        if state==STATE_ERROR:why='进程异常退出，点击查看日志'
        elif not active:
            if blocker:status,fg,fill='资源冲突',P.SUN,P.SUN_BG;why='需先停止 '+blocker.name
            elif swap:
                if self.runtimes[swap.key].adopted:
                    status,fg,fill='外部占用',P.SUN,P.SUN_BG
                    why='外部服务运行中：'+swap.name
                else:status,fg,fill='可切换',P.BLUE,P.BLUE_BG;why='切换后将停止 '+swap.name
            elif key in self._path_issues:status,fg,fill='待配置',P.SUN,P.SUN_BG;why=self._path_issues[key]
        item=self.library.entries.get(key)
        if item and not s.command:
            external=item['engine']=='external'
            status,fg,fill=('外部连接',P.BLUE,P.BLUE_BG) if external else ('待修复' if '待修复' in item.get('result','') else '已收录',P.SUN,P.SUN_BG)
            why=s.display_name
        rt=self.runtimes[key]
        phase=self.manager.phase.get(key)
        if phase:
            status,fg,fill=phase,P.BLUE,P.BLUE_BG
            why='正在按顺序处理服务'
        elif active and s.key==links.SHIM and ('qwen35' not in self.runtimes or self.runtimes['qwen35'].state!=STATE_RUNNING):
            status,fg,fill='等待上游',P.SUN,P.SUN_BG
            why='上游对话模型 8894 尚未就绪'
        elif active and getattr(rt,'gate',None):
            gate=rt.gate
            status=gate.status
            if not gate.ready:
                fg,fill=P.BLUE,P.BLUE_BG
                why=gate.error or ('正在加载本地权重' if gate.active else '端口就绪 · 首次请求时加载')
        elif active and rt.adopted:
            status,fg,fill='外部运行' if state==STATE_RUNNING else '外部加载',P.BLUE,P.BLUE_BG
            why='已在运行，不用再启动 · 点「来源」查看' if state==STATE_RUNNING else '由其他程序启动 · 点击查看来源'
        if self.simple:return lite.card(self,c,x,y,w,h,key,sys.modules[__name__],status,fg,fill,why,active,swap,blocker)
        edge=P.GREEN_EDGE if state==STATE_RUNNING else P.RED_EDGE if state==STATE_ERROR else P.LINE
        c.rect(x,y,w,h,13,P.PANEL,edge)
        right=x+w-16
        cx=x+18
        sy=y+(h//2 if rows else 30)
        if rows:
            c.rect(cx,sy-21,42,42,11,tint)
            c.icon(cx+21,sy,icon,color,24)
            cx+=56
            px=right-379
            name_y=sy-11
            end=px-12
            addr_x=right-274
        else:
            c.rect(cx,sy-16,32,32,9,tint)
            c.icon(cx+16,sy,icon,color,19)
            c.label(cx+42,sy,display_cat(cat),13,P.SUB)
            px=right-76
            name_y=y+(62 if self.small else 70)
            end=right
            addr_x=cx
        sw=measure(font(CJK,12,False),status)+32
        if not rows:px=right-sw
        c.rect(px,sy-12,sw,24,12,fill)
        c.create_oval(px+10,sy-3,px+16,sy+3,width=0,fill=fg)
        c.label(px+22,sy,status,12,fg)
        if why or active:c.hit(px,sy-14,sw,28,key+'state',self.full_log if state==STATE_ERROR else partial(self.service_details,key) if active else None,why)
        c.label(cx,name_y,s.ui_name(),16,P.MAIN,False,'w',SB,end-cx)
        c.hit(cx,name_y-12,end-cx,24,key+'name',partial(self.open_config,key),s.name+'\n'+s.purpose()+'  ·  点击编辑')
        u=self.usage.get(key) or {}
        detail=s.purpose()
        if active:
            if why:detail=why
            elif state==STATE_STARTING:detail='正在启动服务'
            else:detail='内存 '+size_text(u.get('ram_mb'))+'     显存 '+size_text(u.get('vram_mb'))
        elif why:detail=why
        elif not rows:
            detail=detail.removeprefix(cat+' · ')
            if detail==cat:detail=s.runner or '本地进程'
            if cat=='文字转语音' and detail.endswith('B'):detail='Qwen3 语音合成  ·  '+detail
        c.label(cx,name_y+24,detail,13,fg if why else P.DIM,limit=end-cx)
        c.hit(cx,name_y+13,end-cx,24,key+'detail',None,detail)
        ay=y+h-30 if not rows else sy
        if not rows:c.rect(cx,ay-28,right-cx,1,0,P.LINE)
        if s.port:
            col=P.ACCENT if c.active==key+'url' else P.SUB
            c.label(addr_x,ay,':'+str(s.port),14,col,False,'w',MONO)
            c.icon(addr_x+59,ay,'copy',col,14)
            c.hit(addr_x-4,ay-15,76,30,key+'url',partial(self.copy_url,s),'复制 '+s.base_url())
        else:c.label(addr_x,ay,'无端口',12,P.DIM)
        bx=right-79
        if not s.is_bridge and cat in studio.pg.TASKS and s.port and (s.command or item and item.get('engine')=='external') and (cat!='判断模型' or key=='laya' or item and item.get('engine')=='judge') and (rows or bx-108>addr_x+70):
            c.button(bx-108,ay-16,32,32,key+'lab',partial(self.open_lab,key),'chat',tip='在模型体验中打开',col=P.ACCENT)
        if s.is_bridge:
            c.button(bx-108,ay-16,32,32,key+'restart',partial(self.restart_bridge,key) if managed.live(rt) and not self.manager.busy else None,
                     'restart',tip='重启适配器' if cat==ADAPTER else '重启桥接',col=P.SUB if managed.live(rt) and not self.manager.busy else P.DIM)
        c.button(bx-74,ay-16,32,32,key+'dir',partial(self.open_dir,key),'folder',tip='打开工作目录',n=18)
        c.button(bx-40,ay-16,32,32,key+'cfg',partial(self.open_config,key),'edit',tip='服务配置' if cat in SERVICE_CATS else '模型配置')
        if item and not s.command:
            c.button(bx,ay-16,79,32,key+'inspect',partial(self.open_config,key),'edit','详情',bg=P.TINT,hover=P.TINT_HOVER,col=P.ACCENT,n=15)
        elif not active and swap and self.runtimes[swap.key].adopted:
            c.button(bx,ay-16,79,32,key+'blocked',None,'shield','占用',tip=why,bg=P.BASE,col=P.DIM,n=15)
        elif active and rt.adopted:
            c.button(bx,ay-16,79,32,key+'external',partial(self.service_details,key),'shield','来源',tip='查看进程、启动时间和资源占用',bg=P.BASE,col=P.DIM,n=15)
        elif active:
            c.button(bx,ay-16,79,32,key+'stop',partial(self.stop_model,key),'stop','停止',bg=P.RED_BG,hover=P.RED_HOVER,col=P.RED,n=15)
        else:
            c.button(bx,ay-16,79,32,key+'start',partial(self.start_model,key),'play','切换' if swap and not blocker else '启动',
                tip=why or '启动 '+s.name,bg=P.SUN_BG if blocker else P.TINT,hover=P.SUN_HOVER if blocker else P.TINT_HOVER,col=P.SUN if blocker else P.ACCENT,n=15)
    def paint_foot(self,c):
        w=c.w
        c.rect(0,4,w,1,0,P.LINE)
        c.icon(12,31,'log',P.ACCENT,19)
        c.label(31,31,'运行日志',14,P.MAIN,True)
        c.hit(0,5,112,48,'logs',self.toggle_logs,'收起日志' if self.opened else '展开日志  ·  Ctrl + L')
        preview=lv.tabs(self,c,112) if len(self.streams)>1 else 125
        if self.opened:
            c.button(w-292,15,108,32,'auto',self.autoscroll,'check' if self.var_autoscroll.get() else None,'自动滚动',
                     bg=P.TINT if self.var_autoscroll.get() else P.PANEL,col=P.ACCENT if self.var_autoscroll.get() else P.SUB)
            c.button(w-173,15,60,32,'wipe',self._clear_logs,None,'清空',bg=P.PANEL,tip='仅清空「'+self.streams[self.log_kind].name+'」记录')
        else:
            c.label(preview,31,self.last_line or '暂无输出',12,P.DIM,limit=w-preview-112)
            c.hit(preview,4,w-preview-100,49,'peek',self.toggle_logs)
        c.button(w-92,15,92,32,'expand',self.toggle_logs,'down' if self.opened else 'up','收起' if self.opened else '展开',bg=P.PANEL)
    def _open_dialog(self,kind,*args):
        """One live dialog per type, including the interval before its first Map."""
        if kind in self._dialogs:
            dialog=self._dialogs[kind]
            if dialog is None:  # still building: a Tk callback may re-enter here
                return
            if dialog.winfo_exists():
                if dialog.state() in ('iconic','withdrawn'):
                    dialog.deiconify()
                dialog.lift()
                dialog.focus_force()
                return dialog
        self._dialogs[kind]=None
        try:
            dialog=kind(self,*args)
            def forget(event):
                if event.widget is dialog and self._dialogs.get(kind) is dialog:
                    self._dialogs.pop(kind,None)
            dialog.bind('<Destroy>',forget,add='+')
            self._dialogs[kind]=dialog
            return dialog
        except Exception:
            self._dialogs.pop(kind,None)
            raise

    def _leave_page(self,force=False):
        self.guide.close()
        page=self.content_page
        if page is not None:
            if not force and not page.can_leave():return False
            self.hide_hint()
            self.content_page=None
            self.nav.focus_set()
            # Do not tear down a live model deployment merely because the user
            # opened another section.  Keep one hidden HubPage alive so its
            # worker, queue polling and cancellation button remain valid.
            if isinstance(page,HubPage) and page.busy and not force:
                self._background_hub_page=page
                page.place_forget()
                self.layout()
                self.toast('任务仍在后台进行，点「下载中心」查看。')
            else:
                page.destroy()
        return True

    def _show_page(self,kind,*args):
        if self._closing:return
        old=self.content_page
        if isinstance(old,kind) and (not args or old.spec.key==args[0].key):
            return old
        if not self._leave_page():return
        self.hide_hint()
        try:
            self.content_page=kind(self,*args)
        finally:
            self.layout()
        self.content_page.canvas.focus_set()
        return self.content_page

    def back_to_dashboard(self,force=False):
        if not self._leave_page(force):return False
        if not self.specs and not self.logs_full:
            self.open_quick_start()
            return True
        self.layout()
        self.body.focus_set()
        return True

    def open_components(self):
        return self._show_page(component_panel.Center)

    def open_art_studio(self):
        previous=self.content_page
        page=self.open_drawing()
        if page and page is not previous and not page.busy:page.shelf.show('flows')
        return page

    def open_drawing(self,key=None):
        from drawing.panel import Drawing
        page=self._show_page(Drawing)
        if page and key and not page.busy:page.choose(key)
        return page

    def open_lab(self,k=None):
        page=self._show_page(studio.Lab)
        if page and k:page.choose(k)
        return page

    def service_details(self,key):
        from service_origin import show
        show(self,key)

    def open_scheduler(self):
        return self._show_page(scheduling_ui.Schedule)

    def open_hardware(self):
        return self._show_page(studio.Hardware)

    def open_settings(self):
        return self._show_page(SettingsPage)

    def open_diagnostics(self):
        return self._show_page(EnvironmentPage)

    def _editor_key(self,event,method):
        if self.guide.panel:return 'break'
        page=self.content_page
        if isinstance(page,ConfigPage):
            return getattr(page,method)(event)

    def _page_scroll(self,event,direction):
        if self.guide.panel:
            surface=self.guide.panel.canvas
            surface.scroll(surface.offset+direction*surface.winfo_height())
            return 'break'
        page=self.content_page
        if isinstance(page,ConfigPage) or self.logs_full and page is None:return
        surface=page.canvas if page is not None else self.body
        surface.scroll(surface.offset+direction*surface.winfo_height())
        return 'break'

    def _outside(self,event):
        if self.guide.panel:return
        if isinstance(self.content_page,ConfigPage):
            self.content_page.outside(event)

    def combined_specs(self):
        specs=load_config()
        for k,s in self.components.specs(ModelSpec).items():specs.setdefault(k,s)
        for k,v in self.library.entries.items():
            if k not in specs:specs[k]=ModelSpec(**self.library.spec(v))
        return specs

    def rebuild(self):
        self.specs=self.combined_specs()
        self._sync_log_views()
        for key,spec in self.specs.items():
            if key in self.runtimes:
                rt=self.runtimes[key]
                rt.spec=spec
                if rt._runner is not None:rt._runner.spec=spec
            else:self.runtimes[key]=ModelRuntime(spec,self.log_queue)
        for key in set(self.runtimes)-set(self.specs):
            rt=self.runtimes[key]
            if managed.live(rt):self.specs[key]=rt.spec
            else:self.runtimes.pop(key)
        if self.current_cat in CATEGORIES and not self.nav_counts()[self.current_cat]:
            self.current_cat=SERVICES if self.current_cat in SERVICE_CATS else ALL
            self.body.scroll(0)
        self._path_issues={}
        self._probe_paths()
        self.redraw()

    # 日志上限：只留最近 500 行。Tk 的 Text 每多一行都要重算布局，
    # 1000 行时滚动和刷新都肉眼可见地变钝。
    MAX_LOG_LINES = 500

    def log(self, level: str, text: str, model: str = "panel") -> None:
        """单行日志入口（启动信息、面板自身提示走这里）。"""
        self.log_queue.put(("log",model,level,text))

    @property
    def log_text(self):return self.streams[self.log_kind].text
    @property
    def var_autoscroll(self):return self.streams[self.log_kind].follow
    @property
    def last_line(self):return self.streams[self.log_kind].last

    def _sync_log_views(self):
        if lv.SNOW not in self.streams and any(lv.channel(k,v)==lv.SNOW for k,v in self.specs.items()):
            self.streams[lv.SNOW]=lv.Stream(self,lv.SNOW,LOG_COLORS)

    def select_log(self,kind):
        if kind not in self.streams or self._closing:return
        if kind!=self.log_kind:
            self.streams[self.log_kind].hide()
            self.log_kind=kind
        self.opened=True
        self.hide_hint()
        self.layout()

    def _log_append(self,entries):
        # The stable key survives alias changes. Do not search the log body.
        if not entries or self._closing:return
        grouped={}
        for level,text,key in entries:
            spec=self.specs.get(key)
            channel=lv.channel(key,spec)
            if channel==lv.SNOW and channel not in self.streams:
                self.streams[channel]=lv.Stream(self,channel,LOG_COLORS)
            if channel==lv.SNOW and key in ('snowluma',links.BR):
                label='SnowLuma 2.4.2' if key==links.BR else 'SnowLuma 2.3.2'
            else:label=spec.name if spec else key
            grouped.setdefault(channel,[]).append((level,str(text),label))
        stamp=time.strftime('[%H:%M:%S] ')
        for kind,rows in grouped.items():
            self.streams[kind].append(rows,self.MAX_LOG_LINES,stamp)
        self.foot.schedule()

    def _clear_logs(self):
        self.streams[self.log_kind].clear()
        self.foot.schedule()

    # -------------------------------------------------------- 队列消费
    def _drain_queue(self) -> None:
        if self._closing:
            return
        self._visible=bool(self.winfo_viewable())
        ui_lifetime.drain()
        pending_logs = []       # 本轮攒下的日志，最后一次性写进 Text
        try:
            for _ in range(400):
                item = self.log_queue.get_nowait()
                kind = item[0]
                if kind == "log":
                    _, key, level, text = item
                    pending_logs.append((level,text,key))
                elif kind == "state":
                    _, key, state, _ = item
                    prev = self._last_state.get(key)
                    self._last_state[key] = state
                    if state!=prev:
                        if state!=STATE_RUNNING:self.usage.pop(key,None)
                        self.redraw()
                    if state == STATE_ERROR and prev != STATE_ERROR:
                        spec = self.specs.get(key)
                        target=lv.NAMES[lv.channel(key,spec)]
                        self.toast(
                            f"{spec.name if spec else key} 异常退出，请查看「{target}」日志",
                            "error",
                        )
                elif kind in ("ram", "usage"):
                    _, key, payload, _ = item
                    if self.usage.get(key)!=payload:
                        self.usage[key]=payload
                        self.body.schedule()
                elif kind=='path-hints':
                    _,specs,issues=item
                    if specs is self.specs:self._paths_pending=False
                    if specs is self.specs and self._path_issues!=issues:
                        self._path_issues=issues
                        self.body.schedule()
                        page=self.content_page
                        if isinstance(page,HubPage) and page.screen=='starter' and not page.busy:
                            page.wizard.refresh()
                            page.paint()
                elif kind=='meter':
                    _,self.ram,self.vmem,self.hardware=item
                    self.gpu_time=time.monotonic()
                    self.top.schedule()
        except queue.Empty:
            pass
        except Exception:
            pending_logs.append(("err", "UI 队列异常：" + traceback.format_exc(limit=2), "panel"))

        if pending_logs:
            self._log_append(pending_logs)

        # 托盘线程发来的界面动作，在这里（Tk 主线程）执行
        try:
            while True:
                action = self.ui_queue.get_nowait()
                if action == "show":
                    self._show_window()
                elif action == "tray_off" and self.state()=="withdrawn":
                    self._show_window()
                elif isinstance(action,tuple) and action[0]=='notice':
                    if action[2]!='ok' or not isinstance(self.content_page,studio.Lab):
                        self.toast(action[1],action[2],ms=5200)
                elif action in ('redraw','finished'):
                    if action=='finished' and self.manager.stop_requested and not self.manager.busy:
                        self.manager.stop_owned(self.manager.closing)
                    self.redraw()
                elif action=='recover-models':self.manager.recover_one()
                elif action=='exit-ready':
                    self._finish_exit()
                    return
                elif action == "quit":
                    self._quit_app()
        except queue.Empty:
            pass
        except Exception:
            self.log("err", "托盘动作异常：" + traceback.format_exc(limit=2))

        # Auto-install is a user preference, not a reason to keep the download
        # center open.  Promote a READY queue item to a hidden HubPage so the
        # verification/install worker can continue while the user browses the
        # rest of the application.
        self._maybe_auto_install()
        self.after(80, self._drain_queue)

    def _maybe_auto_install(self):
        if self._closing or self.manager.busy:
            return
        try:
            jobs=self.transfers.snapshots()
            states=tuple((j['id'],j['state']) for j in jobs)
            if states!=getattr(self,'_task_states',()):
                self._task_states=states
                self.nav.schedule()
            row=next((j for j in jobs if j.get('state')==downloads.READY and j.get('auto')),None)
        except Exception:
            return
        if row is None:
            return
        current=self.content_page
        if isinstance(current,HubPage) and current.busy:
            return
        background=getattr(self,'_background_hub_page',None)
        if background is not None and background.winfo_exists():
            if background.busy:
                return
            page=background
        elif isinstance(current,HubPage):
            if current.screen!='tools' or current.tools.prompt or current.tools.tab!='downloads':return
            page=current
        else:
            try:
                page=HubPage(self)
                page.go('tools')
                page.place_forget()
                self._background_hub_page=page
            except Exception as exc:
                self.log('warn','后台安装任务未能创建：'+str(exc))
                return
        try:
            page.tools.jobs=page.tools.snapshots()
            page.tools.install(row,True)
            self.nav.schedule()
        except Exception as exc:
            self.log('warn','后台安装任务未能启动：'+str(exc))

    def open_task_center(self):
        """Open the running deployment or the persistent download queue."""
        page=self.open_hub('tools')
        if page:
            page.tools.choose('全部')
        return page

    def _watchdog_loop(self):
        while not self._closing:
            try:
                if self.manager.pool:self.manager.pool.sample()
                for k,rt in list(self.runtimes.items()):
                    if self._closing:break
                    self.manager.poll(k,rt)
                    used=getattr(getattr(rt,'gate',None),'last_success',0)
                    if used:self.history.use(k,used)
                    if rt.state==STATE_RUNNING and self._visible:
                        sample=rt.usage() or {}
                        if managed.live(rt) and sample.get('vram_mb'):
                            self.manager.peak[k]=max(self.manager.peak.get(k,0),sample['vram_mb'])
                        self.log_queue.put(('usage',k,sample,''))
            except Exception as exc:
                self.log('warn',f'状态刷新异常：{exc}')
            if self.manager.owned_watch:self.ui_queue.put('recover-models')
            time.sleep(2)

    def _runtime_active(self,rt):
        return self.manager.active(rt)

    def _conflicting_active(self,key):
        return [r for k,r in self.runtimes.items() if k!=key and
                links.incompatible(self.specs[key],r.spec) and self._runtime_active(r)]

    def start_model(self,key):
        if key in self.library.entries and not self.specs[key].command:return self.open_config(key)
        if self.manager.busy:return self.toast('已有操作进行中，请稍候。','error')
        spec=self.specs[key]
        blockers=self._conflicting_active(key)
        if blockers:
            messagebox.showwarning('资源冲突','请先停止：'+ '、'.join(r.spec.name for r in blockers),parent=self)
            return
        swap=[rt for k,rt in self.runtimes.items() if links.collision(spec,rt.spec) and self._runtime_active(rt)]
        if swap:
            if any(not managed.live(rt) for rt in swap):
                return self.toast('同组服务由外部启动，请在原程序中停止。','error')
            if not messagebox.askyesno('切换服务',f'停止 {swap[0].spec.name} 再启动 {spec.name}？\n切换期间服务会短暂中断，AstrBot 的配置不会变。',parent=self):return
        if key in ('embedding','reranker') and not swap:
            if not messagebox.askyesno('启用备用模型',f'这将使用 {spec.port} 的备用模型。主用 AstrBot 方案需要另一份权重，确认按备用方案启动？',parent=self):return
        if key==links.SHIM and 'qwen35' in self.runtimes and self.runtimes['qwen35'].state!=STATE_RUNNING:
            if not messagebox.askyesno('上游模型','适配器需要 Qwen3.5。是否同时启动 8894 的对话模型？',parent=self):return
            return self.start_plan(['qwen35',key])
        return self.manager.request([key],switch=swap[0].spec.key if swap else None)

    def start_plan(self,keys):
        reason=links.plan_error(keys,self.specs)
        if reason:return self.toast(reason,'error')
        self.manager.request(keys)

    def stop_model(self,key):
        if not managed.live(self.runtimes[key]):
            return self.toast('这是外部进程，请在原程序中停止。','error')
        if key=='qwen35' and links.SHIM in self.runtimes and self._runtime_active(self.runtimes[links.SHIM]):
            if not messagebox.askyesno('关联服务','停止后 8896 的接口适配器将等待上游，确认停止？',parent=self):return
        self.manager.request([key],'stop')

    def open_plan(self):
        if self.manager.busy:return self.toast('正在处理其他操作。','error')
        if not PERSONAL:return self.start_all()
        return self._open_dialog(PlanDialog)

    def start_all(self):
        """Legacy 'compatible services' action, with a preview before dispatch."""
        candidates=[]
        for key in managed.priority(self.specs):
            spec=self.specs[key]
            if self._runtime_active(self.runtimes[key]) or spec.missing_reason():continue
            others=[rt.spec for rt in self.runtimes.values() if self._runtime_active(rt)]
            others.extend(self.specs[k] for k in candidates)
            if any(links.collision(spec,item) or links.incompatible(spec,item) for item in others):continue
            candidates.append(key)
        candidates.sort(key=lambda k:k==links.SHIM)
        if not candidates:return self.toast('没有可追加的兼容服务')
        labels='\n'.join('• '+links.LABEL.get(k,self.specs[k].name) for k in candidates)
        if messagebox.askyesno('启动全部兼容服务',f'将启动以下服务，不停止已在运行的项目：\n\n{labels}',parent=self):
            self.start_plan(candidates)

    def stop_all(self):
        self.manager.stop_owned()

    def open_config(self,key):
        if key.startswith(components.PREFIX):
            page=self.open_components()
            if page:page.settings(key)
            return page
        if key in self.library.entries:
            page=self.open_hub()
            if page:page.detail(key)
            return page
        return self._show_page(ConfigPage,self.runtimes[key].spec)

    def restart_bridge(self,key):
        if not managed.live(self.runtimes[key]):
            return self.toast('仅可重启本次由林枢启动的服务。','error')
        self.manager.request([key],'restart')
    def open_hub(self,screen='home',kind=None):
        current=self.content_page
        if isinstance(current,HubPage) and current.busy:return current
        background=getattr(self,'_background_hub_page',None)
        if background is not None and background.winfo_exists():
            if current is not background:
                if not self._leave_page():return
                self.content_page=background
                self.layout()
            page=background
        else:
            self._background_hub_page=None
            page=self._show_page(HubPage)
        if page:page.go(screen,kind)
        return page

    def open_companion(self):
        return self._show_page(companion_ui.Wizard)

    def open_quick_start(self,section='home'):
        page=self._show_page(quick_start.QuickStart)
        if page:page.select(section)
        return page

    def hub_drop(self,paths):
        self.guide.close()
        if isinstance(self.content_page,component_panel.Center):return self.content_page.drop(paths)
        page=self.open_hub()
        if page:page.scan(paths)

    def import_model(self):
        return self.open_hub()

    def _legacy_import_model(self) -> None:
        """选 zip → 后台解压 → 嗅探 → 弹确认框。"""
        path = filedialog.askopenfilename(
            title="选择模型压缩包",
            filetypes=[("压缩包", "*.zip"), ("所有文件", "*.*")],
            parent=self)
        if not path:
            return
        self.log("info", f"开始导入：{path}")
        threading.Thread(target=self._import_prepare, args=(path,),
                         daemon=True, name="import-prepare").start()

    def _import_prepare(self,zip_path):
        import zipfile
        staging=None
        try:
            os.makedirs(IMPORT_TMP,exist_ok=True)
            staging=tempfile.mkdtemp(prefix='linshu-',dir=IMPORT_TMP)
            tmp_root=os.path.join(staging,'unpacked')
            os.mkdir(tmp_root)
            name=os.path.splitext(os.path.basename(zip_path))[0]
            with zipfile.ZipFile(zip_path) as zf:
                members=zf.infolist()
                total=sum(i.file_size for i in members)
                if total>shutil.disk_usage(staging).free:raise OSError('可用磁盘空间不足')
                self.log('info',f'正在解压 {len(members)} 个条目，约 {total/1048576:.1f} MB')
                for entry in members:
                    pieces=entry.filename.replace('\\','/').split('/')
                    if any(':' in p or p in ('.','..') for p in pieces) or not pieces[0]:
                        raise ValueError('压缩包内含无效路径')
                zf.extractall(tmp_root)
            items=os.listdir(tmp_root)
            if len(items)==1 and os.path.isdir(os.path.join(tmp_root,items[0])):
                tmp_root=os.path.join(tmp_root,items[0])
                name=items[0]
            files=[os.path.join(base,f) for base,_,fs in os.walk(tmp_root) for f in fs]
            if not files:raise ValueError('压缩包中没有文件')
            category,port,kw=sniff_model_category(files)
            entries=sniff_entry_files(tmp_root)
            self.log('ok',f'已解压 {len(files)} 个文件，推测分类：{category}')
            self.after(0,lambda:ImportDialog(self,name,tmp_root,category,port,entries,staging))
        except Exception as exc:
            cleanup_import(staging)
            self.log('err',f'导入准备失败：{exc}')
            if not self._closing:
                self.after(0,lambda err=str(exc):messagebox.showerror('导入失败',err,parent=self))
    def finish_import(self, name: str, tmp_root: str, category: str,
                      port: Optional[int], command: list, alias: str,
                      is_bridge: bool, hide_window: bool) -> bool:
        target=os.path.join(MODELS_DIR,name)
        if (self.manager.busy or not name or name!=os.path.basename(name) or name.endswith(('.',' '))
                or os.path.dirname(os.path.realpath(target))!=os.path.realpath(MODELS_DIR)):
            messagebox.showerror('暂不能导入','请检查模型目录名，或等待当前操作结束。',parent=self)
            return False
        if os.path.exists(target):
            messagebox.showerror('名字重复','已存在：'+target,parent=self)
            return False
        # 命令里的临时路径替换成最终路径
        fixed = [str(p).replace(tmp_root, target) for p in command]
        # key 只留小写字母/数字/下划线：中文和连字符都换成下划线，避免 JSON 键里带奇怪字符
        key = re.sub(r"[^0-9a-z_]+", "_", name.lower()).strip("_") or "model"
        while key in self.specs:
            key += "_2"
        spec = ModelSpec(key=key, name=name, command=fixed, cwd=target,
                         port=port, display_name=alias or guess_alias(name),
                         category=category, is_bridge=is_bridge,
                         hide_window=hide_window)
        try:
            reason=links.validate(spec,self.specs,False)
            if reason:raise ValueError(reason)
            os.makedirs(MODELS_DIR,exist_ok=True)
            links.import_commit(tmp_root,target,lambda:save_config({**self.specs,key:spec}))
        except Exception as exc:
            self.log('err',f'导入未完成：{exc}')
            messagebox.showerror('未导入',str(exc),parent=self)
            return False
        self.rebuild()
        self.select_cat(spec.final_category())
        self.log('ok',f'导入完成：{name} → {target}')
        return True
    def open_market(self) -> None:
        self.open_hub('market')

    def open_dir(self, key: str) -> None:
        if key in self.library.entries:
            it=self.library.entries[key]
            if not it['path']:return self.open_config(key)
            return os.startfile(os.path.dirname(it['path'])) if os.path.isfile(it['path']) else self.toast('原文件已移动','error')
        path = self.runtimes[key].spec.cwd or MODELS_DIR
        if os.path.isdir(path):
            os.startfile(path)
        else:
            messagebox.showwarning("目录不存在", f"找不到目录：\n{path}", parent=self)

    # -------------------------------------------------------- 托盘 / 退出
    def _build_tray(self) -> None:
        """建系统托盘。pystray.run() 会阻塞，所以必须跑在守护线程里。"""
        if not _HAS_TRAY:
            self.log("warn", "系统托盘不可用，关闭前将询问是否退出。")
            return
        image = self._icon_img
        if image is None:
            self.log("warn", "生成图标失败（缺 Pillow），托盘仍可用但图标为空白")
        menu = _pystray.Menu(
            _pystray.MenuItem("显示主界面", self._tray_show, default=True),
            _pystray.MenuItem("彻底退出", self._tray_quit),
        )
        try:
            self._tray = _pystray.Icon("linshu", image, "林枢 · 松间", menu)
            threading.Thread(target=self.tray_main, daemon=True, name="tray").start()

        except Exception as exc:
            self._tray = None
            self.log("err", f"托盘创建失败：{exc}")

    # 托盘菜单回调跑在托盘线程 → 只往 ui_queue 丢动作，由 Tk 线程执行
    def _tray_show(self, *_args) -> None:
        self.ui_queue.put("show")

    def _tray_quit(self, *_args) -> None:
        self.ui_queue.put("quit")

    def _show_window(self) -> None:
        try:
            self.deiconify()
            self.lift()
            self.focus_force()
            self.log("info", "从托盘恢复窗口")
        except Exception:
            pass

    def _quit_app(self):
        if self._closing or self.manager.closing:return
        if ((isinstance(self.content_page,component_panel.Center) or getattr(self.content_page,'modules',None))
                and getattr(self.content_page,'busy',False)) or (
                isinstance(self.content_page,companion_ui.Wizard) and self.content_page.writing):
            self.content_page.quit_pending=True
            self.content_page.abort()
            return
        task=self.content_page if isinstance(self.content_page,HubPage) else getattr(self,'_background_hub_page',None)
        if task is not None and getattr(task,'busy',False):
            task.quit_pending=True
            task.abort()
            return
        if isinstance(self.content_page,ConfigPage):
            if self.state()=='withdrawn':self._show_window()
            if not self.content_page.can_leave():return
        if self.art_transfer.active:
            self.art_transfer.close()
            self.after(250,self._quit_app)
            return
        self.transfers.close()
        self.log('info','准备退出，仅停止本次启动的服务。')
        self.manager.stop_owned(True)

    def _finish_exit(self):
        self._closing=True
        owner=getattr(self,'art_owner',None)
        if owner and owner.proc is not None:
            def release_art():
                try:
                    owner.stop()
                except Exception:
                    # Never stop a busy or externally launched service.
                    pass
            threading.Thread(target=release_art, name='comfy-close', daemon=False).start()
        if self.manager.pool:self.manager.pool.dead.set()
        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
            self._tray = None
        release_single_instance()      # 放掉互斥量，下次双击才能正常起
        self.log("info", "已退出")
        self.after(120, self.destroy)

    def _on_close(self) -> None:
        if self.exit_on_close:
            return self._quit_app()
        if self._tray is None or not self.tray_ready:
            if messagebox.askyesno("退出林枢", "托盘不可用。退出将停止本次由林枢启动的服务，确定退出？\n如需保留服务，请选「否」并最小化窗口。",parent=self):
                self._quit_app()
            return
        self.withdraw()
        self.log("info", "窗口已隐藏到系统托盘（右键托盘图标可唤回）")


# ---------------------------------------------------------------- 单实例保护
MUTEX_NAME = "LinShu_Model_Manager_Mutex" if PERSONAL else "LinShu_Public_Library_Mutex"
ERROR_ALREADY_EXISTS = 183
_mutex_handle = None          # 全局持有，退出时显式 CloseHandle


def acquire_single_instance() -> bool:
    """用命名互斥量保证全系统只有一个「林枢」。

    返回 True = 我是第一个，可以继续；
    返回 False = 已经有一个在跑，调用方应当提示并退出。
    创建失败（极端情况）时不拦人，避免 API 异常把程序锁死。
    """
    global _mutex_handle
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL,
                                          wintypes.LPCWSTR)
        handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
        last_error = ctypes.get_last_error()
        if not handle:
            return True
        if last_error == ERROR_ALREADY_EXISTS:
            # 只是拿到了别人已存在互斥量的句柄，先关掉再说
            kernel32.CloseHandle(handle)
            return False
        _mutex_handle = handle
        return True
    except Exception:
        return True


def release_single_instance() -> None:
    """彻底退出时主动释放（进程结束系统也会释放，这里是双保险）。"""
    global _mutex_handle
    if _mutex_handle:
        try:
            ctypes.windll.kernel32.CloseHandle(_mutex_handle)
        except Exception:
            pass
        _mutex_handle = None


def focus_existing_instance() -> None:
    """把已经在跑的那个「林枢」窗口拎到最前面（它可能正躺在托盘里）。"""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, "林枢")
        if hwnd:
            user32.ShowWindow(hwnd, 9)          # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def notify_already_running() -> None:
    """第二个实例：先把老窗口叫出来，再弹框提示，然后什么都不做。"""
    focus_existing_instance()
    try:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        messagebox.showinfo(
            "林枢",
            "已有林枢正在运行。切换版本前，请在托盘退出原版（会停止模型服务）。",
            parent=root,
        )
        root.destroy()
    except Exception:
        # 连弹窗都失败也不能让第二个实例继续跑
        pass



def verify_ui():
    """显式 --check-ui 模式：检查安装、配置和启动窗口；不发起任何模型启停。"""
    from pathlib import Path
    from PIL import ImageGrab
    report=Path.cwd()/'ui-check.txt'
    report.write_text('starting\n',encoding='utf8')
    app=App()
    problems=[]
    def issue(*exc):
        problems.append(''.join(traceback.format_exception(*exc)))
    app.report_callback_exception=issue
    def finish():
        try:
            assert _HAS_RUNNERS and _HAS_TRAY
            assert app.content_page is None
            assert all(rt._runner is not None for rt in app.runtimes.values())
            assert app.banner_size and app.body.targets
            assert app.nav_counts()[ALL]+app.nav_counts()[SERVICES]==len(app.specs)
            if 'shim-8896' in app.specs:
                assert app.specs['shim-8896'].final_category()==ADAPTER
                assert 'shim-8896' not in app.visible_keys()
            assert app.ram[1] and len(app.specs)>0
            assert (Path(MODEL_ROOT)/'manager_config.json').is_file()
            if 'snowluma' in app.specs and links.BR in app.specs:
                assert {'logs-main','logs-snow'}<={t[4] for t in app.foot.targets}
                app._log_append([('info','test-bridge-old','snowluma'),('ok','test-bridge-new',links.BR),('info','test-panel-message','panel')])
                main,snow=app.streams[lv.MAIN],app.streams[lv.SNOW]
                a,b=main.raw.get('1.0','end'),snow.raw.get('1.0','end')
                assert 'test-panel-message' in a and 'test-bridge-' not in a
                assert 'test-bridge-old' in b and 'test-bridge-new' in b and 'test-panel-message' not in b
                snow.clear()
                assert not snow.lines and main.raw.get('1.0','end')==a
            pic=ImageGrab.grab(window=app.winfo_id())
            pic.save('ui-check.png')
        except Exception:
            problems.append(traceback.format_exc())
        finally:
            app._closing=True
            if app._tray is not None:app._tray.stop()
            result='\n'.join(problems) if problems else f'OK: {len(app.specs)} entries, {len(app.body.targets)} targets; runners loaded; tray ready: {app.tray_ready}; log streams: {len(app.streams)}.'
            report.write_text(result,encoding='utf8')
            app.destroy()
    if '--check-config' in sys.argv and 'reranker' in app.specs:
        def check_window():
            dialog=app.open_config('reranker')
            def check_fields():
                try:
                    assert app.open_config('reranker') is dialog
                    assert dialog.winfo_toplevel() is app and app.nav.winfo_ismapped()
                    assert not app.body.winfo_ismapped() and not dialog.grab_current()
                    assert dialog.e_cmd.winfo_ismapped() and dialog.e_port.winfo_ismapped()
                    assert dialog.e_cmd.get('1.0','end-1c')==dialog.cmd_default
                    assert dialog.address()==dialog.spec.base_url()
                    assert dialog.snapshot()==dialog.baseline
                    assert dialog.e_port.cget('state')=='readonly'
                except Exception:
                    problems.append(traceback.format_exc())
                app.back_to_dashboard(force=True)
            dialog.later(1100,check_fields)
        app.after(700,check_window)
    if '--check-config' in sys.argv:
        def check_plan():
            d=app.open_plan()
            def verify():
                try:
                    assert app.open_plan() is d and d._native_frame_status[1]
                    assert d.canvas.targets and d.keys()==list(links.COMMON)
                    d.choose(1)
                    assert d.keys()==list(links.LEGACY)
                except Exception:
                    problems.append(traceback.format_exc())
                d.destroy()
            d.after(900,verify)
        app.after(2400,check_plan)
        def check_settings():
            d=app.open_settings()
            def verify():
                try:
                    assert d.winfo_ismapped() and d.winfo_toplevel() is app
                    assert app.nav.winfo_ismapped() and d.winfo_x()==app.nav.winfo_width()
                    assert all(app.open_settings() is d for _ in range(30))
                    assert len([t for t in d.canvas.targets if t[4].startswith('theme-') and t[4]!='theme-reset'])==8
                    original=P.key,P.accent_key
                    target='sky' if P.key=='mist' else 'mist'
                    app.apply_appearance(target,'violet',persist=False)
                    assert P.light and app.nav.cget('bg')==P.SIDE and app.search.cget('fg')==P.MAIN
                    assert d.transition and d.canvas._fade
                    def after_fade():
                        try:
                            assert not d.transition and not d.canvas._fade
                            assert d.frame_colors==(P.BASE,P.MAIN,P.LINE)
                            d.canvas.event_generate('<MouseWheel>',delta=-120)
                            if d.canvas.limit:assert d.canvas._wheel.timer and not d.canvas.offset
                            d.later(350,after_scroll)
                        except Exception:
                            problems.append(traceback.format_exc())
                    def after_scroll():
                        try:
                            assert not d.canvas._wheel.timer
                            assert d.canvas.offset==min(d.canvas.unit,d.canvas.limit)
                            app.apply_appearance(*original,persist=False)
                            assert len([w for w in app.winfo_children() if isinstance(w,SettingsPage)])==1
                            app.back_to_dashboard()
                            assert app.content_page is None
                        except Exception:
                            problems.append(traceback.format_exc())
                    d.later(450,after_fade)
                except Exception:
                    problems.append(traceback.format_exc())
            d.later(670,verify)
        app.after(3650,check_settings)
    app.after(6000,finish)
    app.mainloop()



def main() -> None:
    # ① 单实例保护必须在最前面：创建窗口、读配置、起托盘之前就拦住
    if "--check-ui" not in sys.argv and '--check-library' not in sys.argv and not acquire_single_instance():
        notify_already_running()
        sys.exit(0)
    try:
        ctk.deactivate_automatic_dpi_awareness()
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    try:
        if '--check-library' in sys.argv or ('--check-ui' in sys.argv and not PERSONAL):
            import check_library
            if '--check-library' not in sys.argv:sys.argv.append('--check-library')
            check_library.run(sys.modules[__name__])
        elif '--check-ui' in sys.argv:
            verify_ui()
        else:
            App().mainloop()
    finally:
        release_single_instance()


if __name__ == "__main__":
    main()
