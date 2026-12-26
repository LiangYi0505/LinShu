"""Inline playground and hardware views. All inference runs outside Tk's event loop."""
import tkinter as tk
from tkinter import filedialog
from functools import partial
from pathlib import Path
import time,threading,queue,sys,os,ctypes,tempfile,winsound,uuid
import lab_panel,accel,playground as pg,recognize as r,links,managed
from ink import Sheet,Surface,CJK,font
from themes import palette as P
from motion import smooth_text

def label(app,k):return links.LABEL.get(k,app.specs[k].name)
def actual(app,k):
    rt=app.runtimes[k]
    if not managed.live(rt):return ''
    gate=getattr(rt,'gate',None)
    if gate and not gate.ready:return '按需调度 · '+gate.status
    runner=gate.backend if gate else rt._runner
    n=getattr(runner,'offloaded','')
    backend=getattr(runner,'compute','')
    if not backend:return ''
    if n:return backend.split(' ·')[0]+' · 已加载 '+n+' 层'
    val=app.usage.get(k,{}).get('vram_mb')
    return backend.split(' ·')[0]+(f' · 显存 {val:.0f} MB' if val else ' · 进程运行中')
class PopupMenus:
    """One live menu per page, including when the selection opens a new page."""
    _popup_menu=None
    def menu(self,values,cmd):
        # Keep the native menu alive until the user picks an item or dismisses
        # it.  Destroying it immediately after tk_popup() makes the menu look
        # clickable but prevents model selection on Windows.
        self.close_menu()
        m=tk.Menu(self,tearoff=0,bg=P.PANEL,fg=P.MAIN,activebackground=P.TINT,activeforeground=P.ACCENT,font=font(CJK,14,False))
        self._popup_menu=m
        def close():
            if self._popup_menu is not m:
                return
            self._popup_menu=None
            try:m.grab_release()
            except tk.TclError:pass
            try:m.destroy()
            except tk.TclError:pass
        def invoke(key):
            close()
            if self.alive:cmd(key)
        for key,title in values:m.add_command(label=title,command=partial(invoke,key))
        m.bind('<Unmap>',lambda _event:self.after_idle(close),add='+')
        m.bind('<Escape>',lambda _event:(m.unpost(),close()),add='+')
        m.tk_popup(*self.winfo_pointerxy())

    def close_menu(self):
        m=self._popup_menu
        self._popup_menu=None
        if m is None:return
        try:m.grab_release()
        except tk.TclError:pass
        try:m.destroy()
        except tk.TclError:pass

class Page(PopupMenus,tk.Frame):
    def __init__(self,app,paint,scroll=False):
        super().__init__(app,bg=P.BASE)
        self.app=app
        self.host=sys.modules[app.__class__.__module__]
        self.canvas=(Sheet if scroll else Surface)(self,P.BASE,paint)
        self.canvas.place(x=0,y=0,relwidth=1,relheight=1)
        self.alive=True
        self.events=queue.SimpleQueue()
        self._popup_menu=None
    def hint(self,*args):self.app.hint(*args)
    def hide_hint(self):self.app.hide_hint()
    def can_leave(self):return True
    def back(self):self.app.back_to_dashboard();return 'break'
    def destroy(self):
        self.alive=False
        self.close_menu()
        super().destroy()
    def btn(self,c,x,y,w,k,fn,ic,title,style='',tip=''):
        strong=style=='main'
        c.button(x,y,w,36,k,fn,ic,title,tip=tip,n=16,bold=strong,
            bg=P.ACCENT if strong else P.TINT if style else P.PANEL,
            hover=P.ACTIVE if strong else P.TINT_HOVER if style else P.HOVER,
            edge=None if style else P.EDGE,col=P.INK if strong else P.ACCENT if style else P.MAIN)

class Hardware(Page):
    navtitle='硬件评估'
    def __init__(self,app):
        super().__init__(app,self.paint,True)
        self.data=getattr(app,'compute_cache',None)
        self.mode=accel.read_mode(self.host.MODEL_ROOT)
        self.scanning=False
        self.problem=''
        self.scan()
    def scan(self):
        if self.scanning:return
        self.scanning=True
        self.problem=''
        import dispatch
        pool=self.app.manager.pool
        specs={k:(dispatch.adjusted(s,pool.policy.profile) if pool and pool.handles(s) else s) for k,s in self.app.specs.items()}
        def work():
            try:self.events.put(accel.assess_all(self.host.MODEL_ROOT,self.host.PERSONAL,specs))
            except Exception as ex:self.events.put(str(ex))
        def poll():
            if not self.alive:return
            try:v=self.events.get_nowait()
            except queue.Empty:self.after(90,poll);return
            if isinstance(v,str):self.problem=v
            else:self.app.compute_cache=self.data=v
            self.scanning=False
            self.canvas.schedule()
        threading.Thread(target=work,daemon=True).start()
        self.after(90,poll)
        self.canvas.schedule()
    def change(self,k):
        if self.app.manager.busy:return self.app.toast('请等待当前启停操作结束。')
        if k=='gpu' and not self.data['gpu']:return self.app.toast('未找到可用的 GPU 引擎。','error')
        try:accel.save_mode(self.host.MODEL_ROOT,k)
        except Exception as ex:return self.app.toast(str(ex),'error')
        self.mode=k
        self.app.toast('已保存，下一次启动 GGUF 模型时生效。')
        self.canvas.schedule()
    def paint(self,c):
        x=30 if c.w>930 else 22
        w=c.w-2*x;end=x+w
        d=self.data
        rows=[t for t in d['rows'] if t[0] in self.app.specs] if d else []
        c.extent(509+max(1,len(rows))*78,300)
        y=-c.offset
        c.label(x,y+39,'硬件评估',25,P.MAIN,True)
        self.app.guide.button(c,end,y+39)
        self.btn(c,end-336,y+21,110,'scan',self.scan,'restart','检测中' if self.scanning else '重新检测')
        self.btn(c,end-214,y+21,114,'lab',self.app.open_lab,'chat','模型体验','main')
        c.label(x,y+76,self.problem or '按当前可用资源估算单个模型的开销。启动前会再次检查，不会更改端口。',13,P.RED if self.problem else P.SUB,limit=w)
        if not d:
            c.label(x,y+130,'正在读取处理器、显卡和模型元数据…' if self.scanning else '请重新检测。',16,P.ACCENT)
            return
        gpu=d['gpu'];gap=14;cw=(w-gap*2)//3
        def card(j,ic,title,value,detail,ratio,col):
            l=x+j*(cw+gap);t=y+104
            c.rect(l,t,cw,136,14,P.PANEL,P.LINE)
            c.icon(l+27,t+27,ic,col,20)
            c.label(l+46,t+27,title,13,P.SUB,True)
            c.label(l+18,t+61,value,17,P.MAIN,True,limit=cw-35)
            c.label(l+18,t+89,detail,12,P.SUB,limit=cw-35)
            c.hit(l,t,cw,130,'device'+str(j),None,value+'  ·  '+detail)
            c.rect(l+18,t+111,cw-36,5,2,P.NEUTRAL)
            if j==0:
                for idx in range(min(d['threads'],32)):
                    tick=(cw-36)/min(d['threads'],32)
                    c.rect(l+18+int(tick*idx),t+111,max(2,int(tick)-3),5,2,col)
            elif ratio:c.rect(l+18,t+111,max(3,int((cw-36)*min(1,ratio))),5,2,col)
        gb=accel.gb
        card(0,'chip','处理器',d['cpu'],f"{d['cores']} 核心   ·   {d['threads']} 线程",0,P.ACCENT)
        card(1,'ram','可用内存',gb(d['available']),'总计 '+gb(d['ram']),d['available']/d['ram'],P.GREEN)
        card(2,'gpu','显存余量'+('   ·   '+gpu['id'] if gpu else ''),('可用 '+gb(gpu['free'])) if gpu else 'CPU 模式',
             ('占用及保留 '+gb(max(0,gpu['total']-gpu['free']))+'  /  共 '+gb(gpu['total'])) if gpu else d['why'],
             gpu['free']/gpu['total'] if gpu and gpu['total'] else 0,P.LILAC)
        if gpu:c.hit(x+2*(cw+gap),y+104,cw,136,'vram-info',None,gpu['name']+' · 彩条表示可用显存。下方各模型的数字是预估，不是实际占用。')
        y+=257
        c.rect(x,y,w,142,14,P.PANEL,P.LINE)
        c.label(x+20,y+30,'GGUF 加速策略',17,P.MAIN,True)
        c.label(end-20,y+30,(gpu['id']+' 就绪'+('    /    驱动 '+d['driver'] if d['driver'] else '') if gpu else '使用内置 CPU 引擎'),13,P.GREEN if gpu else P.SUB,False,'e')
        for j,(mode,name) in enumerate(accel.MODES.items()):
            self.btn(c,x+20+125*j,y+52,114,mode,partial(self.change,mode),('pulse','gpu','chip')[j],name,'main' if self.mode==mode else '')
        desc={'auto':'显存不足时减少 GPU 层数；加载失败时自动重试 CPU。','gpu':'优先加载到 GPU，可部分加速；资源不足时报错，不自动重试 CPU。','cpu':'强制使用 CPU，显存留给语音、游戏或其他程序。'}[self.mode]
        c.label(x+20,y+113,desc+'下次启动生效。',13,P.SUB,limit=w-40)
        y+=180
        c.label(x,y,'模型适配情况',18,P.MAIN,True)
        c.label(end,y,'显存预留 900 MB   ·   估算不代表峰值',13,P.DIM,False,'e')
        y+=30
        if not rows:
            c.label(x,y+29,'导入 GGUF 模型后，这里会显示每个模型的加载建议。',14,P.SUB)
            self.btn(c,end-128,y+10,127,'import',self.app.open_hub,'plus','导入模型','main')
        for k,est,error in rows:
            n=accel.budget(est,gpu,self.mode)
            c.rect(x,y,w,68,12,P.HOVER if c.active==k else P.PANEL,P.LINE)
            c.icon(x+29,y+34,pg.TASKS.get(self.app.specs[k].final_category(),('','cube'))[1],P.ACCENT,19)
            c.label(x+53,y+22,label(self.app,k),14,P.MAIN,True,limit=w-400)
            if est:
                desc=f"{est['quant']}    ·    权重 {gb(est['size'])}    ·    上下文 {est['ctx']:,}"
                status=actual(self.app,k)
                if not status:
                    status=('全层加速' if n>est['n'] else f"混合加速  {n}/{est['n']+1} 层") if n else ('显存不足' if self.mode=='gpu' else 'CPU 推理' if d['available']>est['need']+512 else '内存偏低')
                c.label(end-318,y+34,'预计 '+gb(est['need']),13,P.SUB)
                c.label(end-46,y+34,status,13,P.GREEN if n else P.SUN,True,'e')
                if gpu and est['cache'] and self.mode!='cpu' and not actual(self.app,k):
                    room=gpu['free']-accel.MARGIN-est['size']-580
                    ctx=int(max(0,room)*est['ctx']/est['cache'])
                    suggested=max((v for v in (512,1024,2048,4096,8192,16384,32768,65536) if v<=min(ctx,est['ctx'])),default=0)
                    if suggested and suggested<est['ctx'] and w>=860:desc+=f'    ·    全层建议 ≤ {suggested:,}'
                tip=f"权重 {gb(est['size'])} + KV 缓存约 {gb(est['cache'])} + 运行开销约 580 MB。点击体验。"
            else:desc=tip=error
            c.label(x+53,y+46,desc,12,P.SUB,limit=w-385)
            c.icon(end-23,y+34,'play',P.ACCENT,15)
            c.hit(x,y,w,68,k,partial(self.app.open_lab,k),tip)
            y+=78
        if rows:c.label(x,y+14,'仅评估本地 llama.cpp 权重；语音、判断和外部服务由各自引擎管理。',12,P.DIM,limit=w)
        c.scrollbar(5,17,36,4)

class Lab(Page):
    navtitle='模型体验'
    def __init__(self,app):
        super().__init__(app,self.paint)
        self.call=None
        self.experiment=lab_panel.Panel(self)
        self.rows={}
        self.key=None
        self.kind=None
        self.history=[]
        self.wav=None
        self.voice='serena'
        self.photo_path=None
        self.audio=''
        self.recording=False
        self.pending=False
        self.problem=''
        self.meta=''
        self.outtext=''
        self.sounds=None
        self.scratch=None
        self.focused=False
        self.out=self.box(15)
        self.out.tag_configure('me',foreground=P.ACCENT,font=font(CJK,13,True),spacing1=6)
        self.out.tag_configure('bot',foreground=P.GREEN,font=font(CJK,13,True),spacing1=9)
        self.out.tag_configure('bad',foreground=P.RED)
        self.out.configure(state='disabled',undo=False)
        self.input=self.box(15)
        self.input.bind('<Control-Return>',self.send)
        self.input.bind('<FocusIn>',lambda _:self.focus(True))
        self.input.bind('<FocusOut>',lambda _:self.focus(False))
        self.scroll=tk.Scrollbar(self,command=self.out.yview,width=11,bd=0,highlightthickness=0)
        def scroll_view(a,b):
            self.scroll.set(a,b)
            if (float(a)>0 or float(b)<1)!=bool(self.scroll.place_info()):self.canvas.schedule()
        self.out.configure(yscrollcommand=scroll_view)
        self.choose(getattr(app,'last_lab',None))
    def box(self,size):
        t=tk.Text(self,font=font(CJK,size,False),wrap='word',spacing1=3,spacing3=3,bg=P.PANEL,fg=P.MAIN,insertbackground=P.ACCENT,
                  highlightthickness=0,bd=0,undo=True,selectbackground=P.SELECT,selectforeground='white')
        t.wheel=smooth_text(t)
        return t
    def focus(self,active):
        self.focused=active
        if self.alive:self.canvas.schedule()
    def choose(self,k=None,kind=None):
        if not self.can_leave():return
        self.experiment.select('single')
        if self.key and self.kind:self.rows[self.key]=(self.history,self.outtext,self.input.get('1.0','end-1c'),self.meta,self.wav,self.audio)
        self.stop_audio()
        self.opts={t:[] for t in pg.TASKS}
        for key,s in self.app.specs.items():
            t=s.final_category()
            if t in self.opts and s.port and (s.command or self.external(key)) and (t!=r.JUDGE or key=='laya' or self.app.library.entries.get(key,{}).get('engine')=='judge'):
                self.opts[t].append(key)
        for vals in self.opts.values():vals.sort(key=lambda v:(self.app.runtimes[v].state!='running',v!='qwen35',v not in links.COMMON))
        valid=[v for vals in self.opts.values() for v in vals]
        if k not in valid:k=None
        if not kind:
            if not k:k=next((v for v in valid if self.app.runtimes[v].state=='running'),valid[0] if valid else None)
            kind=self.app.specs[k].final_category() if k else r.CHAT
        if not k:k=next(iter(self.opts[kind]),None)
        self.key=self.app.last_lab=k
        self.kind=kind
        if kind==r.TTS and self.voice not in self.voice_list():self.voice=next(iter(self.voice_list()))
        self.photo_path=None
        self.history,self.outtext,draft,self.meta,self.wav,self.audio=self.rows.get(k,([], '', '', '',None,''))
        self.problem=''
        self.input.delete('1.0','end');self.input.insert('end',draft);self.input.edit_reset();self.out.edit_reset()
        self.display(self.outtext,replace=True)
        self.canvas.schedule()
    def external(self,k):return self.app.library.entries.get(k,{}).get('engine')=='external'
    def pick(self):
        if not self.can_leave():return
        import model_picker as mp
        title,icon = pg.TASKS[self.kind][:2]
        rows = [mp.model(self.app,k,label(self.app,k)) for k in self.opts[self.kind]]
        mp.show(self,'model','选择'+title+'模型',rows,self.key,self.choose,icon=icon)
    def voice_list(self):
        return pg.DESIGN if self.app.library.entries.get(self.key,{}).get('voice_design') else pg.VOICES
    def speaker(self):
        def set_voice(v):self.voice=v;self.canvas.schedule()
        self.menu([(x,x) for x in self.voice_list()],set_voice)
    def display(self,s,tag=None,replace=False):
        self.out.configure(state='normal')
        if replace:self.out.delete('1.0','end');self.outtext=''
        self.out.insert('end',s,tag or ())
        self.outtext+=s
        self.out.see('end')
        self.out.configure(state='disabled')
    def clear(self):
        self.stop_audio()
        self.history=[]
        self.wav=None
        self.photo_path=None
        self.audio=self.meta=self.problem=''
        self.display('',replace=True)
        self.input.delete('1.0','end');self.input.edit_reset()
        self.canvas.schedule()
    def copy(self):
        if not self.outtext:return
        self.clipboard_clear();self.clipboard_append(self.outtext)
        self.app.toast('已复制结果')
    def example(self):
        self.input.delete('1.0','end');self.input.insert('end',pg.guidance(self.kind,self.app.library.entries.get(self.key,{}))[2])
        self.input.focus_set()
    def attach_photo(self):
        if self.photo_path:
            self.photo_path=None
        else:
            self.photo_path=filedialog.askopenfilename(parent=self.app,title='选择本轮图片',
                    filetypes=[('图片','*.jpg *.jpeg *.png *.webp')]) or None
        self.canvas.schedule()

    def select_file(self):
        path=filedialog.askopenfilename(parent=self.app,title='选择小于 25 MB 的音频',filetypes=[('音频文件','*.wav *.mp3 *.m4a *.ogg *.flac *.aac *.webm')])
        if path:self.audio=path;self.canvas.schedule()
    def folder(self):
        if not self.scratch:
            root=Path(self.host.MODEL_ROOT)/'linshu-runtime'/'studio'
            root.mkdir(exist_ok=True,parents=True)
            self.scratch=tempfile.TemporaryDirectory(dir=root)
        return Path(self.scratch.name)
    def stop_audio(self):
        if self.sounds:
            winsound.PlaySound(None,0)
            self.sounds=None
    def play(self):
        if self.sounds:self.stop_audio()
        else:
            try:
                f=self.folder()/'preview.wav';f.write_bytes(self.wav)
                winsound.PlaySound(str(f),winsound.SND_FILENAME|winsound.SND_ASYNC|winsound.SND_NODEFAULT)
                self.sounds=uuid.uuid4().hex
                tag=self.sounds
                with pg.wave.open(pg.io.BytesIO(self.wav),'rb') as wav:
                    ms=int(1000*wav.getnframes()/wav.getframerate())
                def end():
                    if self.alive and tag==self.sounds:self.sounds=None;self.canvas.schedule()
                self.after(ms+200,end)
            except Exception as ex:self.app.toast('试听失败：'+str(ex),'error')
        self.canvas.schedule()
    def save(self):
        name=filedialog.asksaveasfilename(parent=self.app,initialdir=str(self.app.library.store.parent),initialfile='林枢语音.wav',defaultextension='.wav',filetypes=[('波形音频','*.wav')])
        if not name:return
        try:
            with tempfile.NamedTemporaryFile(dir=Path(name).parent,delete=False) as f:
                tmp=Path(f.name);f.write(self.wav)
            try:tmp.replace(name)
            finally:tmp.unlink(missing_ok=True)
            self.app.toast('已保存 WAV 音频')
        except Exception as ex:self.app.toast('保存失败：'+str(ex),'error')
    def mci(self,cmd):
        err=ctypes.windll.winmm.mciSendStringW(cmd,None,0,None)
        if err:
            buf=ctypes.create_unicode_buffer(260)
            ctypes.windll.winmm.mciGetErrorStringW(err,buf,260)
            raise ValueError(buf.value or '请检查麦克风或系统权限')
    def record(self):
        try:
            if not self.recording:
                self.folder()
                self.mci('open new type waveaudio alias linshumic')
                self.mci('record linshumic')
                self.recording=True
                self.limit=self.after(60000,self.record)
            else:
                self.after_cancel(self.limit)
                f=self.folder()/(uuid.uuid4().hex+'.wav')
                self.mci('stop linshumic')
                self.mci('save linshumic "'+str(f)+'"')
                self.mci('close linshumic')
                self.audio=str(f);self.recording=False
        except Exception as ex:
            ctypes.windll.winmm.mciSendStringW('close linshumic',None,0,None)
            self.recording=False
            self.app.toast('录音失败：'+str(ex),'error')
        self.canvas.schedule()
    def can_leave(self):
        if self.experiment.call:
            self.app.toast('请先取消当前请求或等待结果。');return False
        if self.call or self.pending or self.recording:
            self.app.toast('请先停止录音、取消请求或等待本次操作完成。')
            return False
        return True
    def destroy(self):
        self.experiment.cancel()
        if self.call:self.call.cancel()
        if self.recording:ctypes.windll.winmm.mciSendStringW('close linshumic',None,0,None)
        self.stop_audio()
        if self.scratch:
            try:self.scratch.cleanup()
            except OSError:pass
        super().destroy()
    def toggle(self):
        if self.call or self.pending or self.recording or not self.key:return
        if managed.live(self.app.runtimes[self.key]):self.app.stop_model(self.key)
        else:self.app.start_model(self.key)
    def cancel(self):
        if self.call:self.call.cancel()
        if self.pending:
            self.pending=False;self.input.configure(state='normal')
            self.problem='已取消发送，已提交的启动任务会继续。'
        self.canvas.schedule()
    def send(self,event=None):
        if self.experiment.mode!='single' or not self.key or self.call or self.pending or self.recording:return 'break'
        text=self.input.get('1.0','end-1c').strip()
        if self.kind==r.ASR and not self.audio:self.select_file()
        if self.kind==r.ASR and not self.audio:return 'break'
        if self.kind==r.CHAT and self.photo_path and not text:
            text='请描述这张图片。'
        if self.kind!=r.ASR and not text:
            self.input.focus_set()
            self.app.toast('请先输入内容，或点击「填入示例」。')
            return 'break'
        if self.app.manager.busy:return 'break'
        self.problem=''
        self.stop_audio()
        if self.app.runtimes[self.key].state!='running' and not self.external(self.key):
            self.app.start_model(self.key)
            if not self.app.manager.busy:return 'break'
            self.pending=True;self.input.configure(state='disabled');self.canvas.schedule()
            def wait():
                if not self.alive or not self.pending:return
                if self.app.manager.busy:self.after(150,wait);return
                self.pending=False;self.input.configure(state='normal')
                if self.app.runtimes[self.key].state=='running':self.invoke(text)
                else:self.problem='启动未完成，请检查运行日志或端口占用。';self.canvas.schedule()
            self.after(150,wait)
        else:self.invoke(text)
        return 'break'
    def invoke(self,text):
        k=self.key;s=self.app.specs[k];rt=self.app.runtimes[k]
        item=self.app.library.entries.get(k,{})
        chat=self.kind==r.CHAT
        if chat and self.photo_path:
            if rt.adopted or self.external(k):
                self.problem='外部服务不发送图片，请移除图片。'
                self.canvas.schedule()
                return
            item=dict(item,_image=self.photo_path)
        if chat:
            self.input.delete('1.0','end')
            self.display(('' if not self.outtext else '\n\n')+'你\n','me')
            self.display(('【图片】' if self.photo_path else '')+text+'\n')
            self.display('\n'+label(self.app,k)+'\n','bot')
        else:self.display('',replace=True)
        self.wav=None
        self.input.configure(state='disabled')
        call=self.call=pg.Call()
        self.meta='正在等待模型响应'
        self.problem=''
        self.canvas.schedule()
        start=time.monotonic()
        history=list(self.history);voice=self.voice;audio=self.audio
        def worker():
            try:
                if item.get('engine')!='external':
                    owned=getattr(rt,'gate',None) or managed.local_listener(self.host,rt.proc,s)
                    if not owned and not managed.matches(self.host,s):raise ValueError('端口归属发生变化，请重新启动模型。')
                else:
                    import engines
                    if item['name'] not in engines.external(s.port,item['protocol']):raise ValueError('外部服务未提供该模型')
                result=call.run(s,item,text,history,voice,audio,lambda v:self.events.put(('token',v)))
                call.check()
                self.events.put(('ok',result))
            except Exception as ex:self.events.put(('error',str(ex) or type(ex).__name__))
        def poll():
            if not self.alive:return
            updates=[]
            while True:
                try:op,value=self.events.get_nowait()
                except queue.Empty:
                    if updates:self.display(''.join(updates));self.canvas.schedule()
                    self.after(45,poll);return
                if op=='token':
                    if not call.stop.is_set():updates.append(value)
                    continue
                if updates:self.display(''.join(updates))
                self.call=None
                self.input.configure(state='normal')
                if call.stop.is_set() or op=='error':
                    self.meta=''
                    self.problem='请求已取消' if call.stop.is_set() else str(value).replace('\n',' ')[:350]
                    self.display('\n'+self.problem,'bad')
                    if chat:self.input.insert('1.0',text)
                else:
                    reply,self.wav=value
                    self.photo_path=None
                    if chat:self.history=(self.history+[dict(role='user',content=text),dict(role='assistant',content=reply)])[-12:]
                    else:self.display(reply)
                    self.meta=f'用时 {time.monotonic()-start:.2f} 秒'
                self.input.focus_set();self.canvas.schedule()
                return
        threading.Thread(target=worker,daemon=True).start()
        self.after(40,poll)
    def paint(self,c):
        x=30 if c.w>930 else 22;w=c.w-2*x;end=x+w
        k=self.key;t=self.kind
        task_action,hint,_=pg.guidance(t,self.app.library.entries.get(k,{}))
        busy=self.call or self.pending
        freeze=busy or self.recording
        if self.experiment.header(c,x,w):return
        tab=(w-40)//6
        for i,(kind,(name,ic,_,_)) in enumerate(pg.TASKS.items()):
            sel=kind==t
            c.button(x+i*(tab+8),78,tab,41,kind,partial(self.choose,None,kind),ic,name,bold=sel,
                bg=P.ACCENT if sel else P.PANEL,col=P.INK if sel else P.MAIN,hover=P.ACTIVE if sel else P.HOVER,edge=None if sel else P.LINE)
        if not k:
            for widget in (self.out,self.scroll,self.input):widget.place_forget()
            c.rect(x,136,w,c.h-166,16,P.PANEL,P.LINE)
            mid=c.w//2;cy=c.h//2+28
            c.icon(mid,cy-68,pg.TASKS[t][1],P.ACCENT,46)
            c.label(mid,cy-7,'还没有可用的'+pg.TASKS[t][0]+'模型',20,P.MAIN,True,'center')
            c.label(mid,cy+31,'可导入完整模型并安装环境，或连接已有服务。' if t!=r.JUDGE else '可在「推荐模型 → 路由判断」中安装，或使用本机 Laya。',14,P.SUB,False,'center')
            if t==r.JUDGE:self.btn(c,mid-71,cy+65,142,'browse',partial(self.app.open_hub,'market',r.JUDGE),'stack','浏览判断模型','main')
            else:self.btn(c,mid-71,cy+65,142,'browse',self.app.open_hub,'stack','进入模型中心','main')
            return
        s=self.app.specs[k];rt=self.app.runtimes[k]
        external=self.external(k)
        ready=rt.state=='running' or external
        running=managed.live(rt)
        c.rect(x,136,w,68,13,P.PANEL,P.LINE)
        c.icon(x+30,170,'cube',P.ACCENT,20)
        width=w-418
        c.label(x+53,170,label(self.app,k),15,P.MAIN,True,limit=width)
        c.icon(x+width+68,170,'down',P.SUB,16)
        c.hit(x+10,145,width+75,48,'model',self.pick,'切换模型  ·  '+s.name)
        c.label(end-312,170,':'+str(s.port),13,P.SUB)
        status='外部接口' if external else self.app.manager.phase.get(k) or ('运行中' if ready else '启动中' if running else '未启动')
        if getattr(rt,'gate',None):status=rt.gate.status
        c.label(end-223,170,'●  '+status,13,P.GREEN if ready else P.SUB)
        if not external and not freeze and not self.app.manager.busy and (running or not ready):
            self.btn(c,end-126,152,110,'start',self.toggle,'stop' if running else 'play','停止模型' if running else '启动模型','tint')
        else:c.label(end-21,170,'仅连接' if external or rt.adopted else '处理中',13,P.DIM,False,'e')
        top=220
        ht=min(201,max(152,c.h//4))
        bottom=c.h-ht-36
        c.rect(x,top,w,bottom-top,14,P.PANEL,P.LINE)
        c.label(x+20,top+26,'对话记录' if t==r.CHAT else '体验结果',15,P.MAIN,True)
        c.label(x+115,top+26,('正在加载模型…' if self.pending else self.meta),13,P.SUB,limit=w-398)
        if not freeze:
            c.button(end-161,top+10,68,31,'copy',self.copy,'copy','复制',n=15)
            c.button(end-86,top+10,68,31,'clear',self.clear,'close','清空',n=15)
        c.rect(x+20,top+51,w-40,1,0,P.LINE)
        if not self.outtext:
            self.out.place_forget();self.scroll.place_forget()
            cy=(bottom+top+52)//2
            if bottom-top>220:
                c.rect(c.w//2-28,cy-66,56,56,16,P.TINT)
                c.icon(c.w//2,cy-38,pg.TASKS[t][1],P.ACCENT,27)
                cy+=31
            c.label(c.w//2,cy-10,('等待本地模型响应…' if busy else {r.CHAT:'今天想聊些什么？',r.EMBED:'两段话，意思有多接近？',r.RANK:'哪条内容与问题最相关？',r.JUDGE:'输入内容，看看模型如何判断',r.TTS:'试听不同的声音',r.ASR:'把录音转为文字'}[t]),18,P.MAIN,True,'center')
            c.label(c.w//2,cy+22,'仅调用本机接口，体验记录不写入林枢历史文件。',13,P.DIM,False,'center')
        else:
            self.out.place(x=x+20,y=top+61,width=w-46,height=bottom-top-74)
            if self.out.yview()!=(0.,1.):self.scroll.place(x=end-20,y=top+61,width=11,height=bottom-top-76)
            else:self.scroll.place_forget()
        y=bottom+14
        c.rect(x,y,w,ht,14,P.PANEL,P.ACCENT if self.focused else P.EDGE)
        c.label(x+19,y+24,hint,13,P.SUB,limit=w-240)
        if t==r.ASR:
            self.input.place_forget()
            c.label(x+22,y+ht//2-7,Path(self.audio).name if self.audio else 'WAV、MP3、M4A、FLAC   ·   小于 25 MB',15,P.MAIN,True,limit=w-60)
        else:
            self.input.place(x=x+19,y=y+40,width=w-38,height=ht-101)
            if not freeze:c.button(end-111,y+8,97,31,'example',self.example,'file','填入示例',col=P.ACCENT,n=15)
        by=y+ht-50
        import vision
        if not busy and t==r.CHAT and vision.enabled(self.app.library.entries.get(k,{})):
            self.btn(c,x+16,by,114,'vision',self.attach_photo,'photo','移除图片' if self.photo_path else '本机看图','tint')
            c.label(x+142,by+18,self.problem or (Path(self.photo_path).name if self.photo_path else '仅本轮 · 选图后可直接发送'),13,P.RED if self.problem else P.DIM,limit=w-333)
        elif not busy and t==r.TTS:
            self.btn(c,x+16,by,134,'voice',self.speaker,'down',self.voice)
            if self.wav:
                self.btn(c,x+160,by,96,'listen',self.play,'wave','停止' if self.sounds else '试听','tint')
                self.btn(c,x+266,by,105,'save',self.save,'file','保存音频')
        elif not busy and t==r.ASR:
            if not self.recording:self.btn(c,x+16,by,112,'upload',self.select_file,'folder','选择文件')
            self.btn(c,x+141,by,138,'mic',self.record,'mic','结束录音' if self.recording else '麦克风 · 60s','tint')
        else:
            c.label(x+20,by+18,self.problem or actual(self.app,k) or ('外部服务' if external else '本机推理   ·   Ctrl + Enter'),13,P.RED if self.problem else P.DIM,limit=w-222)
        if busy:self.btn(c,end-156,by,140,'cancel',self.cancel,'close','取消请求')
        elif not self.recording:
            action='发送' if t==r.CHAT else task_action
            self.btn(c,end-176,by,160,'send',self.send,'play',action if ready else '启动并'+action.removeprefix('开始'),'main')
