"""Data only. A recipe selects a compiled graph; no commands or arbitrary nodes from feeds."""

import datetime
import json
import re
from pathlib import Path, PurePosixPath

import recognize as r

DATA = json.loads(Path(__file__).with_name('catalog.json').read_bytes())
FIELDS = set('name description license repo original graph rev key model_date vram ram files'.split())
OPTIONAL = {'source_files', 'price_status'}
CHECKPOINTS = {'sd15', 'sdxl', 'turbo'}
GRAPHS = CHECKPOINTS | {'moss', 'moss_base', 'zimage', 'klein', 'qwen', 'minimax'}
IMAGES = {}


def _reference(v):
    """Normalize official/experimental model-page references.

    Image quantizations are intentionally references rather than installable
    cards: their loaders (QuantFunc, ComfyUI-MOSS-GGUF, comfy-kitchen, etc.)
    are not part of LinShu's pinned ComfyUI workflow. Keeping the family/kind
    supplied by the catalog lets them appear under “绘画” without pretending
    that a generic UNETLoader can install them.
    """
    return dict(
        v,
        original=v['repo'],
        family=v.get('family', '日常对话'),
        kind=v.get('kind', r.CHAT),
        special=v.get('special', '资料'),
        sources=v.get('sources', ['hf']),
    )


LINKS = [_reference(v) for v in DATA['links']]
# These use resource plans, not the single-card standalone installer.
for row in json.loads(Path(__file__).with_name('resource_index.json').read_bytes()):
    if row['group']!='主模型':
        continue
    key = row['family'][0]
    if key not in ('krea','edit','editq'):
        continue
    LINKS.append(dict(name=row['title'],repo=row['repo'],original=row['repo'],kind=r.IMAGE,
                      family='图像生成',model_date=row['date'],special='工作流配套',
                      description='工作流 · '+row['desc']+(' · GGUF 量化' if key!='edit' else ''),
                      sources=['hf','mirror']+(['ms'] if row.get('ms') else []),
                      resource_plan=('01' if key=='krea' else '06',key!='edit')))
REPO = r'[a-zA-Z0-9][a-zA-Z0-9_.-]*/[a-zA-Z0-9][a-zA-Z0-9_.-]*'
WEIGHT = re.compile(r'(?:[\w-]+/){0,3}[\w-][\w.-]{0,135}\.safetensors', re.ASCII)


def validate(row):
    if not isinstance(row, dict) or not FIELDS <= row.keys() <= FIELDS | OPTIONAL:
        raise ValueError('绘画条目字段不完整')
    if row.get('price_status', 'unknown') not in ('free', 'paid', 'subscription', 'unknown'):
        raise ValueError('绘画模型下载价格状态无效')
    for k in ('name', 'description', 'license', 'repo', 'original', 'graph', 'rev', 'key', 'model_date'):
        v = row[k]
        if not isinstance(v, str) or not v.isprintable() or not 1 <= len(v) <= 160:
            raise ValueError('绘画条目格式错误')
    if (
        row['graph'] not in GRAPHS
        or not re.fullmatch(r'[a-z0-9_]{1,50}', row['key'])
        or not re.fullmatch('[0-9a-f]{40}', row['rev'])
        or any(not re.fullmatch(REPO, row[k]) for k in ('repo', 'original'))
    ):
        raise ValueError('绘画架构或仓库无效')
    datetime.date.fromisoformat(row['model_date'])
    if not all(type(row[k]) is int and 1 <= row[k] <= 4096 for k in ('vram', 'ram')):
        raise ValueError('资源参数无效')
    files = row['files']
    if type(files) != list or len(files) != (1 if row['graph'] in CHECKPOINTS else 3):
        raise ValueError('绘画组件数量错误')
    for f in files:
        if (
            not isinstance(f, dict)
            or f.keys() != {'name', 'sha256', 'size'}
            or type(f['size']) is not int
            or not 0 < f['size'] <= 2**40
            or not isinstance(f['name'], str)
            or not WEIGHT.fullmatch(f['name'])
            or not isinstance(f['sha256'], str)
            or not re.fullmatch('[0-9a-f]{64}', f['sha256'])
        ):
            raise ValueError('绘画权重必须使用固定版本和完整 SHA-256')
        r.safe(f['name'])
    _validate_sources(row)


def _validate_sources(row):
    """A second repository must provide every component with the same digest."""
    sources = row.get('source_files', {})
    if not isinstance(sources, dict) or not sources.keys() <= {'ms', 'hf', 'mirror'}:
        raise ValueError('绘画来源无效')
    canonical = {f['name']: f for f in row['files']}
    if len(canonical) != len(row['files']):
        raise ValueError('绘画权重文件重复')
    for spec in sources.values():
        if (
            not isinstance(spec, dict)
            or spec.keys() != {'repo', 'rev', 'files'}
            or not isinstance(spec['repo'], str)
            or not re.fullmatch(REPO, spec['repo'])
            or not isinstance(spec['rev'], str)
            or not re.fullmatch('[0-9a-f]{40}', spec['rev'])
            or not isinstance(spec['files'], list)
            or len(spec['files']) != len(canonical)
        ):
            raise ValueError('绘画来源版本或组件数量错误')
        missing = canonical.copy()
        for alternative in spec['files']:
            if (
                not isinstance(alternative, dict)
                or alternative.keys() != {'local', 'name', 'size', 'sha256'}
                or not isinstance(alternative['local'], str)
                or not isinstance(alternative['name'], str)
                or not WEIGHT.fullmatch(alternative['name'])
            ):
                raise ValueError('绘画来源的文件名无效')
            r.safe(alternative['name'])
            source = missing.pop(alternative['local'], None)
            if (
                not source or type(alternative['size']) is not int
                or alternative['size'] != source['size']
                or alternative['sha256'] != source['sha256']
            ):
                raise ValueError('绘画来源与原模型的版本不匹配')


def cards(extra=()):
    if not isinstance(extra, (list, tuple)) or len(extra) > 100:
        raise ValueError('绘画目录过大')
    out = {}
    original = {a['key']: dict(a, graph=a.get('graph', a['key'])) for a in DATA['images']}
    for item in extra:
        validate(item)
        if item['key'] in original:
            raise ValueError('重复的绘画方案')
        original[item['key']] = item
    for key, v in original.items():
        validate(v)
        out[key] = dict(
            v,
            kind=r.IMAGE,
            family='图像生成',
            sources=['hf', 'mirror'] + (['ms'] if 'ms' in v.get('source_files', {}) else []),
            size=sum(f['size'] for f in v['files']),
        )
    return out


def filenames(card):
    # Hash prefix prevents two revisions with the same upstream name overwriting each other.
    folders = (
        ('checkpoints',) if len(card['files']) == 1 else ('diffusion_models', 'text_encoders', 'vae')
    )
    return [
        (folder, f['sha256'][:16] + '-' + PurePosixPath(f['name']).name)
        for folder, f in zip(folders, card['files'])
    ]


def level(v, d):
    gpu = d.get('gpu') or {}
    if d.get('store') is not None and d['store'] < v['size'] / r.SIZE + 100:
        return 2, '空间不足'
    if not d.get('ram'):
        return 1, '待评估'
    if d['ram'] + 512 < v['ram'] * 1024:
        return 2, '内存偏低'
    if not gpu or 'nvidia' not in gpu.get('name', '').lower() or d.get('mode') == 'cpu':
        return 1, 'CPU 较慢'
    if (gpu.get('total') or 0) + 128 < v['vram'] * 1024:
        return 1, '显存偏低'
    if (gpu.get('free') or 0) < v['vram'] * 768:
        return 1, '显存紧张'
    return 0, '预计可用'


REVISION = 0


def activate(extra=()):
    global REVISION
    rows = cards(extra)
    IMAGES.clear()
    IMAGES.update(rows)
    REVISION += 1


activate()
