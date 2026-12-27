"""Two-pane view. No filesystem, inference or network work in the draw path."""

from browser_links import open_url
from functools import partial

from PIL import Image, ImageDraw, ImageOps

import recognize as r
from themes import palette as P

from . import atelier, catalog, graphs, readiness


def controls(p, c, x, top, w, h):
    card = p.card

    def btn(left, y, width, key, fn, icon, text, style='', tip=''):
        p.btn(c, left, y, width, key, None if p.busy else fn, icon, text, style, tip)

    def field(widget, y, height):
        c.rect(x, y, w, height, 10, P.FIELD, P.LINE)
        widget.configure(
            bg=P.FIELD,
            fg=P.MAIN,
            insertbackground=P.ACCENT,
            selectbackground=P.ACCENT,
            selectforeground=P.INK,
        )
        widget.place(x=x + 12, y=y + 7, width=w - 24, height=height - 14)

    end = x + w
    recipe = p.workflow or (p.external if isinstance(p.external,atelier.Recipe) else None)
    plan = getattr(p.external,'plan',None)
    custom = bool(plan and plan.custom)
    title = plan.title if plan else card['name']
    if recipe:
        title = recipe.no+'   '+atelier.NAMES[recipe.no][0]+'   ·   '+atelier.SIZES[recipe.no][recipe.high]
    if p.external:
        c.button(end-118,top-6,118,32,'draw-local',None if p.busy else partial(p.choose,'sd15'),
                 None,'切回独立引擎',col=P.ACCENT)
    c.label(x, top + 10, f'ComfyUI · {p.external.port}' if p.external else '独立创作', 15, P.MAIN, True)
    if not p.external:
        c.button(
            end - 202, top - 6, 106, 32, 'draw-source',
            None if p.busy else p.source_menu, 'down', p.source_title(),
            col=P.ACCENT, tip='仅为当前模型选择下载来源，不影响全局偏好',
        )
        c.button(
            end - 89,
            top - 6,
            89,
            32,
            'license',
            partial(open_url,p.app, 'https://huggingface.co/' + card['original']),
            'link',
            '来源许可',
            col=P.SUB,
            tip=card['license'],
        )
    y = top + 36
    c.rect(x, y, w, 42, 10, P.FIELD, P.ACCENT_EDGE)
    c.label(x + 14, y + 21, title, 15, P.MAIN, True, limit=w - 50)
    c.icon(end - 22, y + 21, 'down', P.ACCENT, 16)
    c.hit(x, y, w, 42, 'draw-model', None if p.busy else p.select_model, title)
    y += 61
    if p.advanced:
        p.prompt.place_forget()
        fixed_steps = custom or card['graph'] == 'qwen'
        p.inputs[1].configure(
            state='disabled' if fixed_steps else 'normal',
            disabledbackground=P.FIELD,
            disabledforeground=P.SUB,
        )
        step_title = '采样步数 · 固定 8 步' if fixed_steps else '采样步数 · 留空自动'
        if custom:
            step_title = '采样步数 · 沿用工作流'
        use_negative = 'negative_prompt' in plan.route['mapping']['fields'] if custom else graphs.accepts_negative(card)
        neg_title = '反向提示词' if use_negative else '反向提示词 · 此方案不使用'
        p.inputs[2].configure(
            state='normal' if use_negative else 'disabled',
            disabledbackground=P.FIELD,
            disabledforeground=P.DIM,
        )
        has_seed = not custom or 'seed' in plan.route['mapping']['fields']
        p.inputs[0].configure(state='normal' if has_seed else 'disabled', disabledbackground=P.FIELD)
        seed_title = '种子 · 留空随机' if has_seed else '种子 · 沿用工作流'
        for j, (name, widget) in enumerate(zip((seed_title, step_title, neg_title), p.inputs)):
            c.label(x, y + 10, name, 13, P.SUB, True)
            field(widget, y + 30, 40)
            y += 75 if h < 525 else 84
        if not p.external:
            styles=bool(p.style_choices)
            if styles:
                btn(end-113,y,113,'draw-lora',p.pick_style,None,
                    ('风格 '+str(p.style_lora[2])) if p.style_lora else '风格 LoRA','tint')
            btn(
                x,
                y,
                w-120 if styles else w,
                'draw-cpu',
                partial(p.select, 'cpu', not p.cpu),
                'chip',
                '仅 CPU · 较慢' if p.cpu else ('自动加速' if styles else '自动加速 · NVIDIA 优先'),
                'tint',
            )
        y += 44
        btn(x, y, w, 'draw-ext', p.modules.local if p.external else p.modules.open, 'link',
            '切回林枢引擎' if p.external else 'ComfyUI 接入 · AstrBot')
        btn(x, top + h - 44, w, 'draw-basic', p.options, 'back', '返回绘画', 'main')
        return
    for widget in p.inputs:
        widget.place_forget()
    c.label(x, y + 7, '画面描述', 15, P.MAIN, True)
    c.button(
        end - 106,
        y - 9,
        106,
        32,
        'draw-example',
        None if p.busy else p.example,
        'edit',
        '填入示例',
        col=P.ACCENT,
    )
    y += 31
    ph = min(250, max(42, h - (402 if h>=530 else 366)))
    field(p.prompt, y, ph)
    y += ph + 16
    for title, attr, items in [('风格', 'style', graphs.STYLES), ('比例', 'ratio', ('16:9','9:16','1:1') if recipe else graphs.RATIOS)]:
        c.label(x, y + 16, title, 13, P.SUB, True)
        if custom and attr == 'ratio':
            c.label(x+44, y+16, plan.size + ' · 由工作流决定', 13, P.ACCENT, True)
            y += 42
            continue
        for i, item in enumerate(items):
            left = x + 42 + (w - 42) * i // len(items)
            on = getattr(p, attr) == item
            c.button(
                left,
                y,
                (w - 42) // len(items) - 3,
                33,
                attr + str(i),
                None if p.busy else partial(p.select, attr, item),
                None,
                item,
                col=P.ACCENT if on else P.SUB,
                bg=P.TINT if on else P.FIELD,
                bold=on,
            )
        y += 42
    if recipe:
        def toggle(attr,caption,xx,ww):
            btn(xx,y+4,ww,'recipe-'+attr,partial(p.shelf.toggle,attr),None,caption,'tint')
        toggle('high','切到 '+atelier.SIZES[recipe.no][not recipe.high],x,w//2-5)
        if p.workflow:
            btn(x+w//2+5,y+4,w//2-5,'recipe-info',partial(p.shelf.deps,recipe.no),None,'查看配套')
        elif recipe.no in ('01','02'):
            toggle('krea','切到 MOSS' if recipe.krea else '切到 Krea 2',x+w//2+5,w//2-5)
        else:
            btn(x+w//2+5,y+4,w//2-5,'recipe-info',partial(p.shelf.deps,recipe.no),None,'查看依赖')
    else:
        btn(end - 102, y + 4, 102, 'draw-options', p.options, 'settings', '高级')
    if card['graph'] in catalog.CHECKPOINTS and not p.external:
        btn(
            x,
            y + 4,
            min(151, w - 113),
            'draw-ref',
            p.pick,
            'close' if p.reference else 'photo',
            '移除参考图' if p.reference else '添加参考图',
            'tint' if p.reference else '',
            str(p.reference or '按选中比例裁切后进行图生图'),
        )
    elif not recipe and not p.external and card['key'] in ('moss','zimage'):
        choices = ('01','02') if card['key']=='moss' else ('00','04')
        btn(x,y+4,min(150,w-113),'draw-preset',lambda:p.menu(
            [(k,k+'  '+atelier.NAMES[k][0]+' · 自动配套') for k in choices],p.local_flow),
            'stack','新手工作流','tint')
    elif not recipe:
        c.label(x, y + 22, '文本生成', 13, P.SUB)
    y = top + h - 91
    info = (
        'ComfyUI · ' + ('林枢托管' if p.modules.owned else '已有服务') + ' · 不重复下载'
        if p.external
        else ('模型需下载 ' + r.human(p.missing) if p.missing else '权重已找到')
    )
    if recipe and not p.workflow:
        info = (('Krea 2' if recipe.krea else 'MOSS') if recipe.no in ('01','02') else 'Z-Image Turbo')
        info += '  ·  本机 '+str(recipe.port)+'  ·  不自动下载'
    if not p.external:
        if p.workflow:
            info = ('MOSS' if p.workflow.key=='moss' else 'Z-Image')+' · '+info
        info += (' · 需装引擎' if not p.engine_ready else ' · 独立引擎') + (
            ' · 实验性' if card['key'] != 'sd15' else ''
        )
    if p.style_lora and not p.external and not recipe:
        info='风格 '+str(p.style_lora[2])+' · '+info
    if not p.external and any(v.problem for v in p.parts):
        info='请检查右侧异常项，原文件不会被覆盖'
    if h>=530 and not p.advanced and not p.busy:
        if not p.external:
            c.button(x,y-35,112,30,'draw-templates',p.templates,None,
                     '新手模板',col=P.ACCENT,bg=P.TINT,bold=True,sz=13)
            c.button(x+120,y-35,w-120,30,'draw-engine-switch',partial(p.shelf.show,'engine'),None,
                     '连接 ComfyUI / 绘世',col=P.SUB,bg=P.FIELD,sz=13)
        else:
            c.button(x,y-35,w,29,'draw-switch-local',partial(p.choose,'sd15'),None,
                     '不连接外部服务，使用独立创作',col=P.ACCENT,bg=P.TINT,sz=13)
    c.label(x, y + 10, info, 13, P.SUB, limit=w)
    y += 34
    if p.busy:
        btn_title = '正在取消…' if p.token.is_set() else '取消任务' if not p.external else '停止等待'
        p.btn(c, x, y, w, 'draw-cancel', p.cancel, 'close', btn_title, 'tint')
    elif not p.external and any(v.problem for v in p.parts):
        btn(x, y, w - 115, 'draw-inspect', p.recheck if p.parts_open else p.toggle_parts,
            'restart' if p.parts_open else 'list', '重新检查' if p.parts_open else '查看异常', 'main')
        btn(end - 105, y, 105, 'draw-fix', p.modules.change_location if p.parts[-1].problem else p.select_model,
            None, '换目录' if p.parts[-1].problem else '换模型')
    elif not p.external and (p.missing or not p.engine_ready):
        btn(x, y, w - 115, 'draw-start', p.generate, 'play', '安装并生成', 'main')
        btn(end - 105, y, 105, 'draw-install', p.install, 'down', '后台安装')
    else:
        btn(
            x,
            y,
            w,
            'draw-start',
            p.generate,
            'play',
            '参考图重绘' if p.reference else '生成图片',
            'main',
            'Ctrl + Enter',
        )


def paint(p, c):
    pad = 26 if c.w > 930 else 18
    w = c.w - 2 * pad
    end = c.w - pad
    if w < 520 or c.h < 400:
        return
    c.extent(c.h)
    left = min(416, max(335, int(w * 0.39)))
    top = 84
    h = c.h - top - 23
    x = pad + left + 16
    right = end - x
    p.shelf.header(c,pad,end)
    c.rect(pad, top, left, h, 18, P.PANEL, P.LINE)
    c.rect(x, top, right, h, 18, P.PANEL, P.LINE)
    controls(p, c, pad + 20, top + 19, left - 40, h - 34)
    c.label(x + 21, top + 32, '资源检查' if p.parts_open and not p.external and not p.busy else '作品预览' if p.path else '灵感示例', 16, P.MAIN, True)
    if p.path:
        p.btn(c, end - 117, top + 15, 97, 'draw-export', None if p.busy else p.export, 'file', '另存为')
    elif right > 310 and not (p.parts_open and not p.external):
        c.label(end - 21, top + 32, '内置工作流示例' if p.workflow or isinstance(p.external,atelier.Recipe) else '内置示例 · 非生成结果', 13, P.SUB, anchor='e')
    width = right - 40
    height = h - 151
    y = top + 64
    inline = not p.external and not p.busy
    if inline:
        readiness.banner(p, c, x+20, y, width)
        y += 88
        height -= 88
    if inline and p.parts_open:
        readiness.checklist(p, c, x+20, y, width, height)
    else:
        c.rect(x + 19, y, width + 2, height + 2, 13, P.FIELD)
        key = (id(p.picture), width, height)
        if p.preview_key != key:
            img = ImageOps.contain(p.picture, (width, height), Image.Resampling.LANCZOS).convert('RGBA')
            mask = Image.new('L', img.size)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), 12, fill=255)
            img.putalpha(mask)
            p.photo = img
            p.preview_key = key
        c.pic(x + right // 2, y + height // 2 + 1, p.photo)
    y = top + h - 56
    if p.busy:
        msg, n, total = p.progress
        if total:
            msg = f'{100 * n / total:.1f}% · ' + msg
        c.rect(x + 20, y + 22, width, 5, 2, P.LINE)
        if total:
            c.rect(x + 20, y + 22, max(3, int(width * min(1, n / total))), 5, 2, P.ACCENT)
    else:
        msg = p.status or (
            '可添加一张参考图，以原图为基础重绘。'
            if p.card['graph'] in catalog.CHECKPOINTS and not p.external
            else '输入描述，选择画面比例。'
        )
        if not p.status and p.reference:
            msg = '参考图 · ' + p.reference.name
        if not p.status and not p.external and p.card['graph'] == 'sd15' and not p.reference:
            msg = '第一次画？点「填入示例」再生成，英文描述效果更好。'
        if not p.status and not p.external and not p.engine_ready:
            msg = '无需预装 ComfyUI。确认后自动准备引擎和模型。'
    c.label(x + 21, y, msg, 13, P.RED if p.error else P.ACCENT if p.busy else P.SUB, limit=width)
    c.hit(x + 18, y - 17, width, 33, 'draw-message', None, msg)
    if p.error:
        c.button(
            x + 20,
            y + 13,
            95,
            29,
            'draw-error',
            partial(p.app.toast, msg[:240], 'error'),
            None,
            '查看详情',
            col=P.ACCENT,
        )
