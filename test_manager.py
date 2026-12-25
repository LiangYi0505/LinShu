"""Isolated deployment, queue and maintenance regression tests."""
from pathlib import Path
from unittest.mock import patch,Mock
import json,time,tempfile,unittest,threading,hashlib,shutil
import downloads as dl,engines as e,inventory,recognize as r
from test_nodes import Reply

def example(body=b'GGUF1234'):
    return dict(e.RECIPES[0],size=len(body),files=[dict(name='sample.gguf',size=len(body),sha256=hashlib.sha256(body).hexdigest(),blob=None)])

class Files(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve()
        self.lib=inventory.Library(self.root)
        self.v=example()
        self.queue=dl.Queue(self.lib,[self.v])
        self.addCleanup(self.queue.close)
    def settle(self,q):
        for _ in range(250):
            if not q.running:break
            time.sleep(.02)
        self.assertFalse(q.running)
        return q.snapshots()[0]
    def test_pause_resume_relaunch(self):
        q=self.queue
        reached=threading.Event();go=threading.Event()
        class Partial(Reply):
            def read1(self,n):
                if not self.tell():return self.read(4)
                reached.set();go.wait(2);return self.read()
        with patch.object(e.urllib.request,'urlopen',return_value=Partial(b'GGUF1234')):
            ident=q.add(self.v,['hf'])
            self.assertTrue(reached.wait(3))
            q.action(ident,'pause');go.set()
            self.assertEqual(self.settle(q)['state'],'已暂停')
        q.close()
        q=dl.Queue(self.lib,[self.v])
        with patch.object(e.urllib.request,'urlopen',return_value=Reply(b'1234',206,'bytes 4-7/8')) as fetch:
            self.assertEqual(q.snapshots()[0]['done'],4)
            q.action(ident,'start',['mirror'])
            job=self.settle(q)
            self.assertEqual(job['state'],dl.READY,job['note'])
            self.assertEqual(fetch.call_args.args[0].get_header('Range'),'bytes=4-')
            self.assertEqual(fetch.call_args.args[0].host,'hf-mirror.com')
        dest=self.root/'copy';dest.mkdir()
        q.materialize(job,self.v,dest,threading.Event(),Mock())
        self.assertEqual((dest/'sample.gguf').read_bytes(),b'GGUF1234')
        q.action(ident,'forget')
        self.assertTrue((dest/'sample.gguf').is_file())
        self.assertFalse(q.jobs)
    def test_alternate_node_and_corruption(self):
        q=self.queue
        with patch.object(e.urllib.request,'urlopen',side_effect=[Reply(b'brokenxx'),Reply(b'GGUF1234')]):
            q.add(self.v,['hf','mirror'])
            j=self.settle(q)
            self.assertEqual(j['state'],dl.READY)
            self.assertEqual(j['node'],'mirror')
        (q.folder(j)/'0.part').write_bytes(b'GGUFxxxx')
        with self.assertRaises(ValueError):q.materialize(j,self.v,self.root,threading.Event(),Mock())
    def test_reject_bad_range(self):
        p=self.root/'test.part';p.write_bytes(b'GGUF')
        with patch.object(e.urllib.request,'urlopen',return_value=Reply(b'1234',206,'bytes 0-3/8')):
            with self.assertRaises(ValueError):e.transfer('https://huggingface.co/test',p,threading.Event(),Mock(),'0'*64,None,8,resume=True)
        self.assertEqual(p.read_bytes(),b'GGUF')
    def test_links(self):
        repo=self.v['repo']
        for base in ['https://modelscope.cn/models/','https://huggingface.co/','https://hf-mirror.com/']:
            self.assertEqual(dl.parse_link(base+repo,[self.v])[1],[self.v])
        release=next(v for v in e.RECIPES if v.get('github'))
        self.assertIn(release,dl.parse_link(release['github'],e.RECIPES)[1])
        for invalid in ['http://github.com/'+repo,'https://github.com.example/'+repo,'https://huggingface.co/unknown/repo']:
            with self.assertRaises(ValueError):dl.parse_link(invalid,e.RECIPES)
    def test_concurrency(self):
        bodies=[('GGUF'+str(i)).encode() for i in range(3)]
        q=dl.Queue(self.lib,list(map(example,bodies)))
        event=threading.Event()
        def fake(url,path,token,report,sha,*a,**kw):
            event.wait(3);r.check(token)
            path.write_bytes(next(b for b in bodies if hashlib.sha256(b).hexdigest()==sha))
        with patch.object(e,'transfer',side_effect=fake):
            for v in q.recipes:q.add(v,['hf'])
            self.assertEqual(len(q.running),2)
            self.assertEqual(q.jobs[-1]['state'],'等待中')
            event.set();self.settle(q)
            self.assertTrue(all(j['state']==dl.READY for j in q.jobs))

import housekeeping as h

def managed_file(lib):
    k=inventory.identifier()
    folder=lib.store/('demo-'+k)
    folder.mkdir(parents=True)
    path=folder/'sample.gguf';path.write_bytes(b'GGUF1234')
    v=example()
    item=dict(id=k,path=str(path),files=[str(path)],port=9077,name=v['name'],repo=v['repo'],revision=v['rev'],
              enabled=False,engine='gguf',kind=r.CHAT,why='demo',stamp=r.fingerprint([path]))
    lib.commit({k:item})
    return k,path

class Care(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve()
        self.lib=inventory.Library(self.root)
        self.k,self.path=managed_file(self.lib)
        self.cancel=threading.Event();self.history=h.History(self.root)
    def inspect(self,deep=False):
        return h.inspect(self.lib,{},self.history,None,self.cancel,Mock(),deep)['rows']
    def test_discovery(self):
        other=self.lib.store/'test.gguf';other.write_bytes(self.path.read_bytes())
        (self.lib.store/'stub.gguf').write_bytes(b'GGUF0000')
        rows=self.inspect()
        self.assertEqual(sum(x['tag']=='未收录' for x in rows),2)
        self.assertEqual(set(next(x['paths'] for x in rows if x['tag']=='重复')),{other,self.path})
        self.path.unlink()
        self.assertEqual(self.inspect()[0]['tag'],'异常')
    def test_deep(self):
        v=example()
        with patch.object(e,'RECIPES',[v]):
            self.assertIn('完整校验通过',self.inspect(True)[0]['info'])
            v['files'][0]['sha256']='1'*64
            self.assertEqual(self.inspect(True)[0]['tag'],'异常')
            v['rev']='a'*40
            self.assertEqual(self.inspect()[0]['tag'],'可更新')
    def test_undo(self):
        prev=self.lib.raw
        record=h.migrate(self.lib,self.root,self.cancel,Mock())
        lib=inventory.Library(self.root)
        row=lib.entries[self.k];self.assertEqual(row['port'],9077)
        self.assertNotEqual(Path(row['path']),self.path)
        self.assertEqual(Path(row['path']).read_bytes(),self.path.read_bytes())
        self.assertEqual(next(h.pending(lib))[0],record)
        h.undo(lib,record,self.cancel)
        self.assertEqual(lib.raw,prev)
        self.assertEqual(list(h.pending(lib)),[])
    def test_conflict(self):
        rec=h.migrate(self.lib,self.root,self.cancel,Mock())
        self.lib.commit({self.k:dict(self.lib.entries[self.k],port=9020)})
        with self.assertRaises(ValueError):h.undo(self.lib,rec,self.cancel)
        self.assertEqual(self.lib.entries[self.k]['port'],9020)
    def test_ownership(self):
        self.assertFalse(h.managed_dir(self.lib,self.k,dict(self.lib.entries[self.k],files=[str(self.root/'a')])))
        with self.assertRaises(ValueError):h.archive(self.lib,{},dict(path=self.path.parent),self.cancel)
        prev=self.lib.raw
        self.cancel.set()
        with self.assertRaises(InterruptedError):h.migrate(self.lib,self.root,self.cancel,Mock())
        self.assertEqual(prev,self.lib.raw)
    def test_archive(self):
        p=self.lib.engines.home/'cache';p.mkdir(parents=True)
        f=p/'file';f.write_bytes(b'a')
        row=next(v for v in self.inspect() if v['action']=='archive')
        f.write_bytes(b'ab')
        with self.assertRaises(ValueError):h.archive(self.lib,{},row,self.cancel)
        row=next(v for v in self.inspect() if v['action']=='archive')
        record=h.archive(self.lib,{},row,self.cancel)
        self.assertFalse(f.exists())
        p.mkdir()
        with self.assertRaises(ValueError):h.undo(self.lib,record,self.cancel)
        p.rmdir();h.undo(self.lib,record,self.cancel)
        self.assertEqual(f.read_bytes(),b'ab')
    def test_history(self):
        self.history.use(self.k,int(time.time()-h.DAY*35))
        self.assertEqual(self.inspect()[0]['tag'],'低频')
        self.history.use(self.k)
        self.assertEqual(h.History(self.root).label(self.k),'今天使用过')

import model_feed as feed,sign_feed
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

class Catalog(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(feed.activate,list(feed.BASE))
        self.d=Path(folder.name);self.lib=inventory.Library(self.d)
        self.cat=feed.Catalog(self.d)
        self.q=dl.Queue(self.lib,e.RECIPES);self.addCleanup(self.q.close)
        self.raw=feed.read_file(feed.BUNDLE)
        self.signed=feed.unpack(self.raw)[0]
    def test_compatible_overlay(self):
        self.assertEqual(feed.merge(list(feed.BASE)),list(feed.BASE))
        self.cat.switch(self.q,self.signed)
        self.assertEqual(self.cat.current,feed.Catalog(self.d).current)
        self.assertIs(e.RECIPES,self.q.recipes)
        self.cat.switch(self.q,undo=True)
        self.assertEqual(e.RECIPES,list(feed.BASE))
        self.assertFalse(self.lib.file.exists())
    def test_tamper(self):
        bad=json.loads(self.raw);bad['payload']['version']+=1
        with self.assertRaises(ValueError):self.cat.switch(self.q,bad)
        self.assertFalse(self.cat.path.exists())
        self.cat.path.write_bytes(feed.canonical(bad))
        self.assertTrue(feed.Catalog(self.d).error)
        self.assertEqual(list(feed.BASE),e.RECIPES)
    def test_schema(self):
        v=feed.BASE[0]
        for change in ({'kind':'unknown'},{'project':'https://example.com/test'},{'sources':['outside']},
                       {'files':[dict(v['files'][0],name='../p.gguf')]},{'files':[dict(v['files'][0],local='x.py')]},
                       {'ram':False},{'post_install':'x'},{'size':42},{'github':'https://github.com/x/y/'}):
            with self.assertRaises(ValueError):feed.valid(dict(v,**change))
    def test_version_and_queue_lock(self):
        key=Ed25519PrivateKey.generate()
        with patch.object(feed,'PUBLIC',key.public_key().public_bytes_raw().hex()):
            v=feed.BASE[0]
            def sign(n,title):
                return self.cat.preview(sign_feed.sign([dict(v,name=title)],n,key))[0]
            first=sign(2,'A');next_=sign(3,'B')
            self.q.jobs.append(dict(state='已暂停',name=v['name'],ref=dl.identity(v)))
            with self.assertRaises(ValueError):self.cat.switch(self.q,first)
            self.q.jobs.clear()
            self.cat.switch(self.q,first)
            self.cat.switch(self.q,next_)
            self.cat.switch(self.q,undo=True)
            self.assertEqual(feed.Catalog(self.d).current,first)
            with self.assertRaises(ValueError):self.cat.switch(self.q,first)
            with self.assertRaises(ValueError):sign(3,'C')
            self.cat.switch(self.q,next_)
    def test_concurrent_file_change(self):
        self.cat.path.write_bytes(b'other')
        with self.assertRaises(ValueError):self.cat.switch(self.q,self.signed)
        self.assertEqual(self.cat.path.read_bytes(),b'other')
    def test_http_and_offline(self):
        import io
        f=io.BytesIO(self.raw);f.status=200
        opener=Mock();opener.open.return_value=f
        with patch.object(feed.urllib.request,'build_opener',return_value=opener):
            self.assertEqual(self.cat.preview(feed.fetch(threading.Event()))[0],self.signed)
            opener.open.side_effect=TimeoutError()
            with self.assertRaises(ValueError):feed.fetch(threading.Event())
        self.assertFalse(self.cat.path.exists())
