"""catalog_loader.py — 林枢 v4 Step 1：配置驱动的模型清单加载器。

设计目标（见 docs/ARCHITECTURE-v4.md）：
  1) 模型「是什么」写在 catalog/*.yaml|*.json 里，不写在代码里；
  2) 本模块只负责「读文件 + 映射成面板认识的字段」，不 import 面板、不启动任何进程；
  3) 缺 pyyaml 时退回只读 JSON（不硬依赖第三方库，打包不会因此失败）。

输出结构（与 ai_model_center.default_specs() 同构）：
    {"embedding": {"name": ..., "command": [...], "cwd": ..., "port": 8891, ...}, ...}
键 = metadata.id；值 = ModelSpec 的 kwargs（不含 key）。
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional

API_VERSION = "linshu/v1"
CATALOG_DIRNAME = "catalog"

# capabilities -> 面板分类标签（侧栏文案的唯一来源）
CAP_LABEL: Dict[str, str] = {
    "chat": "对话模型",
    "embedding": "检索模型",
    "rerank": "排序模型",
    "tts": "文字转语音",
    "asr": "语音转文字",
    "image": "生图模型",
    "video": "视频生成",
    "judge": "判断模型",
    "bridge": "桥接协议",
}

UNCATEGORIZED = "未分类"
BRIDGE_LABEL = "桥接协议"

_DEFAULT_FIELDS: Dict[str, Any] = {
    "name": "",
    "command": [],
    "cwd": "",
    "port": None,
    "env": {},
    "display_name": "",
    "category": "",
    "group": "",
    "serves": "",
    "hide_window": True,
    "webui_password": "",
    "is_bridge": False,
}


# --------------------------------------------------------------------------- #
# YAML 支持：有 pyyaml 就用；没有则只认 JSON（并在日志里说明）
# --------------------------------------------------------------------------- #
def _load_yaml_module():
    try:
        import yaml  # type: ignore

        return yaml
    except Exception:
        return None


def _read_document(path: str, warnings: List[str]) -> List[Dict[str, Any]]:
    """读一个文件，返回它包含的 manifest 列表（支持单文档或 kind: Catalog 包裹）。"""
    ext = os.path.splitext(path)[1].lower()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        warnings.append(f"读取失败 {os.path.basename(path)}: {exc}")
        return []

    if ext in (".yaml", ".yml"):
        yaml = _load_yaml_module()
        if yaml is None:
            warnings.append(
                f"跳过 {os.path.basename(path)}：当前 Python 没有 pyyaml（可 pip install pyyaml，或改用 .json）"
            )
            return []
        try:
            docs = list(yaml.safe_load_all(text))
        except Exception as exc:
            warnings.append(f"YAML 解析失败 {os.path.basename(path)}: {exc}")
            return []
    elif ext == ".json":
        try:
            docs = [json.loads(text)]
        except Exception as exc:
            warnings.append(f"JSON 解析失败 {os.path.basename(path)}: {exc}")
            return []
    else:
        return []

    out: List[Dict[str, Any]] = []
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        kind = str(doc.get("kind", "Model"))
        if kind == "Catalog":
            for item in doc.get("models") or []:
                if isinstance(item, dict):
                    out.append(item)
        elif kind == "Model":
            out.append(doc)
    return out


# --------------------------------------------------------------------------- #
# manifest -> ModelSpec 字段
# --------------------------------------------------------------------------- #
def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        # Windows 路径里有反斜杠，别用 shlex；只按空白切分并保留引号内容
        return [p.strip('"') for p in re.findall(r'"[^"]*"|\S+', value) if p.strip('"')]
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    return [str(value)]


def _as_int(value: Any) -> Optional[int]:
    try:
        if value is None or value == "":
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def _port_from_url(url: str) -> Optional[int]:
    m = re.search(r":(\d{2,5})(?:/|$)", url or "")
    return int(m.group(1)) if m else None


def _pick_category(manifest: Dict[str, Any]) -> str:
    spec = manifest.get("spec") or {}
    ui = spec.get("ui") or {}
    explicit = (ui.get("category") or "").strip()
    caps = [str(c).lower() for c in _as_list(spec.get("capabilities"))]
    if explicit:
        return explicit
    # 一个模型可属多类，侧栏取第一个可识别的
    for cap in caps:
        if cap in CAP_LABEL:
            return CAP_LABEL[cap]
    return UNCATEGORIZED


def manifest_to_fields(manifest: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """把一个 manifest 映射成 ModelSpec 的 kwargs。缺 id 或缺可执行信息则返回 None。"""
    meta = manifest.get("metadata") or {}
    spec = manifest.get("spec") or {}
    runner = spec.get("runner") or {}
    endpoint = spec.get("endpoint") or {}
    lifecycle = spec.get("lifecycle") or {}
    ui = spec.get("ui") or {}
    secrets = spec.get("secrets") or {}

    key = str(meta.get("id") or "").strip()
    if not key:
        return None

    command = _as_list(runner.get("command"))
    base_url = str(endpoint.get("base_url") or "")
    port = _as_int(endpoint.get("port")) or _port_from_url(base_url)

    # 外部引擎（Ollama / vLLM）没有自己的进程：命令用兜底 ensure_command
    if not command:
        command = _as_list(runner.get("ensure_command"))

    caps = [str(c).lower() for c in _as_list(spec.get("capabilities"))]
    adopt = lifecycle.get("adopt") or {}
    cmdline_hint = _as_list(adopt.get("cmdline_contains"))
    model_names = _as_list(endpoint.get("model_names"))

    fields = dict(_DEFAULT_FIELDS)
    fields.update(
        {
            "name": str(meta.get("name") or meta.get("display_name") or key),
            "command": command,
            "cwd": str(runner.get("cwd") or ""),
            "port": port,
            "env": {str(k): str(v) for k, v in (runner.get("env") or {}).items()},
            "display_name": str(meta.get("display_name") or ""),
            "category": _pick_category(manifest),
            "group": str(lifecycle.get("exclusive_group") or ""),
            "serves": (cmdline_hint[0] if cmdline_hint else (model_names[0] if model_names else "")),
            "hide_window": bool(runner.get("hidden_window", True)),
            "webui_password": str(ui.get("webui_password") or secrets.get("webui_password") or ""),
            "is_bridge": ("bridge" in caps) or str(runner.get("type") or "") == "http-bridge",
            # v4 Step 2：运行时类型交给 runners 包（空 = local-process）
            "runner": str(runner.get("type") or ""),
        }
    )
    return fields


# --------------------------------------------------------------------------- #
# 对外入口
# --------------------------------------------------------------------------- #
def catalog_dir(model_root: str) -> str:
    return os.path.join(model_root, CATALOG_DIRNAME)


def load_catalog(model_root: str) -> Dict[str, Dict[str, Any]]:
    """读 <model_root>/catalog/ 下所有 *.yaml|*.yml|*.json，按文件名排序合并。

    返回 {id: fields}；同名 id 后者覆盖前者（便于 catalog\99-user.yaml 做局部覆盖）。
    读不到任何东西时返回 {}（调用方应回落到代码内置默认值）。
    """
    warnings: List[str] = []
    folder = catalog_dir(model_root)
    specs: Dict[str, Dict[str, Any]] = {}

    if not os.path.isdir(folder):
        return {}

    names = sorted(
        n for n in os.listdir(folder) if os.path.splitext(n)[1].lower() in (".yaml", ".yml", ".json")
    )
    for name in names:
        path = os.path.join(folder, name)
        for manifest in _read_document(path, warnings):
            api = str(manifest.get("apiVersion") or API_VERSION)
            if api != API_VERSION:
                warnings.append(f"跳过 {name} 中的 {manifest.get('metadata', {}).get('id', '?')}：apiVersion={api}")
                continue
            fields = manifest_to_fields(manifest)
            if not fields:
                continue
            specs[str(manifest["metadata"]["id"]).strip()] = fields

    if warnings:
        for line in warnings:
            print(f"[catalog] {line}")
    if specs:
        print(f"[catalog] 已加载 {len(specs)} 个模型定义（来自 {folder}）")
    return specs


def describe(specs: Dict[str, Dict[str, Any]]) -> str:
    if not specs:
        return "(空)"
    rows = [f"{k}[{v.get('category')}|端口 {v.get('port')}]" for k, v in specs.items()]
    return " ".join(rows)


if __name__ == "__main__":  # 便于手工自检：python catalog_loader.py E:\model
    import sys

    root = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)))
    loaded = load_catalog(root)
    print(describe(loaded))
    for k, v in loaded.items():
        print(f"  {k}: {v['name']} | {v['category']} | port={v['port']} | cmd={v['command'][:2]}")
