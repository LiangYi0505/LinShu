"""A single opt-in wizard. No disk/network probes during drawing or startup."""
from dataclasses import replace
from functools import partial
from tkinter import filedialog,messagebox,simpledialog
import queue
import threading

import companion as co
import companion_install as install
import studio
from browser_links import open_url
from themes import palette as P


class Wizard(studio.Page):
    navtitle='QQ 陪伴'

    def __init__(self,app):
        super().__init__(app,self.paint,True)
        self.busy=self.writing=self.quit_pending=self.deploying=False
        self.message=''
        self.error=False
        self.choices={}
        self.path=self.report=None
        self.stage=0
        self.selected=set()
        self.manual=set()
        self.load()

    def can_leave(self):
        if self.writing:self.app.toast('正在处理插件，请等当前操作完成。','error')
        return not self.writing

    def abort(self):
        self.cancel.set()
        self.message='正在等待当前操作结束，之后不再安装其他插件。'
        self.canvas.schedule()

    def reset(self):
        self.canvas._wheel.reset()
        self.canvas.pressed=self.canvas.active=None
        self.canvas.offset=self.canvas.limit=0
        self.canvas.schedule()

    def note(self,text,bad=False):
        self.error=bad
        self.message=text
        self.canvas.schedule()

    def job(self,title,fn,done,write=False):
        if self.busy:return
        self.busy=True
        self.writing=write
        self.cancel=cancel=threading.Event()
        self.note(title)
        self.reset()
        results=queue.SimpleQueue()
        def work():
            try:
                result=fn(cancel,lambda text:results.put(('progress',text)))
                results.put(('done',result))
            except ValueError as exc:
                msg=str(exc) if type(exc) is ValueError else '读取格式异常，请在面板检查。'
                results.put(('error',msg[:180]))
            except Exception:
                results.put(('error','操作未完成，请重新检查实例目录、面板及文件权限。'))
        def poll():
            if not self.alive:return
            try:
                while True:
                    event,value=results.get_nowait()
                    if event!='progress':break
                    if not cancel.is_set():self.note(value)
            except queue.Empty:
                self.after(100,poll)
                return
            self.busy=self.writing=False
            if self.quit_pending:
                self.app._quit_app()
                return
            self.note('')
            if event=='error':
                if write and self.report:self.report=replace(self.report,port=0)
                self.note(value,True)
            else:done(value)
            self.canvas.schedule()
        threading.Thread(target=work,name='companion-setup',daemon=not write).start()
        self.after(90,poll)

    def load(self,manual=''):
        if self.busy:return
        gateway=self.app.gateway
        last=gateway.last
        cache=self.app.library.file.parent/'linshu_instance_names.json'
        extra=tuple(gateway.profiles)+tuple(self.manual)
        previous=self.path
        self.report=None
        def read(cancel,progress):
            return co.candidates(last,extra,cache,manual)
        def done(result):
            self.choices,requested=result
            if manual:self.manual.update(self.choices)
            if requested:self.pick(requested)
            elif manual:self.switch()
            elif previous in self.choices:self.pick(previous)
            elif previous:self.switch();self.note('上次选择的实例已不在列表中，请重新选择。',True)
            elif len(self.choices)==1:self.pick(next(iter(self.choices)))
            else:self.switch()
        self.job('正在查找本机 AstrBot 实例…',read,done)

    def browse(self):
        folder=filedialog.askdirectory(parent=self.app,title='选择启动器目录、机器人实例、core 或 data 目录')
        if folder:self.load(folder)

    def switch(self):
        if self.busy:return
        self.path=self.report=None
        self.stage=0
        self.selected.clear()
        self.note('')
        self.reset()

    def pick(self,path):
        if self.busy or path not in self.choices:return
        if path!=self.path:
            self.stage=0
            self.selected=set(co.BASIC)
        self.path=path
        self.report=None
        def done(report):
            self.report=report
            self.selected.update(s.plugin.name for s in report.states if not s.missing)
        self.job('只读检查配置和插件目录…',lambda *_:co.inspect(path),done)

    def back(self):
        if self.writing:return 'break'
        if self.stage:self.tab(self.stage-1)
        elif self.path and len(self.choices)>1 and not self.busy:self.switch()
        else:self.app.open_quick_start('bot')
        return 'break'

    def tab(self,i):
        if self.busy:return
        self.stage=i
        self.note('')
        self.reset()

    def panel(self):
        report=self.report
        if not report or not report.port:
            messagebox.showinfo('打开 AstrBot','请在 AstrBot 启动器中启动所选实例，并从启动器打开管理面板。回来后点「重新检查」。',parent=self.app)
            return
        def check(*_):
            if co.svc.dashboard(report.path)!=report.port:raise ValueError('面板已变化，请重新检查。')
            return report.address
        self.job('正在核对本机面板…',check,partial(open_url,self.app))

    def test_connection(self):
        report=self.report
        def done(lines):
            self.note('  ·  '.join(lines[:2]))
            messagebox.showinfo('连接测试 · '+self.choices[report.path],
                '\n\n'.join(lines)+'\n\n只检查面板和本机端口，不会唤醒模型。端口已开不代表已登录或能回复，请私聊验证。',parent=self.app)
        self.job('正在测试本机面板和 QQ 桥接…',lambda *_:co.probe(report),done)

    def qq_setup(self):
        def choose(key):
            if key=='panel':return self.panel()
            if key=='bridge':return self.bridge()
            messagebox.showinfo('连接 QQ，选一种方式即可',
                '已有机器人能私聊回复？跳过此步，不用重新登录。\n\n'
                '官方 QQ：在 AstrBot 面板添加 QQ 官方机器人，按平台说明填好应用信息并启用。\n\n'
                'OneBot：在面板添加 aiocqhttp（OneBot v11）机器人，启用后记下反向 WebSocket 地址与端口。'
                '在消息桥接里先找已有 SnowLuma，没有再点「GitHub 下载」。启动后打开 WebUI，登录 QQ，填写反向连接地址。两边的令牌设置需一致。\n\n'
                '私聊测试，面板收到消息后再配置文本模型。',parent=self.app)
        self.menu([('steps','第一次接入？看步骤'),('panel','打开 AstrBot 面板'),('bridge','OneBot 消息桥接')],choose)

    def bridge(self):
        page=self.app.open_components()
        if page and not page.busy:page.select('消息桥接')

    def knowledge(self):
        path=self.path
        page=self.app.open_hub('starter','companion')
        if page and not page.busy:
            agent=page.wizard.agent
            agent.manual.add(path)
            agent.guided=True
            agent.selected=path
            agent.select('connect')

    def copy(self,text):
        self.app.clipboard_clear()
        self.app.clipboard_append(text)
        self.app.toast('已复制。请在对应的窗口粘贴。')

    def toggle(self,plugin):
        if self.busy:return
        self.selected.symmetric_difference_update([plugin.name])
        self.note('')

    def details(self,state):
        p=state.plugin
        def choose(key):
            if key=='copy':return self.copy(p.repo)
            if key=='repo':return open_url(self.app,p.repo)
            if key=='panel':return self.panel()
            info='当前：'+state.status+' '+state.version+'    推荐：'+p.version+'\n适配 AstrBot '+p.requires+'\n\n'
            if state.older:info+='这是较早的版本。需要升级时请先备份设置，再到 AstrBot 面板更新。\n\n'
            if state.missing:
                info+='手动安装：复制项目地址，在 AstrBot「插件管理」从 GitHub 仓库安装，检查启用状态。\n\n'
            messagebox.showinfo(p.title,info+p.guide,parent=self.app)
        self.menu([('guide','查看设置步骤'),('copy','复制安装地址'),('repo','作者项目页'),('panel','打开当前面板')],choose)

    def operate(self,deploy=False):
        if self.busy or not self.report:return
        report=self.report
        plan=report.plan(self.selected) if deploy else ()
        if deploy and not plan:
            self.note('没有需要安装的插件。已有版本不会自动更新。')
            return
        if not report.automatic:
            self.note('请先启动本机 AstrBot 4.30+ HTTP 面板并重新检查，也可以点「设置」手动安装。',True)
            return
        if plan:
            names='\n'.join(p.title+' '+p.version+'  ·  '+p.repo.split('/')[-2] for p in plan)
            title='确认补装 '+str(len(plan))+' 个插件'
            text=(self.choices[self.path]+'\n'+str(self.path.parent.parent)+'\n\n'+names+
                  '\n\n先备份这四个插件已有的设置，再由 AstrBot 从作者仓库安装指定版本、处理依赖并加载。'
                  '不会更新现有插件。请勿同时在面板安装。\n\n只想手动安装？取消后从插件菜单复制地址。')
            if not messagebox.askokcancel(title,text,parent=self.app):return
        key=simpledialog.askstring('补装所选插件' if plan else '核对插件状态',
            self.choices[self.path]+'\n请填此实例的 AstrBot API 密钥（plugin 权限）。\n仅发给本机面板，本次使用，不保存。不是大模型密钥。',
            show='*',parent=self.app)
        if not key:return
        def work(cancel,progress):
            return install.run(report,key.strip(),plan,cancel,progress)
        def done(result):
            states,msg=result
            self.report=replace(report,states=states)
            self.selected.update(s.plugin.name for s in states if not s.missing)
            self.note(msg)
        self.deploying=bool(plan)
        self.job('正在向当前实例核对插件…',work,done,bool(plan))

    def save(self):
        self.deploying=False
        report=self.report
        if messagebox.askokcancel('备份插件设置',self.choices[self.path]+'\n只备份四个插件现有的设置文件，存在当前实例 data/.linshu-backups 下。'
                                  '\n不包含聊天记录、记忆数据库或账号文件。备份含个人设置，请留在本机。',parent=self.app):
            self.job('正在备份…',lambda *_:install.snapshot(report),
                     lambda n:self.note('已备份 '+str(n)+' 份插件设置。' if n else '未发现可备份的插件设置。'),True)

    def recover(self):
        self.deploying=False
        report=self.report
        def ask(rows):
            if not rows:return self.note('没有与当前设置不同的可恢复备份。')
            def apply(row):
                title=co.BY_NAME[row[1]].title
                if not messagebox.askokcancel('恢复 '+title+' 设置',self.choices[self.path]+'\n恢复到 '+row[0][:15]+
                        '。会先备份现有设置。只恢复该插件的配置，不改插件版本和记忆数据。',parent=self.app):return
                self.job('正在恢复…',lambda *_:install.restore(report,row),self.note,True)
            self.menu([(row,co.BY_NAME[row[1]].title+' · '+row[0][:15]) for row in rows],apply)
        self.job('正在查找备份…',lambda *_:install.backups(report),ask)

    def card(self,c,x,y,w,index,title,desc,action,fn,ok=False):
        c.rect(x,y,w,84,14,P.PANEL,P.LINE)
        c.rect(x+16,y+23,36,36,10,P.GREEN_BG if ok else P.TINT)
        if ok:c.icon(x+34,y+41,'check',P.GREEN,20)
        else:c.label(x+34,y+41,str(index),15,P.ACCENT,True,'center')
        c.label(x+66,y+27,title,15,P.MAIN,True,limit=w-223)
        c.label(x+66,y+55,desc,13,P.SUB,limit=w-214)
        c.hit(x,y,w-150,84,'row-'+str(index),fn,title+'\n'+desc)
        self.btn(c,x+w-136,y+24,118,'act-'+str(index),fn,None,action,'tint',desc)

    def paint(self,c):
        x=max(18,(c.w-942)//2)
        w=c.w-2*x
        if w<355:return
        end=x+w
        report=self.report
        top=150 if report else 94
        if self.message:top+=50
        count=len(self.choices)
        height=(436,487,83+92*len(self.trials(report)))[self.stage] if report else 98+max(2,count)*90
        c.extent(235 if self.busy else top+height)
        y=-c.offset
        if self.busy:
            c.label(x,y+40,'QQ 陪伴机器人',22,P.MAIN,True)
            c.rect(x,y+78,w,107,14,P.PANEL,P.LINE)
            c.label(x+22,y+111,self.message,15,P.MAIN,True,limit=w-44)
            c.label(x+22,y+151,('已开始的单项由 AstrBot 处理。' if self.deploying else '只处理当前实例的插件设置。') if self.writing else '仅检查所选范围，不修改机器人。',13,P.SUB,limit=w-209)
            if self.writing and self.deploying:self.btn(c,end-151,y+132,132,'stop',self.abort,None,'停止后续安装')
            return
        self.btn(c,x,y+17,90,'back',self.back,'back','返回','tint')
        c.label(x+106,y+35,'QQ 陪伴机器人',20,P.MAIN,True,limit=w-235)
        self.btn(c,end-117,y+17,117,'refresh',self.load,'restart','重新检查')
        if report:
            c.label(x,y+77,self.choices[self.path]+'   '+report.version+('   ·   已找到面板' if report.port else '   ·   未确认面板'),13,P.SUB,limit=w-142)
            self.btn(c,end-117,y+60,117,'switch',self.switch,None,'换机器人','',str(self.path.parent.parent))
            step=w//3
            for i,label in enumerate(('连接检查','陪伴插件','试聊与维护')):
                active=i==self.stage
                c.button(x+step*i,y+105,step-5,34,'step-'+str(i),partial(self.tab,i),None,str(i+1)+'   '+label,
                         bg=P.TINT if active else P.PANEL,col=P.ACCENT if active else P.SUB,bold=active,edge=P.ACCENT_EDGE if active else P.LINE)
            y+=150
        else:
            c.label(x,y+75,'请选择要设置的机器人。不同实例的插件、账号和记忆相互独立。' if count else '没有找到本机 AstrBot？按下面两步开始。',14,P.SUB,limit=w)
            y+=94
        if self.message:
            c.rect(x,y,w,40,10,P.RED_BG if self.error else P.TINT)
            c.label(x+14,y+20,self.message,13,P.RED if self.error else P.ACCENT,limit=w-35)
            c.hit(x,y,w,40,'message',lambda:messagebox.showinfo('检查结果',self.message,parent=self.app),self.message)
            y+=50
        if not report:
            for i,(path,label) in enumerate(self.choices.items()):
                self.card(c,x,y,w,i+1,label,str(path.parent.parent),'选择这份',partial(self.pick,path))
                y+=90
            if not count:
                self.card(c,x,y,w,1,'下载 AstrBot 启动器','选择 Windows 版。已经安装？直接看下一步。','官方下载',partial(open_url,self.app,co.LAUNCHER))
                y+=93
                self.card(c,x,y,w,2,'新建机器人并启动一次','启动后点重新检查，或手动选择实例目录。','选择目录',self.browse)
                y+=93
            if count:self.btn(c,x,y+8,133,'browse',self.browse,'folder','选择目录','tint')
            self.btn(c,x+(144 if count else 0),y+8,118,'docs',partial(open_url,self.app,co.DOCS),None,'部署文档')
            if count and w>=419:self.btn(c,end-142,y+8,142,'launcher',partial(open_url,self.app,co.LAUNCHER),None,'下载启动器')
        else:
            (self.setup,self.plugins,self.verify)[self.stage](c,x,y,w,report)
        c.scrollbar(5,16,32,3)

    def setup(self,c,x,y,w,r):
        models=r.models
        msg='已配置文本模型，去面板试一次普通对话。' if 'chat_completion' in models else '在面板添加文本模型。已有云端 API 就不必下载。'
        rows=[('打开 AstrBot','已核对面板进程和端口。' if r.port else '在启动器里启动选中的实例，再重新检查。','打开面板' if r.port else '怎么启动',self.panel,r.port),
              ('连接 QQ','已启用 QQ 适配器，登录和收发仍需实测。' if r.qq else '在面板添加 QQ 机器人。用 OneBot 时再配置桥接。','QQ 设置 ▾',self.qq_setup,r.qq),
              ('让机器人能回复',msg,'配置模型',self.panel,'chat_completion' in models)]
        for i,args in enumerate(rows,1):
            self.card(c,x,y,w,i,*args)
            y+=94
        optional=' · '.join(label for k,label in [('embedding','向量检索'),('rerank','重排序'),('decision','决策')] if k in models)
        self.card(c,x,y,w,'+', '增强记忆（可选）', ('已配置：'+optional if optional else '先用基础记忆。需要语义检索时再加向量模型。'),'检索接入',self.knowledge)
        self.btn(c,x,y+97,139,'probe',self.test_connection,'pulse','测试连接','tint')
        self.btn(c,x+w-164,y+97,164,'next',partial(self.tab,1),'next','选择陪伴插件','main')

    def plugins(self,c,x,y,w,r):
        end=x+w
        ready=sum(bool(s.version) for s in r.states)
        c.label(x,y+18,f'已识别 {ready} / 4   ·   默认推荐前两项，地图和视频按需添加',13,P.SUB,limit=w-126)
        self.btn(c,end-112,y,112,'panel',self.panel,None,'打开面板','tint')
        y+=46
        for i,s in enumerate(r.states):
            p=s.plugin
            available=s.missing and p.supported(r.version)
            checked=p.name in self.selected
            good=s.status in ('已启用','已安装')
            status=('需 '+p.requires if not available and s.missing else s.status)
            if s.older and good:status+=' · 旧版'
            c.rect(x,y,w,75,13,P.PANEL,P.ACCENT_EDGE if available and checked else P.LINE)
            c.rect(x+17,y+25,24,24,7,P.ACCENT if available and checked else P.GREEN_BG if good else P.TINT)
            if good or available and checked:c.icon(x+29,y+37,'check',P.GREEN if good else P.INK,15)
            elif not available:c.label(x+29,y+37,'!',15,P.ORANGE,True,'center')
            c.label(x+55,y+24,p.title+'   '+(s.version or p.version),15,P.MAIN,True,limit=w-268)
            c.label(x+55,y+51,p.description,13,P.SUB,limit=w-230)
            c.label(end-123,y+37,status,13,P.GREEN if good else P.SUB if available else P.ORANGE,True,'e')
            c.hit(x+2,y,w-219,74,'choose-'+str(i),partial(self.toggle,p) if available else partial(self.details,s),p.title+' · '+p.description+'\n'+status+' · '+p.repo)
            self.btn(c,end-110,y+19,94,'help-'+str(i),partial(self.details,s),None,'设置 ▾','tint','查看步骤、复制安装地址或进入项目页')
            y+=84
        plan=r.plan(self.selected)
        self.btn(c,x,y+3,112,'audit',self.operate,None,'核对启用','tint')
        if plan and not r.automatic:self.btn(c,end-158,y+3,158,'manual',partial(self.details,next(s for s in r.states if s.plugin==plan[0])),None,'手动安装 ▾','main')
        elif plan:self.btn(c,end-158,y+3,158,'install',partial(self.operate,True),'down','补装 '+str(len(plan))+' 项','main')
        else:self.btn(c,end-158,y+3,158,'next',partial(self.tab,2),'next','去试聊','main')
        c.label(x,y+65,'已安装不代表已启用。没有密钥？点「设置」复制地址，到面板手动安装。',12,P.SUB,limit=w)

    def trials(self,r):
        rows=[('先试 QQ 收发','私聊一句「你好」，确认消息能到达、机器人会回复。','复制问候','你好，能收到我的消息吗？'),
              ('绑定陪伴对象','私聊发送绑定指令，在陪伴小屋核对账号和私聊窗口。','复制指令','companion_bind'),
              ('确认角色状态','完成共享模型、人格和关系引导后再查角色状态。','复制指令','陪伴 状态'),
              ('试一试记忆','告诉它一个偏好，过几轮再问；到记忆面板核对。','复制示例','我最喜欢喝桂花乌龙茶，你可以记住吗？')]
        if r.states[2].version:
            rows.append(('试试陪伴地图','主人私聊发送 /地图，递一杯热饮，再回私聊问它。','复制指令','/地图'))
        if r.states[3].version:
            rows.append(('检查视频陪伴','先运行插件自检，再分享一条能播放的视频链接。','复制指令','/video selftest'))
        if not r.states[1].version:del rows[3]
        if not r.states[0].version:del rows[1:3]
        return rows

    def verify(self,c,x,y,w,r):
        for i,(name,desc,button,text) in enumerate(self.trials(r),1):
            self.card(c,x,y,w,i,name,desc,button,partial(self.copy,text))
            y+=92
        self.btn(c,x,y+3,112,'backup',self.save,None,'备份设置','tint')
        self.btn(c,x+121,y+3,112,'restore',self.recover,None,'恢复设置')
        self.btn(c,x+w-114,y+3,114,'panel',self.panel,None,'打开面板','main')
        c.label(x,y+60,'只复制示例，不代发消息。设置备份不包含记忆库和聊天记录。',12,P.SUB,limit=w)

