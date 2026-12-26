"""Window-only regression, no model requests or writes to the user's configuration."""
import ctypes
from ctypes import wintypes
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
import traceback
import sys
import ai_model_center as m
import window_style as ws
from PIL import ImageGrab, ImageColor

m.ctk.deactivate_automatic_dpi_awareness()
ctypes.windll.shcore.SetProcessDpiAwareness(1)
m.App._build_tray=lambda self:None
m.App.start_watch=lambda self:None
a=m.App()
errors=[]
finished=False
def fail(*args):
    errors.append(True)
    traceback.print_exception(*args)
    a.after(50,a.destroy)
a.report_callback_exception=fail
def check(win,tag,save=False):
    assert win.winfo_exists() and win.winfo_ismapped(),tag
    hwnd=ws.native_handle(win)
    if win!=a:assert hwnd!=ws.native_handle(a)
    dwm=ctypes.WinDLL('dwmapi').DwmGetWindowAttribute
    dwm.argtypes=(wintypes.HWND,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD)
    dwm.restype=ctypes.c_long
    result={}
    for attr in (20,34,35,36):
        v=wintypes.DWORD()
        rc=dwm(hwnd,attr,ctypes.byref(v),ctypes.sizeof(v))
        result[attr]=v.value if rc==0 else rc
    print(tag,win.geometry(),'DWM',result,'writes',win._native_frame_status,flush=True)
    if save:
        shot=ImageGrab.grab(window=hwnd)
        shot.save(tag+'.png')
        print('frame',shot.size,'top pixel',shot.getpixel((shot.width//2,15)))
    if '--capture-frame' in sys.argv and (save or tag=='inactive'):
        import frame_capture
        pic=frame_capture.render(win,tag+'-full')
        if sys.getwindowsversion().build>=22000:
            assert pic.getpixel((int(pic.width*.7),15))==ImageColor.getrgb(m.P.BASE),tag
    last_handle, dark, colors=win._native_frame_status
    assert last_handle==hwnd and dark and result[20]==int(not m.P.light)
    if sys.getwindowsversion().build>=22000:
        assert all(colors.values()),colors
        # Some desktop sessions support setting the colors, but Get returns E_INVALIDARG.
        for k,v in ws.frame_colors().items():
            if result[k]!=-2147024809:assert result[k]==v,result
    return hwnd

def settings_click():
    x,y,r,b,*_=next(t for t in a.nav.targets if t[4]=='设置')
    e=SimpleNamespace(x=(x+r)//2,y=(y+b)//2)
    a.nav.down(e)
    a.nav.up(e)

def children(kind):
    return [d for d in a.winfo_children() if isinstance(d,kind)]
def click(canvas,key):
    x,y,x2,y2,*_=next(t for t in canvas.targets if t[4]==key)
    for event in ('<ButtonPress-1>','<ButtonRelease-1>'):
        canvas.event_generate(event,x=int((x+x2)//2),y=int((y+y2)//2))

def inspect_page(page):
    assert a.content_page is page and page.winfo_ismapped()
    assert page.winfo_toplevel() is a and not children(m.tk.Toplevel)
    assert a.nav.winfo_ismapped() and page.winfo_x()==a.nav.winfo_width()
    assert page.winfo_width()+a.nav.winfo_width()==a.winfo_width()
    assert page.winfo_y()==0 and page.winfo_height()==a.winfo_height()
    assert not a.grab_current()
    assert not any(w.winfo_ismapped() for w in (a.top,a.body,a.foot,a.log_text,a.search))

def steps():
    global finished
    from unittest.mock import patch
    yield 470
    check(a,'main')
    for _ in range(20):settings_click()
    yield 380
    d=a.content_page
    inspect_page(d)
    assert children(m.SettingsPage)==[d]
    check(a,'settings',True)
    for _ in range(10):
        settings_click()
        yield 20
    assert children(m.SettingsPage)==[d]
    with patch.object(m.os,'startfile') as launch:
        click(d.canvas,'open0')
        launch.assert_called_once_with(m.MODEL_ROOT)
    with patch.object(a,'start_all') as start:
        d.canvas.scroll(d.canvas.limit)
        yield 155
        click(d.canvas,'list')
        yield 100
        assert a.is_list
        click(d.canvas,'grid')
        click(d.canvas,'follow')
        yield 120
        assert not a.is_list and not a.var_autoscroll.get()
        click(d.canvas,'follow')
        click(d.top,'back')
        yield 170
        assert a.content_page is None and a.body.winfo_ismapped()
        assert not start.called
    click(a.body,m.links.BIG+'cfg')
    yield 420
    q=a.content_page
    inspect_page(q)
    assert a.open_config(m.links.BIG) is q
    check(a,'config',True)
    click(q.canvas,'高级选项')
    yield 320
    assert q.t_env.winfo_ismapped()
    check(a,'advanced',True)
    q.t_env.focus_force()
    yield 60
    q.t_env.event_generate('<Control-Tab>')
    yield 250
    assert q.page==0
    q.alias.set('draft')
    q.e_alias.focus_force()
    yield 60
    with patch.object(m,'save_config') as save,patch.object(m.messagebox,'askyesno',return_value=False) as ask:
        click(a.nav,'设置')
        yield 120
        assert a.content_page is q and ask.called
        click(a.nav,'运行日志')
        click(a.nav,'检索模型')
        assert a.content_page is q and a.current_cat==m.ALL
        assert q.alias.get()=='draft' and not save.called
        click(a.nav,'fold')
        yield 280
        inspect_page(q)
        assert a.folded and q.alias.get()=='draft'
        click(a.nav,'fold')
        yield 260
        assert not a.folded
        ask.return_value=True
        click(a.nav,'设置')
        yield 250
        assert not save.called and isinstance(a.content_page,m.SettingsPage)
    click(a.nav,'运行日志')
    yield 170
    assert a.content_page is None and a.logs_full and a.log_text.winfo_ismapped()
    settings_click()
    yield 190
    inspect_page(a.content_page)
    a.event_generate('<Escape>')
    yield 165
    assert a.content_page is None and a.logs_full and a.log_text.winfo_ismapped()
    click(a.nav,m.OVERVIEW)
    yield 210
    a.view(True)
    a.q.set('qwen')
    yield 185
    a.body.scroll(95)
    yield 120
    old=(a.current_cat,a.q.get(),a.body.offset,a.is_list)
    assert old[2]>0
    q=a.open_config(m.links.BIG)
    yield 280
    q.e_alias.focus_force()
    yield 65
    q.e_alias.event_generate('<Escape>')
    yield 190
    assert a.content_page is None and old==(a.current_cat,a.q.get(),a.body.offset,a.is_list)
    click(a.nav,m.ALL)
    yield 175
    a.geometry('880x610+60+60')
    a.open_settings()
    yield 330
    inspect_page(a.content_page)
    surface=a.content_page.canvas
    for _ in range(30):
        if surface.w==surface.winfo_width()==808 and surface.h==528:break
        yield 50
    assert surface.limit>0
    surface.event_generate('<MouseWheel>',delta=-1920)
    for _ in range(30):
        if surface._wheel.timer is None:break
        yield 15
    assert surface.offset==surface.limit
    check(a,'settings-small',True)
    with patch.object(a,'start_all') as start:
        click(surface,'batch')
        yield 190
        assert start.called and a.content_page is None
    q=a.open_config(m.links.BIG)
    yield 410
    inspect_page(q)
    assert q.e_cmd.winfo_ismapped() and q.e_cmd.winfo_height()>=24
    assert q.e_cmd.winfo_y()+q.e_cmd.winfo_height()<q.winfo_height()-58
    check(a,'config-small',True)
    click(q.canvas,'category')
    yield 120
    assert q.picker and q.picker.winfo_ismapped()
    q.picker.event_generate('<Escape>')
    yield 100
    assert not q.picker and q.winfo_ismapped()
    click(q.canvas,'back')
    yield 185
    assert a.content_page is None
    a.geometry('1340x906+40+40')
    yield 290


    p=a.open_plan()
    for _ in range(12):assert a.open_plan() is p
    yield 275
    assert len(children(m.PlanDialog))==1
    check(p,'plan')
    p.destroy()
    with TemporaryDirectory() as tmp:
        source=Path(tmp)/'fixture'
        source.mkdir()
        dialog=m.ImportDialog(a,'fixture',str(source),m.UNCATEGORIZED,None,[],tmp)
        yield 320
        check(dialog,'import')
        dialog._cancel()
    yield 150
    assert not a._dialogs
    print('PASS: 30 Settings clicks, embedded pages, Escape, back, scroll, draft, nav, shortcuts, plan, import.')
    finished=True
    a._closing=True
    a.destroy()

g=steps()
def next_step():
    try:a.after(next(g),next_step)
    except StopIteration:pass
a.after(60,next_step)
a.after(24500,a.destroy)
a.mainloop()
assert finished and not errors

