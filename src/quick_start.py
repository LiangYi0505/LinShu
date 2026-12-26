"""Task-based start screen. Only user actions trigger discovery or setup."""
from functools import partial
from pathlib import Path
import queue,threading,time
from tkinter import filedialog,messagebox
import easy_start as easy
import studio,recognize as r,local_resources
from themes import palette as P


class QuickStart(studio.Page):
    navtitle='快速开始'

    def __init__(self,app):
        super().__init__(app,self.paint,True)
        self.section='home'
        self.serial=0
        self.pending=False
        self.failure=''
        self.data=None
        self.recent={}
        self.probes={}
        self.after(2000,self.refresh_status)

    def refresh_status(self):
        if not self.alive:return
        if self.section in ('home','status') and self.winfo_ismapped():
            self.canvas.schedule()
        self.after(2000,self.refresh_status)

    def back(self):
        if self.section!='home':self.select('home')
        elif self.app.specs:self.app.select_cat(self.host.ALL)
        return 'break'

    def select(self,section,refresh=False):
        if self.section==section and self.pending:return
        self.serial+=1
        ticket=self.serial
        self.section=section
        self.canvas._wheel.reset()
        self.canvas.offset=self.canvas.limit=0
        self.canvas.pressed=self.canvas.active=None
        self.app.nav.schedule()
        self.canvas.schedule()
        self.failure=''
        self.pending=False
        self.data=None
        if section not in ('chat','art','local'):return
        cache=self.recent.get(section)
        if cache and not refresh and time.monotonic()-cache[0]<30:
            self.data=cache[1]
            return
        app=self.app
        library=app.library
        specs=dict(app.specs)
        issues=set(app._path_issues)
        root,personal=self.host.MODEL_ROOT,self.host.PERSONAL
        pool=app.manager.pool
        profile=pool.policy.profile if pool and pool.policy.data['profile']!='off' else 'off'
        job={'chat':partial(easy.hardware,library,root,personal,profile),
             'art':partial(easy.art_report,library),
             'local':partial(local_resources.describe,library,specs,issues)}[section]
        self.pending=True
        result=self.probes.get(section)
        start=result is None
        if start:result=self.probes[section]=queue.SimpleQueue()
        def work():
            try:result.put((job(),''))
            except Exception as exc:result.put((None,str(exc) or type(exc).__name__))
        def poll():
            if not self.alive or self.serial!=ticket:return
            try:self.data,self.failure=result.get_nowait()
            except queue.Empty:return self.after(120,poll)
            self.pending=False
            self.probes.pop(section,None)
            if self.failure:app.log('warn','本机检查：'+self.failure[:220])
            else:self.recent[section]=(time.monotonic(),self.data)
            self.canvas.schedule()
        if start:threading.Thread(target=work,name='quick-'+section,daemon=True).start()
        self.after(90,poll)

    def bridge(self):
        page=self.app.open_components()
        if page and not page.busy:page.select('消息桥接')

    def engine(self,bot=False):
        page=self.app.open_drawing()
        if page and not page.busy:page.modules.open(select_only=not bot)

    def market(self):
        page=self.app.open_hub('market',r.CHAT)
        if page and not page.busy:page.sort_market('smart')

    def setup(self,recipe):
        import beginner
        cpu=self.data[0]
        page=self.app.open_hub('market',r.CHAT)
        if not page or page.busy:return
        page.fit_cpu=cpu.copy()
        page.fit_time=time.monotonic()
        page.sync_fit()
        beginner.open_setup(page,recipe,return_to_chat=True)

    def import_local(self):
        page=self.app.open_hub()
        if page and not page.busy:page.files()

    def care(self):
        page=self.app.open_hub('tools','care')
        if page and not page.busy:page.tools.care.scan()

    def art(self,scene):
        title=easy.ART[scene][0]
        if scene in ('edit','scale'):
            path=filedialog.askopenfilename(parent=self.app,title='选择原图',filetypes=[('图片','*.png *.webp *.jpg *.jpeg')])
            if not path:return
            source=Path(path)
        else:source=None
        if scene=='scale':
            if not messagebox.askokcancel('本机放大 2 倍','使用高质量插值，不下载模型，不补画细节。另存为 PNG，原图保持不变。',parent=self.app):return
            page=self.app.open_drawing()
            if page and not page.busy:page.enlarge(source)
            return
        available=self.data[2] if self.data else {}
        key=easy.art_choice(scene,available)
        from drawing.catalog import IMAGES
        if key!=easy.ART[scene][1]:
            if messagebox.askyesno('优先用已有模型','找到兼容模型 '+IMAGES[key]['name']+'，风格可能略有不同。\n\n点「是」直接复用，点「否」选原推荐模型。',parent=self.app) is False:
                key=easy.ART[scene][1]
        page=self.app.open_drawing()
        if page and not page.busy:easy.apply_art(page,scene,key,source)

    def actions(self):
        app=self.app
        if self.section=='bot':
            return [
                ('quick-bridge','link','收发 QQ 消息','优先使用已有 SnowLuma，不用下载模型。','设置连接',self.bridge),
                ('quick-api','book','让 AstrBot 查资料','只需一个向量模型，不改聊天模型。','接入知识库',partial(app.open_hub,'starter','astrbot')),
                ('quick-art-bot','photo','让机器人画图','选择绘画引擎和工作流，确认后再绑定机器人。','连接绘画',partial(self.engine,True)),
                ('quick-services','tools','管理已有组件','查看桥接版本、登录入口和安装记录。','组件中心',app.open_components)]
        if self.section=='local':
            text=self.data or ('选择本机模型文件，不会自动复制。','选择已有目录。','选择绘画引擎所在文件夹。')
            return [
                ('found-open-import','folder','已有模型',text[0],'导入文件',self.import_local),
                ('found-open-snow','link','QQ 消息桥接',text[1],'管理连接',self.bridge),
                ('found-open-comfy','photo','绘画引擎',text[2],'选择引擎',self.engine),
                ('quick-care','shield','检查重复和异常','查看完全相同的权重、缺失文件、缓存和运行环境。只读扫描。','扫描模型',self.care),
                ('quick-connect','link','其他本地接口','连接已经在本机运行的服务，不接管进程。','连接服务',partial(app.open_hub,'connect'))]
        if self.section=='chat':
            items=[]
            keys=easy.local_chat(app)
            if keys:
                k=keys[0]
                items.append(('quick-existing','chat','已有模型 · '+app.specs[k].ui_name(),
                              '直接使用，不必重新下载。聊天页可以切换其他模型。','立即聊天',partial(app.open_lab,k)))
            if self.data:
                for i,(name,v,t) in enumerate(self.data[1]):
                    label=v['name'].split('  ')[0]
                    route={'GPU 全层':'显卡运行','CPU 推理':'处理器运行','CPU + GPU':'混合运行'}.get(t.route,t.route)
                    detail=label+'   ·   '+r.human(v['size'])+'   ·   '+route
                    if t.level:detail+='   ·   '+t.label
                    items.append(('quick-plan-'+str(i),'chip',name,detail,'查看方案',partial(self.setup,v)))
            items.append(('quick-all','cube','自己选模型','按用途、版本、大小和设备适配情况筛选。','全部模型',self.market))
            return items
        if self.section=='art':
            if self.pending:return []
            rows=[]
            if self.data and self.data[0]:
                roots=self.data[0]
                rows.append(('quick-engine','link','复用已有 ComfyUI / 绘世',
                    f'发现 {len(roots)} 份，{sum(bool(port) for port in roots.values())} 份在线。选好引擎和模型后直接创作。','连接已有',self.engine))
            for k,(title,_,*rest) in easy.ART.items():
                if k=='scale':tip='本机放大 2 倍，另存新图。无需下载，不使用 AI。'
                else:
                    from drawing.catalog import IMAGES
                    from drawing.assets import SIZE
                    sizes=self.data[2] if self.data else {}
                    key=easy.art_choice(k,sizes)
                    v=IMAGES[key]
                    if self.data:
                        total=sizes[key]+(0 if self.data[1] else SIZE)
                        tip=('预计下载 '+r.human(total) if total else '本机已有')+' · '+('含便携引擎' if not self.data[1] else '独立引擎')+' · 建议 '+str(v['vram'])+' GB 显存'
                        if app.vmem[1] and app.vmem[1]<v['vram']*1024:tip+=' · 建议小画幅'
                    else:tip='独立创作，先查看方案，确认后再下载。'
                rows.append(('quick-art-'+k,'photo',title,tip,'选择原图' if k in ('edit','scale') else '使用模板',partial(self.art,k)))
            rows.append(('quick-flows','stack','工作流与扩展节点','检查缺少的文件，按工作流选择所需的模型和节点。','工作流',app.open_art_studio))
            return rows
        return [('status-'+str(i),'pulse',title,state+(' · 权重未加载，请求到来时唤醒' if state=='待唤醒' else ' · 由原程序管理' if state=='外部运行' else ''),'查看来源',partial(app.service_details,k)) for i,(k,title,state) in enumerate(easy.status(app))]

    def paint(self,c):
        app=self.app
        x=max(20,(c.w-1000)//2)
        w=c.w-2*x
        if w<360:return
        end=x+w
        if self.section=='home':return self.home(c,x,w)
        rows=self.actions()
        title,hint={'chat':('在电脑上聊天','选择方案 → 确认下载清单 → 开始聊天'),
                    'art':('画一张图','选模板 → 修改描述 → 确认并生成。独立模板不需要额外节点。'),
                    'bot':('连接机器人','选择用途 → 核对要连接的程序 → 确认使用'),
                    'local':('检查本机资源','只读检查。找到目录不等于服务正在运行。'),
                    'status':('运行状态','待唤醒只保留接口。外部程序由原启动器管理。')}[self.section]
        if self.section=='status':
            hint='绘画：'+('后台准备中' if app.art_transfer.active else '本机引擎运行中' if getattr(getattr(app,'art_owner',None),'proc',None) and app.art_owner.proc.returncode is None else '未在林枢中运行')+'   ·   外部服务由原程序管理。'
        if self.pending:hint='正在检查本机资源，不下载、不启动服务…'
        elif self.failure:hint='检查未完成，可重新检测或手动选择。'
        elif self.section=='chat' and self.data:
            d,plans=self.data
            hint=('可用内存 '+easy.fit.gb(d.get('available'))+'   ·   空闲显存 '+easy.fit.gb((d.get('gpu') or {}).get('free'))+'   ·   确认前不会下载。') if plans else '暂时没有更多适合的方案，可查看所有模型或重新检测。'
        c.extent(248+len(rows)*93,260)
        y=-c.offset
        self.btn(c,x,y+16,100,'quick-hide',partial(self.select,'home'),'back','首页','tint')
        c.label(x+120,y+34,title,21,P.MAIN,True,limit=w-270)
        if self.section in ('local','art','chat'):
            self.btn(c,end-132,y+16,132,'quick-refresh',partial(self.select,self.section,True),'restart','重新检查')
        c.label(x,y+86,hint,14,P.SUB,limit=w-8)
        y+=118
        for k,icon,name,desc,button,fn in rows:
            strong=k in ('quick-existing','quick-engine') or name=='均衡推荐'
            c.rect(x,y,w,82,14,P.TINT if strong else P.PANEL,P.ACCENT_EDGE if strong else P.LINE)
            c.icon(x+32,y+41,icon,P.ACCENT,22)
            c.label(x+62,y+26,name,16,P.MAIN,True,limit=w-226)
            c.label(x+62,y+55,desc,13,P.SUB,limit=w-225)
            c.hit(x,y,w-154,82,k+'-card',fn,name+' · '+desc)
            self.btn(c,end-144,y+23,125,k,fn,'next',button,'main' if strong else 'tint')
            y+=93
        if self.section=='art':
            self.btn(c,x,y,165,'quick-manual-engine',self.engine,'folder','选择引擎目录')
            self.btn(c,x+178,y,165,'quick-free',self.app.open_drawing,'photo','自由创作')
        if self.section=='status':
            n=len(rows)
            if not n:c.label(x,y+20,'目前没有运行的模型或桥接服务。',14,P.SUB)
            if not n:y+=49
            self.btn(c,x,y,148,'quick-live',partial(self.app.select_cat,self.host.LIVE),'pulse','管理运行项')
            self.btn(c,x+160,y,134,'quick-schedule',self.app.open_scheduler,'chip','性能调度')
        c.scrollbar(5,16,32,3)

    def home(self,c,x,w):
        app=self.app
        end=x+w
        small=c.h<680
        cols=2 if w>=620 else 1
        row=142 if small else 166
        gap=14
        cw=(w-gap*(cols-1))//cols
        head=120 if small else 146
        c.extent(head+(4//cols)*(row+gap)+196,300)
        y=-c.offset
        c.label(x,y+34,'林枢  /  快速开始',15,P.SUB,True)
        app.guide.button(c,end,y+32)
        c.label(x,y+82,'今天想做什么？',26,P.MAIN,True,limit=w-235)
        if app.guide.visible:app.guide.hint_card(c,end+10,y+52)
        elif w>530:c.label(end,y+82,'选用途   →   确认方案   →   开始使用',14,P.SUB,anchor='e')
        y+=head
        tasks=[('model','chat','在电脑上聊天','已有模型直接用，没有就按电脑配置推荐。','开始聊天','BLUE','chat'),
               ('draw','photo','画一张图','选模板，写描述。不用自己搭工作流。','选择模板','PINK','art'),
               ('bot','link','连接机器人','收发 QQ 消息、查资料或让机器人画图。','选择用途','GREEN','bot'),
               ('resources','folder','使用已有模型','检查本机资源，也可以从其他文件夹导入。','检查本机资源','LILAC','local')]
        for i,(key,ic,title,desc,action,color,section) in enumerate(tasks):
            left=x+i%cols*(cw+gap)
            top=y+i//cols*(row+gap)
            k='quick-'+key
            fn=partial(self.select,section)
            hot=c.active in (k,k+'-card')
            c.rect(left,top,cw,row,16,P.HOVER if hot else P.PANEL,P.ACCENT if hot else P.LINE)
            c.rect(left+20,top+17,38,38,11,getattr(P,color+'_BG'))
            c.icon(left+39,top+36,ic,getattr(P,color),21)
            c.label(left+73,top+36,title,18,P.MAIN,True,limit=cw-93)
            c.label(left+21,top+75,desc,14,P.SUB,limit=cw-39)
            c.hit(left,top,cw,row,k+'-card',fn,desc)
            self.btn(c,left+19,top+row-49,156,k,fn,'next',action,'tint')
        y+=(4//cols)*(row+gap)
        c.rect(x,y,w,84,14,P.PANEL,P.LINE)
        c.icon(x+36,y+41,'pulse',P.GREEN,23)
        c.label(x+67,y+26,'本机服务',15,P.MAIN,True)
        c.label(x+67,y+56,easy.summary(easy.status(app)),13,P.SUB,limit=w-242)
        self.btn(c,end-147,y+24,128,'quick-status',partial(self.select,'status'),'next','运行状态','tint')
        y+=102
        self.btn(c,x,y,148,'quick-auto',partial(app.open_hub,'starter','scene'),'chip','自定义方案')
        self.btn(c,x+162,y,135,'quick-lab',app.open_lab,'chat','模型体验')
        if w>510:self.btn(c,end-140,y,140,'quick-tasks',app.open_task_center,'down','下载中心')
        c.scrollbar(5,16,32,3)
