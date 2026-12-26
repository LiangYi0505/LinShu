"""Regression: never run PIL/Tk destructors on a worker blocked by Thread.start."""
import time,gc,tempfile,os,sys,ctypes,threading,traceback
from unittest.mock import patch
from pathlib import Path

def run(root):
    os.environ['LINSHU_TEST_ROOT']=str(root)
    import ai_model_center as m,download_nodes as dn,accel,frame_capture,ui_lifetime
    from PIL import Image
    m.ctk.deactivate_automatic_dpi_awareness()
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    m.App._build_tray=lambda self:None
    dn.probe=lambda v,k:37
    app=m.App()
    app.geometry('1028x906+12+16')
    err=[]
    app.report_callback_exception=lambda *a:err.append(''.join(traceback.format_exception(*a)))
    def wait(ms):
        v=m.tk.BooleanVar(app,False)
        app.after(ms,lambda:v.set(True))
        app.wait_variable(v)
        if err:raise AssertionError(err[0])
    def snap(name):
        if '--shots' in sys.argv:frame_capture.render(app,'temp/'+name)
    try:
        wait(340)
        assert not gc.isenabled()
        page=app.open_hub('env')
        wait(180)
        box=[ui_lifetime.Photo(Image.new('RGB',(10,10)))]
        th=threading.Thread(target=lambda:box.pop() and None,daemon=True)
        th.start()
        th.join(1)
        assert not th.is_alive(),'Worker blocked on Tcl'
        ui_lifetime.drain()
        beats=[]
        def beat():
            beats.append(time.monotonic())
            app.after(50,beat)
        beat()
        def machine(*a):
            assert not gc.isenabled()
            return dict(cpu='stress',cores=4,threads=8,gpu=None)
        with patch.object(accel,'snapshot',machine):
            for i in range(60):
                page.fit_time=0
                page.go('market')
                wait(110)
                page.go('env')
                wait(36)
                if i%12==0:
                    gc.collect()
                    page=app.open_hub('home')
                    wait(50)
        assert len(beats)>50
        print('120 transitions, heartbeat count',len(beats),'max gap',round(max(y-x for x,y in zip(beats,beats[1:])),3))
        page.fit_time=0
        page.go('market')
        page.keywords.set('Chinese-Emotion-Small')
        for _ in range(100):
            wait(150)
            if not page.fit_busy:break
        assert not page.fit_busy
        wait(260)
        snap('emotion-match')
        page.go('starter');wait(200);snap('easy-setup')
        app.geometry('880x610+20+25');wait(240);snap('easy-small')
        app.geometry('1090x900+25+20')
        s=app.open_settings()
        wait(450)
        s.canvas.scroll(530);wait(180)
        assert any(t[4]=='update-check' for t in s.canvas.targets)
        snap('update')
        # Cancel a real background worker but never fetch assets or start an engine.
        def task(cancel,report):
            for i in range(10000):report('stress',i,10000)
            if cancel.wait(5):raise InterruptedError()
            raise TimeoutError()
        import weakref
        retired=[]
        for _ in range(12):
            art=app.open_drawing()
            wait(75)
            assert art.photo and not art.busy
            retired.append(weakref.ref(art))
            art.options()
            art.run('test',task,lambda _:None)
            wait(125)
            assert art.busy and any(t[4]=='draw-cancel' for t in art.canvas.targets)
            art.cancel()
            for _ in range(40):
                if not art.busy:break
                wait(50)
            assert not art.busy and art.timer is None and not art.error
            app.open_quick_start()
            del art
            wait(70)
        gc.collect()
        assert not any(ref() for ref in retired),'Drawing page retained'
        assert not any(t.name=='drawing-job' for t in threading.enumerate())
        print('OK: 12 drawing pages released, no lingering workers')
        print('OK: owner-thread cleanup, monitor, hardware, starter and settings')
    finally:
        app._closing=True
        app.destroy()
    assert gc.isenabled()

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:run(Path(tmp))
