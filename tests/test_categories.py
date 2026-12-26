"""Check the local catalog read-only. Neither start services nor write user configuration."""
from PIL import ImageGrab
from types import SimpleNamespace
import ctypes,traceback,sys
from dataclasses import replace
import ai_model_center as m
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
def snap(name):
    a.update_idletasks()
    img=ImageGrab.grab(window=a.winfo_id())
    img.save(name+'.png')
    print(name,img.size,[m.display_cat(x[4]) for x in a.nav.targets],flush=True)
def verify():
    global done
    yield 1100
    counts=a.nav_counts()
    assert counts[m.ALL]==9 and counts[m.SERVICES]==3 and counts[m.OVERVIEW]==12
    assert counts[m.BRIDGE]==2 and counts[m.ADAPTER]==1
    assert len(a.visible_keys())==9 and 'shim-8896' not in a.visible_keys()
    assert all(a.specs[k].final_category() in m.MODEL_CATS for k in a.visible_keys())
    s=a.specs['shim-8896']
    assert s.target_port()==8894 and s.port==8896 and s.is_bridge
    assert replace(s,command=['run','--target=5123']).target_port()==5123
    assert all(m.IMPORT_CHOICES[m.import_choice(k)]==k for k in m.CATEGORIES)
    snap('models')
    click(a.nav,m.SERVICES)
    yield 220
    assert set(a.visible_keys())=={'snowluma','snowluma_2_4_2','shim-8896'}
    snap('services')
    click(a.body,'related')
    yield 180
    assert a.visible_keys()==['qwen35']
    click(a.nav,m.ADAPTER)
    yield 140
    assert a.visible_keys()==['shim-8896']
    click(a.body,'shim-8896cfg')
    yield 240
    d=next(d for d in a.winfo_children() if isinstance(d,m.ConfigPage))
    assert d.v_category.get()==m.ADAPTER
    d.switch(1)
    yield 130
    assert not d.e_pwd.winfo_ismapped()
    d.back()
    click(a.nav,m.BRIDGE)
    yield 140
    assert len(a.visible_keys())==2
    click(a.nav,m.OVERVIEW)
    yield 150
    assert len(a.visible_keys())==12 and a.body.limit>0
    a.body.scroll(a.body.limit)
    yield 220
    snap('overview')
    a.q.set('模型垫片')
    yield 150
    assert a.visible_keys()==['shim-8896']
    click(a.nav,m.ALL)
    a.q.set('AstrBot')
    yield 100
    assert not a.visible_keys()
    click(a.body,'global')
    yield 100
    assert a.visible_keys()==['shim-8896']
    click(a.nav,m.SERVICES)
    a.geometry('895x620+100+100')
    yield 180
    snap('mini')
    a.geometry('1120x640+100+90')
    yield 220
    snap('low')
    a._closing=True
    for cat in m.MODEL_CATS:
        if not counts[cat]:
            item=replace(s,key=cat,name=cat,category=cat,command=['test'],is_bridge=False)
            a.specs[cat]=item
            a.runtimes[cat]=SimpleNamespace(state=m.STATE_STOPPED)
    a.geometry('1080x610+120+100')
    a.redraw()
    yield 220
    for mode in [False,True]:
        if mode:a.fold()
        yield 140
        assert all(t[3]<=a.nav.h-(155 if mode else 105) for t in a.nav.targets if t[4] in m.CATEGORIES)
        assert len({t[4] for t in a.nav.targets if t[4] in m.CATEGORIES})==len(m.CATEGORIES)
    print('PASS counts, two groups, adapter, search, linked model, empty categories, resize')
    done=True
    a.destroy()
flow=verify()
def step():
    try:a.after(next(flow),step)
    except StopIteration:pass
a.after(50,step)
a.after(15000,a.destroy)
a.mainloop()
assert done and not errors
