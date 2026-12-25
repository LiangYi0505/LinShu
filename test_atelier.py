"""Offline, isolated tests for the pinned gallery and direct recipes."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch
import hashlib
import json
import tempfile
import threading

from drawing import atelier as a, catalog, shelf


class Gallery(TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()/'ComfyUI'
        (self.root/'models').mkdir(parents=True)
        (self.root/'main.py').touch()
        (self.root/'comfy').mkdir()
        self.t=threading.Event()
        self.report=Mock()
        self.params=dict(prompt='海边灯塔',style='自然',ratio='9:16',seed=25)

    def test_install_preserves_edits(self):
        f=self.root/a.LIBRARY
        self.assertEqual(a.deploy(self.root.parent,a.NAMES,self.t,self.report),(13,[]))
        self.assertEqual(a.deploy(self.root,a.NAMES,self.t,self.report),(0,[]))
        self.assertEqual(len(list(f.glob('*.json'))),8)
        self.assertEqual(len(list((self.root/'input').glob('*.png'))),5)
        flow=next(f.glob('03*.json'))
        flow.write_bytes(b'my own')
        self.assertEqual(a.deploy(self.root,a.NAMES,self.t,self.report),(0,[flow.name]))
        self.assertEqual(flow.read_bytes(),b'my own')
        _,flows=a.summarize(self.root,None,[],self.t,self.report)
        self.assertEqual(flows['03'][0],'已有自定义版')
        self.assertTrue(flows['03'][1])
        self.assertTrue(flows['03'][2])
        self.assertEqual(flows['07'][0],'已导入')

    def test_sample_collision(self):
        f=self.root/'input/LinShu_Lake.png'
        f.parent.mkdir()
        f.write_bytes(b'unrelated')
        with self.assertRaisesRegex(ValueError,'示例'):
            a.deploy(self.root,a.NAMES,self.t,self.report)
        self.assertFalse((self.root/a.LIBRARY).exists())
        self.assertEqual(f.read_bytes(),b'unrelated')

    def test_cancel(self):
        def stop(msg,n,total):
            if n==2:self.t.set()
        with self.assertRaises(InterruptedError):
            a.deploy(self.root,a.NAMES,self.t,stop)
        self.assertFalse(list(self.root.rglob('*.json')))
        self.assertFalse(list(self.root.rglob('*.png')))

    def test_templates(self):
        self.assertEqual(len(a.NAMES),8)
        for no in a.NAMES:
            self.assertEqual(a.cover(no,True).size,(112,88))
            self.assertIn('nodes',json.loads(a.bundle()[a.manifest(no)[0]]))
            if no not in a.DIRECT:
                with self.assertRaises(ValueError):a.api_graph(no,self.params)
                continue
            for krea in (True,False):
                g,out=a.api_graph(no,self.params,True,krea)
                self.assertEqual(g[out]['class_type'],'PreviewImage')
                self.assertEqual(g['1']['inputs']['value'],'海边灯塔')
                self.assertEqual(g['50:31' if no=='00' else '3']['inputs']['value'],2)
                self.assertEqual(g['50:30' if no=='00' else '2']['inputs']['value'],25)
                self.assertTrue(g['50:32' if no=='00' else '4']['inputs']['value'])
                self.assertNotIn('VRAM_Debug',str(g))
                self.assertNotIn('ONNXDetector',str(g))
                for node in g.values():
                    for link in node['inputs'].values():
                        if isinstance(link,list):self.assertIn(link[0],g)
                if no in ('01','02'):
                    self.assertEqual('krea2_turbo' in str(g),krea)
                    self.assertEqual('moss_image_sft' in str(g),not krea)
                if no=='02':self.assertEqual(sum(n['class_type']=='KSampler' for n in g.values()),2)
        for bad in [dict(seed=-1),dict(seed=2**63),dict(prompt=' '),dict(prompt='x'*3001),dict(ratio='4:3')]:
            with self.assertRaises(ValueError):a.api_graph('00',{**self.params,**bad})

    def test_compatibility(self):
        z=catalog.IMAGES['zimage']
        paths={p.relative_to(self.root/'models').as_posix() for p,f in a.components(self.root,z)}
        self.assertEqual(a.direct_files('00'),paths)
        self.assertEqual(a.direct_files('04'),paths)
        g=Mock()
        with patch.object(a.engine,'connect',return_value=(g,'ver',0)),patch.object(a.engine,'schema',return_value={}):
            with self.assertRaisesRegex(ValueError,'缺少'):a.Recipe('00',8188).render(self.params,self.t,self.report)
        g.generate.assert_not_called()

    def test_selection(self):
        other=self.root.parent/'other'
        def check(ports,saved=None):
            with patch.object(a.engine,'candidates',return_value=ports):
                return shelf.discover(Mock(),saved,None,[],None,self.t,self.report)[0]
        self.assertIsNone(check({}))
        self.assertIsNone(check({other:8199,self.root:8188}))
        self.assertEqual(check({other:8199,self.root:8188},self.root),self.root)
        self.assertEqual(check({other:None,self.root:8188}),self.root)
        self.assertFalse((self.root/'user').exists())

    def test_alias_file_reuse(self):
        card=dict(catalog.IMAGES['zimage'])
        card['files']=[dict(x,size=3,sha256=hashlib.sha256(b'abc').hexdigest()) for x in card['files']]
        card['size']=9
        paths=[p for p,f in a.components(self.root,card)]
        old=self.root/'models/unet'/paths[0].name
        old.parent.mkdir(parents=True)
        old.write_bytes(b'abc')
        def transfer(url,path,*args,**kwargs):
            path.write_bytes(b'abc')
        with patch('engines.transfer',side_effect=transfer) as fetch:
            a.install_models(self.root,card,['hf'],self.t,self.report)
            a.install_models(self.root,card,['hf'],self.t,self.report)
            self.assertEqual(fetch.call_count,2)
            self.assertFalse(paths[0].exists())
            old.write_bytes(b'different')
            with self.assertRaisesRegex(ValueError,'未覆盖'):
                a.install_models(self.root,card,['hf'],self.t,self.report)
            self.assertEqual(old.read_bytes(),b'different')
