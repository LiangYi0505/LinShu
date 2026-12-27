"""Theme-aware market toolbar. Measurement and paint use the same wrapping plan."""
from functools import partial

import model_search as finder
import recognize as r
from ink import CJK, font, measure
from themes import palette as P

# The compact view uses the same identifiers as the detailed category buttons.
PURPOSES = {
    '对话与编程': (('日常对话', r.CHAT), ('写代码', '代码编程'), ('推理问答', '推理问答'), ('翻译', '文本翻译'), ('角色扮演', '角色扮演')),
    '检索与排序': (('向量检索', r.EMBED), ('结果重排', r.RANK)),
    '语音': (('文字转语音', r.TTS), ('语音转文字', r.ASR)),
}
HINTS = {
    'scale': '按总参数量分档，分界值计入较小的一档',
    'vram': '按建议显存或整模型放进显存的估算筛选，不代表最低配置。未标明的条目不计入。',
    'voice': '筛选语音合成功能。声音克隆需另装专用环境。',
    'language': '中文优化不含通用多语言模型。多语言模型的具体语种请查看来源说明。',
    'workflow': '内置工作流可在林枢中安装。需要额外环境的只提供来源说明。',
    'quant': '按主模型文件标注的精度筛选，不代表所有组件的精度。',
}


class Toolbar:
    def __init__(self, page, width, result):
        self.page = page
        self.result = result
        self.w = width
        slim = page.app.simple and not page.market_more
        self.group = finder.group_for(page.focus_kind)
        self.purposes = PURPOSES.get(self.group) if slim else None
        self.advanced = not slim and bool(result.options)
        self.expanded = self.advanced and page.facets_open
        self.search = bool(page.keywords.get().strip())
        self.used = 426 + 103 * self.advanced
        self.wrap = width < self.used + 175 + 105 * self.search
        self.height = 46 + 39 * self.wrap
        self.buttons = []
        self.labels = []
        self.extra = self._plan() if self.advanced else 0
        self.height += self.extra

    def _plan(self):
        active = self.page.market_facets
        if not self.expanded and not active:
            return 0
        y = 8
        left = 8
        for key, options in self.result.options:
            if self.expanded:
                self.labels.append((y, finder.FACETS[key][0]))
                left = 93
                values = ('全部', *options)
            elif key in active:
                values = (active[key],)
            else:
                continue
            for value in values:
                title = value if self.expanded else finder.FACETS[key][0] + ' · ' + value
                width = max(54, measure(font(CJK, 12, True), title) + (23 if self.expanded else 40))
                if left + width > self.w - 8:
                    y += 35
                    left = 93 if self.expanded else 8
                self.buttons.append((left, y, width, key, value, title))
                left += width + 5
            if self.expanded:
                y += 35
        return y + (14 if self.expanded else 49)

    def draw_purposes(self, c, x, y):
        if not self.purposes:
            return y
        p = self.page
        step=min(106,self.w//(len(self.purposes)+1))
        for j, (name, kind) in enumerate((('全部用途', self.group), *self.purposes)):
            on = p.focus_kind == kind
            c.button(x + step*j, y, step-6, 31, 'use-' + str(j), partial(p.go, 'market', kind), None,
                     name, bg=P.TINT if on else None, col=P.ACCENT if on else P.SUB, bold=on)
        return y + 44

    def draw(self, c, x, y):
        p = self.page
        end = x + self.w
        for j, (key, text, hint) in enumerate((
            ('all', '最新优先', '按原模型仓库创建日期从新到旧'),
            ('smart', '本机优先', '优先推荐适合这台电脑的模型'),
            ('fit', '仅看合适', '只显示按当前可用资源评估为合适的模型'),
        )):
            on = p.fit_view == key
            c.button(x + 100*j, y, 92, 32, 'fit-' + key, partial(p.sort_market, key), None, text,
                     bg=P.ACCENT if on else P.PANEL, hover=P.ACTIVE if on else P.HOVER,
                     col=P.INK if on else P.SUB, bold=on, edge=None if on else P.LINE, tip=hint)

        on = p.install_only
        gh = p.nodes.choice == 'gh'
        tip = '仅显示有 GitHub 直链的模型。' if gh else '隐藏仅供参考、需要手动配置的模型页。'
        hot = c.active == 'market-install'
        c.rect(x + 300, y, 118, 32, 8, P.TINT if on else P.HOVER if hot else P.PANEL,
               P.ACCENT_EDGE if on else P.LINE)
        c.rect(x + 313, y + 9, 14, 14, 4, P.ACCENT if on else P.PANEL, P.ACCENT if on or hot else P.DIM)
        if on:
            c.icon(x + 320, y + 16, 'check', P.INK, 12)
        c.label(x + 335, y + 16, '仅看可安装', 13, P.ACCENT if on else P.MAIN if hot else P.SUB, on)
        c.hit(x + 300, y, 118, 32, 'market-install', p.toggle_install,
              tip + '含已收录模型，硬件条件请看「仅看合适」。')
        if self.advanced:
            count = len(p.market_facets)
            active = count or self.expanded
            c.button(x + 426, y, 95, 32, 'market-facets', p.toggle_facets, 'up' if self.expanded else 'down',
                     '筛选' + (f' {count}' if count else ''), bg=P.TINT if active else P.PANEL,
                     col=P.ACCENT if active else P.SUB, edge=P.ACCENT_EDGE if active else P.LINE,
                     tip='、'.join(finder.FACETS[k][0] for k, _ in self.result.options))
        if self.wrap:
            y += 39
        used = 0 if self.wrap else self.used
        if self.search:
            c.button(x + used, y, 97, 32, 'market-online', p.web_search, 'search', '在线找',
                     bg=P.TINT, col=P.ACCENT, tip='在选定平台的网页中搜索，不自动下载')
            used += 105
        if p.fit_busy:
            msg = '正在评估…'
        elif self.result.rows and self.result.rows[0][0].get('special')=='云端 API' and len(self.result.rows)==1:
            msg = '仅供查看 · 不在本机安装'
        elif getattr(getattr(p,'market_index',None),'variants',None):
            msg = f'{len(self.result.rows)} 款 · 已合并版本'
        elif p.fit_view == 'fit':
            msg = f'显示 {len(self.result.rows)} / {self.result.total} 款'
        else:
            msg = f'{self.result.total} 款  ·  {self.result.suitable} 款适合本机'
        c.label(end, y + 16, msg, 13, P.SUB, anchor='e', limit=self.w - used)
        y += 46
        if self.extra:
            c.rect(x, y, self.w, self.extra - 12, 12, P.PANEL, P.LINE)
            for dy, label in self.labels:
                c.label(x + 17, y + dy + 15, label, 12, P.SUB, True)
            for left, dy, width, key, value, title in self.buttons:
                on = p.market_facets.get(key, '全部') == value
                target = '全部' if on else value
                c.button(x + left, y + dy, width, 30, 'facet-' + key + '-' + value,
                         partial(p.set_facet, key, target), None if self.expanded else 'close', title,
                         bg=P.TINT if on else None, col=P.ACCENT if on else P.SUB, bold=on, sz=12, n=14,
                         tip=HINTS.get(key, '') if self.expanded else '点击移除此条件')
        return y + self.extra
