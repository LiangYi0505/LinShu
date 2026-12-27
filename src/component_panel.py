"""Inline component collection. Local installation never launches a downloaded installer."""
import time,links
import snow_release as snow
from browser_links import open_url
import os,queue,threading,zipfile,tkinter as tk
from pathlib import Path
from functools import partial
from tkinter import filedialog,simpledialog,messagebox
import components as cm,component_sources as cs,studio,managed,log_views as lv,recognize as r
from themes import palette as P

class Center(studio.Page):
    navtitle='组件中心'
    def __init__(self,app):
        super().__init__(app,self.paint,True)
        self.root=app.library.file.parent
        self.store=app.components
        self.sources=cs.Sources(self.root)
        self.base=(self.root.parent if (self.root.parent/'LinShu.install').is_file() else self.root)/'Components'
        self.tab='全部';self.busy=False;self.quit_pending=False
        self.token=threading.Event();self.progress=('',0,0)
        self.info=None;self.message='';self.error=False;self.accept=False
        self.source_settings=False;self.source_fields={}
        self.port=None;self.doc=None;self.files=[];self.waiting=False
        self.found=cm.find(app.specs)
        self.external={}
        self.refresh_snow()
        self.snap={};self.timer=None;self.before={}
        self.ready=sum(app.library.engines.ready(k) for k in ('llama','asr','tts','judge','emotion'))
        self.web_timer=None
        self.config_key=None
        self.port_value=tk.StringVar(self)
        self.port_entry=tk.Entry(self,textvariable=self.port_value,bd=0,highlightthickness=0,font=studio.font(studio.CJK,14,False))
        self.poll_files()
    def poll_files(self):
        if not self.alive:return
        self.timer=self.after(1700,self.poll_files)
        if self.config_key or self.busy or self.info or self.doc or self.tab not in ('全部','消息桥接'):return
        try:
            current=cs.arrivals(self.root)
            stable=[p for p,t in current.items() if self.snap.get(p)==t]
            self.snap=current
            fresh=[p for p in stable if self.before.get(p)!=current[p]]
            if self.waiting and self.app._visible and not self.app.grab_current() and fresh and not self.app.manager.busy:
                self.waiting=False
                if len(fresh)==1:
                    self.inspect(fresh[0]);return
            if stable!=self.files:
                self.files=stable;self.canvas.schedule()
        except OSError:pass
        except ValueError as ex:
            if not self.error:self.notice(str(ex),True)
    def notice(self,text,bad=False):
        self.message=text;self.error=bad
        self.canvas.schedule()
    def reset(self):
        self.canvas._wheel.reset()
        self.canvas.offset=self.canvas.limit=0
        self.canvas.schedule()
    def can_leave(self):
        if self.busy:self.app.toast('请等待校验完成或先取消当前任务。');return False
        return True
    def abort(self):
        self.token.set();self.canvas.schedule()
    def back(self):
        if self.busy:self.abort()
        elif self.config_key:self.config_key=None;self.notice('');self.reset()
        elif self.doc:self.doc=None;self.reset()
        elif self.info:self.info=None;self.notice('已取消，未安装。');self.reset()
        else:return super().back()
        return 'break'
    def destroy(self):
        self.token.set()
        if self.web_timer is not None:self.after_cancel(self.web_timer)
        if self.timer:self.after_cancel(self.timer)
        super().destroy()
    def job(self,name,work,done):
        if self.busy or self.app.manager.busy:return self.app.toast('请等待当前操作完成。')
        self.token.clear();self.progress=(name,0,0);self.busy=True
        self.notice('');self.reset()
        def report(label,n=0,total=0):
            self.progress=(label,n,total)
        def task():
            try:self.events.put((True,work(self.token,report)))
            except InterruptedError:self.events.put((False,'操作已取消。'))
            except (zipfile.BadZipFile,NotImplementedError):self.events.put((False,'ZIP 文件不完整或压缩方式不受支持，请重新下载或解压后选择目录。'))
            except Exception as ex:self.events.put((False,str(ex)[:230] or '组件操作失败。'))
        def poll():
            if not self.alive:return
            try:ok,result=self.events.get_nowait()
            except queue.Empty:
                self.canvas.schedule();self.after(100,poll);return
            self.busy=False
            try:
                if ok:done(result)
                else:self.notice(result,True)
            except Exception as ex:self.notice(str(ex),True)
            self.reset()
            if self.quit_pending:self.app._quit_app()
        threading.Thread(target=task,name='component-import',daemon=True).start()
        self.after(90,poll)
    def configure_share(self,show=None):
        if show is None:show=not self.source_settings
        if show is False:
            self.source_settings=False
            for entry,var in self.source_fields.values():entry.place_forget()
            self.notice('已关闭网盘设置。');return
        if not self.source_settings:
            for provider in self.sources.shares:
                url,_=self.sources.get(provider.id)
                if provider.id not in self.source_fields:
                    var=tk.StringVar(self,url)
                    entry=tk.Entry(self.canvas,bd=0,highlightthickness=0,relief='flat',
                                   font=('Microsoft YaHei UI',12),textvariable=var,exportselection=False)
                    entry.bind('<MouseWheel>',self.canvas.wheel)
                    self.source_fields[provider.id]=(entry,var)
                else:
                    self.source_fields[provider.id][1].set(url)
            self.source_settings=True
        self.canvas.offset=0
        self.notice('链接与自定义渠道仅保存在本机 Data 目录。')
        self.reset()
    def add_share(self):
        label=simpledialog.askstring('添加下载渠道','渠道显示名称（例如：阿里云盘）',parent=self.app)
        if label is None:return
        host=simpledialog.askstring('添加下载渠道','分享页域名（不含 https:// 和路径，例如 pan.example.com）',parent=self.app)
        if host is None:return
        try:
            provider=self.sources.add_channel(label,host)
            self.source_settings=False
            for entry,_ in self.source_fields.values():entry.place_forget()
            self.source_fields.clear()
            self.notice(f'已添加 {provider.label}。支持 https://域名/s/分享码 形式；在渠道设置中填写链接。')
            self.reset()
        except Exception as ex:self.notice(str(ex),True)
    def save_share(self,provider_id,clear=False):
        entry,var=self.source_fields[provider_id]
        value='' if clear else var.get().strip()
        try:
            self.sources.configure(value,provider_id)
            entry.configure(textvariable=var)
            self.source_settings=False
            for field,_ in self.source_fields.values():field.place_forget()
            name=next(s.label for s in self.sources.shares if s.id==provider_id)
            self.notice(('已移除'+name+'链接。') if clear else ('已保存'+name+'链接到本机。'))
            self.reset()
        except Exception as ex:self.notice(str(ex),True)
    def share(self,provider_id):
        url,code=self.sources.get(provider_id)
        if not url:return self.configure_share()
        try:
            cs.inbox(self.root,True)
            before=cs.arrivals(self.root)
            if not open_url(self.app,url):return
            self.before=before
            if code:
                self.clipboard_clear();self.clipboard_append(code)
            self.waiting=True
            name=next(s.label for s in self.sources.shares if s.id==provider_id)
            self.notice((name+'提取码已复制。' if code else '')+'将 ZIP 下载到接收目录，再由林枢校验。')
        except Exception as ex:self.notice(str(ex),True)
    def inbox(self):
        try:os.startfile(str(cs.inbox(self.root,True)))
        except Exception as ex:self.notice(str(ex),True)
    def received(self):
        if not self.files:return self.inbox()
        self.menu([(p,p.name) for p in self.files],self.inspect)
    def refresh_snow(self):
        self.found=cm.find(self.app.specs)
        try:self.external=cm.discover(self.root,self.base,self.app.specs)
        except (ValueError,OSError,RuntimeError,RecursionError):
            self.message='读取已有目录失败，请检查 linshu_snow_paths.json。'
            self.error=True
            return False
        return True
    def installed_versions(self):
        return set(self.store.items)|{v for _,v in self.found.values() if v}|set(self.external.values())

    def github_menu(self):
        self.refresh_snow()
        installed=self.installed_versions()
        items=[]
        for version in snow.PACKAGES:
            if version not in cm.VERSIONS:continue
            label='已安装' if version in installed else '推荐' if version==snow.DEFAULT else '旧版'
            items.append((version,'SnowLuma '+version+'  ·  '+label+'  ·  '+r.human(snow.PACKAGES[version][0])))
        items.extend([('check','检查作者发布的新版本'),('repo','打开作者仓库 · JosephTian876')])
        self.menu(items,self.github_action)

    def github_action(self,version):
        if version=='repo':return open_url(self.app,snow.RELEASES)
        if version=='check':
            self.waiting=False
            return self.job('检查 SnowLuma 更新',snow.latest,self.update_result)
        if self.refresh_snow() is False:return
        if version not in snow.PACKAGES or version not in cm.VERSIONS:
            return self.notice('这个版本还未收录，请先更新林枢。',True)
        if version in self.installed_versions():
            return self.notice('已有 SnowLuma '+version+'，无需重复下载。请使用下方已有版本。')
        if self.store.error:return self.notice(self.store.error,True)
        if (self.found or self.external or self.store.items) and not messagebox.askokcancel('已有 SnowLuma',
                '原来的版本仍可使用。只想连 QQ？点取消，直接使用已有版本。\n\n'
                '继续将获取 '+version+' 完整包并打开安装预览。确认安装后会使用独立目录，原版和设置保留，不迁移登录。',parent=self.app):return
        self.waiting=False
        root=self.root
        def work(token,report):
            path=snow.fetch(cs.inbox(root,True),version,token,report)
            r.check(token)
            result=cm.inspect(path,token,report)
            if result['version']!=version:raise ValueError('版本不一致，未安装。')
            return dict(result,github=True)
        self.job('获取 SnowLuma '+version,work,self.show_preview)

    def update_result(self,version):
        if self.refresh_snow() is False:return
        if version in self.installed_versions():
            self.notice('已安装作者最新正式版 '+version+'，无需重复下载。')
        elif version in cm.VERSIONS and version in snow.PACKAGES:
            self.notice('可用正式版 '+version+'，点「GitHub 下载」选择版本。旧版可继续用。')
        elif cm.version_order(version)>cm.version_order(snow.DEFAULT):
            self.notice('作者已发布 '+version+'，林枢暂未收录。请先检查林枢更新，现有版本不变。')
        else:self.notice('GitHub 显示的版本为 '+version+'，未更改本机版本。')

    def open_existing(self,path):
        try:url=cm.external_url(path,self.host)
        except (ValueError,OSError,RuntimeError) as ex:return self.notice(str(ex),True)
        open_url(self.app,url)
    def local_result(self,result):
        if 'existing' not in result:return self.show_preview(result)
        path=result['existing']
        if any(s.cwd and Path(s.cwd).resolve()==path for s,_ in self.found.values()):
            return self.notice('该目录已在下方列表，无需再次安装。')
        if not messagebox.askokcancel('连接已有 SnowLuma',
                '使用已有的 SnowLuma '+result['version']+'？\n'+str(path)+
                '\n\n只在林枢记住目录。不复制文件、不改登录设置，仍用原启动器启动。',parent=self.app):return
        cm.remember(self.root,path)
        self.refresh_snow()
        self.notice('已记住原目录。用原启动器启动后，可在下方打开 WebUI。')
    def source(self,provider):
        kind=provider.kind
        if kind=='github':return self.github_menu()
        if kind=='download' and callable(provider.fetch):
            self.waiting=False
            def work(t,p):
                path=Path(provider.fetch(cs.inbox(self.root,True),t,p))
                if path.parent!=cs.inbox(self.root) or path.suffix.lower()!='.zip':raise ValueError('渠道未返回接收目录内的 ZIP 文件。')
                r.check(t)
                return cm.inspect(path,t,p)
            return self.job('获取组件包',work,self.show_preview)
        if kind=='share':
            if (self.found or self.external) and not messagebox.askokcancel('已有 SnowLuma',
                    '已有桥接可以使用。只想连接 QQ 请取消，使用下方已有版本。\n还要打开网盘下载其他版本吗？',parent=self.app):return
            return self.share(provider.id)
        if kind not in ('file','directory'):return self.notice('渠道暂不可用。',True)
        if kind=='file':p=filedialog.askopenfilename(parent=self.app,title='选择 SnowLuma Windows x64 ZIP',filetypes=[('ZIP','*.zip')])
        else:p=filedialog.askdirectory(parent=self.app,title='选择包含 node.exe 和 index.mjs 的程序目录',mustexist=True)
        if p:self.inspect(Path(p))
    def drop(self,paths):
        if self.busy or self.doc or self.info:return self.app.toast('请先完成或取消当前操作。')
        if len(paths)!=1:return self.notice('请一次拖入一个 SnowLuma ZIP 或已解压目录。',True)
        self.inspect(Path(paths[0]))
    def preview_zip(self,filename):
        # Explicit local preview only. Never import, accept terms or start a service from argv.
        try:
            path=Path(filename)
            if not path.is_absolute() or path.drive.startswith('\\\\') or path.suffix.lower()!='.zip':
                raise ValueError('请使用本机 Windows x64 完整版 ZIP 的绝对路径。')
            cm.plain(path)
        except (ValueError,OSError) as ex:
            self.tab='消息桥接'
            return self.notice('无法打开安装包，请重新选择 ZIP。'+str(ex)[:100],True)
        self.inspect(path)
    def inspect(self,path):
        self.tab='消息桥接';self.waiting=False
        def inspect(t,report):
            src=cm.local(path)
            if src.is_dir():
                if not src.name:raise ValueError('请选择具体的程序目录。')
                folders=list(cm.roots(src,t))
                if len(folders)>1:raise ValueError('找到多个程序，请选择单个版本的 app 目录。')
                if folders and (folders[0]/'config/runtime.json').is_file():
                    folder=folders[0]
                    version=cm.existing(folder)
                    if not version:raise ValueError('无法确认已有版本，未安装。')
                    return dict(existing=folder,version=version)
            return cm.inspect(src,t,report)
        self.job('检查已有程序',inspect,self.local_result)
    def show_preview(self,info):
        self.refresh_snow()
        if any(v==info['version'] for s,v in self.found.values()) or info['version'] in self.external.values():
            return self.notice('本机已有 SnowLuma '+info['version']+'，已保留原目录，无需重复安装。')
        self.tab='消息桥接';self.info=info;self.accept=False
        self.replan()
    def replan(self):
        self.port=None
        try:
            self.folder,self.port=self.store.plan(self.info,self.base,self.app.specs,self.app.gateway.port,self.host.port_bindable)
            self.notice('校验匹配 · 仅安装程序文件，不导入账号与个人数据。')
        except Exception as ex:self.notice(str(ex),True)
    def location(self):
        path=filedialog.askdirectory(parent=self.app,title='选择组件安装位置，将创建 SnowLuma 版本子目录',mustexist=True)
        if not path:return
        self.base=Path(path)
        self.refresh_snow()
        if self.info:self.replan()
        else:self.notice('新组件将安装在 '+str(self.base))
    def agree(self):self.accept=not self.accept;self.canvas.schedule()
    def document(self,k):
        self.doc=k;self.reset()
    def install(self):
        if not self.info or not self.port or not self.accept:return self.app.toast('请先阅读并勾选许可协议和隐私说明。')
        preview=self.info;base=self.base;port=self.port;specs=self.app.specs.copy()
        def work(t,p):
            return self.store.install(preview,base,port,specs,self.app.gateway.port,self.host.port_bindable,t,p,accepted=True)
        def done(k):
            self.app.rebuild()
            self.refresh_snow()
            self.info=None;self.port=None;self.waiting=False
            self.notice('已安装到桥接服务，尚未启动。首次启动后请查看 SnowLuma 日志，按提示登录。')
        if (self.found or self.external) and not messagebox.askokcancel('另装一个版本',
                '已有 SnowLuma。继续会单独安装 '+preview['version']+'，不会迁移账号。\n确认需要另一份吗？',parent=self.app):return
        self.job('校验并安装',work,done)
    def verify(self,k):
        s=self.app.specs[k]
        def work(t,p):
            if k.startswith(cm.PREFIX):return cm.verify(s,t,p)
            # Older LinShu releases registered the same data tree through E:\model.
            folder=Path(s.cwd)
            if folder.is_relative_to(Path('E:/model')) and Path('E:/model').resolve()==self.root:
                folder=self.root/folder.relative_to(Path('E:/model'))
            return cm.inspect(folder,t,p)
        self.job('核对本机版本',work,lambda result:self.notice(f"SnowLuma {result['version']} · {result['count']} 个程序文件校验通过。"))
    def logs(self):
        self.app.full_log();self.app.select_log(lv.SNOW)
    def open_web(self,k):
        if self.web_timer is not None:
            self.after_cancel(self.web_timer)
            self.web_timer=None
        s=self.app.specs[k];rt=self.app.runtimes[k]
        if not s.port:return self.notice('请先在配置中设置本机 WebUI 端口。',True)
        if not self.app.manager.active(rt) and k not in self.app.manager.pending:
            if self.app.manager.busy:return self.notice('正在处理其他操作，请稍后再试。',True)
            swap=any(links.collision(s,t.spec) and self.app.manager.active(t) for t in self.app.runtimes.values())
            if not swap and not messagebox.askyesno('打开 WebUI',f'{s.ui_name()} 未启动。现在启动并打开登录管理页（本机 WebUI）？',parent=self.app):
                return
            # Reuse the normal switch confirmation and rollback; never run two versions at once.
            if not self.app.start_model(k):return
        deadline=time.monotonic()+90
        def ready():
            self.web_timer=None
            if not self.alive or self.app.runtimes.get(k) is not rt or rt.spec.port!=s.port:return
            if rt.state=='running' and k not in self.app.manager.pending:
                matches=managed.matches(self.host,s) if rt.adopted else managed.local_listener(self.host,rt.proc,s)
                if not matches:return self.notice('无法确认该端口属于所选 SnowLuma，未打开。请检查桥接日志。',True)
                result=open_url(self.app,s.base_url())
                if result is None:return self.notice('已取消打开 WebUI。')
                if result:
                    return self.notice(f'已打开 {s.ui_name()} · 端口 {s.port}')
                return self.notice('请在浏览器打开 '+s.base_url(),True)
            if time.monotonic()>=deadline or (k not in self.app.manager.pending and not self.app.manager.active(rt)):
                return self.notice('WebUI 尚未就绪，请查看桥接日志，启动完成后可再次点击。',True)
            self.web_timer=self.after(400,ready)
        self.notice('等待 '+s.ui_name()+' 就绪，将自动打开 WebUI…')
        ready()

    def settings(self,k):
        if self.busy:return
        if not k.startswith(cm.PREFIX):return self.app.open_config(k)
        self.config_key=k
        self.port_value.set(str(self.app.specs[k].port))
        self.notice('')
        self.reset()

    def save_settings(self):
        k=self.config_key
        if not k:return
        spec=self.app.specs[k]
        if self.app.manager.busy or self.app.manager.active(self.app.runtimes[k]):
            return self.notice('运行期间可查看配置，改端口请先停止该版本。',True)
        try:
            value=self.port_value.get().strip()
            if not value.isascii() or not value.isdecimal():raise ValueError('请输入整数端口。')
            port=int(value)
            self.store.change_port(spec,port,self.app.specs,self.app.gateway.port,self.host.port_bindable)
        except (ValueError,OSError,RuntimeError) as ex:
            return self.notice(str(ex),True)
        self.app.rebuild()
        self.found=cm.find(self.app.specs)
        self.config_key=None
        self.notice('已保存 WebUI 端口：'+str(port)+'。没有改动 QQ 或 AstrBot 连接设置。')
        self.reset()

    def paint_settings(self,c,x,w):
        k=self.config_key
        s=self.app.specs[k]
        active=self.app.manager.active(self.app.runtimes[k]) or self.app.manager.busy
        c.extent(492)
        y=-c.offset;end=x+w
        c.label(x,y+39,'SnowLuma 配置',24,P.MAIN,True)
        self.btn(c,end-116,y+20,116,'snow-back',self.back,'back','返回')
        y+=82
        c.rect(x,y,w,317,16,P.PANEL,P.LINE)
        left=x+24
        c.label(left,y+35,s.name+'   ·   林枢管理',17,P.MAIN,True)
        c.label(left,y+77,'当前 WebUI   '+s.base_url(),14,P.ACCENT,True)
        self.btn(c,end-148,y+59,124,'snow-visit',partial(self.open_web,k),'link','打开 WebUI','tint')
        c.label(left,y+122,'安装位置   '+s.cwd,13,P.SUB,limit=w-195)
        self.btn(c,end-148,y+104,124,'snow-folder',partial(self.app.open_dir,k),'folder','打开目录')
        c.rect(left,y+156,w-48,1,0,P.LINE)
        c.label(left,y+198,'本机端口',14,P.MAIN,True)
        c.rect(left+95,y+178,135,40,9,P.FIELD,P.LINE)
        self.port_entry.configure(bg=P.FIELD,fg=P.MAIN,insertbackground=P.ACCENT,
                                  disabledbackground=P.FIELD,disabledforeground=P.SUB,
                                  state='disabled' if active else 'normal')
        c.create_window(left+107,y+198,anchor='w',width=112,height=26,window=self.port_entry)
        c.label(left+250,y+198,'5101 – 5200',13,P.SUB)
        self.btn(c,end-148,y+180,124,'snow-save',None if active else self.save_settings,None,
                 '暂不可改' if active else '保存端口','tint' if active else 'main')
        c.label(left,y+252,'服务运行或切换期间仅可查看。改端口请先返回并停止该版本。' if active else
                '保存后，下次启动使用新端口。旧地址的浏览器书签也需要更新。',13,P.SUB,limit=w-48)
        c.label(left,y+282,'这里只改本机管理页面的地址。QQ 登录、消息和机器人连接请在 WebUI 里配置。',13,P.SUB,limit=w-48)
        self.status(c,x,y+333,w)
        c.scrollbar(4,12,33,2)


    def select(self,tab):
        self.tab=tab;self.notice('');self.reset()
    def header(self,c,x,end,y,heading='组件中心'):
        c.label(x,y+39,heading,25,P.MAIN,True)
        if self.busy:self.btn(c,end-112,y+21,112,'cancel',self.abort,'close','取消任务')
        elif self.info:self.btn(c,end-114,y+21,114,'back',self.back,'back','返回')
        else:
            self.app.guide.button(c,end,y+39)
            self.btn(c,end-229,y+21,129,'location',self.location,'folder','安装位置')
    def status(self,c,x,y,w):
        text=self.message or self.store.error or self.sources.error or self.sources.channel_error
        if not text:return
        col=P.RED if self.error or self.store.error or self.sources.error or self.sources.channel_error else P.ACCENT
        c.rect(x,y,w,43,11,P.RED_BG if col==P.RED else P.TINT)
        c.label(x+15,y+22,text,13,col,limit=w-30)
        c.hit(x,y,w,43,'status',None,text)
    def paint(self,c):
        x=30 if c.w>=922 else 22;w=c.w-2*x;end=x+w
        if w<300:return
        if self.config_key:return self.paint_settings(c,x,w)
        if self.busy:
            c.extent(c.h);self.header(c,x,end,0,'组件任务')
            title,n,total=self.progress
            c.rect(x,114,w,163,16,P.PANEL,P.LINE)
            c.label(x+21,153,'正在取消…' if self.token.is_set() else title,16,P.MAIN,True,limit=w-42)
            c.rect(x+21,192,w-42,6,3,P.LINE)
            if total and n:c.rect(x+21,192,max(5,(w-42)*min(1,n/total)),6,3,P.ACCENT)
            c.label(x+21,233,f'{r.human(n)} / {r.human(total)}   ·   {n/total:.0%}' if total else '只在确认后安装，不执行包内启动脚本。',13,P.SUB)
            return
        if self.info:
            if self.doc:self.draw_doc(c,x,w)
            else:self.preview(c,x,w)
            return
        snow=self.tab in ('全部','消息桥接')
        cards=[('Agent','QQ 陪伴机器人','从连接 QQ 到配置陪伴小屋、记忆、地图和视频。','部署向导','link',self.app.open_companion),
               ('Agent','AstrBot 知识库','查资料只需向量检索，排序可选。只收发消息不用配置。','接入知识库','link',partial(self.app.open_hub,'starter','astrbot')),
               ('运行环境','推理引擎',f'已有 {self.ready} / 5 项就绪  ·  管理 llama.cpp、语音与判断引擎。','管理环境','chip',partial(self.app.open_hub,'env'))]
        cards=[v for v in cards if self.tab in ('全部',v[0])]
        banner=bool(self.message or self.store.error or self.sources.error or self.sources.channel_error)
        self.cols=max(1,(w-29)//134)
        self.rows=(len(self.sources.providers)+self.cols-1)//self.cols
        self.grid_extra=46*(self.rows-1)
        self.settings_extra=(54+48*len(self.sources.shares)) if self.source_settings else 0
        self.extra=self.grid_extra+self.settings_extra
        c.extent(183+int(banner)*54+(258+self.extra+(len(self.found)+len(self.external))*78 if snow else 0)+len(cards)*106)
        y=-c.offset;self.header(c,x,end,y)
        c.label(x,y+81,'管理消息桥接、Agent 接入与推理环境。组件不会列入模型分类。',13,P.SUB,limit=w)
        y+=108
        for i,tab in enumerate(('全部','消息桥接','Agent','运行环境')):
            active=self.tab==tab
            c.button(x+i*100,y,91,35,'type-'+tab,partial(self.select,tab),None,tab,bold=active,
                     bg=P.ACCENT if active else P.PANEL,col=P.INK if active else P.SUB,hover=P.ACTIVE if active else P.TINT_HOVER,edge=None if active else P.LINE)
        if snow:self.btn(c,end-127,y,127,'share-config',self.configure_share,'settings','渠道设置' if not self.source_settings else '收起设置')
        y+=50
        if banner:self.status(c,x,y,w);y+=54
        if snow:y=self.snow(c,x,y,w)
        for category,title,note,action,ic,fn in cards:
            c.rect(x,y,w,94,14,P.PANEL,P.LINE);c.rect(x+19,y+22,50,50,13,P.TINT)
            c.icon(x+44,y+47,ic,P.ACCENT,23)
            c.label(x+85,y+30,title+'   ·   '+category,16,P.MAIN,True)
            c.label(x+85,y+61,note,13,P.SUB,limit=w-261)
            self.btn(c,end-146,y+28,126,'card-companion' if title=='QQ 陪伴机器人' else 'card-'+category,fn,None,action,'tint')
            y+=106
        c.scrollbar(5,17,36,4)
    def snow(self,c,x,y,w):
        b=self.btn;end=x+w
        c.rect(x,y,w,244+self.extra+78*(len(self.found)+len(self.external)),16,P.PANEL,P.LINE)
        c.rect(x+19,y+21,50,50,13,P.TINT);c.icon(x+44,y+46,'link',P.ACCENT,25)
        c.label(x+85,y+31,'SnowLuma',19,P.MAIN,True)
        c.label(x+85,y+60,'QQ 消息桥接   ·   Windows x64   ·   '+cm.VERSION_TEXT,13,P.SUB,limit=w-240)
        if self.found:b(c,end-146,y+25,125,'snow-log',self.logs,'log','桥接日志','tint')
        else:c.label(end-22,y+44,'发现已有目录' if self.external else '未找到已有目录',13,P.DIM,False,'e')
        installed=self.installed_versions()
        providers=self.sources.providers
        if installed:providers=sorted(providers,key=lambda item:item.kind!='directory')
        for i,s in enumerate(providers):
            label=(s.label if self.sources.get(s.id)[0] else '配置'+s.label) if s.kind=='share' else s.label
            if s.kind=='github' and installed:label='GitHub 版本 ▾'
            icon={'file':'file','directory':'folder','github':None}.get(s.kind,'down')
            row,col=divmod(i,self.cols)
            b(c,x+19+col*134,y+90+row*46,125,'source-'+s.id,partial(self.source,s),icon,label,'main' if not i else '')
        if self.source_settings:
            sy=y+90+self.rows*46
            c.rect(x+19,sy,w-38,54+48*len(self.sources.shares),12,P.BASE,P.LINE)
            for i,provider in enumerate(self.sources.shares):
                entry,var=self.source_fields[provider.id]
                top=sy+9+i*48
                c.label(x+29,top+17,provider.label,13,P.MAIN,True)
                c.rect(x+113,top,w-292,34,8,P.FIELD,P.EDGE)
                entry.configure(bg=P.FIELD,fg=P.MAIN,insertbackground=P.ACCENT,selectbackground=P.ACCENT,selectforeground=P.INK)
                c.create_window(x+122,top+17,anchor='w',width=max(40,w-426),height=26,window=entry)
                self.btn(c,end-171,top,79,'save-'+provider.id,partial(self.save_share,provider.id),'check','保存','tint')
                self.btn(c,end-87,top,70,'clear-'+provider.id,partial(self.save_share,provider.id,True),None,'清除')
            self.btn(c,x+29,sy+9+48*len(self.sources.shares),145,'add-share',self.add_share,'plus','添加下载渠道','tint')
        y+=self.extra
        hint='第一次用？点「GitHub 下载」选择 '+snow.DEFAULT+' 完整版，下载后先预览。'
        if installed:
            hint='已有 '+snow.DEFAULT+'，无需重复下载。直接使用下方的桥接服务。' if snow.DEFAULT in installed else (
                '可选更新 '+snow.DEFAULT+'，从「GitHub 版本」获取。原版保留，登录不迁移。'
                if all(cm.version_order(v)<cm.version_order(snow.DEFAULT) for v in installed) else '已有 SnowLuma，可直接使用下方版本。')
        c.label(x+20,y+153,hint,13,P.SUB,limit=w-39)
        c.hit(x+18,y+136,w-36,31,'snow-tip',None,hint)
        b(c,end-391,y+176,116,'snow-update',partial(self.github_action,'check'),None,'检查更新')
        b(c,end-264,y+176,116,'snow-repo',partial(self.github_action,'repo'),None,'作者仓库')
        b(c,end-137,y+176,119,'inbox',self.inbox,'folder','接收目录')
        if self.files:
            b(c,x+19,y+176,175,'received',self.received,'down',f'待选 ZIP  ·  {len(self.files)} 个','tint')
            if w>700:c.label(x+209,y+194,self.files[0].name,13,P.SUB,limit=w-615)
        else:
            c.label(x+20,y+194,'安装至   '+str(self.base),13,P.DIM,limit=w-437)
            c.hit(x+18,y+172,w-432,34,'dest',None,str(self.base))
        y+=223
        for i,(folder,version) in enumerate(self.external.items()):
            c.rect(x+18,y,w-36,1,0,P.LINE)
            c.label(x+20,y+24,'SnowLuma '+version+'  ·  使用原启动器',15,P.MAIN,True,limit=w-258)
            c.label(x+20,y+52,str(folder),12,P.SUB,limit=w-258)
            c.hit(x+18,y+7,w-245,61,'external-path'+str(i),None,str(folder))
            b(c,end-219,y+20,92,'external-dir'+str(i),partial(os.startfile,str(folder)),'folder','目录')
            b(c,end-117,y+20,99,'external-web'+str(i),partial(self.open_existing,folder),'link','WebUI','tint')
            y+=78
        for k,(s,v) in sorted(self.found.items(),key=lambda row:cm.version_order(row[1][1]),reverse=True):
            rt=self.app.runtimes[k];active=self.app.manager.active(rt)
            managed_here=k.startswith(cm.PREFIX)
            c.rect(x+18,y,w-36,1,0,P.LINE)
            c.label(x+20,y+24,'SnowLuma '+(v or '· 待检查'),15,P.MAIN,True,limit=w-502)
            state='外部运行' if rt.adopted and active else '运行中' if rt.state=='running' else '启动中' if active else '未启动'
            c.label(x+20,y+52,('自管' if managed_here else '已有')+'  ·  '+state+'  ·  端口 '+str(s.port),12,P.GREEN if active else P.SUB,limit=w-502)
            c.hit(x+14,y+5,w-500,64,'detail-'+k,None,str(s.cwd))
            b(c,end-469,y+20,76,'check-'+k,partial(self.verify,k),None,'校验')
            b(c,end-385,y+20,76,'folder-'+k,partial(self.app.open_dir,k),None,'目录')
            b(c,end-301,y+20,76,'config-'+k,partial(self.settings,k),None,'配置')
            b(c,end-217,y+20,94,'web-'+k,partial(self.open_web,k),'link','WebUI','',
              '打开本机 WebUI' if active else '启动并打开 WebUI；切换版本前会先确认')
            if not (active and rt.adopted):
                b(c,end-115,y+20,95,'power-'+k,partial(self.app.stop_model if active else self.app.start_model,k),None,'停止' if active else '启动','tint')
            y+=78
        return y+35
    def preview(self,c,x,w):
        c.extent(591);y=-c.offset;end=x+w
        self.header(c,x,end,y,'另装一个版本' if self.found or self.external else '安装预览')
        self.status(c,x,y+84,w)
        it=self.info
        c.rect(x,y+145,w,245,15,P.PANEL,P.LINE)
        c.label(x+21,y+181,'SnowLuma '+it['version'],20,P.MAIN,True)
        c.label(end-21,y+181,'SHA-256  ·  '+str(it['count'])+' 个文件通过',13,P.GREEN,True,'e')
        fields=[('来源',('GitHub · '+snow.REPO+'  /  ' if it.get('github') else '')+str(it['path'])),('安装位置',str(self.base/'SnowLuma'/it['version'])),('程序大小',r.human(it['size'])),('WebUI',('仅本机   ·   端口 '+str(self.port)) if self.port else '未分配')]
        for j,(title,value) in enumerate(fields):
            cy=y+229+j*42
            c.label(x+21,cy,title,13,P.SUB);c.label(x+116,cy,value,13,P.MAIN,limit=w-275)
            c.hit(x+106,cy-16,w-265,32,'info-'+str(j),None,value)
        self.btn(c,end-145,y+252,124,'change-dir',self.location,'folder','更换目录')
        for i,(name,doc) in enumerate([('许可协议','EULA.md'),('隐私说明','PRIVACY.md')]):
            self.btn(c,x+i*135,y+409,125,'read-'+doc,partial(self.document,doc),'file',name,'tint')
        c.label(x,y+482,'安装后不自动启动。要切换版本，请先停止原桥接，再启动新版并查看桥接日志。',13,P.SUB,limit=w)
        if self.port:
            c.button(x,y+510,326,39,'accept',self.agree,'check' if self.accept else None,
                     '我已阅读并同意 SnowLuma 许可协议和隐私说明',bg=P.TINT if self.accept else P.PANEL,
                     col=P.ACCENT if self.accept else P.SUB,edge=P.ACCENT if self.accept else P.LINE)
            self.btn(c,end-153,y+511,153,'install',self.install,'down','另装一份' if self.found or self.external else '确认安装','main' if self.accept else '')
        c.scrollbar(5,17,36,4)
    def draw_doc(self,c,x,w):
        import textwrap
        rows=[]
        for line in self.info['docs'][self.doc].splitlines():
            rows.extend(textwrap.wrap(line,max(28,(w-20)//15)) or [''])
        c.extent(177+len(rows)*24)
        y=-c.offset
        self.header(c,x,x+w,y,'SnowLuma  ·  '+('许可协议' if self.doc=='EULA.md' else '隐私说明'))
        for j,line in enumerate(rows):
            cy=y+93+j*24
            if c._range[0]-30<cy+c.offset<c._range[1]+c.h+30:c.label(x,cy,line,13,P.MAIN)
        self.btn(c,x,y+112+len(rows)*24,145,'doc-back',self.back,'back','返回安装预览','tint')
        c.scrollbar(5,17,36,4)
