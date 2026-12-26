"""The drawing library. Discovery is explicit, cached per visit, and never runs during paint."""
from __future__ import annotations

import json
from browser_links import open_url
from dataclasses import replace
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox

import accel
import download_nodes as dn
import recognize as r
from themes import palette as P
from toolbox import engine, choices
from model_picker import Row
from . import atelier as art, catalog, routes, resources
from .resource_view import ResourceView
from . import local_workflow


def discover(store, saved, manual, cards, hardware, token, report, *, index=None, independent=False):
    try:
        roots = engine.candidates(saved,store)
    except (OSError, RuntimeError, ValueError):
        # A failed process/disk probe must not block manual selection or local rendering.
        roots = {}
    r.check(token)
    root = None
    if manual:
        root = engine.locate(manual)
        roots.setdefault(root,None)
    elif saved:
        root = next((k for k in roots if str(k).casefold()==str(saved).casefold()),None)
    if not root:
        live = [k for k,v in roots.items() if v]
        if len(live)==1:
            root = live[0]
        elif len(roots)==1:
            root = next(iter(roots))
    if independent or (root and not manual and root == store.entry.parent and not roots.get(root)):
        root = None
    data = {}
    if hardware:
        try:
            data = accel.snapshot(*hardware)
        except (OSError,ValueError,RuntimeError):
            pass
    need,flows = art.summarize(root,store,cards,token,report)
    thumbs = {no:art.cover(no,True) for no in art.NAMES}
    result = root,roots,{k:engine.edition(k) for k in roots},need,flows,thumbs,data
    if index is None:return result
    scan = resources.inspect(root,roots.get(root),index,token) if root else local_workflow.inspect(store,index,token)
    return (*result,scan)


class Shelf:
    def __init__(self,page):
        self.p = page
        self.tab = 'create'
        self.loaded = False
        self.root = self.manual = None
        self.independent = False
        self.roots,self.editions,self.need,self.flows,self.thumbs = {},{},{},{},{}
        self.sources,self.hardware = {},{}
        self.cards = list(catalog.IMAGES.values())
        self.library = ResourceView(self)

    @property
    def port(self):
        return self.roots.get(self.root)

    def reset(self):
        c = self.p.canvas
        c._wheel.reset()
        c.offset = c.limit = 0
        c.focus_set()
        c.schedule()

    def show(self,tab):
        p = self.p
        if p.busy:
            return
        p.modules.visible = p.advanced = False
        self.tab = tab
        self.library.home()
        for w in [p.prompt,*p.inputs]:
            w.place_forget()
        self.reset()
        p.notice('')
        if tab!='create' and (not self.loaded or (tab=='models' and not self.hardware)):
            self.scan()

    def scan(self,note='',manual=None):
        p = self.p
        if p.busy:
            return
        ep = p.modules.endpoint
        if not manual and self.manual and not self.manual.is_dir():
            self.manual = None
            note = note or '上次选择的目录不可用，已重新检测。'
        saved = (ep and ep.root) or p.modules.last.get('root')
        chosen = Path(manual) if manual else self.manual
        independent = self.independent and not manual
        hardware = (str(p.app.library.file.parent),p.host.PERSONAL) if self.tab=='models' else None
        def done(result):
            old = self.root,self.port
            self.root,self.roots,self.editions,self.need,self.flows,self.thumbs,hw,self.library.scan = result
            if hw:
                self.hardware = hw
            if isinstance(p.external,art.Recipe) and old!=(self.root,self.port):
                p.choose('sd15')
                self.tab = previous
            self.manual = chosen
            self.independent = independent
            self.loaded = True
            p.notice(note)
        previous = self.tab
        self.reset()
        p.run('查找本机 ComfyUI，核对已有文件',partial(discover,p.storage,saved,chosen,self.cards,hardware,index=self.library.index,independent=independent),done)

    def browse(self):
        folder = filedialog.askdirectory(parent=self.p.app,title='选择 ComfyUI 目录或绘世整合包',mustexist=True)
        if folder:
            self.scan(manual=folder)

    def pick(self):
        def choose(root):
            if root=='browse':
                self.browse()
            else:
                if root is None or root=='local':
                    self.independent = root=='local'
                    self.manual = root = None
                self.scan(manual=root)
        rows = [choices.Choice('local', '林枢独立引擎', '无需预装 ComfyUI，不连接外部服务',
                               '内置', 'GREEN', 'adapter', 'GREEN')]
        rows.extend(choices.installation(k, self.editions.get(k, '已有安装'), port, bool(port))
                    for k, port in self.roots.items())
        choices.show(self.p, 'art-location', '选择绘画引擎', rows, self.root or 'local', choose,
                     [Row('browse', '手动选择其他目录', 'folder'), Row(None, '恢复自动识别', 'restart')])

    def connect(self):
        self.loaded = False
        self.reset()
        self.p.modules.open(str(self.root) if self.root else None,select_only=True)

    def portable(self):
        self.reset()
        self.loaded = False
        self.p.modules.install_engine()
        if self.p.busy or self.p.modules.ready:
            self.p.modules.visible = True
        self.p.canvas.schedule()

    def open_ui(self):
        if self.port:
            if self.p.modules.owner.port==self.port and self.p.modules.owner.proc:
                return self.p.notice('当前为隔离引擎。要使用导入的工作流，请从原启动器打开。',True)
            open_url(self.p.app,f'http://{engine.HOST}:{self.port}/')
        elif self.root:
            self.p.notice('请从绘世或原启动器打开 ComfyUI，再点「刷新」。',True)
        else:
            self.show('engine')

    def canvas_tip(self,no):
        if self.port:
            self.p.notice('画布左侧「工作流」→ 林枢工作台 → '+Path(art.manifest(no)[0]).stem)
        self.open_ui()

    def deps(self,no):
        alt = isinstance(self.p.external,art.Recipe) and self.p.external.no==no and self.p.external.krea
        self.library.open_plan(no,alt)

    def deploy(self,numbers):
        if not self.root:
            return self.show('engine')
        p,root = self.p,self.root
        msg = ('导入 '+str(len(numbers))+' 套工作流和配套示例图到：\n'+str(root/art.LIBRARY)+
               '\n示例图放入该安装的 input。已修改的工作流不会被覆盖。\n\n不下载权重，不安装插件。继续？')
        if not messagebox.askokcancel('导入到 ComfyUI · 默认用户',msg,parent=p.app):
            return
        def done(result):
            count,skip = result
            text = f'新增 {count} 个文件，保留 {len(skip)} 个自定义版。刷新 ComfyUI 工作流 → 林枢工作台。'
            self.scan(text)
        self.reset()
        p.run('导入内置工作流',partial(art.deploy,root,numbers),done)

    def example(self):
        p = self.p
        g = json.loads(art.bundle()['graphs/'+(p.workflow or p.external).no+'.json'])
        p.prompt.delete('1.0','end')
        self.last_example = g['1']['inputs']['value']
        p.prompt.insert('1.0',self.last_example)
        p.style = '自然'
        p.canvas.schedule()

    def use(self,no,krea=False):
        if not self.root and not krea:
            return self.p.local_flow(no)
        if not self.root:
            return self.show('engine')
        if not self.port:
            return self.p.notice('请从原启动器启动所选 ComfyUI，然后点「刷新」。',True)
        p = self.p
        plan = self.library.index.plans[no,krea]
        scan = self.library.scan
        if scan.pending(plan.required) or any(scan.nodes.get(n)!='已加载' for n in plan.plugins):
            self.library.open_plan(no,krea)
            return p.notice('请先补齐必需文件并确认节点已加载。',True)
        p.workflow = None
        p.reference = None
        p.external = art.Recipe(no,self.port,krea=krea)
        p.style,p.ratio = '自然','16:9'
        p.steps.set('')
        p.negative.set('')
        p.seed.set('')
        p.path = p.preview_key = None
        p.picture = art.cover(no)
        cur = p.prompt.get('1.0','end-1c').strip()
        if not cur or cur==getattr(self,'last_example',None):
            self.example()
        self.show('create')
        missing = self.library.scan.pending(art.direct_files(no,krea))
        if missing:
            p.notice('当前方案缺 '+str(len(missing))+' 个文件。点「内置工作流 → 配套」查看。',True)
        else:
            p.notice('改描述即可生成。点顶部「内置工作流」切换模板。')

    def toggle(self,field):
        p = self.p
        if p.workflow:
            p.workflow = replace(p.workflow, high=not p.workflow.high)
        elif field=='krea':
            plan = self.library.index.plans[p.external.no,not p.external.krea]
            scan = self.library.scan
            if scan.pending(plan.required) or any(scan.nodes.get(n)!='已加载' for n in plan.plugins):
                return self.library.open_plan(p.external.no,not p.external.krea)
            p.external = replace(p.external,krea=not p.external.krea)
        else:
            p.external = replace(p.external,high=not p.external.high)
        p.notice('')

    def source(self,v):
        p = self.p
        p.nodes.start(p.app)
        def pick(node):
            self.sources[v['key']] = node
            p.notice('已选择 '+dn.LABEL[node]+' · 仅用于 '+v['name'])
        items = routes.options(p.nodes,v,self.sources.get(v['key']))
        p.menu(items,pick)

    def download(self,v):
        p,key = self.p,v['key']
        override = self.sources.get(key)
        if not self.root:
            p.choose(key)
            p.source_override = override
            p.notice('独立引擎 · 点「后台安装」或「安装并生成」即可。')
            return
        root = self.root
        sources = routes.resolve(p.nodes,v,override)
        msg = (v['name']+'  ·  '+v['license']+'\n来源：'+' → '.join(dn.LABEL[n] for n in sources)
               +'\n目标：'+str(root/'models')+'\n\n'+'\n'.join(str(dest.relative_to(root/'models'))
                    for dest,_ in art.components(root,v))+'\n\n预计还需 '+r.human(self.need[key])+
               '。会校验同名文件，不覆盖不同内容。\n仅下载这组模型，不含工作流额外插件、LoRA。继续？')
        if not messagebox.askokcancel('安装到所选 ComfyUI',msg,parent=p.app):
            return
        self.reset()
        p.background(v['name'],partial(art.install_models,root,v,sources),
                     '校验通过。请刷新 ComfyUI 的模型列表。')

    def header(self,c,x,end,y=0):
        p = self.p
        c.label(x,y+41,'AI 绘图',24,P.MAIN,True)
        small=end-x<765
        left = x+(96 if small else 118)
        for tab,key,text,width in [('create','draw-create','创作',70),('flows','draw-flows','内置工作流',107),
                                  ('models','draw-shop','绘图资源库',109),('engine','draw-modules','ComfyUI',91)]:
            if small:width={'create':50,'flows':89,'models':89,'engine':77}[tab]
            active = tab==self.tab
            c.button(left,y+23,width,36,key,None if p.busy else partial(self.show,tab),None,text,
                     bg=P.TINT if active else None,hover=P.TINT_HOVER,col=P.ACCENT if active else P.SUB,
                     bold=active,sz=14)
            left += width+4
        p.app.guide.button(c,end,y+41)
        if p.busy and self.tab!='create':
            p.btn(c,end-201,y+23,103,'draw-cancel',p.cancel,'close','取消任务','tint')
        else:
            def history():
                if self.tab!='create':
                    self.show('create')
                p.history()
            p.btn(c,end-193,y+23,94,'draw-history',None if p.busy else history,'folder','作品')

    def paint(self,c):
        p = self.p
        pad = 26 if c.w>930 else 18
        end,w = c.w-pad,c.w-2*pad
        if w<562:
            return
        models = self.tab=='models'
        rows = 4 if self.tab=='flows' else len(self.cards)
        stride = 106 if models else 156
        if models:c.extent(self.library.measure(w),buffer=380)
        else:c.extent(230+rows*stride if self.tab!='engine' else 591)
        y = -c.offset
        self.header(c,pad,end,y)
        y += 80
        c.rect(pad,y,w,80,15,P.PANEL,P.LINE)
        title = (self.editions[self.root]+'   ·   '+(f'已连接  {self.port}' if self.port else '待启动')
                 if self.root else '林枢独立引擎' if p.engine_ready else '独立创作 · 无需预装')
        c.label(pad+18,y+24,title,15,P.MAIN,True,limit=w-398)
        message = str(self.root or ('使用林枢模型库。已有绘世？点「选目录」。' if self.roots else '首次创作自动准备引擎。已安装可手动选择目录。'))
        c.label(pad+18,y+54,message,13,P.SUB,limit=w-390)
        c.hit(pad+12,y+6,w-390,65,'art-location',None if p.busy else self.pick,message)
        def btn(x,top,width,key,fn,text,style='',icon=None,tip=''):
            p.btn(c,x,top,width,key,None if p.busy else fn,icon,text,style,tip)
        btn(end-355,y+22,102,'pick-root',self.pick,'选目录','','folder')
        btn(end-243,y+22,86,'rescan',self.scan,'刷新','','restart')
        btn(end-147,y+22,130,'art-connect',self.open_ui if self.port else self.connect if self.root else partial(p.choose,'sd15'),
            '打开画布' if self.port else '连接引擎' if self.root else '独立创作','tint','link')
        y+=97
        text = {'flows':'低显存先试「创作 → 新手模板」。00、01、02、04 默认方案可独立画。',
                'engine':'已有绘世？用原启动器启动，再刷新。无需重新安装。',
                'models':'优先显示已有模型和适合本机的方案。模型包不含额外插件。'}[self.tab]
        if models:
            text = self.library.hint()
        text = p.status or text
        if p.busy:
            msg,n,total = p.progress
            text = (f'{n/total:.1%}  ·  ' if total else '')+msg
        c.label(pad+2,y+17,text,13,P.RED if p.error else P.ACCENT if p.busy or p.status else P.SUB,limit=w-165)
        c.hit(pad,y,w-160,35,'shelf-note',None,text)
        if self.tab=='flows':
            btn(end-144,y,144,'import-all',partial(self.deploy,tuple(art.NAMES)) if self.root else partial(self.show,'engine'),
                '全部导入画布' if self.root else '获取 ComfyUI','main','down')
        elif models:
            btn(end-144,y,144,'all-images',partial(p.app.open_hub,'market',r.IMAGE),'更多绘图模型','tint','stack')
        elif self.tab=='engine':
            btn(end-144,y,144,'art-browse',self.browse,'手动选择目录','tint','folder')
        y+=50
        if self.tab=='engine':
            self.engines(c,pad,y,w,btn)
        elif models:
            self.library.paint(c,pad,y,w,btn)
        else:
            self.templates(c,pad,y,w,btn)
        c.scrollbar(4,10,30,2)

    def templates(self,c,x,y,w,btn):
        width = (w-14)//2
        for i,(no,(title,tag,desc)) in enumerate(art.NAMES.items()):
            left,top = x+(width+14)*(i%2),y+(i//2)*156
            end = left+width
            c.rect(left,top,width,143,15,P.PANEL,P.LINE)
            if no in self.thumbs:
                c.pic(left+71,top+63,self.thumbs[no])
            tx = left+141
            c.label(tx,top+28,no+'  '+title,16,P.MAIN,True,limit=width-157)
            c.label(tx,top+54,tag,13,P.ACCENT,True,limit=width-156)
            c.label(tx,top+78,desc,13,P.SUB,limit=width-154)
            c.hit(tx,top+63,width-154,28,'tip-'+no,None,desc)
            state,files,plugins = self.flows.get(no,('待检测',[],[]))
            plan=self.library.index.plans[no,False]
            total=len(self.library.scan.pending(plan.required))+sum(1 for k in plan.plugins
                     if self.library.scan.nodes.get(k) != '已加载')
            if not self.root:state='可独立创作' if no in art.DIRECT else '需要画布'
            c.label(left+71,top+123,state,12,P.SUB,False,'center')
            btn(tx,top+95,84,'deps-'+no,partial(self.deps,no),'缺 '+str(total)+' 项' if total else '配套',
                tip='查看当前方案必需和可选配件，可一键补齐权重')
            if no in art.DIRECT:
                if self.port:
                    fn,label = (partial(self.deps,no),'去补齐') if total else (partial(self.use,no),'用它画')
                elif self.root and total<len(plan.required):
                    fn,label = partial(self.deps,no),'选引擎'
                else:
                    fn,label = partial(self.p.local_flow,no),'独立画'
            elif state in ('已导入','已有自定义版'):
                fn,label = partial(self.canvas_tip,no),'打开画布'
            else:
                fn,label = (partial(self.deploy,(no,)),'导入画布') if self.root else (partial(self.show,'engine'),'先接入')
            btn(end-107,top+95,92,'use-'+no,fn,label,'main' if no=='00' else 'tint',
                tip='在林枢里直接生成，不需要导入' if no in art.DIRECT else 'ComfyUI 左侧工作流 → 林枢工作台')

    def engines(self,c,x,y,w,btn):
        end = x+w
        rows = [
            ('官方便携版','Windows NVIDIA · 选安装盘，预留 10 GiB。模型另下。',
             '使用便携版' if self.p.modules.ready else '一键安装',self.portable,'官方发布页','https://github.com/Comfy-Org/ComfyUI/releases'),
            ('绘世整合包','从秋叶作者主页获取。已有整合包直接选目录。',
             '选择绘世目录',self.browse,'秋叶主页','https://space.bilibili.com/12566101'),
            ('已有服务与 AstrBot','手填端口、使用本机模型或接入 AstrBot。隔离启动不加载自定义节点。',
             '接入设置',self.connect,'独立创作',None)]
        for i,(name,desc,action,fn,link,url) in enumerate(rows):
            c.rect(x,y,w,104,15,P.PANEL,P.LINE)
            c.label(x+21,y+31,name,16,P.MAIN,True)
            c.label(x+21,y+68,desc,13,P.SUB,limit=w-315)
            c.hit(x+18,y+49,w-315,37,'help-engine'+str(i),None,desc)
            btn(end-278,y+34,123,'engine-link'+str(i),partial(open_url,self.p.app,url) if url else partial(self.p.choose,'sd15'),
                link,'','link' if url else 'photo')
            btn(end-144,y+34,126,'engine-get'+str(i),fn,action,'main' if not i else 'tint')
            y+=117
