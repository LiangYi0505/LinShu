"""Two in-memory Tk log views. Workers only send service keys, never touch Tk."""
import tkinter as tk
import customtkinter as ctk
import links
from ink import MONO,CJK
from themes import palette as P
from motion import smooth_text

MAIN='main'
SNOW='snow'
NAMES={MAIN:'模型与系统',SNOW:'桥接服务'}
def channel(key,spec=None):
    # Do not classify message contents, aliases, or the generic "bridge" flag:
    # llama.cpp's API adapter is a bridge too.
    if key in ('snowluma',links.BR) or getattr(spec,'group','')=='snowluma' or (spec is not None and
            (spec.final_category() if hasattr(spec,'final_category') else getattr(spec,'category',''))=='桥接协议'):
        return SNOW
    return MAIN

class Stream:
    def __init__(self,app,kind,colors):
        self.name=NAMES[kind]
        self.follow=tk.BooleanVar(app,True)
        self.text=ctk.CTkTextbox(app,fg_color=P.LOG,text_color=P.MAIN,corner_radius=8,
                font=(MONO,14),wrap='none',scrollbar_button_color=P.SCROLL,
                scrollbar_button_hover_color=P.SCROLL_HOVER,border_width=0)
        self.text.configure(state='disabled')
        self.raw=self.text._textbox
        self.wheel=smooth_text(self.raw)
        self.text._y_scrollbar.bind('<ButtonPress-1>',self.wheel.reset,add='+')
        self.lines=0
        self.last=''
        self.unread=0
        self.visible=False
        self.tail=True
        self.anchor=False
        self.idle=None
        self.empty=tk.Label(app,font=(CJK,-13),fg=P.DIM,bg=P.LOG,
                text='暂无桥接服务日志；SnowLuma 和其他桥接协议的记录会显示在这里。' if kind==SNOW else '暂无模型或系统日志。')
        self.theme(colors)
    def theme(self,colors):
        if self.text.cget('fg_color')!=P.LOG:
            self.text.configure(fg_color=P.LOG,text_color=P.MAIN,scrollbar_button_color=P.SCROLL,
                                scrollbar_button_hover_color=P.SCROLL_HOVER)
        for level,color in colors.items():self.text.tag_config(level,foreground=color)
        self.empty.configure(bg=P.LOG,fg=P.DIM)
    def at_bottom(self):
        if not self.visible or self.idle is not None or not self.raw.winfo_ismapped():return self.tail
        return self.wheel.timer is None and self.raw.yview()[1]>=.9999
    def hide(self):
        if not self.visible:return
        self.tail=self.at_bottom()
        if self.idle is not None:
            self.raw.after_cancel(self.idle)
            self.idle=None
        elif self.raw.winfo_ismapped() and self.lines:
            self.raw.mark_set('read_top','@0,0')
            self.raw.mark_gravity('read_top','left')
            self.anchor=True
        self.visible=False
        self.wheel.reset()
        self.text.place_forget()
        self.empty.place_forget()
    def restore(self):
        self.idle=None
        if not self.visible:return
        if self.follow.get() and self.tail:
            self.raw.yview_moveto(1.0)
        elif self.anchor:self.raw.yview('read_top')
    def show(self,left,y,width,height):
        self.tail=self.at_bottom()
        self.visible=True
        self.unread=0
        self.text.configure(width=width,height=height)
        self.text.place(x=left,y=y)
        self.empty_at=(left+width//2,y+height//2)
        if not self.lines:self.show_empty()
        if self.idle is None:self.idle=self.raw.after_idle(self.restore)
    def show_empty(self):
        if self.visible:
            x,y=self.empty_at
            self.empty.place(x=x,y=y,anchor='center')
            self.empty.lift()
    def toggle(self):
        self.wheel.reset()
        self.follow.set(not self.follow.get())
        if self.follow.get():
            self.tail=True
            if self.visible:self.raw.yview_moveto(1.0)
    def append(self,entries,limit,stamp):
        if not entries:return
        follow=self.follow.get() and self.at_bottom()
        self.empty.place_forget()
        self.last=stamp[1:9]+'    '+entries[-1][1].split('\n',1)[0][:250]
        if not self.visible:self.unread=min(100,self.unread+len(entries))
        # One Tcl insert per batch. Native tags cover multi-line messages and emoji.
        chunks=[]
        added=0
        for level,text,name in entries:
            chunks.extend([stamp,('time',),'['+str(name)+'] ',('model',),text+'\n',(level,)])
            added+=1+text.count('\n')
        t=self.raw
        t.configure(state='normal')
        try:
            t.insert('end',*chunks)
            self.lines+=added
            if self.lines>limit:
                t.delete('1.0',str(self.lines-limit+1)+'.0')
                self.lines=limit
        finally:t.configure(state='disabled')
        if follow:
            self.tail=True
            if self.visible:t.yview_moveto(1.0)
    def clear(self):
        self.wheel.reset()
        self.raw.configure(state='normal')
        try:self.raw.delete('1.0','end')
        finally:self.raw.configure(state='disabled')
        self.anchor=False
        self.tail=True
        self.lines=self.unread=0
        self.last=''
        self.show_empty()

def tabs(app,c,x):
    if SNOW not in app.streams:return x
    c.rect(x,12,244,38,10,P.PANEL,P.LINE)
    for i,kind in enumerate((MAIN,SNOW)):
        pane=app.streams[kind]
        on=app.log_kind==kind
        left=x+4+119*i
        k='logs-'+kind
        hot=c.active==k
        if on or hot:c.rect(left,16,117,30,7,P.TINT if on else P.HOVER)
        count=pane.unread
        color=P.ACCENT if on else P.SUB
        if count:
            num=str(count) if count<100 else '99+'
            c.label(left+44,31,pane.name,13,color,on,'center')
            c.rect(left+83,21,30,20,9,P.ACCENT if not on else P.PANEL)
            c.label(left+98,31,num,11,P.INK if not on else P.ACCENT,True,'center')
        else:c.label(left+58,31,pane.name,13,color,on,'center')
        tip='SnowLuma 与其他消息桥接协议的运行记录' if kind==SNOW else '模型、接口适配和林枢系统记录'
        c.hit(left,15,117,32,k,lambda key=kind:app.select_log(key),tip)
    return x+258
