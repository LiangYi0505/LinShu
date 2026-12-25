"""Offline Tk checks. No models or real SnowLuma processes are launched."""
import ctypes,sys,tempfile,os,traceback,threading
from pathlib import Path
from unittest.mock import patch
def run(root):
    personal='--personal' in sys.argv
    if not personal:os.environ['LINSHU_TEST_ROOT']=str(root)
    import ai_model_center as m,log_views as lv,frame_capture
    m.ctk.deactivate_automatic_dpi_awareness()
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    m.App._build_tray=m.App.start_watch=lambda self:None
    a=m.App()
    errors=[]
    a.report_callback_exception=lambda *e:errors.append(''.join(traceback.format_exception(*e)))
    def wait(ms=170):
        v=m.tk.BooleanVar(a,False)
        a.after(ms,lambda:v.set(True))
        a.wait_variable(v)
        if errors:raise AssertionError(errors[0])
    def click(k):
        c=a.foot
        x,y,r,b,*_=next(t for t in c.targets if t[4]==k)
        for event in ('<ButtonPress-1>','<ButtonRelease-1>'):
            c.event_generate(event,x=(x+r)//2,y=(y+b)//2)
        wait()
    def snap(name):
        if '--shots' in sys.argv:
            Path('temp').mkdir(exist_ok=True)
            frame_capture.render(a,'temp/'+name)
    def contents(pane):return pane.raw.get('1.0','end-1c')
    try:
        a.geometry('1340x906+45+20')
        wait(500)
        if not personal:
            assert list(a.streams)==['main']
            for k in ('snowluma',m.links.BR,m.links.SHIM,'embedding'):
                spec=m.ModelSpec(key=k,name=k,command=[],cwd=str(root))
                a.specs[k]=spec
                a.runtimes[k]=m.ModelRuntime(spec,a.log_queue)
            a.specs[m.links.SHIM].is_bridge=True
            assert lv.channel(m.links.SHIM,a.specs[m.links.SHIM])==lv.MAIN
            generic=m.ModelSpec(key='generic-bridge',name='OtherBridge',command=[],cwd=str(root),category='桥接协议',is_bridge=True)
            a.specs[generic.key]=generic;a.runtimes[generic.key]=m.ModelRuntime(generic,a.log_queue)
            a._sync_log_views()
            assert lv.channel(generic.key,generic)==lv.SNOW
            assert lv.NAMES[lv.SNOW]=='桥接服务'
            a.back_to_dashboard()
        a.select_cat(m.OVERVIEW)
        wait(320)
        assert not a.opened
        main,snow=a.streams['main'],a.streams['snow']
        assert not main.visible and not snow.visible
        click('logs-main')
        assert main.visible and not snow.visible
        snap('log-main')
        click('logs-snow')
        assert not main.visible and snow.visible and snow.empty.winfo_ismapped()
        snap('log-empty')
        click('logs-main')
        def produce():
            a.runtimes['snowluma']._emit_log('info','示例日志 · 旧版桥接输出')
            a.runtimes[m.links.BR]._emit_log('ok','示例日志 · 新版桥接输出')
            a.runtimes[m.links.SHIM]._emit_log('info','示例日志 · 接口适配器输出')
            a.runtimes['embedding']._emit_log('info','示例日志 · 模型输出')
            if not personal:a.runtimes['generic-bridge']._emit_log('ok','示例日志 · 通用桥接输出')
        t=threading.Thread(target=produce)
        t.start();t.join()
        wait(230)
        assert snow.unread==(2 if personal else 3) and '示例日志 · 新版' not in contents(main)
        if not personal:assert '通用桥接输出' in contents(snow) and '通用桥接输出' not in contents(main)
        assert '模型输出' in contents(main) and '接口适配器输出' in contents(main)
        assert '模型输出' not in contents(snow) and '接口适配器输出' not in contents(snow)
        snap('log-unread')
        click('logs-snow')
        assert not snow.unread and not snow.empty.winfo_ismapped()
        assert 'SnowLuma 2.3.2' in contents(snow) and 'SnowLuma 2.4.2' in contents(snow)
        snap('log-snow')
        a.log('info','SnowLuma 只是消息内容，不影响归类')
        a.log('warn','多行测试\n第二行',m.links.BR)
        wait()
        assert '只是消息内容' in contents(main) and '只是消息内容' not in contents(snow)
        assert 'warn' in snow.raw.tag_names(snow.raw.search('多行测试','1.0','end')+'+1c')
        click('auto')
        assert not snow.follow.get() and main.follow.get()
        a._log_append([('info',str(i),'snowluma') for i in range(170)])
        wait()
        snow.raw.yview('46.0')
        wait()
        top=snow.raw.index('@0,0')
        click('logs-main')
        assert '模型输出' in a.last_line or '消息内容' in a.last_line
        a._log_append([('ok','new-'+str(i),m.links.BR) for i in range(120)])
        wait()
        assert snow.unread==100
        click('logs-snow')
        assert snow.raw.index('@0,0')==top,(top,snow.raw.index('@0,0'))
        click('auto')
        assert snow.raw.yview()[1]>.998
        snow.raw.yview('80.0');wait()
        anchor=snow.raw.index('@0,0')
        click('logs-main')
        a.log('ok','hidden update','snowluma');wait()
        click('logs-snow')
        assert snow.raw.index('@0,0')==anchor,(anchor,snow.raw.index('@0,0'))
        saved=contents(main)
        click('wipe')
        assert not contents(snow) and not snow.lines and contents(main)==saved and not a.last_line
        a._log_append([('info','bridge-'+str(i),m.links.BR) for i in range(720)])
        wait()
        assert snow.lines==500 and 'bridge-219\n' not in contents(snow) and 'bridge-719' in contents(snow)
        assert contents(main)==saved
        click('expand')
        assert not a.opened
        a.log('info','折叠后的提示',m.links.BR)
        wait()
        assert snow.unread==1 and '折叠后的提示' in a.last_line
        a.full_log();wait()
        assert a.logs_full and snow.raw.winfo_ismapped()
        click('logs-main')
        assert a.logs_full and not snow.raw.winfo_ismapped()
        a.open_settings();wait(300)
        assert not snow.visible and not main.visible
        a.apply_appearance('ocean',persist=False);wait(760)
        assert all(v.text.cget('fg_color')==m.P.LOG for v in a.streams.values())
        a.back_to_dashboard();wait(210)
        assert main.visible and a.logs_full
        a.full_log();wait()
        a.geometry('880x610+60+50');wait(300)
        click('logs-snow');click('wipe')
        produce();wait(220)
        snap('log-small')
        with patch.object(a.manager,'start_one',side_effect=ValueError('bridge error')),patch.object(a.manager,'preflight'):
            a.manager.worker([m.links.BR],'start',False)
        wait()
        assert 'bridge error' in contents(snow) and 'bridge error' not in contents(main)
        print('OK: sources, version labels, separate preview/clear/scroll, retention, full view, theme, lifecycle, personal:',personal)
    finally:
        a._closing=True
        a.destroy()
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:run(Path(tmp))
