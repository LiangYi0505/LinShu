"""Embedded onboarding, catalog and import workflow. Worker threads only post data."""
import os,sys,json,time,threading,queue,shutil,tempfile,subprocess
from browser_links import open_url
from pathlib import Path
import tkinter as tk
from tkinter import filedialog,messagebox,simpledialog
from functools import partial
from PIL import Image,ImageDraw,ImageOps
import machine_fit as mf,market_index,market_controls
from drawing import routes as art_routes
from studio import PopupMenus
import starter,tools_panel
import model_search as finder, simple_ui as lite
import service_check as svc
import download_nodes as dn
import accel, themes,inventory,recognize as r,engines as e,links
from themes import palette as P
from ink import Sheet,font,CJK,MONO,measure

TASKS={r.CHAT:('对话生成','chat','聊天、问答与写作','BLUE'),r.EMBED:('语义检索','stack','将文本转成向量','GREEN'),
       r.RANK:('结果重排','rank','筛选更相关的结果','ORANGE'),r.TTS:('语音合成','wave','把文字读成语音','LILAC'),
       r.ASR:('语音识别','mic','录音转文字','SUN'),r.IMAGE:('图像生成','photo','根据描述生成图片','PINK'),
       r.JUDGE:('路由判断','shield','识别请求意图','CYAN'),r.OTHER:('未分类','cube','待确认用途','DIM')}
TABS=[('home','模型中心','grid'),('market','推荐模型','stack'),('env','运行环境','chip'),('connect','已有服务','link')]
if not getattr(sys,'frozen',False):sys.path.insert(0,str(Path(__file__).parent/'vendor'))
try:
    from tkinterdnd2.TkinterDnD import DnDWrapper
except ImportError:
    class DnDWrapper:pass
def attach_drop(app):
    try:
        from tkinterdnd2 import TkinterDnD,DND_FILES
        app.update_idletasks()
        TkinterDnD._require(app)
        app.drop_target_register(DND_FILES)
        def drop(event):
            paths=app.tk.splitlist(event.data)
            if paths and not app._closing and not app.grab_current():
                app.after_idle(lambda:app.hub_drop(paths))
                return 'copy'
            return 'refuse_drop'
        app.dnd_bind('<<Drop>>',drop)
        return True
    except Exception as exc:
        app.log('warn','文件拖放不可用，请使用选择文件按钮。'+str(exc))
        return False

class HubPage(PopupMenus,tk.Frame):
    def __init__(self,app):
        super().__init__(app,bg=P.BASE)
        self.app=app
        self.host=sys.modules[app.__class__.__module__]
        self.lib=app.library
        if not hasattr(app,'download_nodes'):app.download_nodes=dn.Nodes(self.lib.file.parent,e.RECIPES)
        self.nodes=app.download_nodes
        self.tools=tools_panel.Tools(self)
        self.from_download=None
        self.gh_scope='all'
        self.judge_family=None
        self.fit_cpu={}
        self.fit_time=0
        self.fit_busy=False
        self.fit_open=None
        self.fit_view='all'
        self.install_only=False
        self.facets_open=False
        self.market_facets={}
        self.canvas=Sheet(self,P.BASE,self.render)
        self.top=Sheet(self,P.BASE,self.header)
        self.top.bind('<MouseWheel>',self.canvas.wheel)
        self.canvas.unit=76
        self.bind('<Configure>',self.layout)
        self.queue=queue.SimpleQueue()
        self.cancel=threading.Event()
        self.busy=False
        self.alive=True
        self.stage=None
        self.screen='home'
        self.items=[]
        self.reason=[]
        self.error=self.lib.error
        self.selected=None
        self.focus_kind=None
        self.setup_connection()
        self.setup_market()
        self.banner=None
        self.quit_pending=False
        self.refresh_space()

    def layout(self,event=None):
        width,height=self.winfo_width(),self.winfo_height()
        h=121 if height>=730 else 102
        if not self.app.specs and self.screen in ('home','market','env','connect') and (not self.busy or self.screen=='connect'):h=78
        if not self.busy:
            if self.app.simple and self.screen in ('home','market'):h=182 if self.screen=='market' else 124
            elif self.screen=='market':h+=57
        self.top.place(x=0,y=0,width=width,height=h)
        self.canvas.place(x=0,y=h,width=width,height=max(1,height-h))

    @property
    def pad(self):return 30 if self.app.winfo_width()>=1170 else 22
    def hint(self,*args):self.app.hint(*args)
    def hide_hint(self):self.app.hide_hint()
    def can_leave(self):
        # 下载/安装任务属于林枢的后台任务，不应因为用户打开设置、日志或
        # 硬件页面而被强制取消。App._leave_page 会把忙碌的 HubPage 隐藏到
        # 后台，worker 和 Tk 轮询仍然保持运行；只有“退出程序”才会要求取消。
        if self.busy:
            return True
        if self.screen=='starter' and self.wizard.agent.working:
            self.app.toast('配置向导正在执行，请先完成或取消。')
            return False
        return True
    def destroy(self):
        self.alive=False
        self.close_menu()
        self.cancel.set()
        if getattr(self.tools,'timer',None):
            try:self.after_cancel(self.tools.timer)
            except tk.TclError:pass
            self.tools.timer=None
        self.release()
        if getattr(self.app,'_background_hub_page',None) is self:
            self.app._background_hub_page=None
        super().destroy()
    def release(self):
        if self.stage:
            path,self.stage=self.stage,None
            threading.Thread(target=inventory.discard,args=(path,),daemon=True).start()
    def refresh_space(self):
        p=self.lib.store
        try:
            self.free=shutil.disk_usage(next(f for f in (p,*p.parents) if f.exists())).free
        except Exception:self.free=0

    def paint(self):
        if self.winfo_width()>5:
            self.layout()
        self.top.schedule()
        self.canvas.schedule()
        self.app.nav.schedule()
    def go(self,screen='home',kind=None):
        if self.busy or (self.screen=='starter' and self.wizard.agent.working):return
        if screen!='preview':
            self.release()
            self.items=[]
        self.tools.dismiss()
        entering=self.screen!='market'
        self.screen=screen
        if screen!='preview':self.from_download=None
        if screen=='market' and (entering or self.focus_kind!=kind):
            self.clear_facets()
        if entering and screen=='market':self.keywords.set('')
        if screen!='connect':
            self.diagnosis=None
            self.remote=[]
        self.fit_open=None
        if kind==r.JUDGE and self.focus_kind!=kind:self.gh_scope='all'
        self.judge_family=None
        self.focus_kind=kind
        self.error=self.lib.error
        self.canvas._wheel.reset()
        self.canvas.offset=self.canvas.limit=0
        self.canvas.active=None
        self.top.active=None
        self.hide_hint()
        self.refresh_space()
        if screen=='tools':self.tools.select(kind or 'downloads')
        if screen=='starter':
            self.wizard=starter.Wizard(self)
            if kind=='astrbot':
                self.wizard.agent.guided=True
                self.wizard.agent.select('connect')
            elif kind=='scene':self.wizard.agent.select('scene')
        if screen=='market':
            if entering:self.gh_scope='all'
            self.nodes.start(self.app)
            self.sync_fit()
            if entering or not self.fit_time or time.monotonic()-self.fit_time>60:self.scan_machine()
        self.paint()
    def back(self):
        if self.busy:return self.app.open_quick_start()
        if self.screen=='starter' and self.wizard.agent.preview:return self.wizard.agent.cancel_preview()
        if self.screen=='starter' and self.wizard.agent.guided:return self.app.open_quick_start()
        if self.tools.prompt:return self.tools.dismiss()
        if self.screen=='preview' and self.from_download:return self.go('tools')
        if self.screen!='home':self.go()
        elif self.app.specs:self.app.back_to_dashboard()
    def abort(self):
        self.cancel.set()
        self.progress=('正在取消，请等待当前文件或请求结束',0,0)
        self.paint()
    def run(self,label,fn,finish):
        if self.busy:return
        if self.app.manager.busy:return self.app.toast('请等待当前服务操作结束','error')
        self.busy=True
        self.task_label=label
        self.tools.filter="全部"
        self.tools.jobs=self.tools.snapshots()
        self.cancel.clear()
        self.progress=(label,0,0)
        self.canvas._wheel.reset()
        self.canvas.offset=self.canvas.limit=0
        self.paint()
        self.app.log('info',label)
        def report(text,n=0,total=0):
            if not self.cancel.is_set():self.progress=(text,n,total)
        def task():
            try:self.queue.put((True,fn(self.cancel,report)))
            except Exception as exc:self.queue.put((False,str(exc) or type(exc).__name__))
        def check():
            if not self.alive:return
            try:ok,result=self.queue.get_nowait()
            except queue.Empty:
                if self.app.content_page is self:
                    self.tools.jobs=self.tools.snapshots()
                    self.canvas.schedule()
                self.after(240,check)
                return
            was_background=getattr(self.app,'_background_hub_page',None) is self
            was_hidden=was_background and self.app.content_page is not self
            was_cancelled=self.cancel.is_set()
            self.busy=False
            self.installing_id=None
            self.tools.jobs=self.tools.snapshots()
            self.canvas.offset=0
            success=False
            try:
                if ok:
                    finish(result)
                    success=not self.error
                else:
                    self.error=result
                    self.app.log('warn',result)
                    if self.screen=='preview' and not self.items:self.screen='home'
            except Exception as exc:
                self.error=str(exc)
                self.app.log('err',str(exc))
            self.paint()
            # A hidden page is disposable after the result has been committed.
            # Keep the active-page case untouched so the user can inspect the
            # result immediately. The toast is deliberately short and clear for
            # first-time users who switched away during the download.
            if was_background:
                self.app._background_hub_page=None
                if was_cancelled:
                    self.app.toast('后台任务已取消，已完成的文件会保留。','error')
                elif success:
                    self.app.toast('后台任务已完成。请在下载中心或我的模型查看。')
                else:
                    self.app.toast('任务没有完成。请在下载中心或运行日志查看原因。','error',4200)
                if was_hidden:self.after_idle(self.destroy)
            if self.quit_pending:self.app._quit_app()
        threading.Thread(target=task,daemon=True,name='library-task').start()
        self.after(85,check)

    def files(self):
        paths=filedialog.askopenfilenames(parent=self.app,title='选择模型文件或 ZIP 压缩包',
            filetypes=[('模型与压缩包','*.zip *.gguf *.safetensors *.bin *.onnx *.pt *.pth *.ckpt'),('所有文件','*.*')])
        if paths:self.scan(paths)
    def folder(self):
        folder=filedialog.askdirectory(parent=self.app,title='选择包含模型配置与权重的文件夹',mustexist=True)
        if folder:self.scan([folder])
    def scan(self,paths=(),recipe=None):
        if self.busy:return
        if recipe:return self.tools.enqueue(recipe)
        if len(paths)>80:return self.app.toast('一次最多选择 80 个来源','error')
        self.go('market' if recipe else 'home')
        def done(result):
            self.items,self.stage,self.reason=result
            self.go('preview')
        self.run('下载并校验模型' if recipe else '正在识别模型',lambda t,p:self.lib.preview(paths,self.app.specs,t,p,recipe),done)
    def set_store(self):
        folder=filedialog.askdirectory(parent=self.app,title='选择以后解压与下载模型的位置（不移动旧模型）')
        if folder:
            if any(j['state']!='已完成' for j in self.tools.snapshots()):return self.app.toast('请先完成或移除现有下载任务。','error')
            try:
                self.lib.change_dir(folder)
                self.refresh_space()
                if self.screen=='market':
                    self.sync_fit()
                    self.scan_machine()
                self.paint()
                self.app.toast('已更新存储位置，已有文件未移动')
            except Exception as ex:self.app.toast('保存失败：'+str(ex),'error')
    def choose(self,it):
        if it.get('duplicate'):return
        it['selected']=not it['selected']
        self.paint()
    def category(self,it):
        menu=tk.Menu(self,tearoff=False,bg=P.PANEL,fg=P.MAIN,activebackground=P.TINT,activeforeground=P.ACCENT,
                     font=font(CJK,14,False),bd=0)
        def select(k):
            it['kind']=k
            it['selected']=True
            if it.get('engine')!='external' and r.mode(it) and not it.get('port'):
                it['port']=inventory.allocate({s.port for s in self.app.specs.values()}|{x.get('port') for x in self.items})
            self.paint()
        for k in r.KINDS:menu.add_command(label=('✓   ' if k==it['kind'] else '     ')+TASKS[k][0],command=partial(select,k))
        try:menu.tk_popup(*self.winfo_pointerxy())
        finally:
            menu.grab_release()
            menu.destroy()
    def edit_port(self,it):
        n=simpledialog.askinteger('本地端口','服务只在本机监听',initialvalue=it.get('port'),minvalue=1024,maxvalue=65535,parent=self.app)
        if not n or n==it.get('port'):return
        if n in links.PORTS.values() or any(s.port==n for s in self.app.specs.values()) or any(x.get('port')==n for x in self.items) or not self.host.port_bindable(n)[0]:
            return self.app.toast('该端口已被占用或预留，请选择其他端口','error')
        it['port']=n
        self.paint()
    def install(self,test=True):
        chosen=[v for v in self.items if v.get('selected') and not v.get('duplicate')]
        if not chosen:return self.app.toast('请先选择模型')
        for v in chosen:
            if v['id'] in self.app.runtimes and self.app.manager.active(self.app.runtimes[v['id']]):
                return self.app.toast('模型正在运行，请先停止再调整。','error')
        if test:
            pending={r.mode(v) for v in chosen if r.mode(v) in ('tts','asr','judge','emotion') and not self.lib.engines.ready(r.mode(v))}
            if pending and not self.confirm_engine(pending):return
        def work(t,p):return self.lib.install(chosen,self.stage,test,self.host,self.app.specs,t,p)
        def done(rows):
            self.outcomes=rows
            if self.from_download and rows and all(k in self.lib.entries for k,_,_,_ in rows):
                self.app.transfers.complete(self.from_download,True,'已入库' if all(ok for _,_,_,ok in rows) else '已入库 · 请在详情重测')
            self.app.rebuild()
            self.go('results')
            if self.cancel.is_set():self.error='已取消，已入库的模型可以从详情页继续。'
            for k,name,msg,ok in rows:self.app.log('ok' if ok else 'err',name+'：'+msg)
        self.run('准备模型与运行环境',work,done)
    def confirm_engine(self,modes):
        desc='、'.join(e.NAMES[k] for k in modes)
        return messagebox.askokcancel('安装独立运行环境',desc+' 将从 Python 安装源和 PyPI 下载依赖（语音合成及中文八类情绪另需 CPU 版 PyTorch），首次安装可能需要几分钟。\n\n使用独立目录，不修改系统 Python。建议至少预留 '+str(sum(8 if k=='tts' else 4 if k=='emotion' else 3 for k in modes))+' GB。',parent=self.app)
    def prepare(self,mode):
        if mode!='llama' and not self.lib.engines.ready(mode) and not self.confirm_engine([mode]):return
        def done(_):
            self.go('env')
            self.app.toast(e.NAMES[mode]+' 已就绪')
        self.run('准备 '+e.NAMES[mode],lambda t,p:self.lib.engines.prepare(mode,t,p),done)
    def detail(self,k):
        self.selected=k
        self.go('detail')
    def retry(self,it):
        if self.app.manager.active(self.app.runtimes[it['id']]):return self.app.toast('请先停止模型，再配置或测试。')
        self.items=[dict(it,selected=True,copy=False,duplicate=False)]
        self.reason=[]
        self.go('preview')
    def remove(self,it):
        if self.app.manager.busy or self.app.manager.active(self.app.runtimes[it['id']]) and it['engine']!='external':
            return self.app.toast('请先停止本次启动的模型')
        if messagebox.askyesno('移除登记','从林枢移除 “'+it['name']+'” 的记录？\n模型文件和运行环境都将保留。',parent=self.app):
            self.lib.remove(it['id'])
            self.app.rebuild()
            self.go()
    def rename(self,it):
        name=simpledialog.askstring('显示名称','仅修改林枢里的名称',initialvalue=it['name'],parent=self.app)
        if name and name.strip():
            self.lib.commit({**self.lib.entries,it['id']:dict(it,name=name.strip()[:100])})
            self.app.rebuild()
            self.paint()
    def setup_connection(self):
        self.protocol='Ollama'
        self.port=svc.DEFAULT
        self.remote=[]
        self.diagnosis=None
        self.port_value=tk.StringVar(self,str(self.port))
        self.port_field=tk.Entry(self.canvas,bd=0,highlightthickness=0,relief='flat',
            font=font(MONO,15,True),textvariable=self.port_value,exportselection=False)
        self.port_field.bind('<Return>',lambda _:self.probe())
        self.port_field.bind('<MouseWheel>',self.canvas.wheel)
        self.port_value.trace_add('write',self.connection_changed)

    def connection_changed(self,*args):
        self.remote=[]
        self.diagnosis=None
        self.error=self.lib.error
        self.paint()

    def protocol_to(self,value):
        if self.busy or self.protocol==value:return
        self.protocol=value
        self.port=svc.DEFAULT if value=='Ollama' else 8000
        self.port_value.set(str(self.port))
        self.canvas.scroll(0)

    def focus_port(self):
        self.canvas.scroll(0)
        self.port_field.focus_set()
        self.port_field.selection_range(0,'end')
        self.port_field.icursor('end')

    def download_ollama(self):
        try:
            opened=open_url(self.app,svc.DOWNLOAD)
            if opened is None:return
            if not opened:raise OSError()
            self.diagnosis=svc.Result('install','已打开 Ollama 官方下载页','安装并打开 Ollama 后，在这里重新检测。','retry')
        except Exception:
            self.copy(svc.DOWNLOAD)
            self.diagnosis=svc.Result('download','下载地址已复制','请在浏览器中打开 '+svc.DOWNLOAD,'download')
        self.paint()

    def probe(self,start=False):
        if self.busy:return
        if self.app.manager.busy:return self.app.toast('请等待当前服务操作结束','error')
        self.connection_changed()
        raw=self.port_value.get().strip()
        if not (raw.isascii() and raw.isdecimal() and len(raw)<=5 and 1<=int(raw)<=65535):
            self.diagnosis=svc.Result('invalid','端口格式不正确','请输入 1 到 65535 之间的整数，不需要填写网址。','edit')
            self.focus_port()
            return
        self.port=port=int(raw)
        self.port_value.set(str(port))
        proto=self.protocol
        spec=self.app.specs.get('ollama-qwen25')
        explicit=spec.command[0] if spec and spec.command else ''
        self.canvas.focus_set()
        def work(cancel,report):
            if start:return svc.start(port,proto,explicit,cancel,report)
            return svc.check(port,proto,explicit)
        def done(result):
            if self.cancel.is_set():
                self.diagnosis=svc.Result('cancel','已取消检测','取消只会停止等待，不会关闭已启动的服务。','retry')
                return
            self.diagnosis=result
            self.remote=[dict(name=n,kind=r.hint(n),engine='external') for n in result.names]
            self.app.log('ok' if result.state in ('ok','empty') else 'info',f'{proto} :{port} · {result.title}')
        self.run('正在确认 Ollama 启动条件' if start else '正在检测本机服务',work,done)

    def link(self,it):
        if self.busy or it not in self.remote:return
        try:
            self.lib.connect(self.port,self.protocol,it['name'],it['kind'])
            self.app.rebuild()
            self.app.toast('已导入模型接口，未复制权重')
            self.paint()
        except Exception as ex:
            self.app.log('warn',str(ex))
            self.app.toast('未能导入，请检查模型是否已登记或目录是否可写','error')

    def connection_card(self,c,x,y,w):
        end=x+w
        compact=w<656
        h=176 if compact else 130
        c.rect(x,y,w,h,14,P.PANEL,P.LINE)
        c.label(x+22,y+27,'本机服务',17,P.MAIN,True)
        c.label(x+22,y+52,'选择协议并填写端口。检测只读取模型列表，支持无需密钥的本机接口。',13,P.SUB,limit=w-44)
        for j,v in enumerate(('Ollama','OpenAI 兼容')):
            self.btn(c,x+21+j*129,y+75,119,v,None if self.busy else partial(self.protocol_to,v),
                     None,v,'tint' if self.protocol==v else '')
        left=x+(21 if compact else 292)
        row=y+(121 if compact else 75)
        c.rect(left,row,176,36,8,P.FIELD,P.ACCENT_EDGE if self.port_field==self.focus_get() else P.EDGE)
        c.label(left+13,row+18,'localhost:',13,P.SUB,face=MONO)
        self.port_field.configure(bg=P.FIELD,fg=P.MAIN,insertbackground=P.ACCENT,
            selectbackground=P.ACCENT,selectforeground=P.INK,disabledbackground=P.FIELD,
            disabledforeground=P.SUB,state='disabled' if self.busy else 'normal')
        c.create_window(left+95,row+18,anchor='w',width=67,height=25,window=self.port_field)
        c.hit(left,row,176,36,'port',None if self.busy else self.focus_port,'只更改本次连接的目标端口')
        if self.busy:self.btn(c,end-149,row,128,'cancel',self.abort,'close','取消等待','tint')
        else:self.btn(c,end-149,row,128,'probe',self.probe,'link','重新检测' if self.diagnosis else '检测服务','blue')
        y+=h+14
        route='/api/tags' if self.protocol=='Ollama' else '/v1/models'
        info=self.diagnosis or svc.Result('idle','等待检测','将读取 '+route+'，不会自动安装软件或改动现有端口。')
        if self.busy:info=svc.Result('busy',self.progress[0],'正在等待本机接口响应。')
        if self.error and not self.lib.error:
            info=svc.Result('error','检测未完成','请检查服务状态后重试，详细原因可在运行日志中查看。','retry')
        success=info.state in ('ok','empty')
        neutral=info.state in ('idle','busy','install','cancel')
        tone,bg=(P.GREEN,P.GREEN_BG) if success else (P.ACCENT,P.TINT) if neutral else (P.SUN,P.SUN_BG)
        c.rect(x,y,w,94,14,P.PANEL,P.LINE)
        c.rect(x+20,y+25,44,44,13,bg)
        c.icon(x+42,y+47,'check' if success else 'link' if neutral else 'shield',tone,22)
        action=info.action if info.action!='retry' else ''
        limit=w-(246 if action else 102)
        c.label(x+80,y+32,info.title,16,tone,True,limit=limit)
        c.label(x+80,y+61,info.hint,13,P.SUB,limit=limit)
        if action:
            label,ic,fn,tip={
                'download':('下载安装','download',self.download_ollama,'打开 Ollama 官网下载页，不会自动安装'),
                'start':('一键启动','play',partial(self.probe,True),'在本机启动 ollama serve，随后自动检测'),
                'edit':('修改端口','edit',self.focus_port,'不会修改已配置的服务端口'),
            }[action]
            self.btn(c,end-149,y+29,128,'service-'+action,fn,ic,label,'tint',tip)
        return y+108

    def setup_market(self):
        self.market_index=market_index.Index()
        self.market_more=False
        self.keywords=tk.StringVar(self,'')
        self.market_entry=tk.Entry(self.top,bd=0,highlightthickness=0,relief='flat',
            font=font(CJK,14,False),textvariable=self.keywords,exportselection=False)
        self.market_entry.bind('<Escape>',self.clear_search)
        self.market_entry.bind('<Return>',lambda e:self.canvas.focus_set())
        self.market_entry.bind('<FocusIn>',lambda e:self.top.schedule())
        self.market_entry.bind('<FocusOut>',lambda e:self.top.schedule())
        self.market_entry.bind('<MouseWheel>',self.canvas.wheel)
        self.keywords.trace_add('write',self.market_changed)

    def market_focus(self):
        if self.busy:return 'break'
        self.market_entry.place(x=self.pad+40,y=self.top.winfo_height()-43,width=max(60,self.top.winfo_width()-self.pad*2-221),height=26)
        self.market_entry.focus_set()
        self.market_entry.selection_range(0,'end')
        return 'break'

    def market_changed(self,*args):
        self.sort_market(self.fit_view)
        self.top.schedule()

    def clear_search(self,*args):
        self.keywords.set('')
        self.canvas.focus_set()
        return 'break'

    def sync_market_group(self):
        # Both sets of purpose buttons use the same kind. Drop technical
        # filters when the controls disappear, but never broaden a chosen task.
        self.clear_facets()
        group=finder.group_for(self.focus_kind)
        if group in ('绘图','判断与分类'):
            self.focus_kind=group if self.app.simple and not self.market_more else (
                r.IMAGE if group=='绘图' else r.JUDGE)
        self.sort_market(self.fit_view)

    def toggle_market(self):
        self.market_more=not self.market_more
        self.sync_market_group()
        self.top.schedule()

    def market_bar(self,c,x,end):
        y=c.h-30
        focus=self.focus_get()==self.market_entry
        short=self.app.simple
        width=end-x-146
        c.rect(x,y-20,width,40,10,P.PANEL,P.ACCENT if focus else P.LINE)
        c.icon(x+20,y,'search',P.DIM,17)
        c.hit(x,y-20,width,40,'market-find',self.market_focus,'搜索当前推荐清单 · Ctrl + F')
        if self.keywords.get() or focus:
            self.market_entry.configure(bg=P.PANEL,fg=P.MAIN,insertbackground=P.ACCENT,
                                        selectbackground=P.ACCENT,selectforeground=P.INK)
            self.market_entry.place(x=x+40,y=y-13,width=width-82,height=26)
        else:
            self.market_entry.place_forget()
            c.label(x+40,y,'搜索模型或用途，如「角色扮演」「中文情绪」「千问」',13,P.DIM,limit=width-100)
            c.label(x+width-15,y,'Ctrl F',12,P.DIM,anchor='e')
        if self.keywords.get():c.button(x+width-37,y-16,32,32,'market-clear',self.clear_search,'close',tip='清空搜索')
        if short:
            self.btn(c,end-132,y-18,132,'advanced',self.toggle_market,'edit','收起选项' if self.market_more else '高级选项','tint' if self.market_more else '')
        else:self.btn(c,end-132,y-18,132,'reset-market',self.reset_market,'restart','重置筛选')

    def reset_market(self):
        self.focus_kind=None
        self.judge_family=None
        self.gh_scope='all'
        self.fit_view='all'
        self.install_only=False
        self.facets_open=False
        self.market_facets={}
        self.clear_search()

    def simple_title(self,c,x,end):
        c.label(x,31,'模型',25,P.MAIN,True)
        c.label(x,62,'选一个版本就够了，点卡片看硬件要求' if self.screen=='market' else '可直接导入已有模型，或使用场景向导',13,P.SUB)
        self.app.guide.button(c,end,35)
        self.btn(c,end-233,17,131,'dl-center',partial(self.go,'tools'),'down','下载中心','tint')
        y=80
        c.rect(x,y+41,end-x,1,0,P.LINE)
        lite.tabs(c,x,y,[('mine','我的模型','stack',partial(self.app.select_cat,self.host.ALL),False),
                 ('market','推荐模型','cube',partial(self.go,'market'),self.screen=='market'),
                 ('home','添加模型','plus',partial(self.go,'home'),self.screen=='home')])
        if end-x>590:self.btn(c,end-152,y+1,152,'quick-agent',partial(self.go,'starter','scene'),'start','场景向导','tint','轻量模型与 AstrBot 接入指引')
        if self.screen=='market':self.market_bar(c,x,end)

    def basic_home(self,c,x,y,w):
        c.rect(x,y,w,150,15,P.PANEL,P.LINE)
        c.rect(x+23,y+23,44,44,12,P.TINT)
        c.icon(x+45,y+45,'folder',P.ACCENT,23)
        c.label(x+85,y+33,'导入已下载的模型',18,P.MAIN,True)
        c.label(x+85,y+59,'拖入 ZIP、GGUF 或完整目录，林枢会自动识别用途。',13,P.SUB)
        self.btn(c,x+85,y+91,128,'files',self.files,'plus','选择文件','blue')
        self.btn(c,x+225,y+91,128,'folder',self.folder,'folder','选择目录')
        y+=167
        for j,(ic,title,hint,action,key,fn) in enumerate([
            ('cube','还没有模型？','按用途、大小和电脑配置挑选。','浏览推荐','recommend',partial(self.go,'market')),
            ('link','连接已有服务','连接本机 Ollama 或 OpenAI 兼容接口。','连接服务','external',partial(self.go,'connect'))]):
            cy=y+102*j
            c.rect(x,cy,w,88,14,P.PANEL,P.LINE)
            c.icon(x+44,cy+44,ic,P.ACCENT,22)
            c.label(x+85,cy+31,title,16,P.MAIN,True)
            c.label(x+85,cy+58,hint,13,P.SUB,limit=w-272)
            self.btn(c,x+w-150,cy+26,128,key,fn,None,action,'tint')

    def web_search(self):
        self.menu([(url,name) for name,url in market_index.online(self.keywords.get())],partial(open_url,self.app))
    def art_row(self,c,x,y,w,v,t):
        k=v['key']
        c.rect(x,y,w,109,13,P.PANEL,P.LINE)
        self.glyph(c,x+17,y+18,v['kind'])
        c.label(x+75,y+26,v['name'],16,P.MAIN,True,limit=w-342)
        c.label(x+75,y+53,'绘画  ·  '+r.human(v['size'])+'  ·  '+v['model_date']+'  ·  '+v['license'],13,P.SUB,limit=w-234)
        status='已实测' if k=='sd15' else '实验性'
        c.label(x+75,y+80,status+'  ·  '+v['description']+f"  ·  建议 {v['vram']} GB 显存",13,P.SUB,limit=w-230)
        c.label(x+w-165,y+26,t.label,13,P.SUN if t.level else P.GREEN,True,'e')
        self.btn(c,x+w-143,y+14,124,'paint-'+k,partial(self.app.open_drawing,k),'photo','进入绘画','blue')
        self.btn(c,x+w-143,y+58,124,'origin-'+k,partial(art_routes.source_menu,self,v),'down','选下载源',
                 tip='选好来源后进入绘画页，确认后才开始安装。也可查看原模型和许可。')
    def reference(self,c,x,y,w,v,j):
        c.rect(x,y,w,109,13,P.PANEL,P.LINE)
        self.glyph(c,x+17,y+18,v['kind'])
        c.label(x+76,y+27,v['name'],16,P.MAIN,True,limit=w-247)
        if v.get('special')=='云端 API':
            c.label(x+76,y+53,'云端 API   ·   需单独申请密钥，按平台计费',13,P.SUB,limit=w-240)
            c.label(x+76,y+80,'查看官方用法，不下载模型，也不会发送聊天内容。',13,P.SUN,limit=w-232)
            self.btn(c,x+w-150,y+35,128,'official'+str(j),partial(open_url,self.app,finder.KIMI_DOC),'link','官方说明','tint','打开 Kimi 开放平台文档')
            return y+122
        c.label(x+76,y+53,v['family']+'   ·   原仓创建 '+v['model_date'],13,P.SUB)
        note=v.get('description') or ('需 '+v['special']+' 专用环境')
        if v.get('resource_plan'):
            def open_plan():
                page=self.app.open_drawing()
                if page and not page.busy:
                    page.shelf.library.open_plan(*v['resource_plan'])
            c.label(x+76,y+80,note,13,P.SUB,limit=w-232)
            self.btn(c,x+w-150,y+35,128,'official'+str(j),open_plan,'stack','配套配置','tint',
                     '查看所需权重、节点与外部 ComfyUI 环境')
            return y+122
        note+=' · 仅提供模型页，不含一键安装'
        c.label(x+76,y+80,note,13,P.SUN,limit=w-195)
        self.btn(c,x+w-150,y+(12 if v.get('previous') else 35),128,'official'+str(j),
                 partial(art_routes.reference_menu,self,v),'link','查看来源 ▾','tint','选择模型介绍页，不会自动安装。')
        if v.get('previous'):
            self.btn(c,x+w-150,y+60,128,'past'+str(j),partial(open_url,self.app,'https://huggingface.co/'+v['previous']),'link','历史版 1017')
        return y+122

    def pick_node(self,k,keep_filters=False):
        if self.busy:return
        if k!=self.nodes.choice and not keep_filters:self.clear_facets()
        try:self.nodes.choose(k)
        except OSError:self.app.toast('节点偏好未能写入，本次会话仍有效。','error')
        self.fit_open=None
        self.gh_scope='all'
        self.error=self.lib.error
        self.canvas._wheel.reset()
        self.canvas.offset=0
        self.nodes.start(self.app)
        self.canvas.schedule()

    def retest(self):
        self.nodes.start(self.app,True)
        self.canvas.schedule()

    def node_row(self,c,x,y,w):
        n=self.nodes
        end=x+w
        c.label(x,y+17,'下载节点',17,P.MAIN,True)
        c.label(x+90,y+18,'首包延迟越低，响应越快  ·  不代表下载速度',13,P.SUB)
        self.btn(c,end-108,y,108,'retest',None if n.testing else self.retest,'restart',
                 '测速中' if n.testing else '重新测速','tint','并行测试 4 个节点，每个节点仅读取 64 字节')
        y+=46
        gap=10 if w>850 else 7
        best=next((k for k in n.order() if isinstance(n.results.get(k),int)),None)
        for j,(k,name) in enumerate(dn.LABEL.items()):
            left=x+(w+gap)*j//5
            width=x+(w+gap)*(j+1)//5-gap-left
            active=n.choice==k
            hot=c.active=='node-'+k
            fg=P.ACCENT if active else P.MAIN
            c.rect(left,y,width,72,12,P.TINT if active else P.HOVER if hot else P.PANEL,P.ACCENT if active else P.ACCENT_EDGE if hot else P.LINE)
            inset=15 if width>=167 else 10
            a=left+inset
            c.label(a,y+21,name,14 if width>157 else 13,fg,True)
            if active:
                c.rect(left+width-inset-16,y+13,16,16,8,P.ACCENT)
                c.icon(left+width-inset-8,y+21,'check',P.INK,12)
            if k=='auto':
                msg='测速中' if n.testing else '按可用性切换' if not best else '优先 '+{'ms':'魔搭','hf':'HF 原站','mirror':'HF-Mirror','gh':'GitHub'}[best]
                c.icon(a+8,y+49,'pulse',P.ACCENT,17)
                c.label(a+23,y+49,msg,12,P.ACCENT,limit=width-2*inset-20)
            else:
                v=n.results.get(k)
                if isinstance(v,int):
                    msg=str(v)+' ms'
                    level=3 if v<=500 else 2 if v<=1300 else 1
                    col=P.GREEN if level==3 else P.SUN if level==2 else P.ORANGE
                else:
                    msg=v or ('测速中' if n.testing else '未检测')
                    col=P.RED if v else P.DIM
                    level=0
                for bar in range(3):
                    bh=5+bar*4
                    c.rect(a+bar*5,y+55-bh,3,bh,1,col if bar<level else P.EDGE)
                c.label(a+22,y+49,msg,13,col,True)
                if k==best and not n.testing and width>=167:c.label(left+width-inset,y+49,'最低',12,P.GREEN,False,'e')
            c.hit(left,y,width,72,'node-'+k,partial(self.pick_node,k),dn.HINT[k]+('   '+dn.DOMAINS[k] if k in dn.DOMAINS else ''))
        return y+86

    def sync_fit(self):
        pool=self.app.manager.pool
        profile=pool.policy.profile if pool and pool.policy.data['profile']!='off' else 'off'
        self.fit_data=mf.resources(self.lib,accel.read_mode(self.host.MODEL_ROOT),profile,self.fit_cpu)

    def scan_machine(self):
        if self.fit_busy:return
        self.fit_busy=True
        self.refresh_space()
        self.sync_fit()
        self.canvas.schedule()
        q=queue.SimpleQueue()
        root,personal=self.host.MODEL_ROOT,self.host.PERSONAL
        def worker():
            try:q.put(accel.snapshot(root,personal))
            except Exception as ex:q.put(dict(why='硬件检测不完整：'+str(ex)[:90],failed=True))
        def poll():
            if not self.alive:return
            try:self.fit_cpu=q.get_nowait()
            except queue.Empty:self.after(90,poll);return
            self.fit_busy=False
            self.fit_time=time.monotonic()
            self.sync_fit()
            if self.screen=='starter' and self.wizard.agent.tab=='scene' and not self.busy:
                self.wizard.agent.scenes.refresh();self.paint()
            if self.tools.prompt:self.canvas.schedule()
            if self.screen=='market' and not self.busy:
                self.canvas.pressed=None
                self.canvas.active=None
                self.hide_hint()
                self.canvas.schedule()
        threading.Thread(target=worker,daemon=True,name='catalog-hardware').start()
        self.after(80,poll)

    def sort_market(self,view):
        self.fit_view=view
        self.fit_open=None
        self.canvas._wheel.reset()
        self.canvas.offset=0
        self.canvas.active=None
        self.canvas.schedule()

    def expand_fit(self,repo):
        self.fit_open=None if self.fit_open==repo else repo
        self.canvas._wheel.reset()
        self.canvas.schedule()

    def machine_row(self,c,x,y,w):
        d=self.fit_data
        gpu=d.get('gpu')
        end=x+w
        c.rect(x,y,w,100,13,P.PANEL,P.LINE)
        c.icon(x+28,y+25,'chip',P.ACCENT,20)
        c.label(x+49,y+25,'本机评估',14,P.MAIN,True)
        cpu=str(d.get('cores','—'))+' 核'
        if w>=950:cpu+=' '+str(d.get('threads') or '—')+' 线程'
        vram=('空闲显存 '+mf.gb(gpu['free'])) if gpu else '未检测到兼容 GPU'
        if d['mode']=='cpu':vram='仅 CPU'
        overview=cpu+'   ·   可用内存 '+mf.gb(d.get('available'))+'   ·   '+vram
        if w>930:overview+='   ·   '+{'eco':'轻量','balanced':'均衡','fast':'性能','off':'直连'}.get(d['profile'],'自动')+'档'
        if self.fit_busy:overview='正在检测处理器、可用内存和显存…'
        elif d.get('failed'):overview='部分硬件信息不可用，建议重新检测'
        c.label(x+137,y+25,overview,13,P.SUB,limit=w-285)
        hint=(d.get('cpu') or 'CPU 未识别')+'  /  内存 '+mf.gb(d.get('ram'))+'\n'+(gpu['name']+'  /  显存 '+mf.gb(gpu['total']) if gpu else d.get('why',''))+'\n按当前资源估算单模型运行条件，实际占用随任务变化。'
        c.hit(x+10,y+4,w-154,41,'hw-info',None,hint)
        self.btn(c,end-123,y+7,108,'fit-refresh',None if self.fit_busy else self.scan_machine,'restart','检测中' if self.fit_busy else '重新检测','tint')
        c.rect(x+15,y+49,w-30,1,0,P.LINE)
        c.icon(x+28,y+74,'folder',P.ACCENT,20)
        c.label(x+49,y+74,'模型目录',14,P.MAIN,True)
        c.label(x+137,y+74,'可用 '+mf.gb(d.get('store')),13,P.SUB)
        c.label(x+270,y+74,str(self.lib.store),12,P.DIM,face=MONO,limit=w-419)
        c.hit(x+270,y+55,w-419,39,'show-path',None,str(self.lib.store))
        self.btn(c,end-123,y+56,108,'storage',self.set_store,'edit','更换目录')
        return y+113

    def clear_facets(self):
        self.facets_open=False
        self.market_facets.clear()

    def remove_conditions(self):
        self.clear_facets()
        self.sort_market(self.fit_view)

    def toggle_install(self):
        self.install_only=not self.install_only
        self.gh_scope='all'
        self.sort_market(self.fit_view)

    def toggle_facets(self):
        self.facets_open=not self.facets_open
        # Leave the open controls and the first results in view on small screens.
        c=self.canvas
        if self.facets_open:
            toolbar=market_controls.Toolbar(self,c.w-2*self.pad,self.market_index.select(self))
            top=next(t[1] for t in c.targets if t[4]=='market-facets')
            c.offset+=max(0,min(top-8,top+toolbar.height+122-c.h))
        c._wheel.reset()
        c.active=None
        c.schedule()

    def set_facet(self,key,value):
        if key not in finder.FACETS:return
        if value=='全部':self.market_facets.pop(key,None)
        elif value in dict(self.market_index.select(self).options).get(key,()):
            self.market_facets[key]=value
        else:return
        self.fit_open=None
        self.canvas._wheel.reset()
        self.canvas.active=None
        self.canvas.schedule()

    def versions(self,v,group):
        key=v['repo'].partition('#')[0]
        def choose(repo):
            self.market_index.picks[key]=repo
            self.fit_open=None
            self.canvas.active=None
            self.canvas.schedule()
        items=[]
        for other,fit,_ in group:
            title={'3 位':'更省内存','4 位':'均衡','5 位':'更精细','8 位':'高精度'}.get(finder.file_traits(other)[1],'')
            picked='✓  ' if other['repo']==v['repo'] else ''
            state='已收录' if other['repo'] in self.market_index.result.installed else fit.label
            items.append((other['repo'],picked+title+' · '+other['name'].split()[-1]+' · '+r.human(other['size'])+' · '+state))
        self.menu(items,choose)

    def model_row(self,c,x,y,w,v,t,primary,j,gh,existing):
        end=x+w
        expanded=self.fit_open==v['repo']
        h=179 if expanded else 109
        key='explain-'+str(j)
        hot=c.active==key
        c.rect(x,y,w,h,13,P.PANEL,P.ACCENT_EDGE if hot or expanded else P.LINE)
        self.glyph(c,x+17,y+18,v['kind'])
        pending=not self.fit_time
        tag='检测中' if pending else '优先推荐' if primary and self.fit_view!='all' else t.label
        color='BLUE' if pending else 'ORANGE' if t.level==1 else 'RED' if t.level else 'GREEN'
        c.rect(x+74,y+15,71,24,7,getattr(P,color+'_BG'))
        c.label(x+109,y+27,tag,12,getattr(P,color),True,'center')
        slim=self.app.simple and not self.market_more and not gh
        variants=self.market_index.variants.get(v['repo'].partition('#')[0]) if slim else None
        compact=slim and v['kind']==r.CHAT
        c.label(x+156,y+27,v['name'],15 if w<920 else 16,P.MAIN,True,limit=w-(413 if variants else 300 if slim else 470))
        details=v['family']+'   ·   '+r.human(v['size'])+'   ·   原仓创建 '+v['model_date']+('   ·   '+v['license'] if w>846 else '')
        if compact or variants:
            details=v['family']+'   ·   下载 '+r.human(v['size'])+'   ·   '+v['license']
        if slim and v.get('judge_mode'):
            details=v['family']+'   ·   下载 '+r.human(v['size'])+'   ·   '+('自己填选项' if v['judge_mode']=='choice' else '直接输入一句话')
        elif v.get('judge_mode'):
            details=details.replace('   ·   原仓创建','   ·   '+('自定义选项' if v['judge_mode']=='choice' else '固定标签')+'   ·  ')
        c.label(x+75,y+53,details,13,P.SUB,limit=w-(335 if compact or variants else 220 if slim else 395))
        note='等待检测结果' if pending else t.route+'   ·   '+(t.reason if t.level or v['kind'] in (r.TTS,r.ASR) else '预计运行占用 '+mf.gb(t.need))
        bundle=v['kind']==r.CHAT and not gh and w>=590
        if not pending and not t.level and v['repo'] in finder.TIPS:
            note=finder.TIPS[v['repo']]
        if variants:
            self.btn(c,end-248,y+15,108,'versions'+str(j),partial(self.versions,v,variants),None,str(len(variants))+' 个版本 ▾','tint','只选一个即可。4 位均衡，3 位省内存。')
        if compact:
            from beginner import open_setup
            self.btn(c,end-129,y+15,110,'bundle-'+str(j),partial(open_setup,self,v),None,'补配功能' if existing else '一键配置','blue','默认只装聊天，可选知识库、语音和意图判断')
            if not existing:
                self.btn(c,end-129,y+60,110,'get'+str(j),partial(self.source_menu,v),None,'下载 ▾',tip='选择来源，加入下载中心，按下载设置安装')
        elif bundle:
            from beginner import open_setup
            self.btn(c,end-248,y+60,108,'bundle-'+str(j),partial(open_setup,self,v),None,'一键配置','tint',
                     '只装聊天，或选配知识库、语音和意图分类')
        c.label(x+75,y+81,note,13,getattr(P,color) if t.level and not pending else P.SUB,limit=w-(392 if gh else 335 if bundle else 240))
        c.hit(x+12,y+10,w-(270 if compact or variants or slim and bundle else 155 if slim else 328),81,key,partial(self.expand_fit,v['repo']),v['name']+'\n'+v['repo']+'\n点击查看硬件评估依据')
        if not compact:self.btn(c,end-129,y+60,110,'basis'+str(j),partial(self.expand_fit,v['repo']),'up' if expanded else 'down','收起依据' if expanded else '评估依据')
        if expanded:
            c.rect(x+18,y+104,w-36,1,0,P.LINE)
            c.label(x+24,y+125,t.memory,12 if w<900 else 13,P.SUB,limit=w-44)
            c.label(x+24,y+151,t.disk,13,P.SUB,limit=w-44)
            c.hit(x+18,y+107,w-36,62,'explain-details'+str(j),None,t.memory+'\n'+t.disk)
        direct=dn.supports(v,'gh')
        if compact:
            if existing:c.label(end-74,y+79,'已收录',14,P.GREEN,True,'center')
            return y+h+13
        if slim:
            if existing:c.label(end-68,y+33,'已收录',14,P.GREEN,True,'center')
            else:self.btn(c,end-129,y+15,110,'get'+str(j),partial(self.source_menu,v),'download','下载 ▾','blue',
                          '选择自动优选或这款模型实际可用的下载站')
            return y+h+13
        outside=gh and not direct
        if gh and direct:
            url=dn.link(v,'gh',v['files'][0])
            self.btn(c,end-303,y+15,93,'direct'+str(j),partial(self.copy,url),'copy','复制直链',tip=url)
        else:
            self.btn(c,end-303,y+15,93,'project'+str(j),partial(open_url,self.app,v['project']),'link','引擎项目' if v.get('engine_project') else '项目页' if gh else 'GitHub',tip='GitHub 项目 · '+v['project'])
        source=dn.page(v,'hf' if outside else self.nodes.choice)
        self.btn(c,end-201,y+15,76,'site'+str(j),partial(open_url,self.app,source),'link','发布页' if gh and direct else '权重页' if outside else '来源',tip='权重来源 · '+source)
        if gh:
            c.label(end-147,y+78,'仅项目 · 权重在外站' if outside else 'GitHub Releases',12,P.SUB if outside else P.GREEN,anchor='e')
        if existing:c.label(end-61,y+33,'已收录',14,P.GREEN,True,'center')
        else:
            self.btn(c,end-112,y+15,94,'get'+str(j),partial(self.source_menu,v),'down','选来源','blue',
                     '选择自动优选或这款模型实际可用的下载站')
        return y+h+13

    def source_menu(self,recipe):
        choices=[('auto','自动优选 · 测速排序，失败时换源')]
        for node in self.nodes.order(recipe):
            result=self.nodes.results.get(node)
            latency=(str(result)+' ms' if type(result) is int else str(result) if result else '未测速')
            spec=recipe.get('source_files',{}).get(node,{})
            version=spec.get('rev') or ('master' if node=='ms' else recipe.get('rev',''))
            if node=='gh':version=recipe['github'].rstrip('/').rsplit('/',1)[-1]
            choices.append((node,dn.LABEL[node]+' · '+latency+' · '+version[:12]))
        self.menu(choices,partial(self.download,recipe))

    def choose_scope(self,scope):
        self.gh_scope=scope
        self.sort_market(self.fit_view)

    def choose_family(self,family):
        self.clear_facets()
        self.judge_family=family
        self.gh_scope='all'
        self.sort_market(self.fit_view)

    def filters(self,c,x,y,w,gh,counts):
        end=x+w
        beginner=self.app.simple and not self.market_more
        opts=([('全部',None), *[(name,name) for name in ('对话与编程','检索与排序','判断与分类','语音','绘图')]]
              if beginner else [('全部',None),('对话',r.CHAT),('语义检索',r.EMBED),('结果重排',r.RANK),('路由判断',r.JUDGE),('语音合成',r.TTS),('语音识别',r.ASR),('代码编程','代码编程'),('推理问答','推理问答'),('文本翻译','文本翻译'),('绘画',r.IMAGE)])
        cols=len(opts) if w>=840 else 6
        step=min(94,w//cols) if cols==len(opts) else w//cols
        for j,(title,kind) in enumerate(opts):
            selected=finder.group_for(self.focus_kind) if beginner else self.focus_kind
            on=selected==kind or (not beginner and selected in finder.MARKET_GROUPS and finder.group_for(kind)==selected)
            c.button(x+step*(j%cols),y+40*(j//cols),step-5,33,'filter'+str(j),partial(self.go,'market',kind),None,title,
                     bg=P.TINT if on else P.PANEL,col=P.ACCENT if on else P.SUB,bold=on)
        if w-step*cols>110:c.label(end,y+16,dn.LABEL[self.nodes.choice] if self.app.simple and not self.market_more else '按用途筛选',13,P.SUB,anchor='e')
        y+=46+40*(cols<len(opts))
        if self.focus_kind in (r.JUDGE,'判断与分类'):
            local='laya' in self.app.specs and bool(self.app.specs['laya'].command)
            step=min(98,(w-132*local)//6)
            for j,kind in enumerate((None,*finder.JUDGE_FAMILIES)):
                on=self.judge_family==kind
                c.button(x+step*j,y,step-4,31,'purpose'+str(j),partial(self.choose_family,kind),None,kind or '全部判断',
                         bg=P.TINT if on else None,col=P.ACCENT if on else P.SUB,bold=on,sz=12,
                         tip=finder.JUDGE_HINTS.get(kind,'浏览所有判断模型'))
            if local:c.button(end-128,y,128,31,'local-laya',partial(self.app.open_lab,'laya'),'play','体验本机 Laya',
                              bg=P.PANEL,edge=P.LINE,col=P.ACCENT,sz=12)
            y+=44
        if gh and not self.install_only:
            total,direct=counts
            for j,(key,name,count) in enumerate([('all','全部',total),('direct','GitHub 直下',direct),('project','仅项目页',total-direct)]):
                on=self.gh_scope==key
                left=x+[0,99,246][j]
                c.button(left,y,[90,138,120][j],32,'scope-'+key,partial(self.choose_scope,key),None,name+'  '+str(count),
                         bg=P.TINT if on else P.PANEL,edge=P.ACCENT_EDGE if on else P.LINE,
                         col=P.ACCENT if on else P.SUB,bold=on)
            msg='直链来自第三方 Releases，下载后校验' if direct else '此分类没有直链，请从「选来源」选择权重'
            if self.gh_scope=='project':msg='项目页不含直链，权重需从其他来源下载'
            c.label(end,y+16,msg,12,P.SUB,anchor='e',limit=w-380)
            y+=44
        return y+3

    def download(self,recipe,override=None,*,link=False):
        import local_resources,downloads
        if self.busy:return
        def checked(found):
            if link and (not self.tools.prompt or self.tools.selected is not recipe or override!=self.tools.route):return
            if recipe['repo'] not in found:
                if link:return self.scan(recipe=dict(recipe,_nodes=[override]))
                return self.confirm_download(recipe,override)
            path,key=found[recipe['repo']]
            if link:self.tools.dismiss()
            if key and key in self.lib.entries:
                self.detail(key)
                return self.app.toast('模型库已有相同文件，不用再下载。')
            if not messagebox.askokcancel('找到相同模型',recipe['name']+'\n\n'+str(path)+
                    '\n\n内容校验一致，无需下载。打开导入预览？原文件会留在原处。',parent=self.app):return
            self.go('home')
            def preview(token,report):
                items,stage,reasons=self.lib.preview([path],self.app.specs,token,report)
                if len(items)!=1 or items[0].get('engine')!='gguf':raise ValueError('文件结构有变化，请从模型库手动导入。')
                downloads.pinned(path,recipe['files'][0],token,tick=lambda n:report('复核已有模型',n,recipe['size']))
                item=items[0]
                item.update(kind=recipe['kind'],repo=recipe['repo'],revision=recipe.get('rev',''),name=recipe['name'],copy=False)
                if recipe.get('context'):item['catalog_ctx']=recipe['context']
                return items,stage,reasons
            def done(result):
                self.items,self.stage,self.reason=result
                self.go('preview')
            self.run('准备已有模型',preview,done)
        local_resources.preflight(self,[recipe],checked)

    def confirm_download(self,recipe,override=None):
        self.refresh_space()
        self.sync_fit()
        self.canvas.schedule()
        if self.free<recipe['size']+100*r.SIZE:return self.app.toast('剩余空间不足，请更换存储位置。','error')
        if override is not None and override!='auto' and (
                override not in dn.DOMAINS or not dn.supports(recipe,override)):
            return
        if override is None and not dn.supports(recipe,self.nodes.choice):
            return self.source_menu(recipe)
        routes=(self.nodes.order(recipe) if override=='auto' else [override] if override is not None
                else self.nodes.routes(recipe))
        first=routes[0]
        detail='下载节点：'+dn.LABEL[first]+('（自动优选，失败时换源）' if len(routes)>1 else '（固定）')
        if override and override!='auto':detail+='\n仅本次使用该来源，不改变全局偏好。'
        elif override=='auto':detail='下载节点：自动优选\n按这款模型的可用来源和测速结果排序，失败时切换已登记来源。'
        if first!='gh':
            source=recipe.get('source_files',{}).get(first,{})
            repo=source.get('repo',recipe['repo']).partition('#')[0]
            rev=source.get('rev',('master' if first=='ms' else recipe['rev']))
            detail+='\n仓库版本：'+repo+' @ '+rev
        if recipe.get('judge_mode'):
            if recipe.get('runtime')=='emotion':
                detail+='\n平淡、关切、开心、愤怒、悲伤、疑问、惊奇、厌恶\nPyTorch · 仅 CPU · 固定标签'
            else:
                detail+='\n'+finder.JUDGE_HINTS[recipe['family']]
                detail+='\nONNX · 仅 CPU · '+('自定义选项' if recipe['judge_mode']=='choice' else '固定标签')
        if first=='gh':detail+='\nGitHub Releases · '+recipe['github'].split('github.com/')[1].split('/releases/')[0]
        msg=recipe['name']+'\n'+'\n'+detail+'\n'+recipe['license']+'　·　'+r.human(recipe['size'])+'\n\n下载至 '+str(self.lib.store)+'\n文件校验通过后再选择安装方式。'
        t=mf.evaluate(recipe,self.fit_data)
        status='仍在检测，请稍后复核条件' if not self.fit_time else t.label+' · '+t.route+' · '+t.reason
        msg+='\n\n'+status+'\n'+t.memory+'\n'+t.disk
        if self.app.transfers.auto:msg=msg.replace('文件校验通过后再选择安装方式。','已启用自动安装；校验后会在后台安装、测试并按需下载独立运行环境。')
        if messagebox.askokcancel('确认下载',msg,parent=self.app):
            self.scan(recipe=dict(recipe,_nodes=routes))

    def dashboard(self):
        self.app.select_cat(self.host.ALL)
    def copy(self,s):
        self.clipboard_clear()
        self.clipboard_append(s)
        self.app.toast('已复制')

    def btn(self,c,x,y,w,key,fn,ic,title,style='',tip=''):
        strong=style=='blue'
        c.button(x,y,w,36,key,fn,ic,title,tip=tip,n=16,bold=strong,
            bg=P.ACCENT if strong else P.TINT if style else P.PANEL,
            hover=P.ACTIVE if strong else P.TINT_HOVER if style else P.HOVER,
            edge=None if style else P.EDGE,col=P.INK if strong else P.ACCENT if style else P.MAIN)
    def glyph(self,c,x,y,kind):
        _,ic,_,cl=TASKS[kind]
        c.rect(x,y,42,42,12,getattr(P,cl+'_BG',P.NEUTRAL))
        c.icon(x+21,y+21,ic,getattr(P,cl),23)
    def header(self,c):
        x=self.pad
        end=c.w-x
        if self.screen!='market' or self.busy:self.market_entry.place_forget()
        if self.app.simple and not self.busy and self.screen in ('market','home'):
            return self.simple_title(c,x,end)
        mid=36 if c.h>110 else 30
        name=dict(tools='下载与管理',home='模型中心' if self.app.specs else '模型库',market='推荐模型',env='运行环境',connect='连接已有服务',
                  starter='一键配置 · Agent 接入',preview='确认导入',detail='模型详情',results='导入结果')[self.screen]
        guided=self.screen=='starter' and self.wizard.agent.guided
        if guided:name='AstrBot 知识库'
        task=self.busy and self.screen!='connect'
        c.label(x,mid,'下载与安装' if task else name,25,P.MAIN,True)
        if task:
            self.app.guide.button(c,end,mid)
            c.label(x,c.h-25,'可以离开这个页面。点侧栏的「下载中心」回来查看进度。',13,P.SUB,limit=end-x)
            return
        self.app.guide.button(c,end,mid)
        if self.app.specs and self.screen in ('home','results','detail'):
            self.btn(c,end-226,mid-18,126,'dashboard',self.dashboard,'grid','模型控制台','blue')
        elif self.screen!='home':self.btn(c,end-222,mid-18,122,'return',self.back,'back',('上一步' if self.wizard.agent.preview else '快速开始') if guided else '返回中心')
        elif self.screen=='home':self.btn(c,end-213,mid-18,113,'head-import',self.files,'plus','导入模型','blue')
        if self.screen in ('home','market') and end-x>=625:
            self.btn(c,end-369,mid-18,132,'quick-agent',partial(self.go,'starter','scene'),'start','场景向导','tint','轻量模型与 AstrBot 接入指引')
        if self.screen in ('home','market'):
            if end-x>=625:self.btn(c,end-499,mid-18,119,'dl-center',partial(self.go,'tools'),'down','下载中心','tint')
            else:self.btn(c,x+114,mid-18,75,'dl-center',partial(self.go,'tools'),None,'下载')
        if self.screen=='tools':
            self.tools.tabs(c,x,c.h-44,end-x)
        elif self.screen=='starter':
            self.wizard.agent.tabs(c,x,c.h-44,end-x)
        elif self.screen=='preview':
            n=sum(bool(it.get('selected')) for it in self.items)
            supported=sum(bool(it.get('selected') and r.mode(it)) for it in self.items)
            c.label(x,c.h-27,f'已选 {n} 项　·　可配置 {supported} 项　·　仅收录 {n-supported} 项',13,P.SUB)
            self.btn(c,end-260,c.h-45,112,'save',partial(self.install,False),'folder','直接入库')
            if supported:self.btn(c,end-136,c.h-45,136,'test',self.install,'play','安装并测试','blue')
        elif self.screen in ('detail','results'):
            c.label(x,c.h-28,'只移除登记，不删除原始文件。' if self.screen=='detail' else '测试服务会自动释放；需要持续运行时，请在控制台点击启动。',13,P.SUB)
        elif self.app.specs:
            for i,(k,title,ic) in enumerate(TABS):
                on=k==self.screen
                c.button(x+119*i,c.h-46-57*(self.screen=='market'),111,36,k,partial(self.go,k),ic,title,
                     bg=P.TINT if on else P.BASE,hover=P.TINT_HOVER if on else P.HOVER,
                     col=P.ACCENT if on else P.SUB,bold=on,n=16)
        if self.screen=='market':self.market_bar(c,x,end)
        c.rect(x,c.h-1,end-x,1,0,P.LINE)
    def store_row(self,c,x,y,w):
        c.rect(x,y,w,69,12,P.PANEL,P.LINE)
        c.icon(x+30,y+34,'folder',P.ACCENT,21)
        c.label(x+52,y+22,'模型存储位置',14,P.MAIN,True)
        c.label(x+170,y+22,'可用 '+r.human(self.free) if self.free else '请确认磁盘可用',12,P.SUB)
        c.label(x+52,y+46,str(self.lib.store),13,P.SUB,face=MONO,limit=w-195)
        self.btn(c,x+w-124,y+16,107,'storage',self.set_store,'edit','更换目录')
        return y+84
    def hero_image(self,w,h):
        tag=(w,h,P.key)
        if not self.banner or self.banner[0]!=tag:
            a=self.app._art
            b=a.crop((a.width-2050,0,a.width,a.height))
            b=ImageOps.fit(b,(w,h),method=Image.Resampling.BILINEAR,centering=(.87,.5))
            b=themes.landscape(b,P.key,True)
            grad=Image.new('L',(w,1))
            grad.putdata([int(255*min(1,max(0,(i/w-.27)/.46))) for i in range(w)])
            b=Image.composite(b,Image.new('RGB',(w,h),P.HERO),grad.resize((w,h)))
            mask=Image.new('L',(2*w,2*h))
            ImageDraw.Draw(mask).rounded_rectangle((0,0,w*2-1,h*2-1),32,fill=255)
            b.putalpha(mask.resize((w,h),Image.Resampling.LANCZOS))
            self.banner=(tag,b)
        return self.banner[1]
    def render(self,c):
        x=self.pad
        w=c.w-2*x
        end=x+w
        if w<280:return
        screen=self.screen
        if self.busy and screen!='connect':
            import task_center
            c.extent(task_center.height(self.tools),min(c.h,400))
            task_center.draw(self.tools,c,x,17-c.offset,w)
            c.scrollbar(5,16,32,3)
            return
        errors=self.error or ('；'.join(self.reason) if screen=='preview' else '')
        if screen=='connect':errors=self.lib.error
        market_height=0
        if screen=='market':
            node=self.nodes.choice
            gh=node=='gh'
            slim=self.app.simple and not self.market_more
            query=self.keywords.get().strip()
            result=self.market_index.select(self)
            candidates,counts=result.rows,result.counts
            total_models=result.total
            toolbar=market_controls.Toolbar(self,w,result)
            secondary=(self.focus_kind in (r.JUDGE,'判断与分类') or bool(toolbar.purposes))
            market_height=(76+245*(not slim)+44*(gh and not self.install_only)+44*secondary+
                           40*(not slim and w<840)+toolbar.height+max(118,result.height(self.fit_open)))
        short=c.h<660
        hero_h=164 if short else 206
        card_h=114 if short else 139
        card_cols=6 if w>=720 else 3
        if card_cols==3:card_h=88
        heights={'tools':self.tools.height() if screen=='tools' else 0,'starter':self.wizard.agent.height() if screen=='starter' else 881,'home':395 if self.app.simple else hero_h+(card_h+12)*(6//card_cols)+255,'market':market_height,'env':784,
                 'connect':285+46*(w<656)+len(self.remote)*90,'detail':450,'results':50+len(getattr(self,'outcomes',[]))*112,
                 'preview':129+len(self.items)*155}
        total=heights[screen]+(69 if errors else 0)
        lo,hi=c.extent(total,min(530,c.h))
        y=17-c.offset
        if errors:
            c.rect(x,y,w,55,10,P.SUN_BG)
            c.icon(x+24,y+28,'shield',P.SUN,19)
            c.label(x+44,y+28,errors.replace('\n',' '),13,P.SUN,limit=w-155)
            if screen!='connect':c.button(end-102,y+10,90,34,'error',lambda:messagebox.showinfo('详细信息',errors,parent=self.app),'log','详情',col=P.SUN)
            y+=69
        if screen=='tools':self.tools.draw(c,x,y,w)
        elif screen=='starter':self.wizard.agent.draw(c,x,y,w)
        elif screen=='home' and self.app.simple:
            self.basic_home(c,x,y,w)
        elif screen=='home':
            c.pic(x,y,self.hero_image(w,hero_h),'nw')
            self.app.guide.hint_card(c,end,y+16)
            cy=y+hero_h//2
            c.label(x+32,cy-43,'从第一个模型开始' if not self.app.specs else '添加本地模型',26,P.MAIN,True)
            c.label(x+32,cy-4,'按用途挑选模型，或直接导入已经下载的文件。',14,P.SUB)
            self.btn(c,x+32,cy+25,146,'recommend',partial(self.go,'market'),'stack','浏览推荐模型','blue')
            self.btn(c,x+190,cy+25,134,'external',partial(self.go,'connect'),'link','连接已有服务')
            y+=hero_h+17
            c.label(x,y+18,'你想用模型做什么？',18,P.MAIN,True)
            c.label(end,y+18,'按用途查看推荐',13,P.DIM,False,'e')
            y+=48
            for i,k in enumerate((r.CHAT,r.EMBED,r.RANK,r.JUDGE,r.TTS,r.ASR)):
                row,j=divmod(i,card_cols)
                top=y+row*(card_h+12)
                l=x+(w+10)*j//card_cols
                width=x+(w+10)*(j+1)//card_cols-l-10
                title,ic,info,col=TASKS[k]
                if width<154:info=('聊天与写作','文本转向量','按相关度排序','识别与分类','把文字读出来','把录音转文字')[i]
                hot=c.active==k
                c.rect(l,top,width,card_h,14,P.HOVER if hot else P.PANEL,P.ACCENT_EDGE if hot else P.LINE)
                side=card_cols==3
                self.glyph(c,l+12,top+(23 if side else 12),k)
                if not side:c.icon(l+width-21,top+31,'plus',P.ACCENT if hot else P.DIM,16)
                dx=64 if side else 13
                c.label(l+dx,top+(31 if side else card_h-43),title,15,P.MAIN,True)
                c.label(l+dx,top+(56 if side else card_h-20),info,12,P.SUB,limit=width-dx-6)
                c.hit(l,top,width,card_h,k,partial(self.go,'market',k))
            y+=(card_h+12)*(6//card_cols)+5
            c.rect(x,y,w,94,14,P.PANEL,P.ACCENT_EDGE)
            c.icon(x+35,y+47,'folder',P.ACCENT,25)
            c.label(x+61,y+32,'已经下载了模型？',16,P.MAIN,True)
            c.label(x+61,y+61,('支持拖入 ' if self.app.dnd else '请选择 ' )+'ZIP、GGUF、Safetensors 或完整目录',13,P.SUB,limit=w-348)
            self.btn(c,end-265,y+29,117,'files',self.files,'file','选择文件','blue')
            self.btn(c,end-135,y+29,116,'folder',self.folder,'folder','选择目录')
            c.hit(x,y,w-280,94,'drop',self.files)
            self.store_row(c,x,y+109,w)
        elif screen=='market':
            if not slim:y=self.node_row(c,x,y,w)
            y=self.filters(c,x,y,w,gh,counts)
            y=toolbar.draw_purposes(c,x,y)
            if not slim:y=self.machine_row(c,x,y,w)
            y=toolbar.draw(c,x,y)
            if not candidates:
                c.rect(x,y,w,100,13,P.PANEL,P.LINE)
                if not total_models and gh and counts[0] and self.gh_scope!='all':
                    c.label(x+24,y+32,'有匹配模型，但不在当前 GitHub 范围内',16,P.MAIN,True)
                    c.label(x+24,y+65,'切回全部条目，再从「选来源」选择可用权重。',13,P.SUB)
                    self.btn(c,end-150,y+32,130,'scope-reset',partial(self.choose_scope,'all'),'back','全部条目')
                elif result.other_nodes:
                    c.label(x+24,y+32,'已找到模型，当前节点没有对应权重',16,P.MAIN,True)
                    c.label(x+24,y+65,'切换至自动优选，保留当前搜索条件。',13,P.SUB)
                    self.btn(c,end-150,y+32,130,'all-nodes',partial(self.pick_node,'auto',True),'back','自动优选')
                elif not total_models and self.market_facets:
                    c.label(x+24,y+32,'没有符合这些筛选条件的模型',16,P.MAIN,True)
                    c.label(x+24,y+65,'清除高级条件，保留用途、搜索词和下载节点。',13,P.SUB,limit=w-190)
                    self.btn(c,end-150,y+32,130,'clear-conditions',self.remove_conditions,'restart','清除条件')
                elif result.hidden_refs:
                    c.label(x+24,y+32,'没有找到可直接安装的模型',16,P.MAIN,True)
                    c.label(x+24,y+65,'关闭「仅看可安装」，也查看需要手动配置的条目。',13,P.SUB,limit=w-190)
                    self.btn(c,end-150,y+32,130,'show-references',self.toggle_install,'back','显示全部')
                elif query and not total_models:
                    c.label(x+24,y+32,'没有匹配的模型',16,P.MAIN,True)
                    c.label(x+24,y+65,'尝试更短的关键词，或清除用途和搜索条件。',13,P.SUB)
                    self.btn(c,end-150,y+32,130,'reset-filters',self.reset_market,'restart','重置筛选')
                elif not total_models and gh:
                    title='此分类暂无 GitHub 直链' if self.gh_scope=='direct' else '此分类没有仅项目页条目'
                    c.label(x+24,y+32,title,16,P.MAIN,True)
                    c.label(x+24,y+65,'切回全部条目，继续浏览当前分类。',13,P.SUB)
                    self.btn(c,end-150,y+32,130,'scope-reset',partial(self.choose_scope,'all'),'back','全部条目')
                elif not total_models:
                    c.label(x+24,y+32,'该节点暂无此类权重',16,P.MAIN,True)
                    c.label(x+24,y+65,'可改用自动优选查看其他来源。',13,P.SUB)
                    self.btn(c,end-150,y+32,130,'all-nodes',partial(self.pick_node,'auto',True),'back','自动优选')
                else:
                    c.label(x+24,y+32,'当前条件下暂无匹配模型',16,P.MAIN,True)
                    c.label(x+24,y+65,'可释放资源后重新检测，或查看全部模型的评估依据。',13,P.SUB)
                    self.btn(c,end-150,y+32,130,'fit-reset',partial(self.sort_market,'all'),'back','查看全部')
            for j,top,(v,t,lead) in result.visible(y,lo,hi,self.fit_open):
                if v['kind']==r.IMAGE and t is not None:self.art_row(c,x,top,w,v,t)
                elif t is None:self.reference(c,x,top,w,v,j)
                else:self.model_row(c,x,top,w,v,t,lead,j,gh,v['repo'] in result.installed)
        elif screen=='env':
            y=self.store_row(c,x,y,w)
            c.label(x,y+22,'推理引擎',18,P.MAIN,True)
            c.label(end,y+22,'仅在需要时安装，多个模型可共用同一环境。',13,P.DIM,False,'e')
            y+=52
            for j,(k,kind,why) in enumerate([('llama',r.CHAT,'GGUF · 加速设置见「硬件评估」'),
                      ('tts',r.TTS,'CustomVoice / VoiceDesign · 独立或已有语音环境'),
                      ('asr',r.ASR,'Whisper CTranslate2 · 独立 CPU 环境'),
                      ('judge',r.JUDGE,'推荐清单内的 ONNX 分类模型 · 独立 CPU 环境'),
                      ('emotion',r.JUDGE,'Chinese-Emotion-Small · 独立 CPU 环境')]):
                ready=self.lib.engines.ready(k)
                c.rect(x,y,w,103,14,P.PANEL,P.LINE)
                self.glyph(c,x+20,y+30,kind)
                c.label(x+78,y+36,e.NAMES[k],16,P.MAIN,True)
                c.label(x+78,y+68,why,13,P.SUB,limit=w-328)
                c.label(end-148,y+51,'已就绪' if ready else '未安装',13,P.GREEN if ready else P.DIM,True,'e')
                if ready:
                    path=self.lib.engines.llama if k=='llama' else self.lib.engines.python(k)
                    self.btn(c,end-126,y+33,108,k,partial(os.startfile,str(path.parent)),'folder','位置')
                else:self.btn(c,end-126,y+33,108,k,partial(self.prepare,k),'down','安装','tint')
                y+=115
            c.label(x,y+21,'运行环境存放在数据目录，与模型权重分开管理。',13,P.SUB)
        elif screen=='connect':
            y=self.connection_card(c,x,y,w)
            known={(v.port,v.name) for v in self.app.specs.values()}
            for j,it in enumerate(self.remote):
                if y+80>lo and y<hi:
                    c.rect(x,y,w,76,12,P.PANEL,P.LINE)
                    c.label(x+22,y+38,it['name'],15,P.MAIN,True,limit=w-302)
                    exists=(self.port,it['name']) in known
                    if exists:
                        c.label(end-79,y+38,'已在库中',13,P.GREEN,True,'center')
                    else:
                        self.btn(c,end-265,y+20,122,'kind'+str(j),partial(self.category,it),'down',TASKS[it['kind']][0])
                        self.btn(c,end-132,y+20,114,'link'+str(j),partial(self.link,it),'plus','导入模型','tint')
                y+=90
        elif screen=='preview':
            c.rect(x,y,w,76,12,P.TINT)
            c.label(x+20,y+24,'ZIP 解压入库，已有文件仅登记路径。测试会临时加载模型，逐项验证后释放。',14,P.ACCENT,True,limit=w-35)
            c.label(x+20,y+51,'点击用途或端口即可修改。没有匹配环境的模型可先收录，直接入库不会下载运行依赖。',13,P.SUB,limit=w-35)
            y+=91
            for j,it in enumerate(self.items):
                if y+144>lo and y<hi:
                    mode=r.mode(it)
                    dup=it.get('duplicate')
                    a=it['selected']
                    c.rect(x,y,w,141,14,P.PANEL,P.ACCENT_EDGE if a else P.LINE)
                    left=x+65
                    c.rect(x+22,y+21,22,22,6,P.ACCENT if a else P.FIELD,None if a else P.EDGE)
                    if a:c.icon(x+33,y+32,'check',P.INK,16)
                    c.label(left,y+32,it['name'],16,P.MAIN if not dup else P.DIM,True,limit=w-337)
                    c.label(left,y+62,it['fmt']+'   ·   '+r.human(it['size'])+'   ·   '+('解压入库' if it['copy'] else '引用原文件')+'   ·   '+e.NAMES[mode],13,P.SUB,limit=w-285)
                    if not dup:
                        c.hit(x,y,w-256,82,'choose'+str(j),partial(self.choose,it),it['path'])
                        self.btn(c,end-251,y+20,118,'type'+str(j),partial(self.category,it),'down',TASKS[it['kind']][0])
                        if mode:self.btn(c,end-123,y+20,100,'port'+str(j),partial(self.edit_port,it),'edit',':'+str(it['port']))
                        c.label(end-23,y+76,('环境已就绪' if self.lib.engines.ready(mode) else '内置引擎' if mode=='llama' else '需要安装环境') if mode else '暂不启动',13,P.GREEN if mode=='llama' or self.lib.engines.ready(mode) else P.SUN,False,'e')
                    else:c.label(end-24,y+38,'已在库中或重复 · 跳过',14,P.SUN,False,'e')
                    c.rect(x+20,y+90,w-40,1,0,P.LINE)
                    c.icon(x+33,y+115,'shield',P.DIM,17)
                    c.label(left,y+115,it['why'],13,P.SUB,limit=w-90)
                y+=155
        elif screen=='results':
            c.label(x,y+10,'本次处理 '+str(len(self.outcomes))+' 项　·　进入详情可重试、调整分类或复制接口。',14,P.SUB)
            y+=35
            for j,(k,name,msg,ok) in enumerate(self.outcomes):
                if y+102>lo and y<hi:
                    c.rect(x,y,w,98,12,P.PANEL,P.LINE)
                    c.icon(x+33,y+34,'check' if ok else 'shield',P.GREEN if ok else P.SUN,21)
                    c.label(x+56,y+32,name,16,P.MAIN,True,limit=w-225)
                    c.label(x+56,y+65,msg.replace('\n',' '),13,P.SUB if ok else P.SUN,limit=w-225)
                    if k in self.lib.entries:self.btn(c,end-119,y+29,100,'info'+str(j),partial(self.detail,k),'edit','详情')
                    if not ok:c.hit(x,y,w-135,96,'reason'+str(j),partial(messagebox.showinfo,'详情',msg,parent=self.app),msg[:300])
                y+=112
        elif screen=='detail':
            it=self.lib.entries[self.selected]
            api=it['engine']=='external'
            m=self.app.specs[it['id']]
            c.rect(x,y,w,320,15,P.PANEL,P.LINE)
            self.glyph(c,x+23,y+23,it['kind'])
            c.label(x+82,y+30,it['name'],18,P.MAIN,True,limit=w-260)
            c.label(x+82,y+56,TASKS[it['kind']][0]+'  ·  '+it['fmt']+'  ·  '+(it.get('protocol') or e.NAMES[r.mode(it)]),13,P.SUB)
            if not api:self.btn(c,end-121,y+24,98,'rename',partial(self.rename,it),'edit','改名')
            url=m.base_url()
            if not api and url:url+=e.route(it)
            detail=it.get('result',it['why'])
            for j,(title,value) in enumerate([('本地接口',url or '暂未启用'),('模型 ID',it['name'] if api else it['id']),
                      ('模型位置',it['path'] or '由外部服务管理'),('识别依据',it['why']),('最近结果',detail)]):
                yy=y+85+j*46
                c.rect(x+22,yy,w-44,1,0,P.LINE)
                c.label(x+23,yy+23,title,13,P.SUB)
                c.label(x+125,yy+23,value.replace('\n',' '),13,P.MAIN,limit=w-205)
                c.button(end-60,yy+6,36,34,'copy'+str(j),partial(self.copy,value),'copy',tip='复制：'+value[:160])
                c.hit(x+119,yy,w-192,46,'show'+str(j),partial(messagebox.showinfo,title,value,parent=self.app),value[:160])
            y+=339
            self.btn(c,x,y,122,'remove',partial(self.remove,it),'close','移除登记')
            if not api:
                self.btn(c,x+135,y,117,'locate',lambda:os.startfile(str(Path(it['path']).parent)) if Path(it['path']).is_file() else self.app.toast('原文件已移动','error'),'folder','打开位置')
                self.btn(c,end-162,y,162,'retry',partial(self.retry,it),'edit','调整与重新测试','blue')
                self.btn(c,end-315,y,141,'rescan',partial(self.rescan,it),'restart','补选完整目录')
            else:
                self.btn(c,end-150,y,150,'recheck',partial(self.recheck,it),'link','重新检测','blue')
        c.scrollbar(5,17,36,4)

    def rescan(self,it):
        if self.app.manager.active(self.app.runtimes[it['id']]):return self.app.toast('请先停止模型')
        path=filedialog.askdirectory(parent=self.app,mustexist=True,title='补选完整模型目录，将替换本条登记，不移动原文件')
        if not path:return
        def done(items):
            if len(items)!=1:raise ValueError('请选择只含一个模型的子目录')
            v=items[0]
            if any(k!=it['id'] and row.get('stamp')==v['stamp'] for k,row in self.lib.entries.items()):raise ValueError('该模型已在库中')
            v.update(id=it['id'],copy=False,port=(it.get('port') or inventory.allocate({s.port for s in self.app.specs.values()})) if r.mode(v) else None)
            self.items=[v]
            self.reason=[]
            self.go('preview')
        self.run('检查补充文件',lambda t,p:r.scan(path,t),done)

    def recheck(self,it):
        self.go('connect')
        self.protocol=it['protocol']
        self.port_value.set(str(it['port']))
        self.probe()


