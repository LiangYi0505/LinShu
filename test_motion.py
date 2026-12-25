"""Deterministic curve checks and real Tk interaction tests. No model launches."""
import ctypes
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

import ai_model_center as m
import motion


def check_curve():
    class Clock:
        now=0.
        def after(self,delay,fn):
            assert wheel.timer is None
            return 'tick'
        def bind(self,*a,**kw):pass
        def after_cancel(self,t):assert t=='tick'
        def winfo_ismapped(self):return True
    clock=Clock()
    history=[]
    wheel=motion.Wheel(clock,history.append)
    def tick(ms):
        clock.now+=ms/1000
        if wheel.timer:wheel.step()
    with patch.object(motion,'perf_counter',lambda:clock.now):
        wheel.push(96)
        for _ in range(11):tick(16)
        assert sum(history)==96 and not wheel.timer
        assert min(history[4:6])>max(history[0],history[-1])*3
        print('16 ms increments:',history)
        history.clear()
        for i in range(120):
            wheel.push(.6)
            clock.now+=.002
            if i%8==7:tick(0)
        assert 0<sum(history)<72
        tick(180)
        assert sum(history)==72
        history.clear()
        wheel.push(170)
        tick(44)
        wheel.push(-16)
        tick(30)
        tick(160)
        assert history[0]>0 and sum(history[1:])==-16 and not wheel.timer


def check_app(root):
    m.APPEARANCE_FILE=str(Path(root)/'appearance.json')
    m.ctk.deactivate_automatic_dpi_awareness()
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    m.App._build_tray=lambda self:None
    m.App.start_watch=lambda self:None
    a=m.App()
    a.geometry('1340x906+20+44')
    errors=[]
    def failure(*exc):
        errors.append(''.join(traceback.format_exception(*exc)))
    a.report_callback_exception=failure
    def wait(ms):
        done=m.tk.IntVar(a)
        a.after(ms,lambda:done.set(1))
        a.wait_variable(done)
        assert not errors,errors
    def wheel(c,delta=-120):
        c.event_generate('<MouseWheel>',x=100,y=160,delta=delta)
    def check_one(c,name):
        c.scroll(0)
        wait(80)
        moves=[]
        def record(delta):
            moves.append((round((perf_counter()-start)*1000),delta))
            return c._pan(delta)
        layer=c._layer
        start=perf_counter()
        with patch.object(c._wheel,'move',record):
            wheel(c)
            assert not c.offset
            wait(315)
        print(name,'(ms, px):',moves,flush=True)
        assert c._wheel.timer is None and c.offset==c.unit
        assert c._layer==layer and len(moves)>=4 and min(d for t,d in moves)>0
        assert c.coords(c._layer)[1]==c._origin-c.offset
        assert c.coords(c._track)[1]==c.thumb[0]
        assert c.targets[-1][1]==0 and c.targets[-1][3]==c.h
    try:
        wait(600)
        a.select_cat(m.OVERVIEW)
        wait(170)
        check_one(a.body,'cards')
        a.view(True)
        wait(160)
        check_one(a.body,'rows')
        c=a.body
        wheel(c)
        wait(40)
        wheel(c)
        wait(32)
        wheel(c)
        wait(235)
        assert c.offset==4*c.unit
        wheel(c)
        wait(45)
        pos=c.offset
        wheel(c,120)
        wait(240)
        assert c.offset==pos-c.unit
        wheel(c)
        a.q.set('none-matches-this')
        wait(245)
        assert c.offset==c.limit==0 and c._wheel.timer is None
        a.q.set('')
        wait(150)
        page=a.open_settings()
        wait(310)
        c=page.canvas
        check_one(c,'settings')
        wheel(page.top,120)
        wait(220)
        assert c.offset==0
        for _ in range(8):wheel(c,-15)
        wait(230)
        assert c.offset==72
        wheel(c,-1920)
        wait(210)
        assert c.offset==c.limit
        wheel(c,120)
        wait(44)
        y=c.thumb[0]+4
        c.down(SimpleNamespace(x=c.w-3,y=y))
        c.drag(SimpleNamespace(x=c.w-3,y=4))
        c.up(SimpleNamespace(x=c.w-3,y=4))
        wait(225)
        assert c.offset==0 and c._wheel.timer is None
        # Mid-scroll hit testing must follow the painted item and stop on press.
        x,y,right,bottom,*_=next(t for t in c.targets if t[4]=='theme-pine')
        wheel(c)
        wait(70)
        pos=c.offset
        p=SimpleNamespace(x=(x+right)//2,y=(y+bottom)//2-pos)
        c.down(p)
        assert c.pressed=='theme-pine'
        c.pressed=None
        wait(170)
        assert c.offset==pos
        c.scroll(0)
        wait(150)
        samples=[]
        blend=c.blend
        def observe(t):
            if c._fade:samples.append(round(t,4))
            blend(t)
        with patch.object(c,'blend',observe):
            a.apply_appearance('sky','jade')
            wait(410)
        print('theme mix:',samples)
        assert len(samples)>=4 and 0<samples[0]<samples[-1]==1
        assert samples==sorted(samples) and page.transition is None
        assert page.frame_colors==(m.P.BASE,m.P.MAIN,m.P.LINE)
        a.apply_appearance('sakura','rose')
        wait(55)
        a.apply_appearance('ocean','blue')
        wait(48)
        a.apply_appearance('nebula','violet')
        wheel(c)
        wait(465)
        assert m.themes.read(m.APPEARANCE_FILE)==('nebula','violet')
        assert c.offset==72 and not c._fade and not page.transition
        a.apply_appearance('mist')
        wheel(c)
        wait(43)
        page.back()
        wait(350)
        assert a.log_text.cget('fg_color')==m.P.LOG and not a.nav._fade
        assert not c.winfo_exists() and not c._wheel.timer
        a.full_log()
        wait(245)
        a._log_append([('info','motion test','fixture')]*120)
        txt=a.log_text._textbox
        txt.yview_moveto(0)
        wait(100)
        wheel(txt)
        wait(65)
        mid=txt.yview()[0]
        wait(220)
        assert txt.yview()[0]>mid>0
        a.full_log()
        q=a.open_config(m.links.BIG)
        q.e_cmd.insert('end','\nline'*70)
        wait(350)
        q.e_cmd.yview_moveto(0)
        wait(50)
        wheel(q.e_cmd)
        wait(65)
        mid=q.e_cmd.yview()[0]
        wait(225)
        assert q.e_cmd.yview()[0]>mid>0
        a.back_to_dashboard(force=True)
        wait(195)
        assert not errors and not a.manager.busy
        print('PASS: curves, bursts, reverse, edges, drag, hit testing, navigation, themes, text')
    finally:
        a._closing=True
        a.destroy()


if __name__=='__main__':
    check_curve()
    with TemporaryDirectory() as root:check_app(root)
