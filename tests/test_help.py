"""Offline GUI checks. Write help state only in a temporary test directory."""
import os,sys,tempfile,ctypes,json,traceback
from pathlib import Path

def check(tmp):
    personal='--personal' in sys.argv
    if not personal:os.environ['LINSHU_TEST_ROOT']=str(tmp)
    import ai_model_center as m
    import frame_capture
    m.ctk.deactivate_automatic_dpi_awareness()
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    m.App._build_tray=m.App.start_watch=lambda self:None
    a=m.App()
    errors=[]
    a.report_callback_exception=lambda *e:errors.append(''.join(traceback.format_exception(*e)))
    g=a.guide
    g.path=tmp/'linshu_help.json'
    g.persist=g.new=True
    def wait(ms=160):
        v=m.tk.BooleanVar(a,False)
        a.after(ms,lambda:v.set(True))
        a.wait_variable(v)
        if errors:raise AssertionError(errors[0])
    def snap(name):
        if '--shots' in sys.argv:
            Path('temp').mkdir(exist_ok=True)
            frame_capture.render(a,'temp/'+name)
    def key(name):
        a.focus_get().event_generate('<'+name+'>')
        wait()
    def has(c,k):return any(t[4]==k for t in c.targets)
    def click(c,k):
        assert has(c,k),(k,[t[4] for t in c.targets])
        x,y,r,b,_,_,_=next(t for t in c.targets if t[4]==k)
        for e in ('<ButtonPress-1>','<ButtonRelease-1>'):c.event_generate(e,x=(x+r)//2,y=(y+b)//2)
        wait()
    try:
        a.geometry('1340x906+70+20')
        wait(640)
        a.nav.focus_force();wait()
        page=a.content_page
        top=page.top if page and hasattr(page,'top') else (page.canvas if page else a.top)
        hero=page.canvas if page else a.top
        g.remind()
        wait(200)
        assert g.visible and json.loads(g.path.read_bytes())['seen']
        snap('dashboard-hint' if personal else 'hint')
        click(hero,'dismiss-help')
        g.remind()
        wait()
        assert not g.visible and not has(hero,'new-help')
        click(top,'help')
        snap('help')
        g.close();wait()
        g.new=True;g.remind();wait()
        click(hero,'new-help')
        p=g.panel
        assert p.mode=='guide' and g.open() is p
        snap('walk')
        click(p.canvas,'next')
        click(p.canvas,'more')
        assert p.mode=='article'
        key('Escape')
        assert p.mode=='guide' and p.index==1
        click(p.head,'close')
        assert g.panel is None and a.content_page is page
        click(top,'help')
        p=g.panel
        assert p.mode=='home' and has(p.canvas,'reset-tour')
        click(p.canvas,'tour')
        assert p.index==1 and json.loads(g.path.read_bytes())['step']==1
        for i in range(1,6):
            assert p.mode=='guide' and p.index==i
            click(p.canvas,'next')
        assert g.finished and g.step is None and p.mode=='home'
        p.home();wait()
        snap('completed')
        click(p.head,'search')
        assert p.focus_get()==p.edit and p.edit.winfo_ismapped(),p.focus_get()
        p.edit.insert(0,'AstrBot');wait()
        assert p.mode=='results' and p.matches
        import guide_content
        assert any(any('一键接入 AstrBot' in section[0] for section in guide_content.TOPICS[i][-1]) for i in p.matches)
        snap('results')
        key('Return')
        assert p.mode=='article'
        key('Escape')
        assert p.mode=='results' and p.q.get()=='AstrBot'
        key('Control-f')
        assert p.focus_get()==p.edit
        p.q.set('xzlg5zx不存在');wait()
        assert not p.matches
        key('Escape')
        assert p.mode=='home' and not p.q.get()
        key('Next')
        assert p.canvas.offset>0
        key('F1')
        assert not g.panel and a.content_page is page
        key('F1')
        p=g.panel
        assert p is not None
        key('Escape')
        assert not g.panel
        if personal:
            a.open_config(next(iter(a.specs)))
            wait(320)
            cfg=a.content_page
            assert isinstance(cfg,m.ConfigPage)
            old=cfg.alias.get()
            cfg.alias.set('draft')
            click(cfg.canvas,'help')
            assert g.panel
            g.close();wait()
            assert cfg is a.content_page and cfg.winfo_ismapped() and cfg.alias.get()=='draft'
            cfg.alias.set(old)
        a.open_settings()
        wait(240)
        a.apply_appearance('ocean',persist=False)
        wait(800)
        a.geometry('880x610+70+60');wait(320)
        p=g.open();wait()
        snap('small')
        assert p.winfo_x()==72
        for i in range(len(guide_content.TOPICS)):
            p.article(i);wait(90)
            assert has(p.canvas,'visit')
            if i==5:snap('read')
        p.home()
        for i in range(6):
            p.guide(i);wait(90)
            assert has(p.canvas,'visit')
            if i==4:snap('small-walk')
        p.guide(1);wait()
        click(p.canvas,'visit')
        assert isinstance(a.content_page,m.HubPage) and g.panel is None
        assert has(a.content_page.top,'help')
        for fn in (a.open_lab,a.open_scheduler,a.open_hardware):
            page=fn();wait(440)
            assert has(page.canvas,'help'),fn
            click(page.canvas,'help')
            assert g.panel
            g.close();wait()
            assert a.content_page is page
        print('OK: help, hint, search, shortcuts, tour, progress, navigation, light/dark, compact, personal:',personal)
    finally:
        a._closing=True
        a.destroy()

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as td:check(Path(td))
