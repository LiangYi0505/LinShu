"""Creation-page resource snapshot. Never inspect the filesystem during painting."""
from dataclasses import dataclass
from pathlib import Path

import recognize as r
from themes import palette as P
from . import assets, catalog
from .local_workflow import relative


@dataclass(frozen=True)
class Part:
    name: str
    detail: str
    size: int
    state: str

    @property
    def problem(self):
        return self.state in ('文件异常', '读取失败', '引擎不完整')

    @property
    def present(self):
        return self.state == '本机已有'


def inspect(store, card, extras, ready):
    parts = []
    labels = {'diffusion_models': '主模型', 'text_encoders': '文本编码器', 'vae': 'VAE 解码器',
              'loras': '风格 / 加速', 'upscale_models': '放大模型'}
    def weight(path, source, name):
        kind = labels.get(path.parent.name, '主模型')
        state = assets.file_state(path, source['size'])
        parts.append(Part(kind+' · '+name, str(path), source['size'], state))
    for path, source in store.assets(card):
        name = card['name'] if path.parent.name in ('diffusion_models','checkpoints') else Path(source['name']).name
        weight(path, source, name)
    for item in extras:
        weight(store.models / relative(item), item.file, item.card['name'])
    state = '本机已有' if ready else '引擎不完整' if store.engine.exists() else '需安装'
    parts.append(Part('ComfyUI 便携引擎', str(store.engine), assets.SIZE, state))
    return tuple(parts)


def summary(parts):
    missing = [v for v in parts if not v.present]
    if not missing:
        return '模型与引擎已找到'
    bad = next((v for v in missing if v.problem), None)
    if bad:
        return bad.state+'：'+bad.name.split(' · ')[-1]
    first = missing[0].name.split(' · ')[-1]
    if len(missing)==2 and not parts[-1].present:
        return '缺少：'+first+' 和引擎'
    if len(missing)>1:
        return '缺少 '+str(len(missing))+' 项配套'+('（含引擎）' if not parts[-1].present else '')
    return '缺少：'+first


def banner(p, c, x, y, width):
    parts = p.parts
    missing = [v for v in parts if not v.present]
    alt = p.alternative
    color = P.SUN if missing else P.GREEN
    c.rect(x, y, width, 76, 12, P.FIELD, P.LINE)
    c.icon(x+21, y+23, 'cube' if missing else 'check', color, 17)
    label = summary(parts)
    c.label(x+39, y+23, label, 14, color, True, limit=width-145)
    c.hit(x, y, width-100, 40, 'draw-summary', p.toggle_parts, label)
    c.button(x+width-97, y+8, 88, 29, 'draw-parts', p.toggle_parts,
             'up' if p.parts_open else 'down', '收起' if p.parts_open else '看清单',
             bg=P.TINT, col=P.ACCENT, sz=13)
    if alt:
        key, original = alt
        name = catalog.IMAGES[key]['name']
        line = ('模板推荐：' if original else '本机可用：') + name
        c.label(x+16, y+54, line, 13, P.SUB, limit=width-137)
        c.hit(x+8, y+39, width-130, 30, 'draw-alternative', None, line+' · 切换后风格可能不同')
        c.button(x+width-116, y+39, 107, 29, 'draw-reuse', p.swap_model, None,
                 '换回推荐' if original else '用已有模型', bg=P.TINT, col=P.ACCENT, sz=13, bold=True)
    else:
        line = '合计约 '+r.human(sum(v.size for v in missing))+' · ' if missing else ''
        note = '请先检查异常项，不会覆盖原文件' if any(v.problem for v in missing) else line+'无需额外节点'
        c.label(x+16, y+54, note, 13, P.SUB, limit=width-30)


def checklist(p, c, x, y, w, height):
    c.rect(x, y, w, height, 12, P.FIELD)
    c.label(x+15, y+23, '配套清单', 15, P.MAIN, True)
    c.button(x+w-115, y+7, 106, 32, 'draw-recheck', p.recheck, 'restart', '重新检查',
             col=P.ACCENT, sz=13)
    rows = sorted(p.parts, key=lambda part:(not part.problem,part.present))
    count = max(1, (height-94)//49)
    pages = (len(rows)+count-1)//count
    page = min(p.parts_page, pages-1)
    for i, part in enumerate(rows[page*count:page*count+count]):
        top = y+44+i*49
        c.rect(x+13, top, w-26, 1, 0, P.LINE)
        c.label(x+15, top+15, part.name, 13, P.MAIN, True, limit=w-115)
        filename = Path(part.detail).name
        if len(filename)>17 and filename[16]=='-' and all(ch in '0123456789abcdef' for ch in filename[:16]):
            filename = filename[17:]
        c.label(x+15, top+34, r.human(part.size)+' · '+filename, 12, P.SUB, limit=w-32)
        c.label(x+w-16, top+15, part.state, 13, P.GREEN if part.present else P.SUN, True, 'e')
        c.hit(x+8, top, w-16, 47, 'part-'+str(i), None, part.name+'\n'+part.detail)
    bottom = y+height-24
    c.label(x+15, bottom, '内置工作流 · 无需额外节点', 12, P.SUB, limit=w-(142 if pages>1 else 30))
    if pages>1:
        c.label(x+w-66, bottom, f'{page+1}/{pages}', 12, P.SUB, False, 'center')
        for d,off,icon in [(-1,122,'back'),(1,40,'next')]:
            c.button(x+w-off, bottom-15, 30, 30, 'parts-'+icon,
                     lambda d=d:p.select('parts_page',(page+d)%pages), icon, col=P.ACCENT)
