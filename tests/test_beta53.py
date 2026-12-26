"""Offline verification for the task-first interface and repair paths."""
import os,tempfile,threading,time,unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace as NS
from pathlib import Path
from PIL import Image
import easy_start as easy,inventory,housekeeping as care,engines,downloads
import test_dispatch,test_manager
import recognize as r
from drawing import service,graphs,catalog
from test_nodes import Reply

class Beta53(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.lib=inventory.Library(self.root)
        self.token=threading.Event()

    def test_recommendations(self):
        d=dict(available=12000,ram=16000,cores=8,mode='cpu',profile='balanced',
               gpu=None,store=20000,runtime=20000,same=True,ready=set())
        rows=easy.chat_plans(engines.RECIPES,d,{})
        self.assertEqual([name for name,_,_ in rows],['省资源','均衡推荐','效果优先'])
        self.assertEqual(len({v['repo'] for _,v,_ in rows}),3)
        self.assertTrue(all(v['kind']==r.CHAT and t.level<2 for _,v,t in rows))
        installed=rows[1][1]
        self.assertNotIn(installed,[v for _,v,_ in easy.chat_plans(engines.RECIPES,d,{'a':installed})])
        self.assertFalse(easy.chat_plans(engines.RECIPES,dict(d,store=0),{}))
        self.assertFalse(easy.chat_plans(engines.RECIPES,dict(d,available=1),{}))

    def test_prioritize_running_chat(self):
        specs={k:test_dispatch.spec(k,7001) for k in ('old','bad','live')}
        app=NS(specs=specs,runtimes={k:NS(state='running' if k!='old' else 'stopped',adopted=False,spec=s)
                                     for k,s in specs.items()},_path_issues={'bad'},manager=NS(phase={}))
        self.assertEqual(easy.local_chat(app),['live','old'])
        app.runtimes['live'].adopted=True
        self.assertIn('外部 1',easy.summary(easy.status(app)))

    def test_templates(self):
        for scene,(title,key,style,ratio,prompt) in easy.ART.items():
            if not key:continue
            self.assertEqual(easy.art_choice(scene,{}),key)
            self.assertEqual(easy.art_choice(scene,{'sd15':0}),'sd15')
            graph=graphs.build(catalog.IMAGES[key],prompt=prompt,seed=123,style=style,
                ratio=ratio,image='reference.png' if scene=='edit' else None)
            self.assertIn('9',graph)
        with patch('toolbox.engine.candidates',return_value={}):
            roots,ready,sizes=easy.art_report(self.lib)
        self.assertFalse(roots or ready)
        self.assertGreater(sizes['sd15'],0)

    def test_enlarge_non_destructive(self):
        p=self.root/'a.png'
        Image.new('RGBA',(24,12),(1,2,3,4)).save(p)
        old=p.read_bytes()
        path,image=service.enlarge(p,self.root,self.token,Mock())
        self.assertEqual(image.size,(48,24))
        with Image.open(path) as out:self.assertEqual(out.size,(48,24))
        self.assertEqual(old,p.read_bytes())
        self.token.set()
        with self.assertRaises(InterruptedError):service.enlarge(p,self.root,self.token,Mock())
        self.assertEqual(len(list(self.root.glob('LS-*'))),1)

    def test_yield_and_wake(self):
        fixture=test_dispatch.Test('test_idle')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        pool=fixture.pool
        s=fixture.slot('chat')
        s.rt.adopted=False
        s.owned=lambda:True
        s.alive=lambda:s.backend is not None
        def load():
            s.loads+=1
            s.backend=NS(compute='CUDA0',stop=lambda:setattr(s,'backend',None))
        s.load=load
        with pool.lease(s):
            self.assertEqual(pool.prepare_drawing(self.token),0)
        for field,value in [('waiting',1),('closing',True),('active',True)]:
            with patch.object(s,field,value):self.assertEqual(pool.prepare_drawing(self.token),0)
        with patch.object(s.rt,'adopted',True):self.assertEqual(pool.prepare_drawing(self.token),0)
        with patch.object(s,'owned',return_value=False):self.assertEqual(pool.prepare_drawing(self.token),0)
        with patch.object(s.backend,'compute','CPU'):self.assertEqual(pool.prepare_drawing(self.token),0)
        pool.policy.edit('chat',mode='常驻')
        self.assertEqual(pool.prepare_drawing(self.token),0)
        pool.policy.edit('chat',mode='按需')
        self.assertEqual(pool.prepare_drawing(self.token),1)
        self.assertFalse(s.ready)
        with pool.lease(s):self.assertEqual(s.loads,2)

    def inspect(self,deep=False):
        return care.inspect(self.lib,{},care.History(self.root),None,self.token,Mock(),deep)

    def test_runtime_duplicates(self):
        for name in ('env1','env2'):
            d=self.lib.engines.home/name
            (d/'Scripts').mkdir(parents=True)
            (d/'Scripts/python.exe').write_bytes(b'python')
            (d/'pyvenv.cfg').write_bytes(b'config')
        self.assertEqual(len([x for x in self.inspect(True)['rows'] if x['tag']=='重复']),1)
        (d/'pyvenv.cfg').write_bytes(b'change')
        self.assertFalse([x for x in self.inspect(True)['rows'] if x['tag']=='重复'])

    def test_cache_consent_revalidation(self):
        base=self.lib.engines.home/'cache'/'wheels-v1'
        base.mkdir(parents=True)
        p=base/'example.whl'
        p.write_bytes(b'package')
        os.utime(p,(1,1))
        keep=base/'user.gguf'
        keep.write_bytes(b'user')
        fresh=base/'new.whl'
        fresh.write_bytes(b'new')
        first=self.inspect()
        row=next(x for x in first['rows'] if x['action']=='clean')
        self.assertEqual(first['cache_bytes'],7)
        p.write_bytes(b'changed')
        with self.assertRaises(ValueError):care.clean_archives(self.lib,{},row,self.token,Mock())
        self.assertTrue(p.is_file())
        os.utime(p,(1,1))
        row=next(x for x in self.inspect()['rows'] if x['action']=='clean')
        self.assertEqual(care.clean_archives(self.lib,{},row,self.token,Mock()),7)
        self.assertFalse(p.exists())
        self.assertTrue(keep.is_file() and fresh.is_file())

    def test_repair_corrupt_resume_same_route(self):
        v=test_manager.example()
        q=downloads.Queue(self.lib,[v])
        self.addCleanup(q.close)
        with patch.object(engines.urllib.request,'urlopen',side_effect=lambda *a,**k:Reply(b'GGUF1234')) as fetch:
            ident=q.add(v,['hf'])
            test_manager.Files.settle(self,q)
            job,recipe=q.claim(ident)
            part=q.folder(job)/'0.part'
            part.write_bytes(b'corrupt!')
            with self.assertRaises(downloads.CacheMismatch):q.materialize(job,recipe,self.root,self.token,Mock())
            q.complete(job,False,'损坏',repair=True)
            self.assertEqual(job['state'],'失败')
            q.action(ident,'start')
            test_manager.Files.settle(self,q)
            self.assertEqual(job['state'],downloads.READY)
            self.assertEqual(part.read_bytes(),b'GGUF1234')
            self.assertEqual(fetch.call_count,2)

