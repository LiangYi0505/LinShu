"""Local integrations in the existing drawing page. All I/O uses Drawing.run workers."""
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog

import recognize
from drawing import assets, catalog, connector
from model_picker import Row
from . import bridge, engine, plugins, flows, choices
from .view import paint


def scan(store, data, saved, port, manual, records, token, report):
    endpoints = connector.discover(store, saved, port)
    # Include saved installs outside the auto-discovery locations. Never link
    # a directory with a process just because it owns the preferred port.
    for record in records.values():
        recognize.check(token)
        if not record['root']:
            continue
        try:
            root = engine.locate(record['root'])
        except (ValueError, OSError, RuntimeError):
            continue
        if not any(ep.root == root for ep in endpoints):
            endpoints.append(connector.Endpoint(root, record['port'], False))
    installations = {}
    for ep in endpoints:
        if ep.root is not None:
            installations[ep.root] = (engine.edition(ep.root),engine.isolation(ep.root))
    recognize.check(token)
    bots = bridge.discover(data, manual)
    profiles = {}
    for bot in bots:
        try:
            profiles[bot] = bridge.profile(bot)
        except (OSError, ValueError, RuntimeError):
            profiles[bot] = {'problem': True}
    return endpoints, bots, profiles, installations


class Panel:
    def __init__(self, page):
        self.page = page
        self.data = page.app.library.file.parent
        self.store = page.storage
        if not hasattr(page.app, 'art_owner'):
            page.app.art_imports = {}
            page.app.art_recent = None
            page.app.art_owner = engine.Owner(self.store.home / 'modules')
            page.app.art_modules = plugins.Catalog(self.store.home / 'modules.json')
        self.owner = page.app.art_owner
        self.catalog = page.app.art_modules
        self.visible = False
        self.endpoints = []
        self.bots = []
        self.profiles = {}
        self.endpoint = self.bot = self.session = None
        self.manual = None
        self.owned = False
        self.saving = False
        self.selected = None
        self.prefs = plugins.Profiles(self.catalog)
        self.last = self.prefs.active()
        self.installations = {}
        self.start_root = None
        self.port = self.last.get('port') or self.prefs._port(self.catalog.state['preferred'].get('comfyui'))
        self.ready = self.store.ready()

    def label(self, ep):
        if not ep.root:
            return f'本机 API · {ep.port}' + ('' if ep.online else ' · 离线')
        title = self.installations.get(ep.root, ('已有安装', ''))[0]
        if ep.root == self.store.entry.parent:
            title = '官方便携版'
        return title + ' · ' + (ep.root.parent.name if ep.root.name.lower()=='comfyui'
                                else ep.root.name) + ' · ' + (str(ep.port) if ep.online else '待启动')

    def restore(self):
        # Keep only plan data between pages, never a widget or the schema cache.
        recent = self.page.app.art_recent
        if not recent:
            return False
        self.endpoint, self.selected, self.owned, self.recent_plans = recent
        self.activate(self.selected)
        self.page.notice('使用 ComfyUI · ' + self.selected.title)
        return True

    def paint(self, c):
        paint(self, c)

    def open(self, start_root=None, *, select_only=False):
        p = self.page
        if p.busy:
            return
        p.advanced = False
        p.prompt.place_forget()
        for w in p.inputs:
            w.place_forget()
        self.visible = True
        self.select_only = select_only
        self.start_root = start_root
        self.refresh()

    def close(self):
        if self.page.busy:
            return
        self.visible = False
        if hasattr(self.page,'shelf'):
            self.page.shelf.tab = 'create'
            if self.page.ratio=='9:16' and not hasattr(self.page.external,'no'):
                self.page.ratio='1:1'
            if not self.page.path and not hasattr(self.page.external,'no'):
                self.page.picture = self.page.cabin
                self.page.preview_key = None
        if self.selected and getattr(self.page.external,'plan',None):
            self.page.notice('使用 ComfyUI · '+self.selected.title)
        self.page.canvas.scroll(0)
        self.page.canvas.schedule()

    def refresh(self):
        root = self.start_root or self.last.get('root')
        if not self.start_root and self.endpoint and self.endpoint.root:
            root = str(self.endpoint.root)
        self.page.run('查找本机 ComfyUI 与 AstrBot',
                      partial(scan, self.store, self.data, root if isinstance(root, str) else '',
                              self.port, self.manual, self.prefs.records()), self.found)

    def found(self, result):
        self.endpoints, self.bots, self.profiles, self.installations = result
        self.ready = self.store.ready()
        # Disconnected directories may share a port. Keep the per-installation
        # choice until the selected process reports a real listening address.
        self.endpoints = [self.preferred_endpoint(ep) for ep in self.endpoints]
        active = [b for b in self.bots if b.running]
        default = active[0] if len(active) == 1 else self.bots[0] if len(self.bots) == 1 else None
        last = self.manual or (self.bot.config if self.bot else None)
        self.bot = next((b for b in self.bots if b.config == last), default)
        endpoint = None
        if self.endpoint or self.last:
            root = self.endpoint.root if self.endpoint else (Path(self.last['root']) if self.last['root'] else None)
            port = self.endpoint.port if self.endpoint else self.last['port']
            endpoint = next((v for v in self.endpoints if v.root == root and (root or v.port == port)), None)
            if not endpoint and not root:
                # Even if a known folder now uses this port, its plans must
                # not replace the manually supplied API profile.
                if any(v.online and v.port == port for v in self.endpoints):
                    self.reset()
                    self.endpoint = connector.Endpoint(None, port, False)
                    self.page.notice('该端口现在属于已识别的安装。请在下拉框中重新选择对应目录。', True)
                    if not self.start_root:
                        return
                else:
                    endpoint = connector.Endpoint(None, port, False)
            if endpoint is None:
                self.reset()
                self.endpoint = None
                self.page.notice('上次使用的目录已移动。请选择正确的安装，不会自动切换引擎。', True)
        elif self.endpoints:
            endpoint = self.endpoints[0]
        requested, self.start_root = getattr(self, 'start_root', None), None
        if requested:
            # Require a literal CLI path, never auto-start a guessed directory.
            wanted = engine.locate(requested)
            match = next((ep for ep in self.endpoints if ep.root == wanted), None)
            if not match:
                raise ValueError('请在林枢中手动选择 ComfyUI 目录。')
            if not match.online and not getattr(self,'select_only',False):
                self.reset()
                self.endpoint = match
                self.attach(match, True)
                return
            endpoint = match
        if endpoint is not None or not self.last:
            self.select_endpoint(endpoint)

    def preferred_endpoint(self, ep):
        if not ep.root or ep.online:
            return ep
        row = self.prefs.lookup(ep)
        # Do not borrow the previous installation's preferred port.
        port = row.get('port', 8188)
        return connector.Endpoint(ep.root, port, False)

    def reset(self):
        self.page.app.art_recent = None
        self.session = self.selected = None
        self.owned = False
        if self.page.external:
            self.page.external = None
            self.page.card = catalog.IMAGES['sd15']
            self.page.steps.set('')
            self.page.refresh()

    def select_endpoint(self, ep):
        self.reset()
        self.endpoint = ep
        if ep:
            self.port = ep.port
            self.last = self.prefs.lookup(ep)
        if ep and ep.online:
            self.attach(ep)
        elif ep and ep.root:
            try:
                self.prefs.remember(ep)
            except (OSError, ValueError) as exc:
                self.page.notice('未能保存引擎设置：' + str(exc), True)
                return
            self.last = self.prefs.lookup(ep)
            issue = self.installations.get(ep.root, ('', ''))[1]
            self.page.notice(issue or '已找到安装。点击「启动并连接」，不需要复制已有模型。', bool(issue))
        elif ep:
            self.page.notice('上次连接的 API 不在线，请先启动原服务或重新填写地址。', True)
        else:
            self.page.notice('未检测到 ComfyUI。已有安装请选目录，已启动的服务可直接填地址。')

    def attach(self, ep, launch=False):
        owner, store = self.owner, self.store
        imports = dict(self.page.app.art_imports)
        prefs = self.prefs

        def work(token, report):
            current = ep
            if launch:
                models = store.models if ep.root == store.entry.parent else None
                port = owner.start(ep.root, ep.port, token, report, models=models)
                current = connector.Endpoint(ep.root, port, True)
            try:
                previous = prefs.imported(current)
                if previous:
                    imports.setdefault((current.root or current.port, previous.title), previous)
                result = connector.attach(current, token, report, tuple(imports.items()))
                return result, owner.port == current.port and owner.owns()
            except BaseException:
                if launch:
                    try:
                        owner.stop()
                    except Exception:
                        pass
                raise
        self.page.run('正在连接 ComfyUI', work, self.connected)

    def connected(self, result):
        if self.selected or self.page.external:
            self.reset()
        self.session, self.owned = result
        self.visible = True
        ep = self.session.endpoint
        if ep != self.endpoint:
            self.endpoints = [ep] + [v for v in self.endpoints if v != ep and v != self.endpoint]
        self.endpoint, self.port = ep, ep.port
        self.last = self.prefs.lookup(ep)
        self.prefs.remember(ep)
        plans = self.session.plans
        if not plans:
            self.selected = None
            self.page.notice('已连接，但没有匹配的文生图方案。可导入 API 工作流或查看检查结果。', True)
            return
        title, digest = self.last.get('plan'), self.last.get('digest')
        plan = next((v for v in plans if v.title == title and
                     (not digest or flows.digest(v.route) == digest)), None)
        if title and not plan:
            self.page.notice('上次工作流已更改或缺少依赖。请重新选择方案，旧记录未被覆盖。', True)
            return
        self.choose(plan or plans[0])
        self.page.notice('ComfyUI 已连接，可直接画图或同步至指定 AstrBot 实例。')

    def remember(self, enabled):
        if not enabled:
            self.catalog.enable('comfyui', False)
            return
        self.prefs.remember(self.endpoint, self.selected, True)
        self.last = self.prefs.lookup(self.endpoint)

    def activate(self, plan):
        p = self.page
        self.selected = plan
        p.workflow = None
        p.external = connector.Selection(self.endpoint.port, plan)
        p.reference = None
        p.card = catalog.IMAGES[plan.key]
        p.steps.set('')
        p.advanced = False

    def choose(self, plan):
        self.activate(plan)
        self.remember(True)
        plans = self.session.plans if self.session else self.recent_plans
        self.page.app.art_recent = (self.endpoint, plan, self.owned, tuple(plans))
        self.page.notice('已选择 ' + plan.title + ' · 机器人需单独同步')

    def picker(self):
        plans = self.session.plans if self.session else self.recent_plans
        if plans:
            anchor = 'comfy-plan' if self.visible else 'draw-model'
            choices.show(self.page, anchor, '选择绘画方案', [choices.plan_row(v) for v in plans],
                         self.selected, self.choose, icon='photo')

    def local(self):
        self.remember(False)
        self.page.choose('sd15')
        self.selected = None
        self.close()
        self.page.notice('已切回林枢独立引擎，不影响机器人。')

    def choose_endpoint(self):
        def pick(target):
            if target == 'folder':
                self.browse()
            elif target == 'address':
                self.manual_port()
            else:
                self.select_endpoint(target)
        choices.show(self.page, 'comfy-ep', '选择本机引擎',
                     [choices.endpoint(self, ep) for ep in self.endpoints], self.endpoint, pick,
                     [Row('folder', '选择其他目录', 'folder'), Row('address', '填写已有服务地址', 'link')])

    def browse(self):
        folder = filedialog.askdirectory(parent=self.page.app, title='选择绘世或 ComfyUI 文件夹')
        if not folder:
            return
        try:
            root = engine.locate(folder)
        except (ValueError, OSError) as exc:
            self.page.notice(str(exc), True)
            return
        ep = next((v for v in self.endpoints if v.root == root), None)
        if not ep:
            ep = self.preferred_endpoint(connector.Endpoint(root, 8188, False))
            self.installations[root] = engine.edition(root), engine.isolation(root)
            self.endpoints.append(ep)
        self.select_endpoint(ep)

    def manual_port(self):
        value = simpledialog.askstring('连接已运行的 ComfyUI', '本机端口号或完整地址',
                                       initialvalue=f'http://127.0.0.1:{self.port}', parent=self.page.app)
        if not value:
            return
        try:
            port = engine.local_port(value)
        except ValueError as exc:
            self.page.notice(str(exc), True)
            return
        ep = next((v for v in self.endpoints if v.online and v.port == port), None)
        self.select_endpoint(ep or connector.Endpoint(None, port, True))

    def get_engine(self):
        from browser_links import open_url
        links = {'official':'https://github.com/Comfy-Org/ComfyUI/releases',
                 'aki':'https://space.bilibili.com/12566101'}
        def pick(key):
            if key == 'install':
                self.install_engine()
            elif key == 'folder':
                self.browse()
            elif key == 'location':
                self.change_location()
            else:
                open_url(self.page.app,links[key])
        item = choices.Choice
        rows = [
            item('folder', '使用已有安装', '选择 ComfyUI 或绘世目录，无需重复下载', icon='folder'),
            item('install', '使用官方便携版' if self.ready else '安装官方便携版',
                 '已安装，选择后使用本机副本' if self.ready else '适用于 NVIDIA 显卡，确认后再下载',
                 '已安装' if self.ready else 'NVIDIA', 'GREEN', 'cube', 'GREEN'),
            item('location', '设置安装位置', '选择官方便携版的存放目录', icon='edit'),
            item('official', 'ComfyUI 官方发布页', '查看其他版本和下载说明', '网页 ↗', 'BLUE', 'link'),
            item('aki', '绘世整合包', '前往秋叶作者主页获取整合包', '网页 ↗', 'LILAC', 'stack', 'LILAC'),
        ]
        choices.show(self.page, 'mod-get', '获取引擎', rows, None, pick, icon='download')

    def change_location(self):
        if any(j['state']!='已完成' for j in self.page.app.art_transfer.snapshots()):
            self.page.notice('请在下载中心完成或移除绘图任务后再更换位置。',True)
            return False
        folder = filedialog.askdirectory(parent=self.page.app, title='选择官方便携版安装位置', mustexist=True)
        if not folder:
            return False
        try:
            store = assets.Storage.set_install_dir(self.page.app.library, folder)
        except (OSError, ValueError, RuntimeError) as exc:
            self.page.notice(str(exc), True)
            return False
        self.store = self.page.storage = store
        self.ready = store.ready()
        self.page.refresh()
        self.page.notice('官方便携版位置：' + str(store.engine) + ' · 不移动原文件')
        return True

    def install_engine(self):
        if not self.store.ready():
            if not self.store.install_dir and not self.change_location():
                return
            if not self.store.ready() and not messagebox.askokcancel(
                    '安装官方便携版', 'ComfyUI · Windows NVIDIA CU126\n'
                    '仅下载并校验官方引擎，约 1.82 GiB，请预留 10 GiB。\n'
                    '不含模型，安装完成后可单独下载权重。\n\n安装到：' + str(self.store.engine),
                    parent=self.page.app):
                return
        store = self.store
        def done(_):
            self.ready = store.ready()
            root = engine.locate(store.entry.parent)
            self.installations[root] = engine.edition(root), engine.isolation(root)
            ep = next((v for v in self.endpoints if v.root == root), None)
            if ep is None:
                ep = self.preferred_endpoint(connector.Endpoint(root, 8188, False))
                self.endpoints.append(ep)
            self.select_endpoint(ep)
        if store.ready():
            done(None)
        else:
            self.page.background('官方 ComfyUI 便携版',store.ensure_engine,
                                 '引擎已就绪，可直接创作或在接入设置选择便携版。')

    def set_port(self):
        ep = self.endpoint
        if not ep or not ep.root or ep.online:
            return
        value = simpledialog.askstring('启动端口', '只用于这套安装；端口被占用时自动选择空闲端口。',
                                       initialvalue=str(ep.port), parent=self.page.app)
        if not value:
            return
        try:
            new = connector.Endpoint(ep.root, engine.local_port(value), False)
            self.select_endpoint(new)
            if self.last.get('port') != new.port:
                self.endpoint, self.port = ep, ep.port
                return
            self.endpoints = [new if item == ep else item for item in self.endpoints]
            self.page.notice(f'已记住此目录的启动端口 {new.port}')
        except (ValueError, OSError) as exc:
            self.page.notice(str(exc), True)

    def start(self):
        ep = self.endpoint
        if not ep or not ep.root:
            return self.browse()
        if not messagebox.askokcancel('启动本机 ComfyUI',
                f'使用此目录的 Python 和模型：\n{ep.root}\n\n'
                '仅监听本机，启用低显存模式，不加载第三方节点。若需自定义节点，请从原启动器启动后刷新。\n'
                '空闲约 3 分钟释放模型；退出林枢时停止空闲的托管服务。', parent=self.page.app):
            return
        self.attach(ep, True)

    def stop(self):
        owner = self.owner
        def done(_):
            self.reset()
            self.endpoint = None
            self.refresh()
        self.page.run('检查队列并停止托管服务', lambda t, r: owner.stop(), done)

    def copy(self, value):
        p = self.page
        p.clipboard_clear()
        p.clipboard_append(value)
        p.notice('已复制：' + value)

    def workflow(self):
        f = filedialog.askopenfilename(parent=self.page.app, title='选择文生图工作流',
                                       filetypes=[('ComfyUI 工作流', '*.json')])
        if not f:
            return
        session = self.session
        def done(plan):
            imports = self.page.app.art_imports
            key = (session.endpoint.root or session.endpoint.port, plan.title)
            imports.pop(key, None)
            imports[key] = plan
            while len(imports) > 12:
                imports.pop(next(iter(imports)))
            session.plans = [p for p in session.plans if p.title != plan.title] + [plan]
            self.choose(plan)
        self.page.run('检查工作流节点和模型',
                      lambda t, r: connector.import_plan(session, Path(f)), done)

    def details(self):
        session = self.session
        skipped = session.skipped[:12]
        text = [self.label(session.endpoint), session.url + ' · ' + session.version,
                f'当前队列 {session.queued} 项 · {len(session.plans)} 个兼容文生图方案',
                '已检查 API、节点参数与模型文件名；实际效果请试画。']
        if not session.plans:
            text.append('请先添加模型或导入兼容的文生图工作流。')
        for plan in session.plans[:10]:
            text.append(f'✓ {plan.title}   {plan.size}')
        if skipped:
            text.extend(['', '不接入文生图（仅检查，不修改）：', *skipped])
        messagebox.showinfo('工作流检查', '\n'.join(text), parent=self.page.app)

    def choose_bot(self):
        def choose(bot):
            if bot:
                self.manual = None
                self.bot = bot
                self.page.notice('已选 ' + bot.title)
            else:
                folder = filedialog.askdirectory(parent=self.page.app, title='选择 AstrBot 实例或 core 目录')
                if not folder:
                    return
                try:
                    self.manual = bridge.al.candidate(folder)
                except (OSError, ValueError) as exc:
                    self.page.notice(str(exc), True)
                    return
                self.refresh()
        choices.show(self.page, 'comfy-bot', '选择 AstrBot 实例',
                     [choices.bot_row(b, self.profiles.get(b, {})) for b in self.bots],
                     self.bot, choose, [Row(None, '手动选择实例目录', 'folder')], 'chat')

    def install(self, disconnect=False):
        bot, plan = self.bot, self.selected
        if not bot:
            return self.choose_bot()
        if not disconnect and (not plan or not self.session):
            self.page.notice('先连接 ComfyUI，选一个文生图方案。', True)
            return
        port = self.port
        title = '断开林枢绘画' if disconnect else '接入 AstrBot'
        desc = ('仅停用林枢绘画绑定，保留插件。' if disconnect else
                f'{plan.title}  ·  {self.session.url}\n\n只安装或同步独立的「林枢绘画」插件。'
                '不会修改聊天模型、知识库或其他插件。\n默认仅管理员可用。')
        if not messagebox.askokcancel(title, f'{bot.title}\n{bot.folder.parent}\n\n{desc}', parent=self.page.app):
            return
        self.saving = True
        def work(token, report):
            recognize.check(token)
            msg = bridge.disconnect(bot) if disconnect else bridge.bind(bot, port, plan.title, plan.route)
            return msg, bridge.profile(bot)
        def done(result):
            msg, self.profiles[bot] = result
            self.page.notice(msg)
        self.page.run(title, work, done)
