"""No model startups, network access or user configuration changes. One throwaway Python child only."""
import sys,queue,tempfile,threading,time,json
import unittest
from unittest.mock import patch,Mock
from types import SimpleNamespace as NS
from pathlib import Path
from dataclasses import replace
import ai_model_center as m
import links as l, managed as g
S=m.load_config()
def fake(keys):
    specs={k:S[k] for k in keys}
    rts={k:NS(spec=s,state='stopped',proc=None,adopted=False,start=Mock(),stop=Mock(),usage=lambda:None,compute_state=lambda:'running') for k,s in specs.items()}
    for rt in rts.values():
        rt._push_state=lambda state,r=rt:setattr(r,'state',state)
        rt.stop.side_effect=lambda r=rt:(setattr(r,'proc',None),r._push_state('stopped'))
        rt.start.side_effect=lambda r=rt:setattr(r,'proc',NS(poll=lambda:None))
    app=NS(specs=specs,runtimes=rts,ui_queue=queue.Queue(),log=Mock(),toast=Mock(),redraw=Mock())
    host=NS(port_open=Mock(return_value=False),port_bindable=Mock(return_value=(True,'')))
    return g.Manager(app,host)
def finished(mgr):
    end=time.monotonic()+5
    while mgr.busy and time.monotonic()<end:time.sleep(.01)
    assert not mgr.busy

class Checks(unittest.TestCase):
    def test_profiles(self):
        self.assertEqual(len(S),12)
        for keys in (l.COMMON,l.LEGACY):
            self.assertFalse(l.plan_error(keys,S))
            self.assertEqual([S[k].port for k in keys[:3]],[8890,8891,8892])
        self.assertTrue(l.plan_error((l.BIG,'tts'),S))
        self.assertTrue(l.plan_error((l.BIG,'embedding'),S))
        self.assertTrue(l.plan_error((l.QRE,'reranker'),S))
        self.assertTrue(l.plan_error((l.BR,'snowluma'),S))
        self.assertTrue(l.plan_error(('missing',),S))
        self.assertTrue(l.plan_error((),S))
    def test_port_lock(self):
        self.assertEqual(set(S),set(l.PORTS))
        for k,s in S.items():
            self.assertEqual(l.validate(s,S,False),'',k)
            if k!='ollama-qwen25':self.assertEqual(l.validate(s,S),'',k)
            self.assertTrue(l.validate(replace(s,port=9999),S,False),k)
            self.assertTrue(l.match_cmd(s,s.command),k)
            self.assertFalse(l.match_cmd(s,['python','different.py']))
        s=S[l.QRE]
        self.assertTrue(l.validate(replace(s,command=[v.replace('8890','8891') for v in s.command]),S,False))
        self.assertTrue(l.validate(replace(s,command=s.command+['--port=9090']),S,False))
        self.assertTrue(l.validate(replace(s,command=s.command+['--alias','else']),S,False))
        s=S[l.SHIM]
        self.assertTrue(l.validate(replace(s,command=[v.replace('8894','9999') for v in s.command]),S,False))
        self.assertTrue(l.validate(replace(S['laya'],env={'LAYA_PORT':8888}),S,False))
        self.assertTrue(l.validate(m.ModelSpec('new','new',['python'],port=8890),S,False))
        for a,b in [(l.QRE,'reranker'),(l.BIG,'embedding'),('tts','tts_06b'),('snowluma',l.BR)]:
            self.assertFalse(l.match_cmd(S[a],S[b].command))
            self.assertFalse(l.match_cmd(S[b],S[a].command))
    def test_save_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg=Path(tmp)/'scratch.json'
            original=b'{"models":{"alpha":{"extra":"ok"}},"keep":23}'
            cfg.write_bytes(original)
            old={'alpha':m.ModelSpec('alpha','a',['run'],cwd='original',port=3100,webui_password='test')}
            with patch.object(m,'CONFIG_FILE',str(cfg)),patch.object(m,'specs_from_catalog',return_value=old),patch.object(m,'_previous_file',original):
                changed=replace(old['alpha'],port=None,cwd='',webui_password='')
                m.save_config({'alpha':changed})
                self.assertEqual(next((cfg.parent/'backups/configs').glob('*.json')).read_bytes(),original)
                d=json.loads(cfg.read_bytes())
                self.assertEqual(d['keep'],23)
                self.assertEqual(d['models']['alpha']['extra'],'ok')
                reloaded=m.load_config()['alpha']
                self.assertEqual((reloaded.port,reloaded.cwd,reloaded.webui_password),(None,'',''))
                cfg.write_bytes(b'{"models":{}}')
                with self.assertRaises(ValueError):m.save_config(old)
                self.assertEqual(cfg.read_bytes(),b'{"models":{}}')
                cfg.write_bytes(b'{')
                with self.assertRaises(ValueError):l.atomic_config(cfg,{},tmp)
                self.assertEqual(cfg.read_bytes(),b'{')
    def test_private_import_rollback(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(m,'IMPORT_TMP',tmp):
            p=Path(tmp)
            keep=p/'other'
            keep.mkdir()
            stage=p/'linshu-test'
            src=stage/'unpacked'
            src.mkdir(parents=True)
            (src/'model').write_bytes(b'content')
            dest=p/'moved'
            with self.assertRaises(OSError):l.import_commit(src,dest,Mock(side_effect=OSError('disk')))
            self.assertTrue(src.exists() and not dest.exists())
            m.cleanup_import(keep)
            self.assertTrue(keep.exists())
            with self.assertRaises(FileExistsError):l.import_commit(src,keep,Mock())
            l.import_commit(src,dest,Mock())
            m.cleanup_import(stage)
            self.assertFalse(stage.exists())
            self.assertEqual((dest/'model').read_bytes(),b'content')
            self.assertTrue(keep.exists())
    def test_external_port_and_conflict(self):
        mgr=fake([l.QRE,'reranker'])
        mgr.host.port_open.return_value=True
        with patch.object(g,'matches',return_value=False):
            with self.assertRaisesRegex(ValueError,'占用'):mgr.preflight([l.QRE],False)
        rt=mgr.app.runtimes['reranker']
        rt.adopted=True
        rt.state='running'
        with patch.object(g,'matches',return_value=True):
            with self.assertRaises(ValueError):mgr.check_others(l.QRE,'reranker')
        mgr.stop_owned(True)
        finished(mgr)
        self.assertFalse(rt.stop.called)
        self.assertEqual(mgr.app.ui_queue.get(timeout=2),'exit-ready')
    def test_real_import_method(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            staging=p/'source'
            staging.mkdir()
            (staging/'run.py').write_bytes(b'pass')
            stub=NS(manager=NS(busy=False),specs={},log=Mock(),rebuild=Mock(),select_cat=Mock())
            args=(stub,'hello',str(staging),m.UNCATEGORIZED,3199,[sys.executable,str(staging/'run.py')],'hi',False,True)
            with patch.object(m,'MODELS_DIR',str(p/'models')),patch.object(m,'save_config') as save,patch.object(m.messagebox,'showerror'):
                save.side_effect=OSError('disk')
                self.assertFalse(m.App.finish_import(*args))
                self.assertTrue((staging/'run.py').exists() and not stub.specs and not stub.rebuild.called)
                save.side_effect=None
                self.assertTrue(m.App.finish_import(*args))
                self.assertEqual(save.call_args.args[0]['hello'].command[1],str(p/'models'/'hello'/'run.py'))
                self.assertTrue((p/'models'/'hello'/'run.py').exists())
                self.assertTrue(stub.rebuild.called)
    def test_preflight_all_before_launch(self):
        mgr=fake(l.COMMON)
        mgr.host.port_bindable.side_effect=lambda port:(port!=8000,'busy')
        mgr.request(l.COMMON)
        finished(mgr)
        self.assertFalse(any(rt.start.called for rt in mgr.app.runtimes.values()))
    def test_upstream(self):
        mgr=fake(['qwen35',l.SHIM])
        with self.assertRaisesRegex(ValueError,'8894'):mgr.preflight([l.SHIM],False)
        mgr.preflight(['qwen35',l.SHIM],False)
    def test_swap_guard_and_rollback(self):
        mgr=fake(['reranker',l.QRE])
        old=mgr.app.runtimes['reranker']
        old.start()
        old._push_state('running')
        with self.assertRaises(ValueError):mgr.preflight([l.QRE],False)
        with patch.object(g,'vram_guard',side_effect=ValueError('blocked')):
            with self.assertRaisesRegex(ValueError,'blocked'):mgr.start_one(l.QRE,'reranker')
            self.assertFalse(old.stop.called)
        mgr.app.runtimes[l.QRE].start.side_effect=lambda:None
        with patch.object(g,'vram_guard'):
            with self.assertRaisesRegex(ValueError,'已恢复'):mgr.start_one(l.QRE,'reranker')
            self.assertTrue(g.live(old) and old.state=='running')
            self.assertEqual(old.stop.call_count,1)
    def test_resource_check(self):
        with patch.object(g.subprocess,'run',return_value=NS(stdout='100\n')):
            with self.assertRaisesRegex(ValueError,'显存'):g.vram_guard(S[l.BIG],{})
    def test_ready(self):
        with patch.object(g,'probe',return_value={'status':'loading','loaded':False}):
            self.assertFalse(g.ready(S['tts']))
            self.assertFalse(g.ready(S[l.QRE]))
        with patch.object(g,'probe',return_value={'status':'ok','loaded':True}):
            self.assertTrue(g.ready(S[l.QRE]) and g.ready(S['tts']))
        with patch.object(g,'probe',return_value={'models':[{'name':S['ollama-qwen25'].name}]}):
            self.assertTrue(g.ready(S['ollama-qwen25']))
    def test_cancel_serial(self):
        mgr=fake(l.COMMON)
        start=threading.Event()
        def block(*args):
            start.set()
            mgr.cancel.wait(4)
        with patch.object(mgr,'start_one',side_effect=block) as op:
            self.assertTrue(mgr.request(l.COMMON))
            self.assertTrue(start.wait(3))
            self.assertFalse(mgr.request(['laya']))
            mgr.stop_owned(True)
            finished(mgr)
            self.assertEqual(op.call_count,1)
            self.assertTrue(mgr.stop_requested and mgr.closing)
            mgr.stop_owned(mgr.closing)
            finished(mgr)
            self.assertTrue(mgr.closing)
    def test_disposable_runner(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg=m.ModelSpec('private','offline-test',[sys.executable,'-u','-B','-c',
                "import time; print('local test ready'); time.sleep(12)"],runner='openai-compat',cwd=tmp)
            logs=queue.Queue()
            rt=m.ModelRuntime(cfg,logs)
            rt.start()
            proc=rt.proc
            try:
                self.assertTrue(g.live(rt))
                self.assertEqual(rt.compute_state(),'running')
                print('private process job assigned:',bool(rt._runner.job and rt._runner.job.handle),flush=True)
                seen=False
                deadline=time.monotonic()+4
                while not seen and time.monotonic()<deadline:
                    entry=logs.get(timeout=3)
                    seen=entry[-1]=='local test ready'
                self.assertTrue(seen)
            finally:
                rt.stop()
            self.assertIsNotNone(proc.poll())
            self.assertFalse(g.live(rt))
            self.assertEqual(rt.state,'stopped')
if __name__=='__main__':unittest.main(verbosity=2)

