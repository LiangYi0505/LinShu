"""Read only environment checks used by the LinShu Beta21 diagnostics page.

The doctor deliberately checks paths that are already present in LinShu's
configuration.  It does not enumerate model weights or start/stop services.
That keeps the page quick even when the model library is large.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
from typing import Any, Iterable, Mapping


@dataclass(frozen=True)
class Finding:
    key: str
    title: str
    status: str  # ok, warn, error, info
    detail: str


def _path(value: Any) -> Path | None:
    if value is None or value == "":
        return None
    try:
        return Path(os.fspath(value))
    except (TypeError, ValueError):
        return None


def _exists(path: Path | None) -> bool:
    try:
        return bool(path and path.exists())
    except OSError:
        return False


def _short(path: Path | None) -> str:
    return str(path) if path is not None else "未配置"


def _iter_specs(specs: Any) -> Iterable[tuple[str, Any]]:
    if isinstance(specs, Mapping):
        return specs.items()
    return ()


_WEIGHT_SUFFIXES = {".gguf", ".safetensors", ".bin", ".onnx", ".pt", ".pth", ".ckpt"}
_PROGRAM_SUFFIXES = {".exe", ".py", ".pyw", ".mjs", ".js", ".bat", ".cmd"}


def _explicit_model_paths(command: Iterable[Any]) -> Iterable[Path]:
    """Yield only command arguments that clearly name a local model file.

    ``--model`` is also used by TTS servers for a logical model ID, so a bare
    name such as ``Qwen3-TTS-...`` must not be treated as a missing filesystem
    path.  Absolute paths and known weight extensions are unambiguous.
    """
    args = list(command or ())
    for index, value in enumerate(args[:-1]):
        if str(value).lower() not in {"-m", "--model", "--model-path", "--checkpoint", "--weights"}:
            continue
        candidate = _path(args[index + 1])
        if candidate is None:
            continue
        try:
            if candidate.is_absolute() or candidate.suffix.lower() in _WEIGHT_SUFFIXES:
                yield candidate
        except OSError:
            continue


def _iter_config_files(root: Path) -> Iterable[Path]:
    """Return small, user editable config files without touching model data."""
    names = {
        "manager_config.json", "linshu_library.json", "webui_tokens.json",
        "linshu_appearance.json", "settings.json", "config.json",
    }
    seen: set[Path] = set()
    for folder in (root, root / "config", root / "settings", root / "scripts"):
        if not folder.is_dir():
            continue
        try:
            for path in folder.iterdir():
                if path.is_file() and (path.name in names or path.suffix.lower() in {".json", ".yaml", ".yml", ".ini", ".toml"}):
                    # A huge JSON file is not a configuration file in practice;
                    # skip it so a diagnostics click never turns into a scan.
                    try:
                        if path.stat().st_size <= 2 * 1024 * 1024:
                            resolved = path.resolve()
                            if resolved not in seen:
                                seen.add(resolved)
                                yield path
                    except OSError:
                        continue
        except OSError:
            continue


def scan(root: str | os.PathLike[str], specs: Mapping[str, Any] | None = None,
         library: Any = None) -> dict[str, Any]:
    """Inspect the configured LinShu environment and return a serialisable report."""
    root_path = Path(root).expanduser()
    findings: list[Finding] = []

    data_ok = _exists(root_path)
    findings.append(Finding(
        "data-root", "数据根目录", "ok" if data_ok else "error",
        f"{_short(root_path)}  ·  {'已找到' if data_ok else '目录不存在'}",
    ))

    store = _path(getattr(library, "store", None)) if library is not None else root_path / "models"
    store_ok = _exists(store)
    findings.append(Finding(
        "model-store", "模型存储目录", "ok" if store_ok else "warn",
        f"{_short(store)}  ·  {'已找到' if store_ok else '尚未创建'}",
    ))

    engines = getattr(library, "engines", None)
    engine_home = _path(getattr(engines, "home", None)) if engines is not None else root_path / "engines"
    engine_ok = _exists(engine_home)
    findings.append(Finding(
        "runtime-home", "运行环境目录", "ok" if engine_ok else "warn",
        f"{_short(engine_home)}  ·  {'已找到' if engine_ok else '尚未准备'}",
    ))

    # Explicit model/service paths in the current configuration are safe to
    # validate.  We never walk a directory and never open a model weight.
    missing_models: list[str] = []
    missing_services: list[str] = []
    checked_specs = 0
    for key, spec in _iter_specs(specs):
        checked_specs += 1
        name = str(getattr(spec, "name", key))
        command = list(getattr(spec, "command", ()) or ())
        cwd = _path(getattr(spec, "cwd", None))
        for model_path in _explicit_model_paths(command):
            if not _exists(model_path):
                missing_models.append(f"{name}：{model_path}")
        if command:
            executable = _path(command[0])
            # Commands such as "python" or "ollama" are resolved by PATH and
            # cannot be judged by is_file alone, so only check explicit paths.
            if executable is not None and executable.parent != Path(".") and not _exists(executable):
                missing_services.append(f"{name}：{executable}")
            for value in command[1:]:
                candidate = _path(value)
                if candidate is None or candidate.suffix.lower() not in _PROGRAM_SUFFIXES:
                    continue
                if not candidate.is_absolute() and cwd is not None:
                    candidate = cwd / candidate
                if (candidate.is_absolute() or candidate.parent != Path(".")) and not _exists(candidate):
                    missing_services.append(f"{name}：{candidate}")
        if cwd is not None and not _exists(cwd):
            missing_services.append(f"{name} 工作目录：{cwd}")

    if missing_models:
        findings.append(Finding("models", "已收录模型文件", "error",
                                "；".join(missing_models[:6]) + (f" 等 {len(missing_models)} 项" if len(missing_models) > 6 else "")))
    else:
        findings.append(Finding("models", "已收录模型文件", "ok",
                                f"已检查 {checked_specs} 项配置中的明确权重路径，未发现缺失文件"))
    if missing_services:
        findings.append(Finding("services", "服务启动路径", "error",
                                "；".join(missing_services[:6]) + (f" 等 {len(missing_services)} 项" if len(missing_services) > 6 else "")))
    else:
        findings.append(Finding("services", "服务启动路径", "ok",
                                f"已检查 {checked_specs} 项配置，未发现明确缺失的启动路径"))

    try:
        usage = shutil.disk_usage(root_path.anchor or root_path)
        free_gb = usage.free / (1024 ** 3)
        level = "error" if free_gb < 5 else "warn" if free_gb < 20 else "ok"
        findings.append(Finding("disk", "磁盘剩余空间", level,
                                f"{free_gb:.1f} GB 可用  ·  建议至少保留 20 GB 供解压和缓存使用"))
    except OSError as exc:
        findings.append(Finding("disk", "磁盘剩余空间", "warn", f"无法读取磁盘空间：{exc}"))

    old_refs: list[str] = []
    for path in _iter_config_files(root_path):
        try:
            text = path.read_text(encoding="utf-8-sig", errors="ignore")
        except OSError:
            continue
        if "F:\\" in text or "F:/" in text or "f:\\" in text or "f:/" in text:
            old_refs.append(str(path))
    # This is a migration-only compatibility check.  Do not show a green row
    # for every normal installation; only surface it when an old drive
    # reference actually exists and needs attention.
    if old_refs:
        findings.append(Finding("old-drive", "迁移兼容性提醒", "warn",
                                "配置文件仍含 F:\\ 路径：" + "；".join(old_refs[:6]) +
                                (f" 等 {len(old_refs)} 个文件" if len(old_refs) > 6 else "")))

    errors = sum(f.status == "error" for f in findings)
    warnings = sum(f.status == "warn" for f in findings)
    return {
        "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "root": str(root_path),
        "findings": [f.__dict__ for f in findings],
        "summary": {"errors": errors, "warnings": warnings, "ok": len(findings) - errors - warnings},
    }


def report_text(report: Mapping[str, Any]) -> str:
    summary = report.get("summary", {})
    lines = [
        "林枢 · 环境诊断报告",
        f"检查时间：{report.get('checked_at', '未知')}",
        f"数据根目录：{report.get('root', '未知')}",
        f"结果：{summary.get('errors', 0)} 个问题，{summary.get('warnings', 0)} 个提醒",
        "",
    ]
    for item in report.get("findings", []):
        status = {"ok": "正常", "warn": "提醒", "error": "问题", "info": "信息"}.get(item.get("status"), "信息")
        lines.append(f"[{status}] {item.get('title', item.get('key', '检查项'))}：{item.get('detail', '')}")
    lines += ["", "说明：本报告只读取已配置路径和小型配置文件，没有扫描模型权重，也没有启动或停止服务。"]
    return "\n".join(lines) + "\n"


def save_report(root: str | os.PathLike[str], report: Mapping[str, Any]) -> Path:
    """Write the human readable report atomically under Data/reports."""
    folder = Path(root) / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "linshu-environment-latest.txt"
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(report_text(report), encoding="utf-8")
    tmp.replace(target)
    # Keep a machine-readable companion for future update/support tooling.
    json_target = folder / "linshu-environment-latest.json"
    json_tmp = json_target.with_suffix(json_target.suffix + ".tmp")
    json_tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    json_tmp.replace(json_target)
    return target
