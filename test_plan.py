"""Open just the panel and its actual dialogs. Capture their client areas; fake the launch handler."""
from PIL import ImageGrab
from types import SimpleNamespace
import ctypes,traceback,sys
from unittest.mock import patch
import ai_model_center as m
from links import *
m.ctk.deactivate_automatic_dpi_awareness()
ctypes.windll.shcore.SetProcessDpiAwareness(1)
m.App._build_tray=lambda self:None
m.App.start_watch=lambda self:None
a=m.App()
errors=[]
done=False
def fail(*args):
    errors.append(True)
    traceback.print_exception(*args)
    a.after(50,a.destroy)
a.report_callback_exception=fail
def click(c,key):
    x,y,r,b,k,fn,_=next(t for t in c.targets if t[4]==key)
    e=SimpleNamespace(x=(x+r)//2,y=(y+b)//2)
    c.down(e)
    c.up(e)
def snap(d,name):
    d.update_idletasks()
    img=ImageGrab.grab(window=d.winfo_id())
    img.save(name+'.png')
    print(name,img.size,flush=True)
def verify():
    global done
    yield 420
    calls=[]
    a.start_plan=lambda keys:calls.append(keys)
    click(a.top,'go')
    yield 390
    d=next(d for d in a.winfo_children() if isinstance(d,m.PlanDialog))
    assert d.keys()==list(COMMON)
    snap(d,'plan')
    click(d.canvas,SHIM)
    yield 100
    assert 'qwen35' in d.keys() and SHIM in d.keys()
    click(d.canvas,'qwen35')
    yield 110
    assert d.keys()==list(COMMON)
    click(d.canvas,'preset1')
    yield 150
    assert d.keys()==list(LEGACY)
    snap(d,'plan2')
    d.geometry('710x555+120+110')
    yield 240
    snap(d,'plan-mini')
    click(d.canvas,'apply')
    yield 80
    assert calls==[list(LEGACY)]
    a.open_config(QRE)
    yield 310
    cfg=next(d for d in a.winfo_children() if isinstance(d,m.ConfigPage))
    assert cfg.e_port.cget('state')=='readonly'
    assert cfg.port.get()=='8890'
    with patch.object(m,'save_config') as save:
        cfg.e_cmd.replace('1.0','end-1c',cfg.cmd_default.replace('8890','8891'))
        cfg._save()
        assert '不一致' in cfg.message and not save.called
    a.back_to_dashboard(force=True)
    a.runtimes[QRE].adopted=True
    a.runtimes[QRE]._push_state(m.STATE_RUNNING)
    a.select_cat(a.specs[QRE].final_category())
    yield 270
    assert not next(t for t in a.body.targets if t[4]==QRE+'external')[5]
    with patch.object(a.runtimes[QRE],'stop') as stop:
        a.stop_all()
        yield 200
        assert not stop.called and not a.manager.busy
    print('PASS: preview, presets, dependencies, submit, fixed port, command mismatch, external read-only')
    done=True
    a._quit_app()
flow=verify()
def step():
    try:a.after(next(flow),step)
    except StopIteration:pass
a.after(50,step)
a.after(15000,a.destroy)
a.mainloop()
assert done and not errors and a._closing

