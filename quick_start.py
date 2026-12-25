"""Task-first, beginner-safe landing page.

The first screen deliberately asks for a goal instead of exposing model IDs,
ports, engines or download nodes. Advanced tools remain available, but are
collapsed behind one explicit button so a first-time user has one obvious path.
"""

from functools import partial

import studio
from themes import palette as P


class QuickStart(studio.Page):
    navtitle = '快速开始'

    def __init__(self, app):
        super().__init__(app, self.paint, True)
        self.more = False

    def bridge(self):
        page = self.app.open_components()
        if page:
            page.select('消息桥接')

    def recommend(self):
        page = self.app.open_hub('market')
        if page:
            page.sort_market('fit')

    def smart_setup(self):
        """Open the hardware-aware scene wizard, the safest default route."""
        self.app.open_hub('starter', 'scene')

    def toggle_more(self):
        self.more = not self.more
        self.canvas._wheel.reset()
        self.canvas.offset = 0
        self.canvas.schedule()

    def paint(self, c):
        x = max(22, (c.w - 1060) // 2)
        w = c.w - 2 * x
        end = x + w
        compact = c.h < 695
        gap = 12 if compact else 16
        row = 82 if compact else 94
        top = 143 if compact else 166
        hero = 128 if compact else 148
        base_rows = 4
        extra_rows = 1 if self.more else 0
        total = top + hero + gap + base_rows * (row + gap) + extra_rows * row + 124
        c.extent(total + 12, 300)
        y = -c.offset

        c.label(x, y + 34, '快速开始', 21, P.MAIN, True)
        self.app.guide.button(c, end, y + 34)
        # Help is anchored to the right edge at 88 px. Keep the advanced-tools
        # button to its left with a real gap; the previous x=end-143 made the
        # two hitboxes overlap, so the screenshot looked like “更多功能帮助”.
        self.btn(c, end - 241, y + 16, 143, 'quick-more', self.toggle_more,
                 'settings' if not self.more else 'back',
                 '更多功能' if not self.more else '收起更多', 'tint')
        hint = self.app.guide.visible
        space = w - (260 if hint else 228)
        c.label(x, y + 72, '不用研究设置，先告诉我你想做什么' if space >= 400 else '先选一件想做的事',
                24, P.MAIN, True, limit=space)
        c.label(x, y + 104, '林枢会检测电脑，优先使用已经下载的模型。', 14, P.SUB, limit=space)
        if hint:
            self.app.guide.hint_card(c, end + 10, y + 61)
        else:
            c.label(end, y + 104, '1 选目标   →   2 自动配置   →   3 测试完成',
                    12, P.ACCENT, False, 'e')

        hero_y = y + top
        c.rect(x, hero_y, w, hero, 16, P.TINT, P.ACCENT_EDGE)
        c.rect(x + 22, hero_y + 22, 54, 54, 16, P.ACCENT)
        c.icon(x + 49, hero_y + 49, 'start', P.INK, 27)
        c.label(x + 96, hero_y + 34, '推荐给第一次使用的人', 16, P.ACCENT, True)
        c.label(x + 96, hero_y + 64, '一键配置本机最合适的轻量方案，可选知识库、语音或本机助手。',
                13, P.MAIN, limit=w - 330)
        c.button(end - 178, hero_y + 37, 151, 42, 'quick-auto', self.smart_setup,
                 'next', '帮我自动配置', bg=P.ACCENT, hover=P.ACTIVE, col=P.INK, bold=True, n=16,
                 tip='按电脑条件推荐方案，并在完成后测试接口')

        y = hero_y + hero + gap
        tasks = [
            ('api', 'link', '接入 AstrBot 知识库',
             '自动查找机器人，补齐检索模型并填好地址。不会更换主聊天模型。',
             '开始接入', 'BLUE', partial(self.app.open_hub, 'starter', 'astrbot')),
            ('draw', 'photo', '生成第一张图片',
             '写句话就能画图。已有绘世？从侧栏「AI 绘图」选内置工作流，也能接入 AstrBot。',
             '开始画图', 'PINK', self.app.open_drawing),
            ('bridge', 'chat', '连接 QQ 消息',
             '选择网盘压缩包或本地文件，安装完成后按提示登录，不需要懂端口。',
             '安装桥接', 'LILAC', self.bridge),
            ('model', 'stack', '安装轻量检索模型',
             '让电脑能查资料、排序和判断意图，适合已经知道自己要接入模型的人。',
             '查看方案', 'GREEN', partial(self.app.open_hub, 'starter')),
        ]
        for key, ic, title, desc, action, clr, fn in tasks:
            k = 'quick-' + key
            hot = c.active in (k, k + '-card')
            c.rect(x, y, w, row, 16, P.HOVER if hot else P.PANEL, P.ACCENT if hot else P.LINE)
            mid = y + row // 2
            color = getattr(P, clr)
            c.rect(x + 20, mid - 23, 46, 46, 13, getattr(P, clr + '_BG'))
            c.icon(x + 43, mid, ic, color, 23)
            c.label(x + 84, mid - 14, title, 16, P.MAIN, True)
            c.label(x + 84, mid + 14, desc, 12, P.SUB, limit=w - 305)
            c.hit(x, y, w, row, k + '-card', fn, desc)
            c.button(end - 172, mid - 19, 149, 38, k, fn, 'next', action,
                     bg=P.ACCENT if hot else P.TINT, hover=P.ACTIVE if hot else P.TINT_HOVER,
                     col=P.INK if hot else P.ACCENT, bold=True, n=15)
            y += row + gap

        if self.more:
            c.label(x + 3, y + 2, '更多功能（不确定时可以先不用）', 14, P.SUB, True)
            y += 24
            for i, (key, ic, title, fn, tip) in enumerate((
                ('check', 'chip', '检测电脑', self.app.open_hardware, '查看内存、显存和适合的模型'),
                ('fit', 'cube', '只看适合的模型', self.recommend, '按当前电脑条件筛选推荐'),
                ('local', 'folder', '导入本地文件', self.app.open_hub, '已有 ZIP、GGUF 或完整目录'),
                ('service', 'link', '连接已有服务', partial(self.app.open_hub, 'connect'), '复用已运行的 Ollama 或兼容接口'),
            )):
                self.btn(c, x + i * ((w + 12) // 4), y, (w - 36) // 4,
                         'quick-' + key, fn, ic, title, tip=tip)
            y += 50
        else:
            c.label(x + 3, y + 5, '电脑不确定？', 13, P.DIM)
            self.btn(c, x + 104, y - 10, 124, 'quick-check', self.app.open_hardware,
                     'chip', '先检测电脑', tip='查看林枢会为你推荐什么')

        y += 54
        c.rect(x, y, w, 58, 12, P.FIELD, P.LINE)
        c.label(x + 18, y + 29,
                '高级设置、端口和详细日志会保留在「高级管理」里；新手不需要先学习这些。',
                12, P.SUB, limit=w - 36)
        c.scrollbar(5, 16, 32, 3)
