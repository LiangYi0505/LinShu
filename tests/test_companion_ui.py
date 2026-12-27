"""Run directly on Windows; never connects to a live AstrBot or QQ account."""
import ctypes
import os
from pathlib import Path
import sys
import tempfile
import traceback
from unittest.mock import patch


def main(root):
    os.environ['LINSHU_TEST_ROOT']=str(root/'profile')
    import ai_model_center as m
    import frame_capture
    from test_companion import co,instance,put,P
    import companion_ui as ui
    m.ctk.deactivate_automatic_dpi_awareness()
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    m.App.start_watch=m.App._build_tray=lambda self:None
    a=instance(root/'日常聊天',provider=[dict(id='chat',provider_type='chat_completion')],platform=[dict(type='aiocqhttp',enable=True)])
    b=instance(root/'测试机器人')
    for p in P:put(a,p)
    put(b,P[0],version='7.4.0')
    put(b,P[1])
    paths=[]
    app=m.App()
    errors=[]
    app.report_callback_exception=lambda *exc:errors.append(''.join(traceback.format_exception(*exc)))
    def wait(ms=230):
        v=m.tk.BooleanVar(app,False)
        app.after(ms,lambda:v.set(True))
        app.wait_variable(v)
        if errors:raise AssertionError(errors[0])
    def settle():
        for _ in range(50):
            wait(100)
            if not app.content_page.busy:break
        assert not app.content_page.busy
        wait()
    def click(k):
        c=app.content_page.canvas
        t=next((i for i in c.targets if i[4]==k),None)
        assert t,(k,[i[4] for i in c.targets])
        x,y,r,b=t[:4]
        for event in ('<ButtonPress-1>','<ButtonRelease-1>'):
            c.event_generate(event,x=(x+r)//2,y=(y+b)//2)
        wait()
    def snap(tag):
        if '--shots' in sys.argv:
            image=frame_capture.render(app,'temp/companion-'+tag)
            image.thumbnail((960,710))
            image.save('temp/small-'+tag+'.png')
    try:
        with patch.object(co.ab,'discover',return_value=paths),patch.object(co.ab,'running',return_value=True),patch.object(co.svc,'dashboard',return_value=6123):
            app.geometry('1340x906+24+12')
            wait(550)
            if not app.simple:m.lite.switch(app)
            app.open_quick_start('bot')
            wait()
            snap('entry')
            click('quick-companion')
            settle()
            page=app.content_page
            assert not page.choices and not page.report
            snap('empty')
            paths.extend([a,b])
            click('refresh')
            settle()
            assert not page.path
            snap('picker')
            click('act-2')
            settle()
            assert page.path==b and page.report
            snap('setup')
            with patch.object(co,'probe',return_value=['HTTP 200','等待桥接']),patch.object(ui.messagebox,'showinfo') as info:
                click('probe')
                settle()
                assert info.called and '等待桥接' in page.message
            assert len(page.trials(page.report))==4
            click('next')
            assert page.stage==1
            click('choose-2')
            assert page.report.plan(page.selected)==P[2:3]
            snap('plugins')
            with patch.object(ui.messagebox,'askokcancel',return_value=False),patch.object(ui.simpledialog,'askstring',side_effect=AssertionError):
                click('install')
            with patch.object(page,'menu',side_effect=lambda items,fn:fn('guide')),patch.object(ui.messagebox,'showinfo') as info:
                click('help-2')
                assert info.called and P[2].guide in info.call_args.args[1]
            click('switch')
            click('act-1')
            settle()
            assert page.report.qq and page.path==a
            click('next')
            assert not page.report.plan(page.selected)
            snap('ready')
            click('next')
            assert len(page.trials(page.report))==6
            snap('verify')
            app.geometry('880x610+30+25')
            wait()
            click('back')
            snap('small')
            click('back')
            click('act-+')
            wait(600)
            agent=app.content_page.wizard.agent
            assert agent.guided and agent.selected==a and a in agent.choices
            app.geometry('1340x906+24+12')
            m.lite.switch(app)
            app.open_settings()
            app.apply_appearance('ocean',persist=False)
            assert ui.P.mode=='dark'
            wait(720)
            paths[:]=[a]
            app.open_components().select('Agent')
            wait(500)
            click('card-companion')
            settle()
            assert app.content_page.report.path==a
            click('next')
            snap('dark')
            click('back')
            click('back')
            assert app.content_page.section=='bot'
            print('PASS: two entries, picker, setup, missing, opt-in, cancel, instructions, ready, verify, knowledge selection, compact and dark')
    finally:
        app._closing=True
        app.destroy()


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:main(Path(d))

