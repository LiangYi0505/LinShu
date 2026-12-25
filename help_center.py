"""Embedded help: keep the current workspace alive beneath the manual."""
import sys,tempfile,json,re
from pathlib import Path
from functools import partial
import tkinter as tk
from ink import CJK,Sheet,font,measure
from themes import palette as P
from guide_content import TOPICS,TOUR

def wrap(text,width,size=14):
    f=font(CJK,size,False)
    lines=[]
    while text:
        a,b=1,len(text)
        while a<b:
            m=(a+b+1)//2
            if measure(f,text[:m])<=width:a=m
            else:b=m-1
        if a<len(text) and text[a].isascii() and not text[a].isspace():
            word=re.search(r'[A-Za-z0-9_./:+-]+$',text[:a])
            if word and word.start()>0:a=word.start()
        if a<len(text) and text[a] in '。；，、）？！：':a+=1
        lines.append(text[:a]);text=text[a:].lstrip()
    return lines

class Guide:
    def __init__(self,app,root):
        self.app=app
        self.path=Path(root)/'linshu_help.json'
        self.panel=None
        self.step=None
        self.finished=False
        self.new=True
        self.visible=False
        self.persist=getattr(sys,'frozen',False) and not any(s.startswith('--check') for s in sys.argv)
        self.timer=None
        try:
            data=json.loads(self.path.read_text(encoding='utf8'))
            self.new=not data.get('seen')
            self.finished=bool(data.get('finished'))
            n=data.get('step')
            if type(n) is int and 0<=n<len(TOUR):self.step=n
        except Exception:pass
        app.bind('<F1>',self.toggle,add='+')
        app.nav.bind('<ButtonPress-1>',lambda e:self.close(),add='+')
        if self.persist and self.new:app.after(700,self.remind)
    def save(self):
        if not self.persist:return
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent,delete=False) as f:
                tmp=Path(f.name)
                f.write(json.dumps(dict(seen=not self.new,step=self.step,finished=self.finished)).encode())
            try:tmp.replace(self.path)
            finally:tmp.unlink(missing_ok=True)
        except OSError:self.app.log('warn','未能保存帮助提示偏好，本次会话仍然有效。')
    def refresh(self):
        a=self.app
        if a._closing:return
        a.redraw()
        page=a.content_page
        if hasattr(page,'top'):page.top.schedule()
    def remind(self):
        if self.app._closing or self.panel or not self.new:return
        if not self.app.winfo_viewable():
            self.app.after(900,self.remind);return
        self.visible=True
        self.new=False
        self.save()
        self.refresh()
        self.timer=self.app.after(12500,self.dismiss)
    def dismiss(self):
        if self.timer:self.app.after_cancel(self.timer);self.timer=None
        if not self.visible and not self.new:return
        was_new=self.new
        self.visible=False
        self.new=False
        if was_new:self.save()
        self.refresh()
    def button(self,c,end,mid):
        c.button(end-88,mid-18,88,36,'help',self.open,'help','帮助',tip='新手引导与使用说明    F1',
                 bg=P.PANEL,hover=P.TINT,col=P.ACCENT,edge=P.ACCENT_EDGE,n=18,bold=True)
        if self.new or self.visible or self.step is not None:
            c.rect(end-12,mid-14,8,8,4,P.ORANGE)
    def hint_card(self,c,end,y):
        if not self.visible:return
        x=end-250
        c.rect(x,y,240,64,12,P.TINT if c.active=='new-help' else P.PANEL,P.ACCENT_EDGE)
        c.rect(x+12,y+14,35,35,10,P.TINT)
        c.icon(x+29,y+31,'book',P.ACCENT,21)
        c.label(x+58,y+21,'第一次使用林枢？',14,P.MAIN,True)
        c.label(x+58,y+43,'点这里，6 步上手',12,P.ACCENT)
        c.hit(x,y,204,64,'new-help',self.start)
        c.button(x+203,y+5,31,30,'dismiss-help',self.dismiss,'close',n=14,tip='知道了，不再提醒')
    def toggle(self,*args):
        if self.panel:self.close()
        else:self.open()
        return 'break'
    def start(self):
        self.open()
        if self.panel:self.panel.guide(0)
    def open(self):
        a=self.app
        if self.panel:return self.panel
        if a._closing or a.grab_current():return
        if getattr(a.content_page,'transition',None):return a.toast('主题切换完成后再打开帮助。')
        if getattr(a.content_page,'recording',False):return a.toast('请先结束录音。')
        self.dismiss()
        a.hide_hint()
        self.focus=a.focus_get()
        self.panel=Manual(self)
        self.layout()
        self.panel.update_idletasks()
        self.panel.canvas.focus_set()
        return self.panel
    def layout(self):
        if self.panel is None:return
        a=self.app
        nw=72 if a.compact else 226
        self.panel.place(x=nw,y=0,width=a.winfo_width()-nw,height=a.winfo_height())
        self.panel.lift()
        if a.note.winfo_ismapped():a.note.lift()
    def close(self):
        if not self.panel:return
        old=self.panel
        self.panel=None
        self.app.hide_hint()
        old.destroy()
        if self.focus and self.focus.winfo_exists() and self.focus.winfo_ismapped():self.focus.focus_set()
        else:self.app.nav.focus_set()
        self.refresh()
    def jump(self,key):
        a=self.app
        page=a.content_page
        if getattr(page,'busy',False) or getattr(page,'pending',False) or getattr(page,'call',None):
            return a.toast('任务尚未结束，请稍后再切换页面。')
        if getattr(page,'screen','')=='preview':
            return a.toast('请先完成或取消当前导入预览。')
        self.close()
        destinations=dict(hardware=a.open_hardware,lab=a.open_lab,scheduler=a.open_scheduler,
                          dashboard=a.back_to_dashboard,log=a.full_log,settings=a.open_settings,
                          quick=a.open_quick_start)
        if key=='dashboard':
            if not a.specs:a.open_hub();a.toast('入库第一个模型后即可进入控制台。')
            else:a.select_cat(sys.modules[a.__class__.__module__].ALL)
        elif key in destinations:
            if key!='log' or page is not None or not a.logs_full:destinations[key]()
        else:a.open_hub(key)
        if self.step is not None:a.toast('按 F1 返回帮助，继续新手引导。',ms=2300)

class Manual(tk.Frame):
    def __init__(self,owner):
        a=self.app=owner.app
        super().__init__(a,bg=P.BASE)
        self.owner=owner
        self.head=Sheet(self,P.BASE,self.header)
        self.canvas=Sheet(self,P.BASE,self.draw)
        self.head.bind('<MouseWheel>',self.canvas.wheel)
        self.mode='home'
        self.index=0
        self.previous='home'
        self.origin=0
        self.banner=None
        self.q=tk.StringVar(self,'')
        self.edit=tk.Entry(self.head,textvariable=self.q,bg=P.PANEL,fg=P.MAIN,bd=0,relief='flat',font=font(CJK,14,False),highlightthickness=0,insertbackground=P.ACCENT,selectbackground=P.SELECT,selectforeground='#ffffff')
        self.edit.bind('<FocusIn>',self.search_style)
        self.edit.bind('<FocusOut>',self.search_style)
        self.edit.bind('<Return>',self.first)
        self.query_trace=self.q.trace_add('write',self.changed)
        self.bind('<Configure>',self.resize)
        self.head.place(x=0,y=0,relwidth=1,height=86)
        self.canvas.place(x=0,y=86,relwidth=1,relheight=1,height=-86)
        self.matches=[]
    def destroy(self):
        self.q.trace_remove('write',self.query_trace)
        super().destroy()
    def hint(self,*args):self.app.hint(*args)
    def hide_hint(self):self.app.hide_hint()
    def resize(self,e):
        if e.widget==self:self.search_style()
    def search_style(self,*args):
        self.head.schedule()
        if self.mode in ('home','results') and (self.q.get() or self.focus_get()==self.edit):
            pad,end=self.bounds(self.winfo_width())
            size=min(404,end-pad-300)
            self.edit.place(x=end-137-size+39,y=29,width=max(70,size-75),height=26)
        else:self.edit.place_forget()
    def bounds(self,w):
        pad=30 if w>920 else 22
        return pad,w-pad
    def focus_search(self,*args):
        if self.mode not in ('home','results'):self.changed()
        end=self.winfo_width()
        pad,end=self.bounds(self.winfo_width())
        size=min(404,end-pad-300)
        self.edit.place(x=end-137-size+39,y=29,width=max(70,size-75),height=26)
        self.edit.update_idletasks()
        self.edit.focus_set()
        self.edit.selection_range(0,'end')
        return 'break'
    def first(self,*_):
        if self.matches and self.mode=='results':self.article(self.matches[0])
        return 'break'
    def changed(self,*_):
        query=self.q.get().strip().lower().split()
        self.matches=[]
        for i,(title,_,_,description,_,action,sections) in enumerate(TOPICS):
            body=' '.join([title,description,action]+[s for pair in sections for s in pair]).lower()
            if all(q in body for q in query):self.matches.append(i)
        self.matches.sort(key=lambda i:not all(q in TOPICS[i][0].lower() for q in query))
        self.show('results' if query else 'home')
    def show(self,mode,index=0,offset=0):
        self.mode,self.index=mode,index
        self.canvas._wheel.reset()
        self.canvas.offset=offset
        self.canvas.active=self.head.active=None
        self.hide_hint()
        self.search_style()
        self.canvas.schedule()
    def home(self):
        self.canvas.focus_set()
        self.q.set('')
        self.show('home')
    def back(self):
        if self.mode=='article':
            self.show(self.previous,self.owner.step or 0,self.origin)
        elif self.mode!='home' or self.q.get():self.home()
        else:self.owner.close()
        return 'break'
    def article(self,i):
        if self.mode!='article':
            self.previous=self.mode
            self.origin=self.canvas.offset
        self.canvas.focus_set()
        self.show('article',i)
    def guide(self,i):
        self.owner.step=i
        self.owner.save()
        self.canvas.focus_set()
        self.show('guide',i)
    def complete(self):
        self.owner.step=None
        self.owner.finished=True
        self.owner.save()
        self.home()
        self.app.toast('新手引导已完成，可随时重看。',ms=1700)
    def copy(self):
        t=TOPICS[self.index]
        self.clipboard_clear();self.clipboard_append(t[0]+'\n\n'+'\n\n'.join(k+'\n'+v for k,v in t[-1]))
        self.app.toast('已复制本篇说明')
    def btn(self,c,x,y,w,key,fn,ic,title,main=False):
        c.button(x,y,w,36,key,fn,ic,title,n=16,bold=main,bg=P.ACCENT if main else P.PANEL,col=P.INK if main else P.MAIN,hover=P.ACTIVE if main else P.TINT,edge=None if main else P.EDGE)
    def header(self,c):
        x,end=self.bounds(c.w)
        c.label(x,42,'帮助中心',25,P.MAIN,True)
        if self.mode in ('home','results'):
            size=min(404,end-x-300);l=end-137-size
            c.rect(l,23,size,38,10,P.PANEL,P.ACCENT if self.focus_get()==self.edit else P.EDGE)
            c.icon(l+20,42,'search',P.SUB,17)
            if not self.q.get() and self.focus_get()!=self.edit:c.label(l+40,42,'搜索教程、术语或问题',13,P.DIM)
            c.hit(l,23,size,38,'search',self.focus_search,'Ctrl + F')
            if self.q.get():c.button(l+size-36,25,32,34,'clear',self.home,'close')
        else:
            self.btn(c,end-261,24,124,'back',self.back,'back','返回目录' if self.previous!='guide' or self.mode=='guide' else '返回引导')
        self.btn(c,end-124,24,124,'close',self.owner.close,'close','关闭帮助')
        c.rect(x,85,end-x,1,0,P.LINE)
    def hero(self,w,h):
        from hub_ui import HubPage
        return HubPage.hero_image(self,w,h)
    def draw(self,c):
        x,end=self.bounds(c.w)
        w=end-x
        if w<450:return
        if self.mode=='guide':return self.steps(c,x,w,end)
        if self.mode=='article':return self.read(c,x,w,end)
        if self.mode=='results':
            c.extent(95+len(self.matches)*82)
            y=29-c.offset
            c.label(x,y,'找到 '+str(len(self.matches))+' 篇说明',18,P.MAIN,True)
            if not self.matches:
                c.label(x,y+58,'换一个关键词试试，例如「启动」「显存」「端口」或「语音」。',15,P.SUB)
                self.btn(c,x,y+98,130,'reset',self.home,'back','查看全部')
            for i in self.matches:
                y+=82
                self.row(c,x,y-45,w,i)
            c.scrollbar(5,16,32,3)
            return
        h=172 if c.h>=665 else 145
        gap=14
        ch=123 if c.h>=665 else 108
        c.extent(20+h+65+2*ch+gap+62+(len(TOPICS)-6)*59+22)
        y=18-c.offset
        c.pic(x,y,self.hero(w,h),'nw')
        step=self.owner.step
        c.label(x+26,y+34,'新手引导',22,P.MAIN,True)
        subtitle='从选择第一个模型，到发出第一次请求。' if step is None else f'上次看到第 {step+1} 步：'+TOUR[step][0]
        c.label(x+26,y+68,subtitle,14,P.SUB)
        title='继续引导' if step is not None else '重新观看' if self.owner.finished else '开始引导'
        self.btn(c,x+26,y+h-56,127,'tour',partial(self.guide,step or 0),'play',title,True)
        if step is not None:self.btn(c,x+165,y+h-56,113,'reset-tour',partial(self.guide,0),'restart','从头开始')
        else:c.label(x+172,y+h-38,'6 个步骤   ·   随时退出',13,P.SUB)
        self.btn(c,end-165,y+h-56,141,'open-quick',partial(self.owner.jump,'quick'),'book','快速开始')
        y+=h
        c.label(x,y+34,'使用说明',18,P.MAIN,True)
        c.label(end,y+34,'离线可用    /    F1 打开帮助',13,P.DIM,False,'e')
        y+=63
        for i,(title,ic,color,desc,*_) in enumerate(TOPICS[:6]):
            l=x+(w+gap)*(i%3)//3
            cw=x+(w+gap)*(i%3+1)//3-l-gap
            top=y+(i//3)*(ch+gap)
            key='topic'+str(i)
            hot=c.active==key
            c.rect(l,top,cw,ch,13,P.HOVER if hot else P.PANEL,P.ACCENT_EDGE if hot else P.LINE)
            c.rect(l+16,top+13,33,33,10,getattr(P,color+'_BG'))
            c.icon(l+32,top+29,ic,getattr(P,color),19)
            c.icon(l+cw-24,top+29,'next',P.ACCENT if hot else P.DIM,17)
            c.label(l+16,top+ch-45,title,15,P.MAIN,True,limit=cw-30)
            c.label(l+16,top+ch-21,desc,12,P.SUB,limit=cw-30)
            c.hit(l,top,cw,ch,key,partial(self.article,i),desc)
        y+=ch*2+gap
        c.label(x,y+34,'常见问题与操作',18,P.MAIN,True)
        y+=61
        for i in range(6,len(TOPICS)):
            self.row(c,x,y,w,i,True)
            y+=59
        c.scrollbar(5,16,32,3)
    def row(self,c,x,y,w,i,small=False):
        title,ic,clr,desc=TOPICS[i][:4]
        key='topic'+str(i)
        h=51 if small else 73
        c.rect(x,y,w,h,11,P.HOVER if c.active==key else P.PANEL,P.LINE)
        c.icon(x+26,y+h//2,ic,getattr(P,clr),19)
        c.label(x+50,y+(25 if small else 23),title,14,P.MAIN,True)
        if not small:c.label(x+50,y+48,desc,13,P.SUB)
        else:c.label(x+w-52,y+25,desc,12,P.DIM,False,'e',limit=w-348)
        c.icon(x+w-24,y+h//2,'next',P.SUB,16)
        c.hit(x,y,w,h,key,partial(self.article,i))
    def steps(self,c,x,w,end):
        i=self.index
        title,key,action,topic,main,extra=TOUR[i]
        n=len(TOUR)
        small=c.h<635
        hh=125 if small else 154
        c.extent(hh+381)
        y=20-c.offset
        c.pic(x,y,self.hero(w,hh),'nw')
        c.label(x+26,y+29,f'新手引导    /    第 {i+1} 步，共 {n} 步',14,P.ACCENT,True)
        c.label(x+26,y+hh//2+4,title,23,P.MAIN,True)
        for j in range(n):
            k='stage'+str(j);left=x+26+j*53
            c.rect(left,y+hh-27,44,5,2,P.ACCENT if j<=i else P.EDGE)
            c.hit(left-3,y+hh-39,50,28,k,partial(self.guide,j),TOUR[j][0])
        y+=hh+19
        c.rect(x,y,w,250,14,P.PANEL,P.LINE)
        c.icon(x+30,y+30,TOPICS[topic][1],P.ACCENT,21)
        c.label(x+54,y+30,'跟着做',16,P.MAIN,True)
        for j,line in enumerate(wrap(main,w-54,15)):c.label(x+25,y+68+j*24,line,15,P.MAIN)
        c.rect(x+23,y+113,w-46,58,10,P.TINT)
        c.icon(x+45,y+142,'help',P.ACCENT,18)
        lines=wrap(extra,w-116)
        for j,line in enumerate(lines):c.label(x+66,y+142+(2*j-len(lines)+1)*11,line,14,P.ACCENT)
        self.btn(c,x+23,y+191,164,'visit',partial(self.owner.jump,key),'next',action,True)
        self.btn(c,x+199,y+191,122,'more',partial(self.article,topic),'book','详细说明')
        c.label(end-25,y+209,'操作后按 F1 可继续引导',13,P.SUB,False,'e')
        y+=272
        if i:self.btn(c,x,y,105,'prev',partial(self.guide,i-1),'back','上一步')
        self.btn(c,end-234,y,105,'skip',self.home,None,'稍后继续')
        self.btn(c,end-117,y,117,'next',self.complete if i==n-1 else partial(self.guide,i+1),'check' if i==n-1 else 'next','完成引导' if i==n-1 else '下一步',True)
        c.scrollbar(5,16,32,3)
    def read(self,c,x,w,end):
        i=self.index
        title,ic,clr,desc,key,action,sections=TOPICS[i]
        rows=[(name,wrap(body,w-98,15)) for name,body in sections]
        total=185+sum(65+len(lines)*26 for _,lines in rows)
        c.extent(total)
        y=22-c.offset
        c.rect(x,y,49,49,14,getattr(P,clr+'_BG'))
        c.icon(x+24,y+24,ic,getattr(P,clr),25)
        c.label(x+64,y+13,title,20,P.MAIN,True)
        c.label(x+64,y+41,desc,13,P.SUB)
        self.btn(c,end-279,y+7,111,'copy',self.copy,'copy','复制说明')
        self.btn(c,end-156,y+7,156,'visit',partial(self.owner.jump,key),'next',action,True)
        y+=76
        for j,(name,lines) in enumerate(rows):
            height=53+len(lines)*26
            c.rect(x,y,w,height,13,P.PANEL,P.LINE)
            c.rect(x+18,y+14,26,26,8,P.TINT)
            c.label(x+31,y+27,str(j+1),13,P.ACCENT,True,'center')
            c.label(x+58,y+27,name,16,P.MAIN,True)
            for v,line in enumerate(lines):c.label(x+58,y+58+26*v,line,15,P.SUB)
            y+=height+12
        if i:self.btn(c,x,y+7,110,'prev',partial(self.article,i-1),'back','上一篇')
        if i+1<len(TOPICS):self.btn(c,end-110,y+7,110,'next',partial(self.article,i+1),'next','下一篇')
        c.scrollbar(5,16,32,3)
