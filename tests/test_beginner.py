"""Offline regression checks for independent startup, workflow bundles and model variants."""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch, Mock
import hashlib
import tempfile
import threading
import unittest
import zipfile

from PIL import Image
import beginner
import download_nodes as dn
import downloads
import engines
import model_search
import model_feed
import recognize as r
from drawing import assets, atelier, catalog, graphs, local_workflow as local, nodepacks, resources, service, shelf


class Beginner(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.token=threading.Event()
        self.store=assets.Storage(self.root/'run',self.root/'local')
        self.nodes=dn.Nodes.__new__(dn.Nodes)
        self.nodes.choice='auto'
        self.nodes.results={}
        self.index=resources.Index(list(catalog.IMAGES.values()))

    def test_creation_checklist(self):
        from drawing import readiness
        card=catalog.IMAGES['anything3']
        parts=readiness.inspect(self.store,card,(),False)
        self.assertIn('Anything V3',readiness.summary(parts))
        self.assertEqual([p.state for p in parts],['需下载','需安装'])
        path,source=next(self.store.assets(card))
        path.parent.mkdir(parents=True)
        path.write_bytes(b'short')
        bad=readiness.inspect(self.store,card,(),True)
        self.assertIn('文件异常',readiness.summary(bad))
        self.assertEqual(path.read_bytes(),b'short')
        self.assertEqual(self.store.missing(card),source['size'])
        with patch.object(Path,'stat',side_effect=PermissionError):
            self.assertEqual(assets.file_state(path,5),'读取失败')
        self.assertEqual(assets.file_state(path,5),'本机已有')
        self.store.engine.mkdir(parents=True)
        issue=readiness.inspect(self.store,card,(),False)[-1]
        self.assertTrue(issue.problem)
        self.assertEqual(issue.state,'引擎不完整')

    def test_workflow_checklist(self):
        from drawing import readiness
        for no in atelier.DIRECT:
            flow=local.Workflow.create(self.index,no)
            card=catalog.IMAGES[flow.key]
            parts=readiness.inspect(self.store,card,flow.extras,True)
            self.assertEqual(len(parts),1+len(flow.extras)+len(card['files']))
            self.assertEqual(sum(p.size for p in parts if not p.present),self.store.missing(card)+sum(v.size for v in flow.extras))
            self.assertTrue(parts[-1].present)

    def test_external_dependencies_distinguish_unloaded(self):
        plan=self.index.plans['01',True]
        scan=resources.Scan({}, {'ComfyUI-GGUF':'未加载'})
        text=scan.concerns(plan)
        self.assertIn('ComfyUI-GGUF（未加载）',text)
        self.assertIn('ComfyUI-KJNodes（未检测到）',text)
        self.assertIn(plan.required[0].split('/')[-1],text)
        scan.files={p:'服务可见' for p in plan.required}
        scan.nodes={n:'已加载' for n in plan.plugins}
        self.assertEqual(scan.concerns(plan),'')

    def test_templates_enter_creation_before_deciding_to_reuse(self):
        import quick_start as q, easy_start as easy
        from drawing.panel import Drawing
        for scene in ('photo','anime','wall','product','edit'):
            page=Mock(busy=False)
            quick=NS(app=Mock(),data=({},True,{'sd15':0}))
            quick.app.open_drawing.return_value=page
            with patch.object(q.messagebox,'askyesno') as ask,patch.object(q.filedialog,'askopenfilename',return_value='test.png'):
                q.QuickStart.art(quick,scene)
                ask.assert_not_called()
                page.choose.assert_called_once_with(easy.ART[scene][1])
                page.generate.assert_not_called()
                page.install.assert_not_called()
                if scene=='edit':self.assertEqual(page.reference,Path('test.png'))
        self.assertEqual(easy.art_choice('anime',{'sdxl':0}),'anything3')
        page=NS(busy=False,external=None,alternative=('sd15',False),storage=self.store,
                choose=Mock(),refresh=Mock(),notice=Mock())
        Drawing.swap_model(page)
        page.choose.assert_not_called()
        page.refresh.assert_called_once()

    def test_variants_have_independent_identity(self):
        rows=[v for v in model_feed.BASE if v['kind']==r.CHAT and '#' in v['repo']]
        self.assertEqual(len(rows),57)
        self.assertEqual(len(set(map(downloads.identity,rows))),len(rows))
        for v in rows:
            model_feed.valid(v)
            self.assertEqual(model_search.file_traits(v)[1],v['repo'].split('#Q')[1][0]+' 位')
            self.assertTrue(model_search.matches(v,'量化 GGUF'))
            for node in v['sources']:
                url=dn.link(v,node,v['files'][0])
                self.assertNotIn('#',url)
                self.assertNotIn('#',dn.page(v,node))
                self.assertEqual(downloads.parse_link(url,model_feed.BASE),(node,[v]))
        with self.assertRaises(ValueError):
            model_feed.valid(dict(rows[0],repo=rows[0]['repo'].partition('#')[0]+'#Q8_0'))

    def test_chat_only_or_addons(self):
        recipe=next(v for v in engines.RECIPES if v.get('family')=='角色扮演')
        rows=beginner.plan(NS(entries={}),{},set(),recipe,self.nodes)
        self.assertEqual([v['kind'] for v in beginner.selected(rows,())],[r.CHAT])
        self.assertEqual([v['kind'] for v in beginner.selected(rows,('kb',))],[r.CHAT,r.EMBED])
        self.assertEqual([v['kind'] for v in beginner.selected(rows,('judge',))],[r.CHAT,r.JUDGE])
        self.assertEqual(len(beginner.selected(rows,('kb','rank','judge'))),4)
        with self.assertRaises(ValueError):beginner.selected(rows,('rank',))
        self.assertTrue(all(t['routes'] and t['bytes'] for t in rows))
        with self.assertRaises(ValueError):beginner.selected(rows,('other',))

    def test_existing_and_pending(self):
        recipe=next(v for v in engines.RECIPES if v.get('family')=='角色扮演')
        lib=NS(entries={'old':dict(recipe,passed=True,enabled=True)},error='')
        spec=NS(port=11001,command=['test'],final_category=lambda:r.CHAT)
        rows=beginner.plan(lib,{'old':spec},set(),recipe,self.nodes)
        self.assertTrue(rows[0]['valid'])
        self.assertEqual(rows[0]['bytes'],0)
        q=Mock()
        q.snapshots.return_value=[dict(state='已暂停',ref=downloads.identity(rows[1]['recipe']))]
        with self.assertRaisesRegex(ValueError,'下载中心'):
            beginner.preflight(NS(app=NS(transfers=q),lib=lib),rows)

    def test_low_free_memory(self):
        hw=dict(ram=32000,gpu=dict(name='NVIDIA',total=24000,free=1600))
        self.assertEqual(self.index.recommend(resources.Scan({},{}),hw),'sd15')

    def test_presets(self):
        for key,(_,style,ratio,steps,example) in local.TEMPLATES.items():
            card=catalog.IMAGES[key]
            self.assertLess(card['size'],2*1024**3)
            graph=graphs.build(card,example,0,ratio,style,steps=steps)
            self.assertEqual(graph['1']['class_type'],'CheckpointLoaderSimple')
            self.assertEqual(graph['7']['inputs']['steps'],steps)

    def test_missing_engine_and_cached_weights(self):
        path,f=next(self.store.assets(catalog.IMAGES['sd15']))
        path.parent.mkdir(parents=True)
        path.write_bytes(b'short')
        with patch.object(shelf.engine,'candidates',return_value={}):
            out=shelf.discover(self.store,None,None,list(catalog.IMAGES.values()),None,self.token,Mock(),index=self.index)
        self.assertIsNone(out[0])
        self.assertEqual(out[-1].files[self.index.main['sd15'].paths[0]],'同名异常')
        self.assertFalse(self.store.engine.exists())

    def test_detection_error_still_allows_independent_use(self):
        with patch.object(shelf.engine,'candidates',side_effect=PermissionError()):
            result=shelf.discover(self.store,None,None,list(catalog.IMAGES.values()),None,self.token,Mock(),index=self.index)
        self.assertIsNone(result[0])
        self.assertEqual(len(result[3]),len(catalog.IMAGES))
        self.assertFalse(result[-1].files)

    def test_workflows_only_use_required_branch(self):
        for no in atelier.DIRECT:
            wf=local.Workflow.create(self.index,no)
            card=catalog.IMAGES[wf.key]
            graph,out=wf.build(dict(prompt='test',style='自然',ratio='16:9',seed=5))
            self.assertEqual('PreviewImage',graph[out]['class_type'])
            self.assertNotIn('UnetLoaderGGUF',str(graph))
            extras=wf.jobs(self.nodes,{},'hf')
            targets={self.store.models/rel for rel,_,_ in extras}|{p for p,_ in self.store.assets(card)}
            self.assertEqual(len(targets),len(wf.items))
            for path in targets:self.assertIn(path.name,str(graph))
            with patch.object(assets.Storage,'ready',return_value=True), patch.object(assets,'obtain') as fetch, patch.object(assets.shutil,'disk_usage',return_value=NS(free=2**40)):
                self.store.ensure(card,['hf'],self.token,Mock(),extras=extras)
                self.assertEqual({call.args[0] for call in fetch.call_args_list},targets)
        with self.assertRaises(ValueError):local.Workflow.create(self.index,'06')

    def test_local_render_does_not_connect_to_external(self):
        wf=local.Workflow.create(self.index,'01')
        self.store.home.mkdir()
        with patch.object(assets.Storage,'ensure'),patch.object(service.comfy,'launch') as launch,patch.object(atelier.engine,'connect') as other:
            cli=launch.return_value.__enter__.return_value
            cli.generate.return_value=Image.new('RGB',(8,8))
            result=service.render(self.store,catalog.IMAGES[wf.key],['hf'],dict(prompt='test',style='自然',ratio='1:1',seed=5),
                self.token,Mock(),cpu=True,workflow=wf,extras=wf.jobs(self.nodes,{},'hf'))
            self.assertTrue(result[0].is_file())
            self.assertEqual(cli.generate.call_args.kwargs['output'],'7')
            other.assert_not_called()

    def test_nodes_are_opt_in(self):
        with patch.object(nodepacks,'install') as nodes,patch.object(atelier,'deploy') as canvas,patch.object(resources,'install') as weights:
            nodepacks.deploy(self.root,[],(),None,self.token,Mock())
            nodes.assert_not_called()
            canvas.assert_not_called()
            weights.assert_not_called()

    def test_node_package_integrity_and_no_overwrite(self):
        source=self.root/'sample.zip'
        name='ComfyUI-GGUF'
        with zipfile.ZipFile(source,'w') as z:z.writestr('__init__.py',b'')
        (self.root/'main.py').touch()
        (self.root/'comfy').mkdir()
        (self.root/'models').mkdir()
        with self.assertRaisesRegex(ValueError,'校验失败'):
            nodepacks.extract(source,self.root/'bad',name,self.token)
        content=source.read_bytes()
        fake=('mock/test/1',len(content),hashlib.sha256(content).hexdigest())
        with patch.dict(nodepacks.PACKS,{name:fake}),patch.object(engines,'transfer',side_effect=lambda url,dest,*a,**kw:dest.write_bytes(content)) as transfer:
            nodepacks.install(self.root,(name,),self.token,Mock())
            target=self.root/'custom_nodes'/name/'__init__.py'
            target.write_bytes(b'keep')
            with self.assertRaises(ValueError):nodepacks.install(self.root,(name,),self.token,Mock())
            self.assertEqual(target.read_bytes(),b'keep')
            self.assertEqual(transfer.call_count,1)
