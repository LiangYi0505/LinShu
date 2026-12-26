"""Run on an isolated library. --live probes only 64 bytes from each node."""
import os,sys,tempfile,ctypes,traceback,time,json
from pathlib import Path
from unittest.mock import patch
def run(root):
    personal='--personal-readonly' in sys.argv
    if not personal:os.environ['LINSHU_TEST_ROOT']=str(root)
    import ai_model_center as m,recognize,frame_capture,engines as e,download_nodes as dn
    m.ctk.deactivate_automatic_dpi_awareness()
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    m.App._build_tray=m.App.start_watch=lambda self:None
    if '--live' not in sys.argv:dn.probe=lambda r,k:dict(gh=328,ms=121,hf='超时',mirror=702)[k]
    a=m.App()
    if personal:a.download_nodes=dn.Nodes(root,e.RECIPES)
    errors=[]
    a.report_callback_exception=lambda *e:errors.append(''.join(traceback.format_exception(*e)))
    deadline=time.monotonic()+105
    def wait(ms=200):
        assert time.monotonic()<deadline,'UI regression test timed out'
        v=m.tk.BooleanVar(a,False)
        a.after(ms,lambda:v.set(True))
        a.wait_variable(v)
        if errors:raise AssertionError(errors[0])
    def snap(name):
        if '--shots' in sys.argv:
            if a.state()=='iconic':
                a.deiconify();wait(300)
            Path('temp').mkdir(exist_ok=True)
            frame_capture.render(a,'temp/'+name)
    def click(k):
        c=a.content_page.canvas
        if a.state()=='iconic':
            a.deiconify();wait(300)
        t=next((t for t in c.targets if t[4]==k),None)
        assert t,(k,[t[4] for t in c.targets])
        x,y,r,b=t[:4]
        for event in ('<ButtonPress-1>','<ButtonRelease-1>'):c.event_generate(event,x=(x+r)//2,y=(y+b)//2)
        wait()
    try:
        a.geometry('1340x906+50+20')
        wait(500)
        if not personal:
            lab=a.open_lab()
            lab.choose(None,recognize.JUDGE)
            wait()
            click('browse')
            assert a.content_page.focus_kind==recognize.JUDGE
            click('filter0')
        page=a.open_hub('market')
        wait(240)
        n=page.nodes
        while n.testing or page.fit_busy:wait(180)
        wait(460)
        print('Measured:',n.results,flush=True)
        assert set(n.results)==set(dn.DOMAINS)
        snap('personal-fit' if personal else 'nodes')
        assert page.fit_time and page.fit_data['ram']>0
        print('RAM / GPU free MiB',round(page.fit_data['available']), (page.fit_data.get('gpu') or {}).get('free'))
        print('Top:',next(t[5].args[0]['name'] for t in page.canvas.targets if t[4].startswith('get')))
        assert page.fit_view=='all'
        page.keywords.set('qwen4.0');wait()
        assert sum(t[4].startswith('get') for t in page.canvas.targets)==1
        page.clear_search();wait()
        click(next(t[4] for t in page.canvas.targets if t[4].startswith('basis')))
        assert page.fit_open
        snap('personal-why' if personal else 'why')
        click(next(t[4] for t in page.canvas.targets if t[4].startswith('basis')))
        assert not page.fit_open
        click('fit-fit')
        assert page.fit_view=='fit'
        click('fit-all')
        assert page.fit_view=='all'
        click('filter7')
        assert page.focus_kind=='代码编程'
        click('filter8')
        assert page.focus_kind=='推理问答'
        click('filter0')
        click('fit-smart')
        before=page.fit_time
        click('fit-refresh')
        while page.fit_busy:wait(120)
        wait(150)
        assert page.fit_time>before
        if personal:
            click('node-gh')
            snap('gh-personal')
            click('filter2')
            snap('gh-knowledge')
            print('OK: read-only personal hardware and manual recheck')
            return
        page.fit_data['store']=0
        click('fit-fit')
        assert any(t[4]=='fit-reset' for t in page.canvas.targets)
        click('fit-reset')
        page.sync_fit()
        click('fit-smart')
        for k in ('hf','mirror','ms','gh'):
            click('node-'+k)
            assert n.choice==k and dn.Nodes(root,e.RECIPES).choice==k
            if k=='gh':click('scope-direct')
            print('Selecting',k,flush=True)
            with patch('hub_ui.tk.Menu') as menu,patch('hub_ui.messagebox.askokcancel',return_value=True),patch.object(page,'scan') as scan:
                click('get0')
                calls=menu.return_value.add_command.call_args_list
                assert not scan.called and len(calls)>1
                picked=next(c for c in calls if c.kwargs['label'].startswith(dn.LABEL[k]))
                picked.kwargs['command']()
                for _ in range(50):
                    if scan.called:break
                    wait(100)
                assert scan.called,page.error
                for _ in range(25):
                    if any(t[4]=='node-gh' for t in page.canvas.targets):break
                    wait(80)
                recipe=scan.call_args.kwargs['recipe']
                assert recipe['_nodes']==[k]
                assert dn.DOMAINS[k] in dn.link(recipe,k,recipe['files'][0])
        snap('github')
        page.canvas.scroll(0);wait()
        direct=next(t[5].args[0] for t in page.canvas.targets if t[4]=='direct0')
        assert direct.startswith('https://github.com/') and '/releases/download/' in direct
        click('scope-all')
        def count(key):
            rows=page.market_index.result.rows
            if key in ('direct','other'):
                return sum(dn.supports(v,'gh')==(key=='direct') for v,t,_ in rows)
            if key=='get':return sum(t is not None and v['kind']!=recognize.IMAGE for v,t,_ in rows)
            return sum(t[4].startswith(key) for t in page.canvas.targets)
        gh_direct=sum(dn.supports(v,'gh') for v in e.RECIPES)
        gh_other=len(e.RECIPES)-gh_direct
        assert count('filter')==11 and count('direct')==gh_direct and count('other')==gh_other and gh_direct and gh_other
        click('scope-direct')
        assert count('direct')==gh_direct and not count('other')
        click('filter2')
        assert count('direct')==4 and n.choice=='gh'
        snap('github-search')
        click('filter5')
        assert page.focus_kind==recognize.TTS and n.choice=='gh' and count('scope-reset')==1
        click('scope-reset')
        assert count('other')==3 and count('get')==3
        snap('github-voice')
        with patch('hub_ui.tk.Menu') as menu,patch('hub_ui.messagebox.askokcancel',return_value=True) as confirm,patch.object(page,'scan') as scan:
            click('get0')
            commands=menu.return_value.add_command.call_args_list
            available=n.order(page.market_index.result.rows[0][0])
            assert len(commands)==1+len(available) and not scan.called
            assert all(dn.LABEL[k] in cmd.kwargs['label'] for k,cmd in zip(available,commands[1:]))
            commands[0].kwargs['command']()
            for _ in range(50):
                if scan.called:break
                wait(100)
            assert scan.called,page.error
            assert scan.call_args.kwargs['recipe']['_nodes']==n.order(scan.call_args.kwargs['recipe'])
            assert n.choice=='gh' and '自动优选' in confirm.call_args.args[1]
            assert '下载价格' not in confirm.call_args.args[1]
            assert scan.call_args.kwargs['recipe']['license'] in confirm.call_args.args[1]
        click('node-hf')
        click('node-gh')
        assert page.focus_kind==recognize.TTS and n.choice=='gh'
        click('filter9')
        assert count('direct')==1
        click('filter0')
        click('scope-project')
        assert not count('direct') and count('other')==gh_other
        click('scope-all')
        click('filter2')
        assert count('direct')==4 and count('other')==10
        click('filter3')
        assert not count('direct') and count('other')==6
        click('filter4')
        assert not count('direct') and count('other')==10 and count('purpose')==6
        snap('github-judge')
        click('purpose4')
        assert count('other')==3
        page.keywords.set('五档');wait()
        assert count('other')==1
        page.clear_search();wait()
        click('purpose0')
        click('scope-direct')
        assert count('scope-reset')==1
        click('scope-reset')
        click('filter0')
        assert not count('purpose')
        click('node-hf')
        assert count('get')==sum(dn.supports(v,'hf') for v in e.RECIPES)
        page.keywords.set('Chinese-Emotion-Small');wait()
        assert count('get')==1
        click('node-ms')
        assert count('all-nodes')==1
        click('all-nodes')
        assert count('get')==1 and page.keywords.get()=='Chinese-Emotion-Small'
        snap('emotion')
        page.clear_search();wait()
        page.go('starter');wait()
        assert count('starter-run')==1
        snap('agent')
        page.go('market');wait()
        click('node-gh')
        a.open_settings();wait(250)
        a.apply_appearance('ocean',persist=False)
        wait(810)
        a.geometry('880x610+80+50');wait(260)
        page=a.open_hub('market');wait(350)
        assert page.nodes.choice=='gh'
        snap('gh-small')
        click('filter4')
        snap('gh-judge-small')
        click('filter0')
        click('node-ms')
        while page.fit_busy:wait(120)
        wait(180)
        assert count('market-install')==count('market-facets')==1
        click('node-gh')
        click('scope-project')
        click('market-install')
        assert page.install_only and count('direct')==gh_direct and not count('other')
        assert not count('scope-project')
        click('filter5')
        assert count('all-nodes')==1
        click('all-nodes')
        assert n.choice=='auto' and count('get')==3 and page.install_only
        click('market-install')
        click('filter10')
        click('market-facets')
        buttons=[t for t in page.canvas.targets if t[4].startswith('facet-')]
        assert buttons
        for i,(x,y,right,bottom,*_) in enumerate(buttons):
            assert 0<=x<right<=page.canvas.w
            assert all(right<=l or x>=r or bottom<=top or y>=b for l,top,r,b,*_ in buttons[i+1:])
        snap('drawing-options-small')
        click('facet-vram-8 GB')
        assert page.market_facets=={'vram':'8 GB'}
        click('market-facets')
        assert count('facet-')==1
        click('facet-vram-8 GB')
        assert not page.market_facets
        click('filter0')
        click('market-facets')
        click('facet-format-GGUF')
        assert all(v.get('layers') or 'GGUF' in v['name'] for v,t,_ in page.market_index.result.rows)
        click('filter4')
        assert not page.market_facets and not page.facets_open and count('get')==10
        click('market-facets')
        assert count('facet-labels-') and not count('facet-vram-')
        click('facet-language-中文优化')
        assert count('get')==2
        click('purpose4')
        assert not page.market_facets and count('get')==3
        click('node-ms')
        page.reset_market();wait()
        assert not page.market_facets and not page.install_only
        snap('nodes-small')
        click('retest')
        a.open_settings()
        wait(550)
        a.open_hub('market')
        while n.testing:wait(100)
        print('OK: route selection, persistence, confirmation, filters, async re-entry and compact layout')
    finally:
        a._closing=True
        a.destroy()
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:run(Path(tmp))
