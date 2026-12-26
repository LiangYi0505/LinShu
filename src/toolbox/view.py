"""Three decisions, one page. Drawing does not probe processes or touch the disk."""
from functools import partial

from themes import palette as P
from . import choices


def paint(m, c):
    p, ep, session, plan = m.page, m.endpoint, m.session, m.selected
    x = max(20, (c.w - 980)//2)
    w, end = c.w - 2*x, c.w - x
    if w < 560:
        return
    gap = 12 if c.h < 690 else 16
    row = min(178, max(146, (c.h - 130 - 2*gap)//3))
    c.extent(108 + row*3 + gap*2 + 22)
    y = -c.offset
    left, right = x+68, end-20
    area = right-left

    def btn(l, top, width, key, action, icon, title, style='', tip=''):
        p.btn(c, l, top, width, 'mod-'+key, None if p.busy else action, icon, title, style, tip)

    def card(num, top, title, tag, active):
        c.rect(x, top, w, row, 16, P.PANEL, P.LINE)
        c.rect(x+17, top+15, 34, 34, 12, P.TINT if active else P.FIELD)
        c.label(x+34, top+32, num, 14, P.ACCENT if active else P.SUB, True, 'center')
        c.label(left, top+31, title, 16, P.MAIN, True)
        c.label(right, top+31, tag, 13, P.ACCENT if active else P.SUB, True, 'e', limit=area-205)

    def field(top, width, key, label, fn, item=None):
        hot = c.active == key and fn and not p.busy
        c.rect(left, top, width, 38, 10, P.TINT if hot else P.FIELD, P.ACCENT_EDGE if hot else P.LINE)
        edge, cy = left+width-36, top+19
        tip = label
        if item:
            tip = '\n'.join(filter(None, (item.title, item.detail, item.tip)))
            if width >= 340:
                edge = choices.badge(c, item, edge, cy)
        c.icon(left+20, cy, item.icon if item else 'search', getattr(P, item.color) if item else P.SUB, 17)
        c.label(left+38, cy, label, 14, P.MAIN if item else P.SUB, bool(item), limit=edge-left-38)
        if fn:
            c.icon(left+width-19, cy, 'down', P.ACCENT if hot else P.SUB, 15)
        c.hit(left, top, width, 38, key, None if p.busy else fn, tip)

    c.label(x, y+35, 'ComfyUI 引擎', 24, P.MAIN, True)
    if w > 820:
        c.label(x+185, y+37, '复用已有安装或安装便携版', 14, P.SUB, limit=w-555)
    if p.busy and not m.saving:
        p.btn(c, end-354, y+18, 110, 'mod-cancel', p.cancel, 'close', '停止等待')
    else:
        btn(end-354, y+18, 110, 'refresh', m.refresh, 'restart', '重新检测')
    btn(end-232, y+18, 120, 'get', m.get_engine, 'down', '获取引擎', 'tint',
        '选择官方便携版安装目录、官方发布页或秋叶作者主页')
    btn(end-104, y+18, 104, 'back', m.close, 'back', '返回绘画', 'tint')
    msg = p.progress[0] if p.busy else p.status
    if p.busy and p.progress[2]:
        msg += f'  ·  {p.progress[1]/p.progress[2]:.1%}'
    msg = msg or '复用已有模型，不需要再下载一份。'
    c.rect(x, y+64, w, 33, 9, P.TINT if not p.error else P.FIELD)
    c.label(x+13, y+80, msg, 13, P.RED if p.error else P.ACCENT, limit=w-28)
    c.hit(x, y+64, w, 33, 'mod-notice', None, msg)
    top = y+108
    offset = (row-146)//2
    a = top+56+offset
    b = top+row-46
    modules = m.catalog.modules
    tag = ('林枢托管 · 低显存' if m.owned else '已连接 · 仅借用') if session else '等待连接'
    card('01', top, modules['comfyui']['title'], tag, bool(session))
    engine = choices.endpoint(m, ep) if ep else None
    field(a, area-224, 'comfy-ep', f'{engine.title}  ·  {ep.port}' if ep else '选择已有安装',
          m.choose_endpoint, engine)
    btn(right-214, a+1, 101, 'dir', m.browse, 'folder', '选目录')
    btn(right-103, a+1, 103, 'port', m.manual_port, 'link', '填地址')
    if session:
        text = f'{session.url}   ·   {session.version}   ·   队列 {session.queued}'
        c.label(left, b+17, text, 13, P.SUB, limit=area-232)
        btn(right-(214 if m.owned else 103), b-1, 103, 'copy', partial(m.copy, session.url),
            'copy', '复制 API', 'tint')
        if m.owned:
            btn(right-103, b-1, 103, 'stop', m.stop, 'stop', '停止')
    else:
        if ep and ep.root and not ep.online:
            btn(left, b-1, 119, 'set-port', m.set_port, 'edit', f'端口 {ep.port}', 'tint')
            c.label(left+127, b+17, '已有服务可直接填地址', 13, P.SUB, limit=area-282)
        else:
            hint = '核对端口后重试，或重新填地址。' if ep else '未安装？可选官方便携版或查看绘世整合包。'
            c.label(left, b+17, hint, 13, P.SUB, limit=area-158)
        if ep and (ep.online or not ep.root):
            btn(right-145, b-1, 145, 'retry', m.refresh, 'restart', '重试连接', 'main')
        elif ep and m.installations.get(ep.root, ('',''))[1]:
            btn(right-145, b-1, 145, 'recheck', m.refresh, 'restart', '启动后检测', 'tint')
        elif ep:
            btn(right-145, b-1, 145, 'start', m.start, 'play', '启动并连接', 'main')
        else:
            btn(right-145, b-1, 145, 'browse', m.install_engine, 'download',
                '使用便携版' if m.ready else '安装便携版', 'main')
    step = row+gap
    top, a, b = top+step, a+step, b+step
    tag = f'{len(session.plans)} 个可选方案' if session else '自动匹配本地模型'
    card('02', top, '选择绘画方案', tag, bool(plan))
    if session:
        field(a, area-250, 'comfy-plan', plan.title if plan else '请选择兼容方案' if session.plans else '暂无可用方案',
              m.picker if session.plans else None, choices.plan_row(plan) if plan else None)
        btn(right-240, a+1, 119, 'workflow', m.workflow, 'file', '导入工作流')
        btn(right-111, a+1, 111, 'details', m.details, 'list', '检查结果')
        detail = (plan.size + ('   ·   沿用工作流参数' if plan.custom else '   ·   文本生成图片')
                  if plan else '请检查模型或导入文生图 JSON')
        c.label(left, b+17, detail, 13, P.SUB, limit=area-284)
        btn(right-261, b-1, 140, 'local', m.local, 'adapter', '切回独立引擎')
        if plan:
            btn(right-111, b-1, 111, 'draw', m.close, 'photo', '去画图', 'tint')
    else:
        c.label(left, a+17, '连接后，林枢会检查模型、节点和文生图工作流。', 14, P.MAIN, limit=area)
        c.label(left, b+15, '不会改动原工作流；视频和改图不混入文生图列表。', 13, P.SUB, limit=area-160)
        btn(right-140, b-1, 140, 'local', m.local, 'adapter', '切回独立引擎')

    top, a, b = top+step, a+step, b+step
    profile = m.profiles.get(m.bot, {})
    bound = profile.get('active')
    tag = '已绑定 · '+str(profile.get('title', '')) if bound else '可选 · 默认仅管理员'
    if bound and (not session or not plan):
        tag = '已绑定旧方案 · 当前未同步'
    elif bound and (profile.get('port') != m.port or profile.get('route') != plan.route):
        tag = '方案或地址已变更 · 待同步'
    if profile.get('problem'):
        tag = '已有同名插件，请检查'
    card('03', top, modules['astrbot']['title'], tag, bool(bound))
    field(a, area-160, 'comfy-bot', m.bot.title.rsplit(' · ', 1)[0] if m.bot else '请选择要接入的实例',
          m.choose_bot, choices.bot_row(m.bot, profile) if m.bot else None)
    if session and plan and m.bot and not profile.get("problem"):
        btn(right-150, a+1, 150, 'install', m.install, 'link', '同步方案' if bound else '接入 AstrBot', 'main')
    else:
        hint = '检查同名插件' if profile.get('problem') else '先选实例' if not m.bot else '先选绘画方案'
        c.label(right, a+19, hint, 13, P.DIM, True, 'e')
    cmd = '/林枢画图 夕阳下的湖边木屋'
    note = '首次安装后重启该实例，先发 /林枢状态' if bound else '不更换聊天模型，也不修改知识库和其他插件。'
    c.label(left, b+16, note, 13, P.SUB, limit=area-(250 if bound else 0))
    if bound:
        btn(right-231, b-1, 118, 'command', partial(m.copy, cmd), 'copy', '复制指令', 'tint', cmd)
        btn(right-103, b-1, 103, 'unbind', partial(m.install, True), 'close', '断开')
    c.scrollbar(4, 10, 30, 2)
