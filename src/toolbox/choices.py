"""Connection choices use detection snapshots only; drawing a row never probes a service."""
from dataclasses import dataclass, replace
from functools import partial

import model_picker as mp
from ink import CJK, font, measure
from themes import palette as P


@dataclass(frozen=True)
class Choice(mp.Row):
    icon: str = 'chip'
    color: str = 'BLUE'
    tip: str = ''


def installation(root, edition, port=None, online=False, problem=False):
    if root is None:
        return Choice(root, '本机 API', f'localhost:{port}  ·  未关联安装目录',
                      '在线' if online else '离线', 'GREEN' if online else 'SUB', 'link')
    folder = root.parent.name if root.name.casefold() == 'comfyui' else root.name
    detail = f'端口 {port}  ·  {root}' if port else str(root)
    aki = '绘世' in edition
    status, tone = ('在线', 'GREEN') if online else (
        ('需手动启动', 'SUN') if problem else ('待启动', 'SUB'))
    return Choice(root, '  ·  '.join(filter(None, (edition, folder))), detail, status, tone,
                  'stack' if aki else 'cube', 'LILAC' if aki else 'BLUE')


def endpoint(m, ep):
    edition, problem = m.installations.get(ep.root, ('已有安装', ''))
    if ep.root == m.store.entry.parent:
        edition = '官方便携版'
    row = installation(ep.root, edition, ep.port, ep.online, bool(problem))
    return replace(row, key=ep, tip=problem if not ep.online else '')


def bot_row(bot, profile):
    parts = bot.title.rsplit(' · ', 2)
    path = str(bot.config.parent.parent)
    name, tag = (parts[0], '实例 ' + parts[1]) if len(parts) == 3 else (bot.title, path)
    binding = '未绑定绘画'
    if profile.get('problem'):
        binding = '插件需检查'
    elif profile.get('active'):
        binding = '已绑定：' + str(profile.get('title') or '绘画方案')
    return Choice(bot, name, tag + '  ·  ' + binding, '运行中' if bot.running else '未启动',
                  'GREEN' if bot.running else 'SUB', 'chat', 'LILAC', path)


def plan_row(plan):
    return Choice(plan, plan.title, plan.size + ('  ·  沿用工作流参数' if plan.custom else '  ·  文本生成图片'),
                  '导入工作流' if plan.custom else '本机匹配', 'LILAC' if plan.custom else 'BLUE',
                  'file' if plan.custom else 'photo', 'LILAC' if plan.custom else 'BLUE')


def badge(c, row, right, cy):
    if not row.status:
        return right
    width = min(120, measure(font(CJK, 12, True), row.status)+22)
    bg = P.NEUTRAL if row.tone == 'SUB' else getattr(P, row.tone+'_BG')
    c.rect(right-width, cy-12, width, 24, 12, bg)
    c.label(right-width//2, cy, row.status, 12, getattr(P, row.tone), True, 'center', limit=width-10)
    return right-width-12


class ConnectionPicker(mp.Picker):
    MIN_WIDTH, MAX_WIDTH = 490, 680
    ROW = 72
    SEARCH_AFTER = 5
    SEARCH_HINT = '搜索名称、目录、端口或状态'
    EMPTY = '还没找到，试试下方的手动选择'
    NO_MATCH = '没有匹配项，换个关键词试试'

    def paint_row(self, c, row, i, y, selected, hot):
        w = c.w
        fill = (P.TINT_HOVER if hot else P.TINT) if selected else P.HOVER if hot else P.FIELD
        c.rect(10, y, w-20, 66, 11, fill, P.ACCENT_EDGE if selected or hot else P.LINE)
        c.rect(23, y+14, 38, 38, 11, getattr(P, row.color+'_BG'))
        c.icon(42, y+33, row.icon, getattr(P, row.color), 20)
        right = badge(c, row, w-57 if self.current is not None else w-24, y+33)
        if selected:
            c.rect(w-45, y+23, 20, 20, 10, P.ACCENT)
            c.icon(w-35, y+33, 'check', P.INK, 14)
        c.label(75, y+21, row.title, 15, P.ACCENT if selected else P.MAIN, True, limit=right-75)
        c.label(75, y+45, row.detail, 13, P.SUB, limit=right-75)
        tip = '\n'.join(filter(None, (row.title, row.detail, row.tip)))
        c.hit(10, y, w-20, 66, i, partial(self.invoke, i), tip)


def show(page, anchor, title, rows, current, choose, actions=(), icon='chip'):
    if getattr(page, 'busy', False):
        return

    def apply(key):
        if not getattr(page, 'busy', False):
            choose(key)

    mp.show(page, anchor, title, rows, current, apply, actions, icon, picker_type=ConnectionPicker)
