"""Run with a disposable preference file; no writes to the real model directory."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from PIL import ImageColor
import ctypes
import json
import sys
import traceback
import subprocess
import ai_model_center as m
import themes as t
from frame_capture import render

def lum(rgb):
    def linear(c):return c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4
    return sum(weight*linear(c/255) for weight,c in zip([.2126,.7152,.0722],ImageColor.getrgb(rgb)))
def contrast(one,two):
    a,b=sorted((lum(one),lum(two)))
    return (b+.05)/(a+.05)

def check_palettes():
    results=[]
    for key in t.THEMES:
        for accent in ['auto',*t.ACCENTS]:
            p=t.scheme(key,accent)
            for fg,bg in [('MAIN','BASE'),('MAIN','PANEL'),('SUB','BASE'),('DIM','PANEL'),
                          ('DIM','BASE'),('ACCENT','TINT'),('ACCENT','PANEL'),
                          ('INK','ACCENT'),('MAIN','HERO'),('SUB','HERO'),('ACCENT','HERO'),
                          ('GREEN','GREEN_BG'),('RED','RED_BG'),('BLUE','BLUE_BG'),('SUN','SUN_BG')]:
                ratio=contrast(getattr(p,fg),getattr(p,bg))
                results.append((round(ratio,3),key,accent,fg,bg))
    print('Contrast checks',len(results),'minimum',min(results),flush=True)
    print('under 4.5',sum(1 for v in results if v[0]<4.5),sorted(v for v in results if v[0]<4.5)[:8])
    return min(results)[0]

def click(c,key):
    x,y,x2,y2,*_=next(t for t in c.targets if t[4]==key)
    assert y>=0 and y2<=c.winfo_height(),(key,y,y2)
    for event in ('<ButtonPress-1>','<ButtonRelease-1>'):
        c.event_generate(event,x=int((x+x2)//2),y=int((y+y2)//2))

def settled(page):
    for _ in range(60):
        if page.transition is None:
            assert not any(s._fade for s in (page.app.nav,page.top,page.canvas))
            return
        yield 15
    raise AssertionError('theme transition did not finish')

def snapshot(win,name):
    win.update_idletasks()
    img=render(win,name)
    assert img.getpixel((int(img.width*.7),15))==ImageColor.getrgb(m.P.BASE)
    if name.endswith('-home'):
        assert img.getpixel((600,290))==ImageColor.getrgb(m.P.BASE)

def make_app():
    m.ctk.deactivate_automatic_dpi_awareness()
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    m.App._build_tray=lambda self:None
    m.App.start_watch=lambda self:m.threading.Thread(target=self.monitor,daemon=True).start()
    m.App._quit_app=lambda self:None
    return m.App()

def check_restart():
    m.APPEARANCE_FILE=sys.argv[2]
    app=make_app()
    app.update()
    assert (m.P.key,m.P.accent_key)==('sky','violet')
    assert app.nav.cget('bg')==m.P.SIDE and app.search.cget('fg')==m.P.MAIN
    app._closing=True
    app.destroy()
    print('PASS restart: sky + violet')
    return

def run(temp):
    cfg=Path(temp)/'appearance.json'
    assert t.read(cfg)==('pine','auto')
    cfg.write_text('{"theme":"unknown","accent":"bad","other":42}')
    assert t.read(cfg)==('pine','auto')
    m.APPEARANCE_FILE=str(cfg)
    a=make_app()
    errors=[]
    finished=False
    def fail(*exc):
        errors.append(True)
        traceback.print_exception(*exc)
        a.after(100,a.destroy)
    a.report_callback_exception=fail
    def steps():
        nonlocal finished
        yield 385
        d=a.open_settings()
        yield 490
        snapshot(a,'themes-dark')
        for k in t.THEMES:
            click(d.canvas,'theme-'+k)
            yield from settled(d)
            assert m.P.key==k and m.P.accent_key=='auto'
            assert t.read(cfg)==(k,'auto')
            assert m.ctk.get_appearance_mode().lower()==m.P.mode
            assert a.nav.cget('bg')==m.P.SIDE and a.top.cget('bg')==m.P.BASE
            assert a.search.cget('fg')==m.P.MAIN and d.canvas.cget('bg')==m.P.BASE
            assert a.log_text.cget('fg_color')==m.P.LOG
            assert a.state()=='normal' and a.content_page is d
            if k in ('mist','sky','nebula','sakura'):snapshot(a,'themes-'+k)
        click(d.canvas,'theme-sky')
        yield from settled(d)
        for k in t.ACCENTS:
            click(d.canvas,'accent-'+k)
            yield from settled(d)
            assert t.read(cfg)==('sky',k)
            assert m.P.ACCENT==t.accent_color(k,True)
        click(d.canvas,'accent-auto')
        yield from settled(d)
        assert t.read(cfg)==('sky','auto')
        assert json.loads(cfg.read_text())['other']==42
        click(d.canvas,'theme-reset')
        yield from settled(d)
        assert t.read(cfg)==('pine','auto')
        old=cfg.read_bytes()
        with patch.object(t.os,'replace',side_effect=OSError('test-write')):
            click(d.canvas,'theme-sand')
            yield from settled(d)
            assert a.appearance_error and cfg.read_bytes()==old
            assert not list(Path(temp).glob('.linshu-ui-*'))
        click(d.canvas,'theme-sand')
        yield from settled(d)
        assert not a.appearance_error and t.read(cfg)==('sand','auto')
        a.geometry('880x610+90+90')
        yield 400
        snapshot(a,'themes-small')
        a.geometry('1340x906+130+54')
        yield 300
        click(d.canvas,'theme-sky')
        yield 175
        d.back()
        yield 400
        snapshot(a,'sky-home')
        q=a.open_config(m.links.BIG)
        yield 340
        assert q.e_alias.cget('bg')==m.P.FIELD
        assert q.e_port.cget('readonlybackground')==m.P.FIELD
        snapshot(a,'sky-config')
        q.back()
        yield 130
        p=a.open_plan()
        yield 370
        snapshot(p,'sky-plan')
        p.destroy()
        yield 160
        source=Path(temp)/'source'
        source.mkdir()
        dialog=m.ImportDialog(a,'fixture',str(source),m.UNCATEGORIZED,None,[],temp)
        yield 340
        snapshot(dialog,'sky-import')
        dialog._cancel()
        a.select_cat(m.SERVICES)
        yield 325
        snapshot(a,'sky-services')
        a.select_cat(m.ALL)
        a.view(False)
        for k in ['nebula','sakura','mist','ocean','ember','sand','pine']:
            d=a.open_settings()
            yield 180
            click(d.canvas,'theme-'+k)
            yield 155
            d.back()
            yield 230
            snapshot(a,k+'-home')
        d=a.open_settings()
        yield 250
        click(d.canvas,'theme-sky')
        yield 140
        click(d.canvas,'accent-violet')
        yield from settled(d)
        snapshot(a,'themes-accent')
        assert not a.manager.busy and not a._dialogs
        assert t.read(cfg)==('sky','violet')
        finished=True
        a._closing=True
        a.destroy()
    gen=steps()
    def step():
        try:a.after(next(gen),step)
        except StopIteration:pass
    a.after(70,step)
    a.after(42000,a.destroy)
    a.mainloop()
    assert finished and not errors
    subprocess.run([sys.executable,'-B','-X','utf8',__file__,'--reload',str(cfg)],check=True,timeout=12)
    print('PASS: themes, accents, reset, disk fault, retry, settings, config, plan, import, services, screen sizes, persistence')

if __name__=='__main__':
    if '--reload' in sys.argv:check_restart()
    else:
        assert check_palettes()>=4.5
        with TemporaryDirectory() as tmp:run(tmp)

