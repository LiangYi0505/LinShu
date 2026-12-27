"""Offline checks of opt-in startup, compact views, transfer ownership and multimodal pairs."""
import base64
import copy
import hashlib
import io
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch

from PIL import Image
import beginner,dispatch,download_nodes as dn,engines,gateway,inventory,market_index
import model_feed,playground,recognize as r,service_origin,vision
from drawing import assets,background,catalog,graphs,local_workflow as local,resources
from test_dispatch import spec
from test_machine_fit import hw


class Beta49(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name).resolve()
        self.cancel=threading.Event()
        self.recipe=next(v for v in model_feed.BASE if v['repo']==vision.REPO)

    def app(self):
        policy=dispatch.Policy(self.root)
        pool=NS(policy=policy,handles=lambda s:policy.rule(s.key)['mode']!='直连')
        manager=NS(active=lambda rt:rt.state=='running',pool=pool,request=Mock(),busy=False,
                   closing=False,stop_requested=False)
        specs={k:spec(k,port) for k,port in [('laya',8000),('other',8000),('third',8002)]}
        return NS(specs=specs,manager=manager,library=NS(file=self.root/'library.json',entries={}),
                  _closing=False,_path_issues={},log=Mock(),usage={},
                  runtimes={k:NS(adopted=False,proc=None,spec=s,state='stopped') for k,s in specs.items()})

    def test_explicit_startup_and_conflict(self):
        app=self.app()
        policy=app.manager.pool.policy
        self.assertEqual(service_origin.candidates(app),[])
        policy.edit('laya',startup=True)
        policy.edit('other',startup=True)
        policy.edit('third',startup=True)
        app._path_issues['third']='missing'
        self.assertTrue(dispatch.Policy(self.root).rule('laya')['startup'])
        service_origin.resume(app)
        app.manager.request.assert_called_once_with(['laya'],switch=False)
        app.runtimes['other'].state='running'
        self.assertFalse(service_origin.candidates(app))
        policy.save(profile='off')
        app._path_issues.clear()
        self.assertFalse(service_origin.candidates(app))
        with self.assertRaises(ValueError):policy.edit('third',startup=1)

    def test_external_source_and_manual_override(self):
        app=self.app()
        app.manager.pool.policy.edit('laya',startup=False)
        gateway.Gateway(app).restore(['laya'])
        app.manager.request.assert_not_called()
        app.runtimes['laya'].adopted=True
        app.usage['laya']=dict(pid=4321,process='local.exe',created=120000,parent='launcher.exe')
        text=service_origin.describe(app,'laya')
        for label in ('外部','4321','launcher.exe','尚不确定'):
            self.assertIn(label,text)
        app.manager.pool.policy.edit('laya',startup=True)
        self.assertFalse(service_origin.candidates(app))

    def test_compact_then_specific_then_advanced(self):
        query='Qwen3.5 4B'
        p=NS(nodes=NS(choice='auto'),app=NS(simple=True),keywords=NS(get=lambda:query),focus_kind=r.CHAT,
             judge_family=None,gh_scope='all',fit_view='smart',fit_time=1,fit_data=hw(),lib=NS(entries={}))
        index=market_index.Index()
        rows=index.select(p).rows
        self.assertEqual(len(rows),1)
        group,variants=next(iter(index.variants.items()))
        self.assertEqual(len(variants),4)
        self.assertIn('Q4_K_M',rows[0][0]['name'])
        index.picks[group]=variants[-1][0]['repo']
        self.assertIs(index.select(p).rows[0][0],variants[-1][0])
        query+=' Q3_K_M'
        self.assertIn('Q3_K_M',index.select(p).rows[0][0]['name'])
        query='Qwen3.5 4B'
        p.market_more=True
        self.assertEqual(len(index.select(p).rows),5)
        p.market_more=False
        index.picks.clear()
        p.lib.entries['local']=variants[0][0]
        self.assertIs(index.select(p).rows[0][0],variants[0][0])

    def test_roleplay_helpers_are_optional(self):
        app=self.app()
        nodes=dn.Nodes.__new__(dn.Nodes)
        nodes.choice='auto'
        nodes.results={}
        recipe=next(v for v in model_feed.BASE if v['family']=='角色扮演')
        rows=beginner.plan(app.library,app.specs,{},recipe,nodes,app)
        self.assertEqual(beginner.selected(rows,()),[rows[0]])
        helpers=beginner.selected(rows,('judge','mood'))[1:]
        self.assertEqual([v['recipe']['judge_mode'] for v in helpers],['choice','fixed'])
        self.assertTrue(all(t['bytes'] and t['routes'] for t in helpers))
        self.assertIn('Horizon-Labs',helpers[1]['repo'])
        with self.assertRaises(ValueError):beginner.selected(rows[:-1],('mood',))

    def test_voice_is_optional(self):
        app=self.app()
        nodes=dn.Nodes.__new__(dn.Nodes)
        nodes.choice='auto'
        nodes.results={}
        rows=beginner.plan(app.library,app.specs,{},self.recipe,nodes,app)
        self.assertEqual([t['kind'] for t in beginner.selected(rows,())],[r.CHAT])
        self.assertEqual([t['kind'] for t in beginner.selected(rows,('asr','tts'))],[r.CHAT,r.ASR,r.TTS])
        self.assertEqual(len(beginner.selected(rows,('asr','tts','judge','kb'))),5)
        self.assertEqual(len(beginner.selected(rows,('asr','tts','judge','kb','rank'))),6)

    def test_background_pause_retry_and_forget(self):
        jobs=background.Transfer()
        self.addCleanup(jobs.close)
        started=threading.Event()
        def work(cancel,report):
            report('测试',42,100)
            if not started.is_set():
                started.set()
                if cancel.wait(3):raise InterruptedError()
        ident=jobs.submit('测试',work,'完成')
        self.assertTrue(started.wait(1))
        self.assertEqual(jobs.snapshots()[0]['done'],42)
        with self.assertRaises(ValueError):jobs.submit('重复',work,'完成')
        jobs.action(ident,'pause')
        def expect(state):
            for _ in range(200):
                if not jobs.active:break
                time.sleep(.01)
            self.assertEqual(jobs.snapshots()[0]['state'],state)
        expect('已暂停')
        self.assertTrue(jobs.action(ident,'start'))
        expect('已完成')
        jobs.action('stale','forget')
        self.assertTrue(jobs.snapshots())
        jobs.action(ident,'forget')
        self.assertFalse(jobs.snapshots())

    def test_import_verified_copy_only(self):
        root=self.root/'external'
        src=root/'models/checkpoints/sample.safetensors'
        src.parent.mkdir(parents=True)
        src.write_bytes(b'model')
        (root/'comfy').mkdir()
        (root/'main.py').touch()
        item=resources.Item('checkpoints/'+src.name,{},dict(size=5,sha256=hashlib.sha256(b'model').hexdigest()))
        store=assets.Storage(self.root/'runtime',self.root/'lib')
        def run():
            return local.import_weights(store,root,[item],self.cancel,Mock())
        self.assertEqual(run(),1)
        dest=store.models/local.relative(item)
        self.assertEqual(src.read_bytes(),dest.read_bytes())
        dest.write_bytes(b'other')
        with self.assertRaises(ValueError):run()
        self.assertEqual(src.read_bytes(),b'model')
        self.assertEqual(dest.read_bytes(),b'other')

    def test_node_requirements_are_read_only(self):
        from drawing import nodepacks
        root=self.root/'ComfyUI'
        (root/'models').mkdir(parents=True)
        (root/'comfy').mkdir()
        (root/'main.py').touch()
        folder=root/'custom_nodes/ComfyUI-GGUF'
        folder.mkdir(parents=True)
        manifest=folder/'requirements.txt'
        content='gguf>=0.13\nimage-utils[dev]\n--index-url https://private.example.invalid\n'
        manifest.write_text(content,'utf8')
        env=self.root/'python_embeded'
        (env/'Lib/site-packages/image_utils-1.0.dist-info').mkdir(parents=True)
        (env/'python.exe').touch()
        result=nodepacks.dependencies(root,'ComfyUI-GGUF',self.cancel,Mock())
        self.assertIn('gguf',result)
        self.assertNotIn('image-utils',result)
        self.assertNotIn('private',result)
        self.assertEqual(manifest.read_text('utf8'),content)

    def test_style_and_retry_dimensions(self):
        index=resources.Index(list(catalog.IMAGES.values()))
        for key in ('sdxl','moss'):
            item,=local.styles(index,key)
            extra=(index.entries[item.path],item,.7)
            graph=graphs.build(catalog.IMAGES[key],'test',41,style_lora=extra,small=True)
            self.assertEqual(graph['7']['inputs']['model'],['18',0])
            self.assertEqual(graph['18']['inputs']['strength_model'],.7)
            self.assertEqual(graph['6']['inputs']['width'],768)
            self.assertEqual(graph['7']['inputs']['seed'],41)
            with self.assertRaises(ValueError):graphs.build(catalog.IMAGES['sd15'],'test',41,style_lora=extra)
        self.assertFalse(local.styles(index,'turbo'))

    def test_vision_pair_installation(self):
        model_feed.valid(self.recipe)
        bad=copy.deepcopy(self.recipe)
        bad['files'][1]['sha256']='0'*64
        with self.assertRaises(ValueError):model_feed.valid(bad)
        lib=inventory.Library(self.root)
        def prepare(dest,cancel,report):
            (dest/vision.MAIN).write_bytes(b'GGUF main')
            (dest/vision.PROJECTION).write_bytes(b'GGUF projection')
        with patch.object(r,'metadata',return_value={'general.architecture':'qwen3vl'}):
            items,stage,_=lib.preview([],{},self.cancel,Mock(),self.recipe,prepare)
        self.addCleanup(inventory.discard,stage)
        item,=items
        self.assertTrue(vision.enabled(item))
        self.assertEqual(len(item['files']),2)
        self.assertEqual(item['stamp'],r.fingerprint(list(map(Path,item['files']))))
        args=lib.engines.command(item)
        self.assertEqual(args[args.index('--mmproj')+1],item['files'][1])
        with self.assertRaises(ValueError):lib.engines.command(dict(item,files=item['files'][:1]))

    def test_single_turn_photo_without_metadata(self):
        source=self.root/'private.jpg'
        raw=Image.new('RGB',(1536,600))
        meta=raw.getexif()
        meta[270]='not-for-inference'
        raw.save(source,exif=meta)
        call=playground.Call()
        history=[]
        item=dict(engine='gguf',kind=r.CHAT,repo=vision.REPO,vision=True,_image=str(source))
        with patch.object(call,'request',return_value='ok') as post:
            call.run(spec('ls_vl',12345),item,'描述',history,'','',Mock())
        content=post.call_args.args[2]['messages'][-1]['content']
        self.assertFalse(history)
        img=base64.b64decode(content[0]['image_url']['url'].split(',')[1])
        self.assertNotIn(b'not-for-inference',img)
        with Image.open(io.BytesIO(img)) as frame:
            self.assertEqual(frame.size,(768,300))
        with self.assertRaises(ValueError):
            call.run(spec('ls_vl',12345),dict(item,engine='external'),'描述',history,'','',Mock())
