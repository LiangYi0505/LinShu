from pathlib import Path
import ctypes,sys,traceback
from unittest.mock import patch
import ai_model_center as m
from types import SimpleNamespace
m.ctk.deactivate_automatic_dpi_awareness()
ctypes.windll.shcore.SetProcessDpiAwareness(1)
m.App._build_tray=lambda self:None
m.App.start_watch=lambda self:None
a=m.App()
problems=[]
def fail(*e):
    traceback.print_exception(*e)
    problems.append('error')
    a.after(100,a.destroy)
a.report_callback_exception=fail
def click(s,key):
    x,y,r,b,k,fn,_=next(t for t in s.targets if t[4]==key)
    e=SimpleNamespace(x=(x+r)//2,y=(y+b)//2)
    s.down(e)
    s.up(e)
def actions():
    yield 280
    assert len(a.specs)==12
    click(a.nav,'检索模型')
    yield 90
    assert len(a.visible_keys())==2
    click(a.top,'find')
    a.q.set('4b')
    yield 100
    assert len(a.visible_keys())==1 and a.search.winfo_ismapped()
    click(a.top,'clear')
    yield 80
    assert len(a.visible_keys())==2
    click(a.nav,'全部模型')
    click(a.top,'list')
    yield 100
    assert a.is_list
    a.body.scroll(1000)
    yield 120
    assert a.body.offset>0
    assert '语音转文字' not in [t[4] for t in a.nav.targets] and '语音转文字' in m.CATEGORIES
    a.q.set('nothing-matches-this-search')
    yield 80
    assert len(a.visible_keys())==0
    click(a.body,'all')
    yield 100
    click(a.foot,'expand')
    yield 80
    assert a.opened
    click(a.foot,'auto')
    assert not a.var_autoscroll.get()
    click(a.nav,'运行日志')
    yield 100
    assert a.logs_full
    click(a.foot,'wipe')
    click(a.foot,'expand')
    yield 90
    assert not a.opened
    click(a.nav,'设置')
    yield 180
    d=next(d for d in a.winfo_children() if isinstance(d,m.SettingsPage))
    assert d.winfo_exists()
    d.back()
    a.open_config('embedding')
    yield 150
    d=next(d for d in a.winfo_children() if isinstance(d,m.ConfigPage))
    assert d.winfo_exists()
    d.back()
    click(a.top,'grid')
    yield 80
    log=[]
    old=a.start_model
    a.start_model=lambda k:log.append(('start',k))
    a.stop_model=lambda k:log.append(('stop',k))
    click(a.nav,'检索模型')
    yield 100
    click(a.body,'embeddingstart')
    a.runtimes['embedding']._push_state(m.STATE_RUNNING)
    yield 200
    click(a.body,'embeddingstop')
    assert log==[('start','embedding'),('stop','embedding')],log
    print('ui flow passed', log)
    a._runtime_active=lambda rt: rt.state in (m.STATE_RUNNING,m.STATE_STARTING)
    big='qwen3_embedding_4b_w4a16'
    for active,target,allowed in [(big,'tts',False),(big,'tts_06b',True),('embedding','tts',True),('embedding','tts_06b',True),('tts',big,False)]:
        for k,rt in a.runtimes.items():
            rt._push_state(m.STATE_RUNNING if k==active else m.STATE_STOPPED)
        assert (not a._conflicting_active(target))==allowed
        if not allowed:
            with patch.object(m.messagebox,'showwarning') as mw:
                old(target)
                assert mw.called
    print('resource constraints passed')
    for k,rt in a.runtimes.items():
        rt._push_state(m.STATE_RUNNING if k==big else m.STATE_STOPPED)
    log.clear()
    a.start_plan=lambda keys:log.extend(('start',k) for k in keys)
    with patch.object(m.messagebox,'askyesno',return_value=True):
        a.start_all()
    assert ('start',m.links.QRE) in log and ('start','reranker') not in log
    assert ('start',m.links.BR) in log and ('start','snowluma') not in log
    assert ('start','tts_06b') in log and ('start','tts') not in log and ('start','embedding') not in log
    print('batch selection passed')
    a._closing=True
    a.destroy()
g=actions()
def step():
    try: a.after(next(g),step)
    except StopIteration:pass
a.after(60,step)
a.after(10000,a.destroy)
a.mainloop()
sys.exit(int(bool(problems)))
