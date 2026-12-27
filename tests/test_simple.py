"""Offline smoke test of both modes, temporary preferences, simulated clicks and search."""
import sys,os,tempfile,ctypes,traceback,json,threading
from pathlib import Path
from unittest.mock import patch,Mock

def main(root):
    os.environ['LINSHU_TEST_ROOT']=str(root)
    import ai_model_center as m,frame_capture,model_search as finder,engines,download_nodes as dn
    import voice_host,recognize as r,inventory
    a=engines.RECIPES
    assert len({v['repo'] for v in a})==len(a)==145
    assert all(len(v['model_date'])==10 for v in a)
    assert finder.matches(a[33],'通义千问4.0 35B Q4') and not finder.matches(a[8],'Qwen4')
    assert finder.matches(a[34],'千问 3.8 27b') and finder.matches(a[49],'语音 音色设计')
    assert finder.matches(a[42],'知识库 检索') and finder.matches(a[47],'重排 8b')
    model=Mock()
    voice_host.synthesize(model,True,'hello',{'instructions':'自然'})
    model.generate_voice_design.assert_called_once_with(text='hello',instruct='自然',language='Auto')
    voice_host.synthesize(model,False,'hello',{})
    model.generate_custom_voice.assert_called_once()
    def placeholder(url,path,*args,**kwargs):
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(b'GGUF')
    with patch.object(engines,'transfer',side_effect=placeholder),patch.object(r,'metadata',return_value={'general.architecture':'qwen4exp','split.count':2}):
        lib=inventory.Library(root)
        rows,folder,errors=lib.preview([],{},threading.Event(),lambda *a:None,a[33])
        assert not errors and len(rows)==1 and len(rows[0]['files'])==2 and '00001-of' in rows[0]['path'] and r.mode(rows[0])=='llama'
        inventory.discard(folder)
    import struct
    def string(v):return struct.pack('<Q',len(v))+v
    head=root/'demo-00001-of-00002.gguf'
    head.write_bytes(struct.pack('<4sIQQ',b'GGUF',3,0,4)+string(b'general.architecture')+struct.pack('<I',8)+string(b'qwen4exp')+
        b''.join(string(k)+struct.pack('<II',4,v) for k,v in [(b'split.no',0),(b'split.count',2),(b'split.tensors.count',10)]))
    assert r.metadata(head)['split.count']==2
    assert not r.scan(head,threading.Event())[0]['engine']
    bad=root/'incomplete.gguf'
    bad.write_bytes(head.read_bytes())
    try:r.metadata(bad)
    except ValueError:pass
    else:raise AssertionError('standalone empty GGUF accepted')
    print('OK: aliases, dates, voice routing, split GGUF grouping')
    m.ctk.deactivate_automatic_dpi_awareness()
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    m.App.start_watch=m.App._build_tray=lambda self:None
    dn.probe=lambda r,k:dict(gh=328,ms=121,hf='超时',mirror=702)[k]
    app=m.App()
    errors=[]
    app.report_callback_exception=lambda *ex:errors.append(''.join(traceback.format_exception(*ex)))
    def wait(ms=220):
        v=m.tk.BooleanVar(app,False)
        app.after(ms,lambda:v.set(True));app.wait_variable(v)
        if errors:raise AssertionError(errors[0])
    def click(c,k):
        t=next((t for t in c.targets if t[4]==k),None)
        assert t,(k,[t[4] for t in c.targets][:20])
        x,y,r,b=t[:4]
        for event in ('<ButtonPress-1>','<ButtonRelease-1>'):c.event_generate(event,x=(x+r)//2,y=(y+b)//2)
        wait()
    def mode_box():
        boxes=[t[:4] for t in app.nav.targets if t[4]=='mode']
        assert len(boxes)==1 and boxes[0][1:4:2]==(21,53),boxes
        return boxes[0]
    def roundtrip():
        box=mode_box()
        flags=app.simple,app.folded,app.compact
        for expected in (not flags[0],flags[0]):
            click(app.nav,'mode')
            assert (app.simple,app.folded,app.compact)==(expected,*flags[1:])
            assert mode_box()==box
        print('mode fixed:',box,'folded:',app.folded,'compact:',app.compact)
    def snap(name):
        if '--shots' in sys.argv:
            frame_capture.render(app,'temp/'+name)
    try:
        app.geometry('1340x906+25+12')
        wait(500)
        if not app.specs:
            assert type(app.content_page).__name__=='QuickStart'
            click(app.nav,'quick' if app.simple else '快速开始')
            assert {t[4] for t in app.content_page.canvas.targets}>={'quick-bot','quick-model','quick-resources','quick-draw'}
            snap('quick-start')
            import astrbot_link as ab,starter,local_resources
            with patch.object(local_resources,'describe',return_value=('本机模型已收录 2 个  ·  向量已配置  ·  重排未登记','SnowLuma  ·  已登记 1 份，另找到 0 份','找到 1 份 ComfyUI（含绘世 1 份）')):
                click(app.content_page.canvas,'quick-resources')
                wait()
                assert app.content_page.data and not app.transfers.jobs
                snap('quick-resources')
                click(app.content_page.canvas,'quick-hide')
            cfg=root/'sample/core/data/cmd_config.json'
            cfg.parent.mkdir(parents=True)
            original=ab.encode(dict(config_version=6,provider_settings={},provider=[]))
            cfg.write_bytes(original)
            with patch.object(ab,'discover',return_value=[cfg.resolve()]),patch.object(ab,'running',return_value=False):
                click(app.content_page.canvas,'quick-bot')
                snap('quick-bot')
                click(app.content_page.canvas,'quick-api')
                agent=app.content_page.wizard.agent
                for _ in range(50):
                    if not agent.scanning:break
                    wait(100)
                assert agent.selected==cfg.resolve() and not agent.direct()
                assert agent.guided
                assert not any(t[4]=='agent-monitor' for t in agent.page.top.targets)
                snap('quick-astrbot')
                assert {'agent-import','agent-bridge'}<={t[4] for t in agent.page.canvas.targets}
                with patch.object(starter.messagebox,'askokcancel',return_value=False) as ask:
                    click(app.content_page.canvas,'agent-apply')
                    for _ in range(30):
                        if ask.called:break
                        wait(100)
                    assert ask.called and '结果重排' not in ask.call_args.args[1] and not app.transfers.jobs
                with patch.object(starter.messagebox,'askokcancel',return_value=False) as ask,patch.object(agent.page,'run') as run,patch.object(local_resources,'preflight',side_effect=lambda p,r,cb:cb({})):
                    click(app.content_page.canvas,'agent-apply')
                    assert not run.called and '向量检索' in ask.call_args.args[1] and '结果重排' not in ask.call_args.args[1]
                    click(app.content_page.canvas,'agent-rank')
                    click(app.content_page.canvas,'agent-apply')
                    assert '结果重排' in ask.call_args.args[1] and not run.called
                    ask.return_value=True
                    click(app.content_page.canvas,'agent-apply')
                    assert run.call_count==1
                    label,work,done=run.call_args.args
                    with patch.object(starter,'deploy',return_value=[]) as deploy:
                        work(threading.Event(),Mock())
                        rows=deploy.call_args.args[3]
                        assert len(rows)==2 and [t['repo'] for t in rows]==[v[2] for v in starter.PACK[:2]]
                    with patch.object(agent,'connect') as connect:
                        agent.page.cancel.set()
                        done([])
                        agent.page.cancel.clear()
                        connect.assert_not_called()
                assert not agent.preview and cfg.read_bytes()==original
                with patch.object(starter.agent_panel.filedialog,'askdirectory',return_value=str(cfg.parents[1])):
                    click(agent.page.canvas,'agent-browse')
                    for _ in range(30):
                        if not agent.scanning:break
                        wait(100)
                assert agent.selected==cfg.resolve()
                click(agent.page.top,'agent-details')
                assert agent.advanced and not agent.guided
                with patch.object(starter.messagebox,'askokcancel',return_value=False) as ask:
                    click(agent.page.canvas,'agent-apply')
                    for _ in range(30):
                        if ask.called:break
                        wait(100)
                    assert ask.call_count==1
                    prompt=ask.call_args.args[1]
                    assert all(t['name'] in prompt for t in agent.w.rows[:2])
                    assert agent.w.rows[2]['name'] not in prompt
                assert not agent.preview and cfg.read_bytes()==original
                agent.guided=True;agent.page.paint();wait()
                with patch.object(starter,'deploy',side_effect=AssertionError('unexpected download')):
                    click(agent.page.canvas,'agent-bridge')
                    assert type(app.content_page).__name__=='Center' and app.content_page.tab=='消息桥接'
                    assert not app.transfers.jobs
                    snap('bridge-existing')
            app.open_quick_start();wait()
            click(app.content_page.canvas,'quick-bot')
            click(app.content_page.canvas,'quick-bridge')
            assert type(app.content_page).__name__=='Center'
            app.open_quick_start();wait()
            assert type(app.content_page).__name__=='QuickStart'
        prefs=app.open_settings();wait()
        assert not app.exit_on_close
        click(prefs.canvas,'on-close-1')
        assert app.exit_on_close and m.exit_on_close(root)
        with patch.object(app,'_quit_app') as stop:
            app._on_close()
            stop.assert_called_once()
        snap('close-action')
        click(prefs.canvas,'on-close-0')
        assert not app.exit_on_close and not m.exit_on_close(root)
        print('OK: AstrBot knowledge-base consent, QQ bridge, close preferences')
        app.open_quick_start();wait()
        if '--feedback' in sys.argv:return
        click(app.nav,'mode')
        assert app.simple and json.loads((root/'linshu_view.json').read_text())['simple']
        click(app.nav,'quick')
        mode=mode_box()
        nav=sorted(t[1:4:2] for t in app.nav.targets if t[4] in ('mode','quick','models'))
        assert len(nav)==3 and all(b<=y for (_,b),(y,_) in zip(nav,nav[1:])),nav
        click(app.content_page.canvas,'quick-model')
        for _ in range(80):
            if not app.content_page.pending:break
            wait(100)
        assert app.content_page.section=='chat' and app.content_page.data,app.content_page.failure
        for _ in range(40):
            if not app.content_page.data[1] or any(t[4]=='quick-plan-0' for t in app.content_page.canvas.targets):break
            wait(80)
        snap('quick-chat')
        if app.content_page.data[1]:
            with patch('setup_choices.choose',return_value=None) as choose:
                click(app.content_page.canvas,'quick-plan-0')
                for _ in range(80):
                    if choose.called and type(app.content_page).__name__=='QuickStart':break
                    wait(100)
                assert choose.call_count==1 and not app.transfers.jobs
                assert app.content_page.section=='chat'
        click(app.content_page.canvas,'quick-all')
        chat_page=app.content_page
        assert chat_page.screen=='market' and chat_page.focus_kind==r.CHAT and chat_page.fit_view=='smart'
        chat_page.keywords.set('Qwen3.5 4B')
        wait()
        assert len(chat_page.market_index.result.rows)==1
        assert any(t[4].startswith('versions') for t in chat_page.canvas.targets)
        app.open_hub('starter')
        wait()
        assert app.content_page.wizard.agent.tab=='models'
        click(app.nav,'quick')
        snap('simple-empty')
        click(app.nav,'services')
        assert app.current_cat==m.SERVICES and app.foot.winfo_ismapped() and not app.opened
        assert 'get-service' in {t[4] for t in app.body.targets}
        click(app.foot,'expand')
        assert app.opened and app.streams[app.log_kind].visible
        click(app.foot,'expand')
        assert app.foot.winfo_ismapped() and not app.opened
        click(app.nav,'quick')
        assert not any(t[4] in ('market','logs','tools','live') for t in app.nav.targets)
        with patch('toolbox.engine.candidates',return_value={}):
            click(app.nav,'drawing')
            wait()
            for _ in range(40):
                if any(t[4]=='quick-art-product' for t in app.content_page.canvas.targets):break
                wait(80)
            assert app.content_page.data
            snap('quick-art')
            from drawing import assets, catalog
            def state(path,size):
                return '本机已有' if size==catalog.IMAGES['sd15']['files'][0]['size'] else '需下载'
            with patch.object(assets,'file_state',side_effect=state), patch.object(assets.Storage,'ready',return_value=True), \
                    patch('quick_start.messagebox.askyesno',side_effect=AssertionError('template dialog')), \
                    patch('quick_start.messagebox.askokcancel',side_effect=AssertionError('unexpected consent')):
                click(app.content_page.canvas,'quick-art-anime')
                art=app.content_page
                assert art.card['key']=='anything3' and art.alternative==('sd15',False)
                assert art.missing and not art.busy
                snap('anime-inline')
                click(art.canvas,'draw-parts')
                assert art.parts_open and any(t[4]=='part-0' for t in art.canvas.targets)
                snap('anime-parts')
                click(art.canvas,'draw-recheck')
                art.prompt.insert('end',', custom prompt')
                art.steps.set('22')
                art.seed.set('908')
                app.toggle_logs();wait()
                assert app.content_page is art
                click(art.canvas,'draw-reuse')
                assert art.card['key']=='sd15' and not art.missing
                assert art.ratio=='16:9' and art.prompt.get('1.0','end-1c').endswith('custom prompt')
                assert art.steps.get()=='22' and art.seed.get()=='908'
                click(art.canvas,'draw-reuse')
                assert art.card['key']=='anything3' and not app.art_transfer.snapshots()
            click(app.nav,'drawing')
            for _ in range(60):
                if any(t[4]=='quick-art-product' for t in app.content_page.canvas.targets):break
                wait(80)
            click(app.content_page.canvas,'quick-art-product')
            assert app.content_page.style=='摄影' and not app.content_page.busy
            assert 'teapot' in app.content_page.prompt.get('1.0','end')
            with patch('drawing.panel.messagebox.askokcancel',return_value=False) as confirm:
                click(app.content_page.canvas,'draw-start')
                assert confirm.called and not app.content_page.busy
        click(app.nav,'quick')
        click(app.content_page.canvas,'quick-status')
        assert not app.transfers.jobs
        click(app.nav,'quick')
        roundtrip()
        click(app.nav,'fold')
        roundtrip()
        click(app.nav,'fold')
        app.specs=m.default_specs()
        if not app.specs:
            for i in range(5):
                spec=m.ModelSpec(key='test'+str(i),name='Qwen3.'+str(i),category=r.CHAT,command=['local'],port=9000+i)
                app.specs[spec.key]=spec
        app.specs['laya']=m.ModelSpec(key='laya',name='laya-multilingual',category=r.JUDGE,command=['local'],port=8000)
        for k,s in app.specs.items():app.runtimes[k]=m.ModelRuntime(s,app.log_queue)
        app._sync_log_views()
        app.select_cat(m.ALL)
        wait(500)
        assert app.body.targets
        snap('simple-home')
        for key,name,kind in [('test-bridge','SnowLuma 2.4.3',m.BRIDGE),('test-adapter','本地接口适配器',m.ADAPTER)]:
            spec=m.ModelSpec(key=key,name=name,category=kind,is_bridge=True,command=['local'],port=5101 if kind==m.BRIDGE else 9312)
            app.specs[key]=spec
            app.runtimes[key]=m.ModelRuntime(spec,app.log_queue)
        app._sync_log_views()
        click(app.nav,'services')
        assert set(app.visible_keys())>={'test-bridge','test-adapter'}
        click(app.top,'service-bridge')
        assert 'test-bridge' in app.visible_keys() and 'test-adapter' not in app.visible_keys()
        click(app.top,'service-adapter')
        assert 'test-adapter' in app.visible_keys() and 'test-bridge' not in app.visible_keys()
        click(app.top,'service-all')
        click(app.foot,'logs-snow')
        assert app.opened and app.streams['snow'].visible
        snap('simple-services')
        click(app.foot,'logs-main')
        assert app.opened and not app.streams['snow'].visible
        roundtrip()
        assert app.opened
        click(app.foot,'expand')
        assert not app.opened and app.foot.winfo_ismapped()
        click(app.nav,'models')
        click(app.nav,'mode')
        snap('full-home')
        click(app.nav,'mode')
        click(app.nav,'fold')
        roundtrip()
        click(app.nav,'fold')
        click(app.top,'recommend')
        page=app.content_page
        for _ in range(140):
            if not page.fit_busy:break
            wait(120)
        wait()
        def totals(kind):
            rows=page.market_index.result.rows
            return sum((t is None)==(kind=='official') for v,t,_ in rows)
        assert page.fit_view=='all' and page.market_index.result.rows[0][0]['model_date']==max(v['model_date'] for v,t,_ in page.market_index.result.rows)
        assert any(t[4].startswith('get') for t in page.canvas.targets)
        assert len([t for t in page.canvas.targets if t[4].startswith('get')])<20
        snap('simple-market')
        for term,shot in [('角色扮演','role'),('中文情绪','emotion'),('kimi 3.2flash','kimi')]:
            page.keywords.set(term);wait()
            assert page.market_index.result.rows
            snap('market-'+shot)
        page.clear_search();wait()
        click(page.top,'market-find')
        page.market_entry.insert('end','千问3.8')
        wait()
        assert sum(t[4].startswith('get') for t in page.canvas.targets)==2
        snap('simple-search')
        click(page.top,'advanced')
        assert page.market_more and page.keywords.get()
        click(page.canvas,'node-ms')
        assert page.keywords.get() and page.nodes.choice=='ms'
        click(page.top,'market-clear')
        click(page.top,'advanced')
        assert sum(t[4].startswith('filter') for t in page.canvas.targets)==6
        click(page.canvas,'filter3')
        assert page.focus_kind=='判断与分类'
        assert sum(t[4].startswith('get') for t in page.canvas.targets)==4
        assert sum(t[4].startswith('official') for t in page.canvas.targets)==1
        click(page.canvas,'purpose5')
        assert any(t[4]=='all-nodes' for t in page.canvas.targets)
        click(page.canvas,'all-nodes')
        assert sum(t[4].startswith('get') for t in page.canvas.targets)==1
        click(page.canvas,'purpose0')
        assert totals('get')==13
        assert totals('official')==3
        snap('simple-judge')
        page.keywords.set('Chinese-Emotion-Small');wait()
        assert sum(t[4].startswith('get') for t in page.canvas.targets)==1
        snap('simple-emotion')
        page.clear_search();wait()
        assert any(t[4]=='local-laya' for t in page.canvas.targets)
        click(page.canvas,'filter4')
        assert totals('official')>0 and page.focus_kind=='语音'
        click(page.canvas,'use-1')
        assert page.focus_kind==r.TTS and all(v['kind']==r.TTS for v,_,_ in page.market_index.result.rows)
        click(page.canvas,'market-install')
        assert totals('official')==0 and totals('get')==3
        snap('simple-tts')
        click(page.top,'advanced')
        click(page.canvas,'market-facets')
        click(page.canvas,'facet-voice-音色设计')
        assert totals('get')==1
        click(page.top,'advanced')
        assert not page.market_facets and page.install_only and page.focus_kind==r.TTS and totals('get')==3
        click(page.canvas,'market-install')
        click(page.canvas,'filter2')
        click(page.canvas,'use-2')
        assert page.focus_kind==r.RANK and all(v['kind']==r.RANK for v,_,_ in page.market_index.result.rows)
        click(page.canvas,'filter4')
        voice_rows=page.market_index.result.rows
        click(page.top,'advanced')
        assert page.focus_kind=='语音' and page.market_index.result.rows==voice_rows
        click(page.top,'advanced')
        assert page.focus_kind=='语音' and page.market_index.result.rows==voice_rows
        click(page.canvas,'filter5')
        assert page.focus_kind=='绘图' and totals('official')>=4
        page.keywords.set('MOSS');wait()
        assert totals('official')>=4
        page.clear_search();wait()
        snap('simple-asr')
        click(page.canvas,'filter0')
        app.find();wait()
        page.keywords.set('no_such_model_1900');wait()
        click(page.canvas,'reset-filters')
        click(app.nav,'mode')
        assert not app.simple and not json.loads((root/'linshu_view.json').read_text())['simple']
        wait()
        snap('full-market')
        app.open_settings();wait(300)
        app.apply_appearance('ocean',persist=False);wait(720)
        app.geometry('880x610+30+20');wait(310)
        click(app.nav,'mode')
        app.select_cat(m.ALL);wait()
        snap('simple-compact')
        click(app.nav,'services')
        click(app.foot,'expand')
        assert app.opened and app.body.winfo_height()>=166
        snap('small-services')
        click(app.foot,'expand')
        art=app.open_drawing('anything3');wait()
        click(art.canvas,'draw-parts')
        snap('small-parts')
        art.storage.engine.mkdir(parents=True,exist_ok=True)
        click(art.canvas,'draw-recheck')
        assert any(t[4]=='draw-fix' for t in art.canvas.targets)
        with patch('toolbox.panel.filedialog.askdirectory',return_value='') as directory:
            click(art.canvas,'draw-fix')
            directory.assert_called_once()
        art.storage.engine.rmdir()
        click(art.canvas,'draw-recheck')
        assert any(t[4]=='draw-start' for t in art.canvas.targets)
        art.local_flow('01');wait()
        click(art.canvas,'draw-parts')
        snap('workflow-parts')
        if any(t[4]=='parts-next' for t in art.canvas.targets):
            click(art.canvas,'parts-next')
            assert art.parts_page==1
        click(app.nav,'models')
        roundtrip()
        click(app.top,'recommend');wait(400)
        page=app.content_page
        page.keywords.set('检索');wait()
        snap('simple-dark')
        page.clear_search();wait()
        click(page.canvas,'filter3')
        assert any(t[4]=='market-install' for t in page.canvas.targets)
        assert not any(t[4]=='market-facets' for t in page.canvas.targets)
        snap('simple-judge-small')
        click(page.canvas,'local-laya')
        assert app.content_page.key=='laya' and app.content_page.kind==r.JUDGE
        click(app.nav,'settings')
        click(app.content_page.canvas,'logs')
        assert app.logs_full and app.foot.winfo_ismapped()
        print('OK: mode persistence, library, full market, search, advanced options, ASR, dark, logs')
    finally:
        app._closing=True
        app.destroy()

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:main(Path(tmp))
