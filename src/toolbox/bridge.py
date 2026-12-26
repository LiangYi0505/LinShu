"""Opt-in AstrBot adapter. Never change another plugin, provider or cmd_config.json."""
import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import astrbot_link as al
import downloads
import recognize
from . import engine, flows

NAME = 'astrbot_plugin_linshu_comfyui'
HERE = Path(__file__).resolve().parent
FILES = ('main.py', 'metadata.yaml', '_conf_schema.json', 'portable.py')
# Beta30's UI strings refer to 绘世. Keep existing unmodified deployments
# bindable without overwriting plugin files to change wording.
PREVIOUS = {'main.py':'088c556fcea50cc84fdf87a063b0eb8855d40470da747780419b62a7458acaa6',
            'portable.py':'4aa3f06190021ecb8e557ac00c93bbeae819e5bc2edd5c4fddb55b58bc1b35cf'}



@dataclass(frozen=True)
class Bot:
    config: Path
    title: str
    running: bool

    @property
    def folder(self):
        return self.config.parent / 'plugins' / NAME


def discover(data, manual=None):
    paths = al.discover(extra=(manual,) if manual else ())
    if manual:
        path = al.candidate(manual)
        if path not in paths:
            paths.append(path)
    try:
        cache = Path(data) / 'linshu_instance_names.json'
        names = json.loads(cache.read_bytes()) if cache.stat().st_size < 131072 else {}
    except (ValueError, OSError, RecursionError):
        names = {}
    bots = []
    for path in paths:
        core = path.parents[1]
        tag = core.parent.name[:8] if core.name == 'core' else core.name
        key = al.checksum(str(path).casefold().encode())
        name = al.launcher_name(path) or (names.get(key) if isinstance(names, dict) else '')
        if not isinstance(name, str) or not name or not name.isprintable() or len(name)>64:
            name = 'AstrBot'
        live = al.running(path)
        label = f"{name} · {tag} · {'运行中' if live else '未启动'}"
        bots.append(Bot(path, label, live))
    return sorted(bots, key=lambda b: (not b.running, b.title))


def bundle():
    return {f: (HERE / ('' if f == 'portable.py' else 'bundle') / f).read_bytes() for f in FILES}


def verify(bot):
    """Allow an update only of our own unmodified deployment."""
    path = bot.config
    if al.candidate(path) != path or path.resolve() != path:
        raise ValueError('此实例已移动，请重新选择。')
    base = bot.folder.parent
    for d in (path.parent, base, bot.folder):
        if os.path.lexists(d) and (recognize.linked(d) or not d.is_dir() or d.resolve() != d):
            raise ValueError('插件目录是链接或已移动，请重新选择。')
    if not bot.folder.exists():
        return None
    for filename, data in bundle().items():
        item = bot.folder / filename
        if not item.is_file() or recognize.linked(item) or item.stat().st_size > 131072:
            raise ValueError('插件内容异常，已保留原文件。')
        actual = item.read_bytes()
        if actual != data and hashlib.sha256(actual).hexdigest() != PREVIOUS.get(filename):
            raise ValueError('已存在不同版本或被修改的同名插件，已保留原文件。')
    binding = bot.folder / 'binding.json'
    if (not binding.is_file() or recognize.linked(binding) or binding.stat().st_nlink != 1
            or binding.stat().st_size > 524288):
        raise ValueError('已有接入记录异常，未覆盖。')
    raw = binding.read_bytes()
    doc = json.loads(raw)
    if not isinstance(doc, dict) or doc.get('schema') != 1:
        raise ValueError('接入记录版本不兼容。')
    return raw


def profile(bot):
    raw = verify(bot)
    return json.loads(raw) if raw else {}


def _replace(bot, previous, body):
    if len(body) > 524288:
        raise ValueError('工作流太大，请精简后接入')
    if verify(bot) != previous:
        raise ValueError('实例已变化，请重新检测。')
    if previous is not None:
        downloads.atomic(bot.folder / 'binding.previous.json', previous)
        downloads.atomic(bot.folder / 'binding.json', body)
        return
    base = bot.folder.parent
    base.mkdir(exist_ok=True)
    # Stage alongside plugins, not inside a directory scanned by plugin loaders.
    with tempfile.TemporaryDirectory(dir=base.parent, prefix='.linshu-bind-') as tmp:
        stage = Path(tmp) / NAME
        stage.mkdir()
        for filename, content in bundle().items():
            (stage / filename).write_bytes(content)
        (stage / 'binding.json').write_bytes(body)
        stage.rename(bot.folder)


def bind(bot, port, title, route):
    old = verify(bot)
    client, _, _ = engine.connect(port)
    _, checked, errors = flows.inspect(route['workflow'], client, {}, low=False)
    if errors or not checked:
        raise ValueError('工作流不可用：'+'；'.join(errors[:3]))
    body = al.encode(dict(schema=1, active=True, port=client.port,
                          title=title[:140], route=checked))
    if old != body:
        _replace(bot, old, body)
    return '首次安装：请重启该 AstrBot 实例，再发 /林枢状态' if old is None else '已同步，下一次绘图生效 · 发送 /林枢状态'


def disconnect(bot):
    old = verify(bot)
    if not old or not json.loads(old).get('active'):
        return '此实例未绑定'
    _replace(bot, old, al.encode(dict(schema=1, active=False)))
    return '已断开；插件保留，重新接入即可恢复。'
