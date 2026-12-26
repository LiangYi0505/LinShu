"""One lightweight, page-local model picker. Rows are snapshots, not service commands."""
from dataclasses import dataclass
from functools import partial
import tkinter as tk

from ink import Surface, CJK, font, measure
from themes import palette as P


@dataclass(frozen=True)
class Row:
    key: object
    title: str
    detail: str = ''
    status: str = ''
    tone: str = 'SUB'


def model(app, key, name, category=''):
    rt = app.runtimes[key]
    spec = app.specs[key]
    external = (rt.adopted or app.library.entries.get(key, {}).get('engine') == 'external'
                or not spec.command)
    origin = '外部服务' if external else '本机模型'
    detail = ' · '.join(s for s in (category, origin, '端口 '+str(spec.port) if spec.port else '') if s)
    if not external:
        item=app.library.entries.get(key,{})
        if item.get('repo') and item.get('engine')=='gguf':
            import math,engines,machine_fit as mf
            v=next((v for v in engines.RECIPES if v['repo']==item['repo'] and
                    v.get('rev','')==item.get('revision','') and 'kv_per_token' in v),None)
            if v:
                ctx=v.get('context',mf.CONTEXT)
                need=math.ceil(v['size']/mf.MB)+math.ceil(v['kv_per_token']*ctx/mf.MB)+580
                detail=' · '.join(filter(None,(category or v['kind'],'全显存约 '+mf.gb(need),
                            '端口 '+str(spec.port) if spec.port else '本机模型')))
    phase = app.manager.phase.get(key)
    if phase:
        return Row(key, name, detail, phase, 'SUN')
    if rt.state == 'running':
        gate = getattr(rt, 'gate', None)
        return Row(key, name, detail, gate.status if gate else '运行中', 'GREEN')
    if rt.state == 'error':
        return Row(key, name, detail, '异常', 'RED')
    return Row(key, name, detail, '未连接' if external else '未启动')


def matches(rows, query):
    tokens = query.casefold().split()
    return [r for r in rows if all(t in (r.title+' '+r.detail+' '+r.status).casefold() for t in tokens)]


def show(page, anchor, title, rows, current, choose, actions=(), icon='cube', *, picker_type=None):
    page.close_menu()
    if not rows and not actions:
        return
    popup = (picker_type or Picker)(page, anchor, title, rows, current, choose, actions, icon)
    page._popup_menu = popup
    popup.open()


class Picker(Surface):
    MIN_WIDTH, MAX_WIDTH = 424, 492
    SEARCH_AFTER = 7
    SEARCH_HINT = '搜索名称、用途或状态'
    EMPTY = '还没有可选模型'
    NO_MATCH = '没有匹配的模型'
    ROW = 57
    ACTION = 36

    def __init__(self, page, anchor, title, rows, current, choose, actions, icon):
        super().__init__(page, P.BASE, self.paint)
        self.page, self.title, self.title_icon = page, title, icon
        self.rows, self.actions = list(rows), list(actions)
        self.current, self.choose = current, choose
        self.visible = self.rows
        self.search = None
        self.cursor = next((i for i,r in enumerate(rows) if r.key == current), 0)
        self.first = 0
        self.keyboard = self.action_focus = False
        self.scroll_grip = None
        self.anchor = anchor
        self.header = 49
        if len(rows) > self.SEARCH_AFTER:
            self.query = tk.StringVar(self)
            self.search = tk.Entry(self, textvariable=self.query, bg=P.FIELD, fg=P.MAIN,
                                   insertbackground=P.ACCENT, font=font(CJK,14,False),
                                   bd=0, highlightthickness=0, relief='flat')
            self.query.trace_add('write', self.filter)
            self.header += 42
        self.footer = 10 + (10+len(actions)*self.ACTION if actions else 0)
        for widget in (self, self.search):
            if widget is None:
                continue
            widget.bind('<Escape>', self.dismiss)
            widget.bind('<Return>', self.enter)
            widget.bind('<KP_Enter>', self.enter)
            widget.bind('<Up>', partial(self.move_cursor, -1))
            widget.bind('<Down>', partial(self.move_cursor, 1))
            widget.bind('<MouseWheel>', self.wheel)
            widget.bind('<FocusOut>', self.lost)
            widget.bind('<Tab>', self.dismiss)
            widget.bind('<Control-f>', lambda e: 'break')
        self.bind('<Button-3>', self.dismiss)
        self.bind('<Unmap>', self.dismiss)

    def open(self):
        page = self.page
        area = next((t[:4] for t in page.canvas.targets if t[4]==self.anchor), (10,0,460,60))
        x, top, right, bottom = area
        width = min(max(right-x, self.MIN_WIDTH), self.MAX_WIDTH, page.winfo_width()-16)
        room = page.winfo_height()-16
        below, above = room-bottom, top-16
        n = min(6, max(1,len(self.rows)))
        space = max(above,below)
        fixed = self.header + self.footer
        if space < fixed+min(3,n)*self.ROW:
            space = room
        self.count = max(1, min(n,(space-fixed)//self.ROW))
        height = fixed+self.count*self.ROW
        left = max(8, min(x,page.winfo_width()-width-8))
        y = bottom+6 if below>=height or below>=above else top-height-6
        y = max(8,min(y,page.winfo_height()-height-8))
        self.reveal()
        self.place(x=left,y=y,width=width,height=height)
        tk.Misc.tkraise(self)
        if self.search:
            self.search.place(x=46,y=52,width=3,height=25)
        self.resize_id = page.bind('<Configure>', self.dismiss, add='+')
        self.after_idle(self.activate)

    def activate(self):
        if self.page._popup_menu is not self or not self.winfo_viewable():
            return
        self.grab_set()
        (self.search or self).focus_set()
        self.draw()

    def destroy(self):
        if getattr(self,'resize_id',None):
            self.page.unbind('<Configure>',self.resize_id)
            self.resize_id = None
        if self.page._popup_menu is self:
            self.page._popup_menu = None
        super().destroy()

    def lost(self, event):
        if self.page._popup_menu is self:
            self.after_idle(self.check_focus)

    def check_focus(self):
        w = self.focus_get()
        if w is not self and (w is None or w is not self.search):
            self.dismiss()

    def dismiss(self, event=None):
        if self.page._popup_menu is self:
            self.page.hide_hint()
            self.page.close_menu()
        return 'break'

    def filter(self,*args):
        self.search.place_configure(width=self.winfo_width()-74 if self.query.get() else 3)
        self.visible = matches(self.rows,self.query.get())
        self.first = self.cursor = 0
        self.action_focus = False
        self.active = self.pressed = None
        self.keyboard = True
        self.draw()

    def reveal(self):
        if self.cursor < len(self.visible):
            self.first = max(0,min(self.cursor,max(self.first,self.cursor-self.count+1)))

    def move_cursor(self, step, event):
        n = len(self.visible) + len(self.actions)
        if n:
            if not self.visible and not self.action_focus:
                self.cursor = 0 if step > 0 else n-1
            else:
                self.cursor = (self.cursor+step)%n
            self.action_focus = self.cursor>=len(self.visible)
            self.keyboard = True
            self.active = None
            self.reveal()
            self.draw()
        return 'break'

    def enter(self,event):
        # An unmatched search must never trigger a footer command on plain Enter.
        if self.visible or not self.search or not self.query.get().strip() or self.action_focus:
            self.invoke(self.cursor)
        return 'break'

    def invoke(self,i):
        entries = self.visible+self.actions
        if not 0 <= i < len(entries):
            return
        key = entries[i].key
        self.dismiss()
        if self.page.alive and (i >= len(self.visible) or key != self.current):
            self.choose(key)

    def wheel(self,event):
        self.first = max(0,min(len(self.visible)-self.count,self.first+(-1 if event.delta>0 else 1)))
        self.active = self.pressed = None
        self.keyboard = self.action_focus = False
        self.cursor = self.first
        self.draw()
        return 'break'

    def down(self,event):
        if not (0<=event.x<self.winfo_width() and 0<=event.y<self.winfo_height()):
            return self.dismiss()
        if event.x>=self.w-12 and self.header <= event.y < self.header+self.count*self.ROW and len(self.visible)>self.count:
            start,size = self.thumb_box()
            self.scroll_grip = event.y-start if start<=event.y<start+size else size//2
            return self.drag(event)
        if self.search and 46<=event.y<84:
            self.search.focus_set()
            return 'break'
        super().down(event)

    def thumb_box(self):
        track = self.count*self.ROW-4
        size = max(18, track*self.count//len(self.visible))
        return self.header+(track-size)*self.first//(len(self.visible)-self.count), size

    def drag(self,event):
        if self.scroll_grip is None or len(self.visible)<=self.count:
            return
        _,size = self.thumb_box()
        ratio = (event.y-self.header-self.scroll_grip)/(self.count*self.ROW-4-size)
        self.first = round((len(self.visible)-self.count)*min(1,max(0,ratio)))
        self.cursor = self.first
        self.keyboard = False
        self.active = None
        self.draw()

    def up(self,event):
        if self.scroll_grip is not None:
            self.scroll_grip = None
            return
        super().up(event)

    def motion(self,event):
        target = self.under(event)
        if target and isinstance(target[4],int):
            self.cursor = target[4]
        self.keyboard = self.action_focus = False
        super().motion(event)

    def paint_row(self,c,row,i,y,selected,hot):
        w=c.w
        if selected or hot:
            c.rect(9,y,w-18,54,9,(P.TINT_HOVER if hot else P.TINT) if selected else P.HOVER,
                   P.ACCENT_EDGE if hot and self.keyboard else None)
        if selected:
            c.icon(27,y+27,'check',P.ACCENT,17)
        bw = 0
        if row.status:
            bw = min(132,measure(font(CJK,12,True),row.status)+18)
            bg = P.NEUTRAL if row.tone=='SUB' else getattr(P,row.tone+'_BG')
            c.rect(w-bw-22,y+15,bw,24,8,bg)
            c.label(w-22-bw//2,y+27,row.status,12,getattr(P,row.tone),True,'center',limit=bw-10)
        c.label(44,y+17,row.title,14,P.ACCENT if selected else P.MAIN,True,limit=w-bw-80)
        c.label(44,y+38,row.detail,12,P.SUB,limit=w-bw-80)
        c.hit(9,y,w-18,54,i,partial(self.invoke,i))

    def paint(self,c):
        w,h = c.w,c.h
        c.rect(0,0,w,h,13,P.PANEL,P.ACCENT_EDGE)
        c.icon(25,24,self.title_icon,P.ACCENT,18)
        c.label(43,24,self.title,15,P.MAIN,True)
        c.button(w-42,8,32,32,'dismiss',self.dismiss,'close',tip='关闭（Esc）')
        if self.search:
            c.rect(12,47,w-24,35,8,P.FIELD,P.LINE)
            c.icon(29,64,'search',P.SUB,16)
            if not self.query.get():
                c.label(53,64,self.SEARCH_HINT,13,P.DIM)
            c.label(w-53,24,f'{len(self.visible)} / {len(self.rows)}',12,P.SUB,False,'e')
        n = len(self.visible)
        if not n:
            c.label(w//2,self.header+28,self.NO_MATCH if self.rows else self.EMPTY,14,P.SUB,False,'center')
        for j,row in enumerate(self.visible[self.first:self.first+self.count]):
            i = self.first+j
            y = self.header+j*self.ROW
            selected = self.current == row.key
            hot = c.active==i or (self.keyboard and self.cursor==i)
            self.paint_row(c,row,i,y,selected,hot)
        if n>self.count:
            start,size = self.thumb_box()
            c.rect(w-7,start,3,size,1,P.SCROLL)
        y = h-self.footer
        if self.actions:
            c.rect(16,y+3,w-32,1,0,P.LINE)
        for j,row in enumerate(self.actions):
            i = n+j
            top = y+10+j*self.ACTION
            if c.active==i or (self.keyboard and self.cursor==i and (n or self.action_focus)):
                c.rect(9,top,w-18,35,8,P.HOVER)
            c.icon(27,top+17,row.detail or 'next',P.ACCENT,16)
            c.label(44,top+17,row.title,13,P.ACCENT,limit=w-80)
            c.icon(w-27,top+17,'next',P.SUB,13)
            c.hit(9,top,w-18,35,i,partial(self.invoke,i))

