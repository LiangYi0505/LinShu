"""Packaged smoke test in an isolated temporary library."""
from pathlib import Path
import sys,time,tempfile,traceback,zipfile
import inventory

def run(host):
    report=Path.cwd()/'library-check.txt'
    report.write_text('starting',encoding='utf8')
    failures=[]
    summary=[]
    def note(*exc):failures.append(''.join(traceback.format_exception(*exc)))
    try:
        with tempfile.TemporaryDirectory(prefix='linshu-smoke-') as d:
            temp=Path(d)
            host._data_dir=temp
            host.MODEL_ROOT=str(temp)
            host.PERSONAL=False
            host.CONFIG_FILE=str(temp/'empty.json')
            host.APPEARANCE_FILE=str(temp/'appearance.json')
            host.MODELS_DIR=str(temp/'models')
            a=host.App()
            a.report_callback_exception=note
            def wait(ms):
                v=host.tk.BooleanVar(a,False)
                a.after(ms,lambda:v.set(True))
                a.wait_variable(v)
                if failures:raise RuntimeError(failures[0])
            def finish(page,ms=40000):
                deadline=time.monotonic()+ms/1000
                while page.busy or a.manager.busy:
                    if time.monotonic()>deadline:raise TimeoutError('test timeout')
                    wait(90)
                wait(130)
                assert not page.error,page.error
            try:
                wait(590)
                d=a.content_page
                assert not a.specs and isinstance(d,host.quick_start.QuickStart)
                assert {'quick-bot','quick-model','quick-resources','quick-draw'} <= {t[4] for t in d.canvas.targets}
                art=a.open_drawing()
                wait(220)
                assert art.photo and art.card['key']=='sd15' and not art.busy
                assert {'draw-start','draw-example','draw-shop','draw-modules','draw-source'} <= {t[4] for t in art.canvas.targets}
                from drawing import atelier
                assert len(atelier.NAMES)==8 and all(atelier.cover(n,True).size==(112,88) and atelier.manifest(n) for n in atelier.NAMES)
                assert 'draw-flows' in {t[4] for t in art.canvas.targets}
                summary.append('AI Art: 8 pinned workflows, thumbnails and dependencies')
                for name in ('sd15','dream8','anything3','interior'):
                    art.apply_template(name)
                    wait(70)
                    assert art.card['key']==name and not art.external and art.prompt.get('1.0','end-1c').strip()
                for no in atelier.DIRECT:
                    art.local_flow(no)
                    wait(100)
                    assert art.workflow.no==no and not art.external
                art.choose('sd15')
                summary.append('4 beginner presets and 4 independent workflow branches')
                browser=art.shelf.library
                from drawing import resources
                assert set(resources.GROUPS[1:])=={e.group for e in browser.index.entries.values()}
                assert all(browser.index.all_paths(no)<=browser.index.files.keys() for no in atelier.NAMES)
                art.shelf.loaded=True
                art.shelf.hardware={'ram':16000}
                art.shelf.show('models')
                wait(180)
                assert {'res-byflow','res-find','res-group-7'}<={t[4] for t in art.canvas.targets}
                browser.change('group','加速器')
                browser.q.set('MOSS 四步')
                wait(180)
                assert len(browser.rows)==1
                browser.open_plan('02')
                wait(160)
                assert len(browser.core)==5 and any(t[4]=='res-alt' for t in art.canvas.targets)
                browser.change('alt',True)
                wait(160)
                assert any(v.endswith('.gguf') for v in browser.core) and not any('moss' in v for v in browser.core)
                browser.back()
                art.shelf.show('create')
                art.shelf.loaded=False
                wait(160)
                summary.append('Drawing resources: 7 categories, search, all plans, MOSS/Krea switch')
                art.example()
                assert art.prompt.get('1.0','end-1c').strip()
                assert not art.storage.engine.exists()
                summary.append('Drawing: offline example, no auto-install')
                prefs=a.open_settings();wait(260)
                assert {'browser-test','browser-0'}<={t[4] for t in prefs.canvas.targets}
                assert not a.link_browser.selected and not a.link_browser.config.exists()
                from unittest.mock import patch
                import browser_links
                with patch('browser_links.webbrowser.open',return_value=True) as test_url:
                    prefs.browser_picker.test()
                    test_url.assert_called_once_with(browser_links.TEST_URL)
                summary.append('Per-app browser selection and test link')
                art=a.open_drawing();wait(190)
                from toolbox import bridge
                bundle = bridge.bundle()
                assert set(bundle)==set(bridge.FILES) and all(bundle.values())
                assert not art.modules.catalog.state['enabled'] and not art.modules.owner.proc
                assert 'linshu_draw' in bundle['main.py'].decode('utf-8')
                summary.append('ComfyUI opt-in + standalone AstrBot payload')
                d=a.open_hub();wait(200)
                assert d.screen=='home' and d.canvas.targets
                assert a.dnd and a.tk.call('bind','.', '<<Drop>>'),'drag and drop not loaded'
                summary.append('Empty library, DnD registered')
                panel=a.guide.open()
                wait(240)
                assert any(t[4]=='tour' for t in panel.canvas.targets)
                panel.guide(0)
                wait(200)
                assert any(t[4]=='visit' for t in panel.canvas.targets)
                a.guide.close()
                wait(100)
                assert a.content_page is d and not a.guide.path.exists()
                summary.append('Help + guide')
                d.go('tools','care')
                d.tools.care.scan()
                finish(d)
                assert d.tools.care.result['count']==0
                d.tools.select('feed')
                wait(200)
                obj=d.tools.feed.proposal
                assert obj and d.tools.feed.note
                a.catalog.switch(a.transfers,obj)
                assert a.catalog.current==obj
                a.catalog.switch(a.transfers,undo=True)
                d.tools.select('downloads')
                wait(150)
                assert any(t[4]=='paste-url' for t in d.canvas.targets)
                tools=d.tools
                tools.paste()
                wait(150)
                assert tools.field.winfo_ismapped() and not a.grab_current()
                for i,(_,url) in enumerate(tools.examples):
                    tools.fill(url)
                    wait(100)
                    assert tools.matches and not tools.issue and not a.transfers.jobs
                    if i==0:
                        assert tools.selected and tools.route=='mirror'
                        assert 'url-confirm' in {t[4] for t in d.canvas.targets}
                    if i==3:
                        assert len(tools.matches)>1 and not tools.selected
                        tools.pick(tools.matches[1])
                        assert tools.selected==tools.matches[1]
                from unittest.mock import patch
                import download_nodes as dn, engines
                sample=next(v for v in engines.RECIPES if not dn.supports(v,'gh'))
                tools.node='gh'
                tools.pick(sample)
                wait(140)
                assert not tools.route and 'url-confirm' not in {t[4] for t in d.canvas.targets}
                with patch.object(d,'menu') as menu:
                    tools.link_sources(sample)
                    choices,select=menu.call_args.args
                    assert choices and all(key!='gh' and dn.supports(sample,key) for key,_ in choices)
                    select(choices[0][0])
                wait(140)
                assert tools.route==choices[0][0] and not a.transfers.jobs
                assert 'url-confirm' in {t[4] for t in d.canvas.targets}
                tools.url.set('https://huggingface.co/not-collected/example')
                assert not tools.selected
                tools.recognize()
                assert tools.issue and not tools.matches and not a.transfers.jobs
                d.back()
                wait(140)
                assert not tools.prompt and not tools.field.winfo_ismapped()
                summary.append('Inline link examples + no automatic transfer')
                summary.append('Downloads + maintenance + signed catalog rollback')
                for name in ['market','env','connect','home']:
                    d.go(name)
                    wait(160)
                    assert d.canvas.targets
                    if name=='connect':
                        assert d.port_field.winfo_ismapped()
                        d.port_value.set('70000')
                        d.probe()
                        wait(100)
                        assert d.diagnosis.state=='invalid' and any(t[4]=='service-edit' for t in d.canvas.targets)
                        d.port_value.set('11434')
                        summary.append('Inline diagnostics')
                    if name=='market':
                        assert d.nodes.offline and not d.nodes.testing
                        assert {'node-ms','node-gh','node-hf','node-mirror','node-auto','retest'}<={t[4] for t in d.canvas.targets}
                        for _ in range(260):
                            if not d.fit_busy:break
                            wait(100)
                        wait(180)
                        assert d.fit_time and d.fit_data['ram'] and d.fit_data['store']
                        assert {'fit-smart','fit-fit','fit-all','fit-refresh'}<={t[4] for t in d.canvas.targets}
                        assert any(t[4].startswith('basis') for t in d.canvas.targets)
                        summary.append('Machine fit')
                        a.simple=True
                        # A global search also matches the role-play edition. Check the daily chat family.
                        d.go('market','对话模型')
                        wait(230)
                        d.keywords.set('Qwen3.5 4B')
                        wait(220)
                        assert len(d.market_index.result.rows)==1,[row[0]['name'] for row in d.market_index.result.rows]
                        assert any(t[4].startswith('versions') for t in d.canvas.targets)
                        assert any(t[4].startswith('bundle-') for t in d.canvas.targets)
                        summary.append('Chat family grouping + opt-in setup')
                        d.keywords.set('千问4.0')
                        wait(200)
                        assert sum(t[4].startswith('get') for t in d.canvas.targets)==1
                        assert any(t[4]=='advanced' for t in d.top.targets)
                        d.clear_search()
                        d.go('market','绘图')
                        wait(180)
                        assert len(d.market_index.result.rows)>=13
                        assert {'market-install','filter5'} <= {t[4] for t in d.canvas.targets}
                        assert not any(t[4]=='market-facets' for t in d.canvas.targets)
                        d.toggle_install()
                        wait(180)
                        assert d.market_index.result.total==14
                        d.toggle_market()
                        wait(180)
                        d.toggle_facets()
                        wait(180)
                        assert any(t[4]=='facet-vram-8 GB' for t in d.canvas.targets)
                        d.set_facet('vram','8 GB')
                        wait(200)
                        assert 0 < d.market_index.result.total < 14
                        d.go('market','语音转文字')
                        wait(180)
                        assert not d.market_facets and d.install_only and d.market_index.result.total==9
                        assert 'vram' not in dict(d.market_index.result.options)
                        d.toggle_market()
                        d.reset_market()
                        summary.append('Install-only + category filters')
                        a.simple=False
                        d.paint()
                        wait(200)
                        summary.append('Simple view + catalog search')
                        d.pick_node('gh')
                        wait(220)
                        assert d.market_index.result.counts==(145,11)
                        d.choose_scope('direct')
                        wait(180)
                        assert any(t[4].startswith('direct') for t in d.canvas.targets)
                        d.choose_scope('all')
                        wait(180)
                        assert len(d.market_index.result.rows)==145 and 0<sum(t[4].startswith('get') for t in d.canvas.targets)<20
                        assert sum(t[4].startswith('filter') for t in d.canvas.targets)==11
                        d.go('market','判断模型')
                        wait(180)
                        assert d.market_index.result.counts==(13,0)
                        assert sum(t[4].startswith('purpose') for t in d.canvas.targets)==6
                        assert (Path(__file__).parent/'judge_host.py').is_file()
                        d.keywords.set('Chinese-Emotion-Small')
                        wait(150)
                        assert sum(t[4].startswith('get') for t in d.canvas.targets)==1
                        d.clear_search()
                        d.go('starter')
                        wait(160)
                        assert any(t[4]=='starter-run' for t in d.canvas.targets)
                        summary.append('ONNX + Chinese-Emotion-Small + Agent setup')
                        d.go('market','语音转文字')
                        wait(160)
                        assert d.nodes.choice=='gh' and d.market_index.result.counts==(9,0)
                        d.go('market')
                        wait(150)
                        full,direct=d.market_index.result.counts
                        assert (full,direct)==(145,11)
                        summary.append(f'GitHub: {direct} releases + {full-direct} project entries, 11 filters')
                        d.pick_node('auto')
                        wait(120)
                        assert not d.nodes.path.exists()
                        summary.append('Download nodes + GitHub')
                import components
                center=a.open_components()
                wait(240)
                assert {'2.4.4','2.4.3','2.4.2','2.3.2'}<=set(components.pins())==set(components.VERSIONS)
                assert {'source-github','snow-update','snow-repo','source-baidu','source-zip','source-folder','inbox'}<={t[4] for t in center.canvas.targets}
                assert {'source-baidu','source-quark','source-zip','source-folder','share-config'}<={t[4] for t in center.canvas.targets}
                center.configure_share();wait(150)
                center.source_fields['baidu'][1].set('https://pan.baidu.com/s/demo?pwd=ab12')
                center.save_share('baidu');wait(120)
                center.configure_share();wait(150)
                assert {'save-baidu','save-quark','clear-baidu','clear-quark'}<={t[4] for t in center.canvas.targets}
                qsave=next(t for t in center.canvas.targets if t[4]=='save-quark')
                inbox=next(t for t in center.canvas.targets if t[4]=='inbox')
                assert inbox[1]>=qsave[3],(qsave,inbox)
                center.source_fields['quark'][1].set('https://pan.quark.cn/s/demo123?pwd=Ab12')
                center.save_share('quark');wait(150)
                assert center.sources.get('quark')==('https://pan.quark.cn/s/demo123?pwd=Ab12','Ab12')
                center.configure_share();wait(130)
                assert center.source_fields['baidu'][1].get()=='https://pan.baidu.com/s/demo?pwd=ab12'
                assert center.source_fields['quark'][1].get()=='https://pan.quark.cn/s/demo123?pwd=Ab12'
                center.configure_share(False);wait(120)
                from unittest.mock import patch
                with patch('browser_links.webbrowser.open',return_value=True) as open_share:
                    center.share('quark')
                    open_share.assert_called_once_with('https://pan.quark.cn/s/demo123?pwd=Ab12')
                    assert center.waiting and center.sources.code=='ab12'
                center.select('Agent')
                wait(150)
                assert 'card-Agent' in {t[4] for t in center.canvas.targets}
                assert not any(t[4].startswith('source-') for t in center.canvas.targets)
                center.back()
                wait(180)
                assert not center.alive and a.content_page is not center
                summary.append('Baidu + Quark channels, independent local settings')
                summary.append('Component center + SnowLuma manifest')
                hw=a.open_hardware()
                for _ in range(180):
                    if not hw.scanning:break
                    wait(100)
                assert hw.data and hw.data['ram']>0,hw.problem
                summary.append('Hardware: '+(hw.data['gpu'] or {}).get('id','CPU'))
                plan=a.open_scheduler()
                wait(180)
                assert plan.canvas.targets
                summary.append('Scheduler UI')
                lab=a.open_lab()
                wait(170)
                assert lab.key is None
                lab.experiment.select('speed');wait(165)
                assert any(t[4]=='bench-browse' for t in lab.canvas.targets)
                lab.experiment.select('single');wait(120)
                lab.experiment.select('search');wait(165)
                assert lab.experiment.search.input.winfo_ismapped()
                assert any(t[4]=='rag-run' for t in lab.canvas.targets)
                lab.experiment.select('single');wait(165)
                assert not lab.experiment.search.input.winfo_ismapped()
                summary.append('Performance lab + retrieval lab')
                d=a.open_hub()
                wait(120)
                d.prepare('llama')
                finish(d)
                assert a.library.engines.ready('llama')
                summary.append('Runtime verified')
                z=temp/'test.zip'
                with zipfile.ZipFile(z,'w') as out:
                    out.writestr('whisper/speech_config.json','{}')
                    out.writestr('whisper/config.json','{"model_type":"whisper"}')
                    out.writestr('whisper/model.safetensors',b'sample1')
                    out.writestr('qwen3-reranker/model.safetensors',b'sample2')
                    out.writestr('qwen3-reranker/ignored.cmd',b'ignored')
                a.hub_drop([str(z)])
                finish(d)
                assert len(d.items)==2 and {x['kind'] for x in d.items}=={'语音转文字','排序模型'}
                assert not list(d.stage.rglob('*.cmd'))
                d.install(False)
                finish(d)
                restored=inventory.Library(temp)
                assert len(a.specs)==2 and len(restored.entries)==2,(d.outcomes,restored.error,len(a.specs),len(restored.entries),a.library.file)
                assert not Path(host.CONFIG_FILE).exists()
                summary.append('ZIP, mixed inventory, reload')
                if '--check-weight' in sys.argv:
                    path=Path(sys.argv[sys.argv.index('--check-weight')+1]).resolve(strict=True)
                    assert path.is_file() and path.suffix.lower()=='.gguf'
                    d.scan([path])
                    finish(d)
                    assert len(d.items)==1 and d.items[0]['engine']=='gguf',d.items
                    d.install(True)
                    finish(d,320000)
                    k,name,msg,ok=d.outcomes[0]
                    assert ok and a.library.entries[k].get('passed'),msg
                    summary.append('Actual inference: '+msg)
                    a.start_model(k)
                    finish(d,150000)
                    assert a.runtimes[k].state=='running',(a.last_line,a.runtimes[k].state)
                    lab=a.open_lab(k)
                    lab.example()
                    lab.send()
                    for _ in range(2200):
                        if not lab.call:break
                        wait(100)
                    assert lab.meta and lab.outtext and not lab.problem,lab.problem
                    slot=a.runtimes[k].gate
                    assert slot.loads==1 and slot.ready
                    summary.append('Playground: '+lab.meta+' '+getattr(slot.backend,'offloaded',''))
                    assert a.manager.pool.sweep(True)==1
                    assert not slot.ready and not slot.alive() and host.managed.probe(slot.spec.port)['loaded']==False
                    lab.example()
                    lab.send()
                    for _ in range(2200):
                        if not lab.call:break
                        wait(100)
                    assert not lab.problem and slot.loads==2 and slot.ready
                    summary.append('Released + woke on same port')
                    d=a.open_hub()
                    a.stop_model(k)
                    finish(d)
                    assert not host.managed.live(a.runtimes[k])
                    summary.append('Owned lifecycle start/stop passed')
                d.dashboard()
                wait(190)
                assert a.body.targets and a.nav.targets
                a.open_settings()
                wait(330)
                a.apply_appearance('sky',persist=False)
                wait(400)
                a.back_to_dashboard()
                wait(165)
                assert not failures
            finally:
                for rt in a.runtimes.values():
                    if host.managed.live(rt):rt.stop()
                a._closing=True
                a.destroy()
    except Exception:
        failures.append(traceback.format_exc())
    report.write_text(('\n'.join(failures) if failures else 'OK: ')+'; '.join(summary),encoding='utf8')
    if failures:raise SystemExit(1)
