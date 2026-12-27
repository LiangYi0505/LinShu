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
from . import readiness
from .local_workflow import Workflow, relative, TEMPLATES, styles, import_weights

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
        self.parts_open = False
        self.parts_page = 0
        self.recommended = key
        self.advanced = False
        if self.ratio not in graphs.RATIOS:
            self.ratio = '1:1'
        if not self.path:
            self.picture = self.cabin
            self.preview_key = None
        self.workflow = None
        self.style_lora = None
        self.style_choices = styles(self.shelf.library.index,key)
        self.shelf.loaded = False
        self.card = catalog.IMAGES[key]
        self.source_override = None
        self.external = None
        self.steps.set('')
        if self.card['graph'] not in catalog.CHECKPOINTS:
            self.reference = None
        self.refresh()
        self.notice('')

    def local_flow(self, no):
        if self.busy:
            return
        workflow = Workflow.create(self.shelf.library.index, no)
        override = self.source_override if self.card['key']==workflow.key else None
        self.choose(workflow.key)
        self.workflow = workflow
        self.source_override = override or self.shelf.sources.get(workflow.key)
        self.ratio = '16:9'
        self.picture = atelier.cover(no)
        self.path = self.preview_key = None
        if not self.prompt.get('1.0','end-1c').strip() or self.prompt.get('1.0','end-1c').strip()==getattr(self.shelf,'last_example',None):
            self.shelf.example()
        self.refresh()
        self.notice('独立工作流 · 自动配齐所需文件，不用另装节点。')

    def extra_jobs(self):
        if self.workflow:
            return self.workflow.jobs(self.nodes, self.shelf.sources, self.source_override)
        if self.style_lora:
            _,item,_=self.style_lora
            keys=art_routes.resolve(self.nodes,item.card,self.shelf.sources.get(item.path))
            return ((relative(item),item,keys),)
        return ()

    def pick_style(self):
        choices=[(None,'不使用额外风格')]
        for item in self.style_choices:
            entry=self.shelf.library.index.entries[item.path]
            for weight,label in ((0.4,'轻微'),(0.7,'适中'),(1.0,'明显')):
                choices.append(((entry,item,weight),entry.name+' · '+label+' · '+r.human(item.size)))
        def pick(value):
            self.style_lora=value
            self.refresh()
            self.notice((value[0].name+' · 强度 '+str(value[2])) if value else '不加载额外风格。')
        self.menu(choices,pick)

    def refresh(self):
        self.engine_ready = self.storage.ready()
        extras = self.workflow.extras if self.workflow else [self.style_lora[1]] if self.style_lora else ()
        self.parts = readiness.inspect(self.storage, self.card, extras, self.engine_ready)
        self.missing = sum(v.size for v in self.parts[:-1] if not v.present)
        self.alternative = None
        if self.workflow or self.style_lora or self.card['graph'] != 'sd15':
            return
        if self.card['key'] != self.recommended:
            self.alternative = (self.recommended, True)
        elif self.missing:
            for key, other in catalog.IMAGES.items():
                if key != self.recommended and other['graph']=='sd15' and not self.storage.missing(other):
                    self.alternative = (key, False)
                    break

    def toggle_parts(self):
        if self.busy or self.external:
            return
        self.parts_page = 0
        self.parts_open = not self.parts_open
        self.canvas.schedule()

    def recheck(self):
        if not self.busy and not self.external:
            self.refresh()
            self.parts_page = 0
            self.notice('已重新检查文件和引擎。生成前还会校验文件内容。')

    def swap_model(self):
        if self.busy or self.external or not self.alternative:
            return
        key, original = self.alternative
        if not original and self.storage.missing(catalog.IMAGES[key]):
            self.refresh()
            self.notice('已有模型文件发生变化，请重新检查。', True)
            return
        recommended, steps = self.recommended, self.steps.get()
        self.choose(key)
        self.recommended = recommended
        self.steps.set(steps)
        self.refresh()
        self.notice('已换回模板推荐模型。' if original else '已选本机兼容模型，画风可能略有不同。')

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
        elif self.parts_open and not self.external:
            self.toggle_parts()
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
        if hasattr(self,'shelf'):
            self.shelf.library.close()
        self.photo = self.picture = None
        super().destroy()

    def run(self, title, work, finish, failed=None):
        if self.busy:
            return
        self.advanced = self.parts_open = False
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
                if self.shelf.tab=='create':
                    self.shelf.loaded=False
                if ok:
                    finish(value)
                elif self.token.is_set():
                    self.notice(
                        '已停止等待，外部任务可能仍在运行。'
                        if self.external and self.shelf.tab=='create'
                        else '已取消。' if self.modules.visible else '已取消 · 已下载的部分可续传。'
                    )
                elif failed:
                    failed(value)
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

    def templates(self):
        if self.busy:
            return
        import model_picker as mp
        items=[]
        for key,(label,*_) in TEMPLATES.items():
            card=catalog.IMAGES[key]
            size=self.storage.missing(card)
            mark='需下载 '+r.human(size) if size else '本地已有'
            items.append(mp.Row(key,label,card['name'],mark,'SUB' if size else 'GREEN'))
        mp.show(self,'draw-model','选择新手模板',items,None,self.apply_template,icon='grid')

    def apply_template(self,key):
        if self.busy:
            return
        name,style,ratio,steps,example=TEMPLATES[key]
        old=self.prompt.get('1.0','end-1c').strip()
        self.choose(key)
        self.reference=None
        self.style,self.ratio=style,ratio
        self.steps.set(str(steps))
        self.seed.set('')
        self.negative.set('low quality, blurry, watermark, text')
        from easy_start import ART
        examples = {t[-1] for t in TEMPLATES.values()} | {t[-1] for t in ART.values()}
        if not old or old in (EXAMPLE,getattr(self.shelf,'last_example',None)) or old in examples:
            self.prompt.delete('1.0','end')
            self.prompt.insert('1.0',example)
        self.notice(name+' · 可修改描述。已设置画幅和步数，不用安装扩展节点。')

    def select_model(self, more=False):
        if self.busy:
            return
        import model_picker as mp
        compact = self.app.simple and not more
        current = None
        if not self.external:
            current = ('local',self.workflow.no) if self.workflow else ('model',self.card['key'])
        items, actions = [], []
        for k,v in catalog.IMAGES.items():
            size = self.storage.missing(v)
            if compact and size and k not in TEMPLATES and k!=self.card['key']:
                continue
            status = '需下载 '+r.human(size) if size else '本地已有'
            items.append(mp.Row(('model',k),v['name'],f"建议 {v['vram']} GB 显存 · "+v['description'],status,'SUB' if size else 'GREEN'))
        for no in atelier.DIRECT:
            if compact and current != ('local',no):
                continue
            family = 'MOSS' if no in ('01','02') else 'Z-Image'
            items.append(mp.Row(('local',no),atelier.NAMES[no][0],family+' · 工作流 '+no,'独立创作','LILAC'))
        if compact:
            actions.append(mp.Row(('all',None),f'全部 {len(catalog.IMAGES)} 套模型与进阶工作流','stack'))
        else:
            items.extend([mp.Row(('plan','01'),'Krea 2 Turbo Q3','需要扩展节点','工作流','LILAC'),
                          mp.Row(('plan','06'),'Qwen Edit 2511 Q4','在画布中改图','工作流','LILAC'),
                          mp.Row(('fp','06'),'Qwen Edit 2511 FP8','在画布中改图','工作流','LILAC')])
        actions.append(mp.Row(('templates',None),'新手模板 · 风景 / 奇幻 / 动漫 / 室内','grid'))
        if getattr(self.external,'plan',None):
            actions.insert(0,mp.Row(('session',None),'选择当前服务的其他方案','list'))
        actions.append(mp.Row(('engine',None),'连接已有 ComfyUI 或绘世','link'))
        def pick(value):
            kind, key = value
            if kind == 'templates':
                self.templates()
            elif kind == 'all':
                self.select_model(True)
            elif kind == 'model':
                self.choose(key)
            elif kind == 'session':
                self.modules.picker()
            elif kind == 'engine':
                self.shelf.show('engine')
            elif kind == 'local':
                self.local_flow(key)
            else:
                self.shelf.library.open_plan(key, kind=='plan')
        mp.show(self,'draw-model','选择绘画模型',items,current,pick,actions,'photo')

    def example(self):
        if self.workflow or isinstance(self.external,atelier.Recipe):
            return self.shelf.example()
        self.prompt.delete('1.0', 'end')
        self.prompt.insert('1.0', TEMPLATES[self.card['key']][-1] if self.card['key'] in TEMPLATES and self.card['key']!='sd15' else EXAMPLE)
        self.style,self.ratio = TEMPLATES.get(self.card['key'],TEMPLATES['sd15'])[1:3]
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
        options=art_routes.options(self.nodes,self.card,self.source_override)
        options.append(('import','从本机 ComfyUI 导入已有权重…'))
        self.menu(options,self.select_source)

    def select_source(self, node):
        if self.busy or self.external:
            return
        if node=='import':
            directory=filedialog.askdirectory(parent=self.app,title='选择已有 ComfyUI 或绘世目录',mustexist=True)
            if not directory:return
            index=self.shelf.library.index
            items=[index.files[p] for p in index.main[self.card['key']].paths]
            items.extend(item for _,item,_ in self.extra_jobs())
            msg='仅复制当前方案中同名且校验一致的文件，不改原目录。最多占用 '+r.human(sum(i.size for i in items))+'。\n目标：'+str(self.storage.models)
            if messagebox.askokcancel('导入已有权重',msg,parent=self.app):
                self.background('导入 · '+self.card['name'],partial(import_weights,self.storage,directory,items),
                                '导入检查完成，缺少的文件可在创作页补齐。')
            return
        self.source_override = art_routes.selected(self.nodes, self.card, node)
        self.notice('当前模型下载来源：' + dn.LABEL[node] + ' · 不改变全局偏好')

    def prepare(self, only=False, routes=None, extras=()):
        if self.external:
            return True
        self.refresh()
        if any(v.problem for v in self.parts):
            self.parts_open = True
            self.parts_page = 0
            self.notice('引擎不完整，请点「换目录」选择其他安装位置。' if self.parts[-1].problem
                        else '请检查清单中的异常文件，原文件不会被覆盖。', True)
            return False
        size = self.missing + (0 if self.engine_ready else assets.SIZE)
        if not size:
            return True
        v = self.card
        lines = [v['name'] + ' · ' + v['license']]
        if self.app.simple:
            lines.extend(['模型：'+('补齐 '+r.human(self.missing) if self.missing else '校验并复用已有文件'),
                          '绘画引擎：'+('复用独立引擎' if self.engine_ready else '安装官方 ComfyUI 便携版，另留 10 GiB'),
                          '工作流：内置，无需另装节点','保存位置：'+str(self.storage.models)])
            if not self.engine_ready:lines.append('引擎目录：'+str(self.storage.engine))
            for _,item,_ in extras:lines.append(item.card['name']+' · '+item.card['license'])
            lines+=['','最多下载 '+r.human(size)+' · 建议显存 '+str(v['vram'])+' GB']
            if not only and not self.cpu:lines.append('生成前可释放空闲的按需聊天模型，下一次聊天时自动加载。')
            lines.append('确认安装？' if only else '安装后直接生成图片？')
            return messagebox.askokcancel('确认绘画方案', '\n'.join(lines),parent=self.app)
        if self.missing:
            routes = routes or self.routes()
            first = v.get('source_files', {}).get(routes[0], v)
            mode = '自动换源' if len(routes) > 1 else '固定来源'
            lines.extend([
                mode + '：' + ' → '.join(dn.LABEL[k] for k in routes),
                '首选仓库：' + first['repo'] + ' @ ' + first['rev'][:12],
                '模型：' + r.human(self.missing) + '  →  ' + str(self.storage.models),
            ])
        if self.workflow:
            lines.append('内置 '+self.workflow.no+' · '+atelier.NAMES[self.workflow.no][0]+'，无需第三方节点。')
        for rel, item, keys in extras:
            lines.append(item.card['name']+' · '+item.card['license']+' · '+' → '.join(dn.LABEL[k] for k in keys))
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

    def background(self,title,work,note,*,destination=None):
        from .background import watch
        try:
            ident=self.app.art_transfer.submit(title,work,note,destination)
        except (ValueError,RuntimeError) as exc:
            return self.notice(str(exc),True)
        self.notice('已在后台准备，可切换页面。进度和暂停在「下载中心」。')
        watch(self.app,ident)

    def install(self):
        if self.busy or self.external:
            return
        # A pending probe can finish inside the native confirmation dialog.
        # Pass the exact route order that was shown, not a second live ranking.
        routes = self.routes()
        extras = self.extra_jobs() if getattr(self,'workflow',None) or getattr(self,'style_lora',None) else ()
        if not self.prepare(True, routes, extras):
            return
        self.background(
            self.card['name'],
            partial(self.storage.ensure, self.card, routes, extras=extras),
            '安装完成，点「去绘图」试试。',destination=(self.card['key'],self.workflow.no if getattr(self,'workflow',None) else None),
        )

    def generate(self, event=None, retry_seed=None):
        if self.busy or self.modules.visible or self.shelf.tab!='create':
            return 'break'
        if not self.external and self.app.art_transfer.active:
            self.notice('绘图资源还在下载，请在下载中心查看进度。',True)
            return 'break'
        text = self.prompt.get('1.0', 'end-1c').strip()
        if not text:
            self.notice('先写下画面描述，或点击「填入示例」。', True)
            self.prompt.focus_set()
            return 'break'
        try:
            seed = int(self.seed.get()) if self.seed.get().strip() else secrets.randbits(52)
            if retry_seed is not None:seed=retry_seed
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
        if not self.external and not self.workflow:
            if self.style_lora:params['style_lora']=self.style_lora
            total=getattr(self.app,'vmem',(None,None))[1]
            smaller=self.app.simple and not self.cpu and total and total<self.card['vram']*1024 and self.card['graph']=='sd15'
            if retry_seed is not None or smaller:params['small']=True
        try:
            if self.workflow:
                self.workflow.build(params)
            elif isinstance(self.external,atelier.Recipe):
                atelier.api_graph(self.external.no,params,self.external.high,self.external.krea)
            else:
                graphs.build(self.card, **params)
            routes = [] if self.external else self.routes()
            extras = self.extra_jobs()
            if not self.prepare(routes=routes, extras=extras):
                return 'break'
        except (ValueError, OSError) as ex:
            self.notice(str(ex), True)
            return 'break'
        self.advanced = False

        def done(result):
            self.path, self.picture = result
            self.preview_key = None
            self.notice(('已缩小画幅并保存 · 种子 ' if params.get('small') else '已保存 · 种子 ') + str(seed))

        def failed(value):
            self.notice(value,True)
            if (not self.quit_pending and retry_seed is None and not params.get('small') and not self.external and not self.workflow
                    and not self.cpu and self.card['graph']!='qwen' and '显存不足' in value
                    and messagebox.askyesno('显存不足','保留描述和种子，缩小画幅重试一次？不会更改默认设置。',parent=self.app)):
                self.after_idle(lambda:self.generate(retry_seed=seed))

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
                cpu=self.cpu, workflow=self.workflow, extras=extras, pool=self.app.manager.pool,
            ),
            done,failed,
        )
        return 'break'

    def enlarge(self,source):
        if self.busy:return
        self.shelf.tab='create'
        self.modules.visible=False
        def done(result):
            self.path,self.picture=result
            self.preview_key=None
            self.notice('已放大 2 倍并另存为 PNG，原图未改动。')
        self.run('本机放大',partial(service.enlarge,source,self.storage.outputs),done)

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
