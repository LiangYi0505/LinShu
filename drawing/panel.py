"""Drawing controller: one job slot, one UI poll, zero background work while idle."""

import os
import queue
import secrets
import threading
import tkinter as tk
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox

from PIL import Image

import accel
import download_nodes as dn
import recognize as r
import studio
from toolbox.panel import Panel
from ink import CJK, font

from . import assets, atelier, catalog, graphs, routes as art_routes, service, view
from .shelf import Shelf

EXAMPLE = 'illustration of a little orange cabin in a pine forest beside a beautiful mountain lake, sunset, reflections, art print, indigo and orange, beautiful landscape, richly detailed'


class Drawing(studio.Page):
    navtitle = 'AI 绘图'

    def __init__(self, app):
        super().__init__(app, self.paint, True)
        self.storage = assets.Storage.from_library(app.library)
        self.busy = self.quit_pending = self.advanced = False
        self.token = threading.Event()
        self.timer = None
        self.progress = ('', 0, 0)
        self.status = ''
        self.error = False
        self.external = None
        self.cpu = accel.read_mode(self.host.MODEL_ROOT) == 'cpu'
        self.reference = None
        self.strength = 0.65
        self.style = '自然'
        self.ratio = '1:1'
        self.seed = tk.StringVar(self)
        self.steps = tk.StringVar(self)
        self.negative = tk.StringVar(self)
        self.inputs = [
            tk.Entry(self, textvariable=v, bd=0, highlightthickness=0, font=font(CJK, 14, False))
            for v in (self.seed, self.steps, self.negative)
        ]
        self.prompt = tk.Text(
            self,
            wrap='word',
            bd=0,
            highlightthickness=0,
            undo=True,
            maxundo=25,
            spacing1=3,
            font=font(CJK, 15, False),
        )
        self.prompt.bind('<Control-Return>', self.generate)
        self.photo = None
        self.preview_key = None
        self.path = None
        if not getattr(app, 'download_nodes', None):
            # The drawing page can be opened directly, before the model hub.
            import engines

            app.download_nodes = dn.Nodes(app.library.file.parent, engines.RECIPES)
        self.nodes = app.download_nodes
        with Image.open(Path(__file__).with_name('cabin.jpg')) as im:
            self.picture = im.convert('RGB')
        self.cabin = self.picture
        self.shelf = Shelf(self)
        self.choose('sd15')
        self.modules = Panel(self)
        if 'comfyui' in self.modules.catalog.state['enabled'] and not self.modules.restore():
            self.notice('上次使用了外部引擎，在「ComfyUI → 接入设置」重新连接。')

    def choose(self, key):
        if self.busy:
            return
        if hasattr(self, 'modules'):
            self.app.art_recent = None
            self.modules.visible = False
            self.canvas.scroll(0)
        self.shelf.tab = 'create'
        self.advanced = False
        if self.ratio not in graphs.RATIOS:
            self.ratio = '1:1'
        if not self.path:
            self.picture = self.cabin
            self.preview_key = None
        self.card = catalog.IMAGES[key]
        self.source_override = None
        self.external = None
        self.steps.set('')
        if self.card['graph'] not in catalog.CHECKPOINTS:
            self.reference = None
        self.refresh()
        self.notice('')

    def refresh(self):
        self.missing = self.storage.missing(self.card)
        self.engine_ready = self.storage.ready()

    def notice(self, msg, bad=False):
        self.error = bad
        self.status = msg
        self.canvas.schedule()

    def can_leave(self):
        if self.busy:
            self.app.toast('正在保存接入信息。' if self.modules.saving else '绘画任务进行中，可先点取消。')
            return False
        return True

    def back(self):
        if self.busy:
            self.cancel()
        elif self.modules.visible:
            self.modules.close()
        elif self.shelf.tab=='models' and self.shelf.library.back():
            pass
        elif self.shelf.tab!='create':
            self.shelf.show('create')
        elif self.advanced:
            self.options()
        else:
            self.app.open_quick_start()
        return 'break'

    def abort(self):
        self.cancel()

    def cancel(self):
        if self.modules.saving:
            return
        self.token.set()
        self.canvas.schedule()

    def destroy(self):
        self.token.set()
        if self.timer is not None:
            self.after_cancel(self.timer)
        self.photo = self.picture = None
        super().destroy()

    def run(self, title, work, finish):
        if self.busy:
            return
        self.advanced = False
        self.busy = True
        self.error = False
        self.token.clear()
        self.progress = (title, 0, 0)
        self.prompt.configure(state='disabled')
        self.canvas.schedule()
        # The worker never holds a Tk widget. Coalesce fast progress events to one
        # snapshot; a slow UI cannot build up a backlog of stale updates.
        events = self.events
        cancel = self.token
        latest = [self.progress]

        def report(msg, n=0, total=0):
            latest[0] = (msg, n, total)

        def worker():
            try:
                events.put((True, work(cancel, report)))
            except Exception as ex:
                events.put((False, str(ex)[:600] or type(ex).__name__))

        def poll():
            self.timer = None
            if not self.alive:
                return
            try:
                ok, value = self.events.get_nowait()
            except queue.Empty:
                if self.progress != latest[0]:
                    self.progress = latest[0]
                    self.canvas.schedule()
                self.timer = self.after(120, poll)
                return
            self.busy = False
            self.modules.saving = False
            self.prompt.configure(state='normal')
            try:
                self.refresh()
                if ok:
                    finish(value)
                elif self.token.is_set():
                    self.notice(
                        '已停止等待，外部任务可能仍在运行。'
                        if self.external and self.shelf.tab=='create'
                        else '已取消。' if self.modules.visible else '已取消 · 已下载的部分可续传。'
                    )
                else:
                    self.notice(value, True)
            except Exception as ex:
                self.notice(str(ex), True)
            self.canvas.schedule()
            if self.quit_pending:
                self.app._quit_app()

        threading.Thread(target=worker, name='drawing-job', daemon=True).start()
        self.timer = self.after(100, poll)

    def options(self):
        if self.busy:
            return
        self.advanced = not self.advanced
        self.canvas.focus_set()
        self.canvas.schedule()

    def select(self, field, v):
        if self.busy:
            return
        setattr(self, field, v)
        self.canvas.schedule()

    def select_model(self):
        if isinstance(self.external,atelier.Recipe):
            return self.shelf.show('flows')
        if self.external:
            self.modules.picker()
        else:
            self.menu(
                [
                    (
                        k,
                        v['name'] + '   ·   ' + (
                            '已就绪' if self.storage.missing(v) == 0
                            else '需下载 ' + r.human(self.storage.missing(v))
                        ),
                    )
                    for k, v in catalog.IMAGES.items()
                ],
                self.choose,
            )

    def example(self):
        if isinstance(self.external,atelier.Recipe):
            return self.shelf.example()
        self.prompt.delete('1.0', 'end')
        self.prompt.insert('1.0', EXAMPLE)
        self.style = '插画'
        self.ratio = '4:3'
        self.prompt.focus_set()
        self.canvas.schedule()

    def pick(self, path=None):
        if self.reference and not path:
            self.reference = None
        else:
            file = path or filedialog.askopenfilename(
                parent=self.app, title='选择参考图', filetypes=[('图片', '*.png *.jpg *.jpeg *.webp')]
            )
            if not file:
                return
            self.reference = Path(file)
        self.canvas.schedule()

    def routes(self):
        return art_routes.resolve(self.nodes, self.card, self.source_override)

    def source_title(self):
        return art_routes.SHORT[art_routes.selected(self.nodes, self.card, self.source_override)]

    def source_menu(self):
        if self.busy or self.external:
            return
        self.nodes.start(self.app)
        self.menu(art_routes.options(self.nodes, self.card, self.source_override), self.select_source)

    def select_source(self, node):
        if self.busy or self.external:
            return
        self.source_override = art_routes.selected(self.nodes, self.card, node)
        self.notice('当前模型下载来源：' + dn.LABEL[node] + ' · 不改变全局偏好')

    def prepare(self, only=False, routes=None):
        if self.external:
            return True
        self.refresh()
        size = self.missing + (0 if self.engine_ready else assets.SIZE)
        if not size:
            return True
        v = self.card
        lines = [v['name'] + ' · ' + v['license']]
        if self.missing:
            routes = routes or self.routes()
            first = v.get('source_files', {}).get(routes[0], v)
            mode = '自动换源' if len(routes) > 1 else '固定来源'
            lines.extend([
                mode + '：' + ' → '.join(dn.LABEL[k] for k in routes),
                '首选仓库：' + first['repo'] + ' @ ' + first['rev'][:12],
                '模型：' + r.human(self.missing) + '  →  ' + str(self.storage.models),
            ])
        if not self.engine_ready:
            lines.extend(['引擎：ComfyUI 官方便携版（GitHub）· 预留 10 GiB', str(self.storage.engine)])
        lines.extend(
            [
                '',
                '合计最多下载 ' + r.human(size) + '。已校验的组件将复用。',
                '建议显存 ' + str(v['vram']) + ' GB / 内存 ' + str(v['ram']) + ' GB。',
            ]
        )
        if v['key'] != 'sd15':
            lines.append('实验性方案，未在本机逐款验证。')
        lines.append('现在下载并校验？' if only else '现在安装并启动引擎生成图片？')
        return messagebox.askokcancel('准备本地绘画', '\n'.join(lines), parent=self.app)

    def install(self):
        if self.busy or self.external:
            return
        # A pending probe can finish inside the native confirmation dialog.
        # Pass the exact route order that was shown, not a second live ranking.
        routes = self.routes()
        if not self.prepare(True, routes):
            return
        self.run(
            '准备绘画资源',
            partial(self.storage.ensure, self.card, routes),
            lambda _: self.notice('安装完成 · 输入描述即可生成。'),
        )

    def generate(self, event=None):
        if self.busy or self.modules.visible or self.shelf.tab!='create':
            return 'break'
        text = self.prompt.get('1.0', 'end-1c').strip()
        if not text:
            self.notice('先写下画面描述，或点击「填入示例」。', True)
            self.prompt.focus_set()
            return 'break'
        try:
            seed = int(self.seed.get()) if self.seed.get().strip() else secrets.randbits(52)
            steps = int(self.steps.get()) if self.steps.get().strip() else None
        except ValueError:
            self.notice('种子和步数需填整数，也可留空。', True)
            return 'break'
        params = dict(
            prompt=text,
            style=self.style,
            ratio=self.ratio,
            seed=seed,
            steps=steps,
            negative=self.negative.get(),
            strength=self.strength,
        )
        try:
            if isinstance(self.external,atelier.Recipe):
                atelier.api_graph(self.external.no,params,self.external.high,self.external.krea)
            else:
                graphs.build(self.card, **params)
            routes = [] if self.external else self.routes()
            if not self.prepare(routes=routes):
                return 'break'
        except (ValueError, OSError) as ex:
            self.notice(str(ex), True)
            return 'break'
        self.advanced = False

        def done(result):
            self.path, self.picture = result
            self.preview_key = None
            self.notice('已保存 · 种子 ' + str(seed))

        self.run(
            '准备生成',
            partial(
                service.render,
                self.storage,
                self.card,
                routes,
                params,
                reference=self.reference,
                external=self.external,
                cpu=self.cpu,
            ),
            done,
        )
        return 'break'

    def history(self):
        def done(paths):
            if not paths:
                return self.notice('还没有作品，先生成第一张图片吧。')
            self.menu([(p, p.stem[3:18]) for p in paths] + [(None, '打开作品目录')], self.load)

        outputs = self.storage.outputs
        self.run('读取最近 24 张作品', lambda t, p: service.history(outputs), done)

    def load(self, path):
        if path is None:
            return os.startfile(str(self.storage.outputs))

        def done(picture):
            self.path, self.picture = path, picture
            self.preview_key = None
            self.notice('已打开 ' + path.name)

        self.run('读取作品', lambda t, p: service.thumbnail(path), done)

    def export(self):
        if not self.path:
            return
        target = filedialog.asksaveasfilename(
            parent=self.app,
            initialfile=self.path.name,
            initialdir=str(self.storage.outputs),
            defaultextension='.png',
            filetypes=[('PNG', '*.png')],
        )
        if not target:
            return
        if Path(target).resolve() == self.path.resolve():
            return
        import downloads

        source = self.path

        def copy(t, p):
            if source.stat().st_size > 24 * r.SIZE:
                raise ValueError('图片过大')
            data = source.read_bytes()
            r.check(t)
            downloads.atomic(Path(target), data)

        self.run('正在另存', copy, lambda _: self.notice('已另存为 ' + target))

    def paint(self, c):
        if self.modules.visible:
            self.modules.paint(c)
        elif self.shelf.tab!='create':
            self.shelf.paint(c)
        else:
            view.paint(self, c)
