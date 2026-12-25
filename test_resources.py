"""Offline tests: no connection to the user's ComfyUI and no global model store."""
import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch,Mock

import download_nodes as dn
from drawing import anime,assets,atelier as art,catalog,resources as lib

class ResourceTests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root=Path(td.name).resolve()
        for d in ('models','comfy','custom_nodes'):(self.root/d).mkdir()
        (self.root/'main.py').touch()
        self.index=lib.Index(list(catalog.IMAGES.values()))
        self.token=threading.Event()
        self.nodes=dn.Nodes.__new__(dn.Nodes)
        self.nodes.choice='auto'
        self.nodes.results={}
        self.scan=lib.Scan({},{})
        self.hw={'ram':24300,'gpu':{'name':'NVIDIA Laptop GPU','total':7956,'free':6680}}
    def test_all_groups(self):
        self.assertEqual(set(e.group for e in self.index.entries.values()),set(lib.GROUPS[1:]))
        for e in self.index.entries.values():
            if e.group=='主模型':
                self.assertIn(len(e.paths),(1,3))
            for file in e.paths:self.assertIn(file,self.index.files)
        self.assertEqual(len(self.index.files),len({f.casefold() for f in self.index.files}))
    def test_routes(self):
        for path,item in self.index.files.items():
            self.assertEqual(lib._norm('MOSS 四步'),lib._norm('moss 4步'))
            for k in item.card['sources']:
                url=dn.link(item.card,k,item.file)
                self.assertTrue(url.startswith('https://'+dn.DOMAINS[k]+'/'),path)
                self.assertNotIn('/master/',url)
            self.assertTrue(lib.jobs(self.index,[path],self.nodes,{path:'mirror'})[0][1][0].startswith('https://hf-mirror.com/'))
    def test_search(self):
        results=self.index.results(self.scan,self.hw,'加速器','MOSS 四步')
        self.assertEqual([e.name for e in results],['MOSS SFT · 4 步 LoRA'])
        self.assertTrue(self.index.results(self.scan,self.hw,q='gguf 节点'))
        rows=self.index.results(self.scan,self.hw,sort='最新优先')
        self.assertEqual([e.date for e in rows],sorted([e.date for e in rows],reverse=True))
    def test_fit(self):
        idx=self.index
        e=idx.main['moss']
        self.scan.files[e.paths[0]]='本地已有'
        self.assertFalse(self.scan.ready(e))
        self.assertTrue(all('moss' in i.family for i in idx.results(self.scan,self.hw,'加速器',fit=True)))
        self.assertTrue(idx.results(self.scan,self.hw,'加速器',fit=True))
        self.assertNotIn(e,idx.results(self.scan,self.hw,'主模型',fit=True))
        self.assertIn(idx.main['krea'],idx.results(self.scan,self.hw,'主模型',fit=True))
        self.assertEqual(idx.recommend(self.scan,self.hw),'sd15')
        for f in idx.plans['01',False].required:self.scan.files[f]='本地已有'
        self.assertEqual(idx.recommend(self.scan,self.hw),'01')
        self.assertEqual(idx.results(self.scan,self.hw)[0].key,'moss')
        self.assertNotIn(e,idx.results(self.scan,self.hw,missing=True))
        self.assertEqual(idx.recommend(self.scan,{}),'sd15')
    def test_plans(self):
        for (no,alt),plan in self.index.plans.items():
            self.assertEqual(set(plan.required)|set(plan.extra),self.index.all_paths(no))
            self.assertFalse(set(plan.required)&set(plan.extra))
            self.assertTrue(set(plan.required+plan.extra)<=self.index.files.keys())
            self.assertTrue(set(plan.plugins+plan.optional_plugins)<=lib.NODES.keys())
            if no in art.DIRECT:self.assertEqual(set(plan.required),art.direct_files(no,alt))
        self.assertEqual(len(self.index.plans['02',False].required),5)
        self.assertNotIn('ComfyUI-GGUF',self.index.plans['02',False].plugins)
        self.assertIn('ComfyUI-GGUF',self.index.plans['02',True].plugins)
        self.assertFalse(any('onnx' in f for f in self.index.plans['02',False].required))
        self.assertFalse(any('gguf' in f for f in self.index.plans['07',False].required))
        self.assertFalse(any('fp8mixed' in f for f in self.index.plans['06',True].required))
    def test_shared_and_nodes(self):
        (self.root/'custom_nodes'/'ComfyUI-Impact-Pack').mkdir()
        (self.root/'custom_nodes'/'rgthree-comfy').mkdir()
        path=self.index.main['krea'].paths[0]
        def schema(q,**kw):
            kind=q.split('/')[-1]
            return {'UnetLoaderGGUF':{'input':{'required':{'unet_name':[[Path(path).name]]}}}} if kind=='UnetLoaderGGUF' else {}
        with patch('drawing.comfy.Client.request',side_effect=schema):
            scan=lib.inspect(self.root,8188,self.index,self.token)
        self.assertEqual(scan.nodes['ComfyUI-GGUF'],'已加载')
        self.assertEqual(scan.nodes['ComfyUI-Impact-Pack'],'未加载')
        self.assertEqual(scan.nodes['rgthree-comfy'],'目录已有')
        self.assertEqual(scan.files[path],'服务可见')
        self.assertEqual(scan.pending([path]),[])
    def test_batch(self):
        p=self.index.main['moss'].paths[0]
        original=self.index.files[p]
        f=dict(original.file,size=3,sha256=hashlib.sha256(b'abc').hexdigest())
        self.index.files[p]=lib.Item(p,dict(original.card,sources=['hf','mirror']),f)
        batch=lib.jobs(self.index,[p,p],self.nodes,{p:'hf'})
        self.assertEqual(len(batch),1)
        dest=self.root/'models/unet'/Path(p).name
        dest.parent.mkdir()
        dest.write_bytes(b'xx')
        with patch('engines.transfer') as call:
            with self.assertRaisesRegex(ValueError,'同名文件'):
                lib.install(self.root,batch,self.token,Mock())
            call.assert_not_called()
            self.assertEqual(dest.read_bytes(),b'xx')
            dest.write_bytes(b'abc')
            lib.install(self.root,batch,self.token,Mock())
            call.assert_not_called()
            self.assertEqual(lib.inspect(self.root,None,self.index,self.token).files[p],'已校验')
            dest.unlink()
            call.side_effect=lambda url,path,*args,**kw:path.write_bytes(b'abc')
            lib.install(self.root,batch,self.token,Mock())
            self.assertEqual((self.root/'models'/p).read_bytes(),b'abc')
            self.assertEqual(call.call_count,1)
    def test_cancel(self):
        self.token.set()
        with self.assertRaises(InterruptedError):
            lib.install(self.root,lib.jobs(self.index,self.index.main['sd15'].paths,self.nodes,{}),self.token,Mock())
        self.assertFalse(assets.LOCK.locked())
    def test_invalid_paths(self):
        row=json.loads((lib.HERE/'resource_index.json').read_bytes())[0]
        for changed in [dict(filename='../f.onnx'),dict(folder='custom_nodes'),dict(filename='go.exe'),dict(rev='master'),dict(sha256='0')]:
            with self.assertRaises(ValueError):lib._extra({**row,**changed})
        with self.assertRaises(ValueError):anime.convert(b'PK')
    def test_source_selection(self):
        path=anime.PATH
        jobs=lib.jobs(self.index,[path],self.nodes,{path:'gh'})
        self.assertEqual(jobs[0][1],[anime.SOURCE['source']])
        self.assertTrue(all(i.path not in lib.NODES for i in self.index.files.values()))

if __name__=='__main__':unittest.main()

