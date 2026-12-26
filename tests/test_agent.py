"""Offline tests for the gateway, dispatch lifecycle and reversible AstrBot edits."""
import tempfile,threading,json,queue,http.client,unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import astrbot_link as ab,gateway as gw,dispatch as d,engines as eng,recognize as r,links
from test_dispatch import spec,port

class Folder(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.p=self.root/'instance/core/data/cmd_config.json'
        self.p.parent.mkdir(parents=True)
        self.doc=dict(config_version=6,provider_settings={'chat':'cloud'},provider_sources=[{'id':'one'}],
                      provider=[{'id':'cloud','type':'chat','enable':True,'key':['untouched']}],
                      knowledge={'books':['kept']})
        self.models={'embedding':('ls_embed',8891),'rerank':('ls_rank',8890)}
        self.write()
        p=patch.object(ab,'running',return_value=False)
        self.running=p.start()
        self.addCleanup(p.stop)
    def write(self):
        self.raw=json.dumps(self.doc,ensure_ascii=False).encode()
        self.p.write_bytes(self.raw)
    def plan(self,n=1024,via=9820):
        return ab.plan(self.p,via,self.models,n)

class Connection(Folder):
    def test_paths_and_undo(self):
        for folder in (self.p,self.p.parent,self.p.parents[1],self.p.parents[2]):
            self.assertEqual(ab.candidate(folder),self.p)
        change=self.plan()
        self.assertNotIn('untouched',repr(change))
        self.assertTrue(ab.apply(change))
        _,doc=ab.read(self.p)
        self.assertEqual(doc['provider'][:1],self.doc['provider'])
        for k in ('provider_settings','provider_sources','knowledge'):
            self.assertEqual(doc[k],self.doc[k])
        em,rk=doc['provider'][1:]
        base='http://'+eng.HOST+':9820'
        self.assertEqual(em['embedding_api_base'],base+'/v1')
        self.assertEqual(em['embedding_dimensions_mode'],'never')
        self.assertEqual(em['embedding_dimensions'],1024)
        self.assertEqual(rk['rerank_api_base']+rk['rerank_api_suffix'],base+'/v1/rerank')
        self.assertFalse(ab.apply(self.plan()))
        self.assertEqual(len(list(ab.journal(self.p).glob('*.bak'))),1)
        self.assertTrue(ab.restore(self.p))
        self.assertEqual(self.p.read_bytes(),self.raw)
        with self.assertRaises(ValueError):ab.restore(self.p)
    def test_only_compatible_local_rows(self):
        em,rk=self.plan().result['provider'][1:]
        em.update(embedding_api_base='http://localhost:8891/v1',id='old',timeout=20)
        rk.update(rerank_api_base='http://localhost:8890',id='oldrank')
        self.doc['provider']+=[em,rk]
        self.write()
        self.assertEqual(ab.hints(self.p,9820),dict(embedding='ls_embed',rerank='ls_rank'))
        change=self.plan()
        self.assertEqual(len(change.result['provider']),3)
        self.assertEqual(change.result['provider'][1]['id'],'old')
        self.assertEqual(change.result['provider'][1]['timeout'],300)
        for edits in (dict(embedding_dimensions=2560),dict(embedding_model='different'),dict(embedding_api_key='custom'),
                      dict(enable=False),dict(embedding_api_base='https://example.org:8891/v1'),dict(proxy='custom')):
            self.doc['provider'][1]=dict(em,**edits)
            self.write()
            rows=self.plan().result['provider']
            self.assertEqual(rows[1],self.doc['provider'][1])
            self.assertEqual(len(rows),4)
    def test_changed_or_running(self):
        change=self.plan()
        self.running.return_value=True
        with self.assertRaises(ValueError):ab.apply(change)
        self.assertEqual(self.p.read_bytes(),self.raw)
        self.running.return_value=False
        self.p.write_bytes(self.raw+b' ')
        with self.assertRaises(ValueError):ab.apply(change)
        ab.apply(self.plan())
        newer=self.p.read_bytes()+b'\n'
        self.p.write_bytes(newer)
        with self.assertRaises(ValueError):ab.restore(self.p)
        self.assertEqual(self.p.read_bytes(),newer)
    def test_invalid_or_duplicate(self):
        for bad in (b'{',b'{"config_version":6,"provider":[],"provider":[],"provider_settings":{}}',
                    ab.encode(dict(self.doc,config_version=5)),ab.encode(dict(self.doc,provider=[{'id':'a'}]*2))):
            self.p.write_bytes(bad)
            with self.assertRaises(ValueError):self.plan()
            self.assertEqual(bad,self.p.read_bytes())
    def test_launcher_names_are_hints_only(self):
        uid='12345678-1234-1234-1234-123456789abc'
        p=self.root/'DCIM'/'instances'/uid/'core/data/cmd_config.json'
        p.parent.mkdir(parents=True)
        p.write_bytes(self.raw)
        db=self.root/'DCIM'/'data.redb'
        data=lambda name:json.dumps({'instances':{uid:{'name':name}}},separators=(',',':')).encode()
        db.write_bytes(b'\x00'+data('机器人 A')+b'\xff')
        self.assertEqual(ab.launcher_name(p),'机器人 A')
        db.write_bytes(data('机器人 A')+data('机器人 B'))
        self.assertEqual(ab.launcher_name(p),'')
        self.assertEqual(ab.candidate(p),p)
        self.assertFalse(ab.instance_info(p,9820)['direct'])
    def test_launcher_override_uninitialized_and_manual_root(self):
        uid='65798321-0000-4302-8101-222233334444'
        data=self.root/'custom storage'
        folder=data/'instances'/uid
        folder.mkdir(parents=True)
        (folder.parent/'unrelated').mkdir()
        cfg=folder/'core/data/cmd_config.json'
        override=self.root/'com.github.raven95676.astrbot-launcher/.data-dir.json'
        override.parent.mkdir()
        override.write_bytes(ab.encode({'data_dir':str(data)}))
        with patch.dict(ab.os.environ,APPDATA=str(self.root)),patch.object(ab.Path,'home',return_value=self.root),patch.object(ab.psutil,'process_iter',return_value=[]),patch.object(ab.psutil,'disk_partitions',return_value=[]):
            self.assertEqual(ab.discover(),[])
            self.assertEqual(ab.discover(pending=True),[cfg])
            first={cfg:ab.instance_info(cfg,9820)}
            self.assertTrue(first[cfg]['pending'])
            self.assertFalse(ab.needs_refresh(first))
            self.assertFalse(cfg.parent.exists())
            cfg.parent.mkdir(parents=True)
            (folder/'core/pyproject.toml').write_bytes(b'[project]\nversion = "4.29.1"\n')
            cfg.write_bytes(self.raw)
            self.assertTrue(ab.needs_refresh(first))
            self.assertEqual(ab.discover(pending=True,extra=[folder.parent,cfg]),[cfg])
            self.assertEqual(ab.instance_info(cfg,9820)['version'],'v4.29.1')
            self.assertFalse(ab.instance_info(cfg,9820)['pending'])
            override.write_bytes(b'{"data_dir":"relative"}')
            self.assertEqual(ab.discover(),[])
            self.assertEqual(ab.discover(extra=[ab.instance_folder(data)]),[cfg])
            self.assertEqual(ab.discover(str(cfg)),[cfg])
            self.assertEqual(cfg.read_bytes(),self.raw)
    def test_ambiguous_or_locked_names_never_change_identity(self):
        data=self.root/'launcher/DCIM'
        uids=['12345678-1234-1234-1234-123456789ab'+i for i in 'cd']
        paths=[data/'instances'/uid/'core/data/cmd_config.json' for uid in uids]
        for p in paths:
            p.parent.mkdir(parents=True)
            p.write_bytes(self.raw)
        self.assertEqual(ab.instance_folder(data.parent),data/'instances')
        self.assertEqual(ab.discover_folder(data/'instances'),paths)
        db=data/'data.redb'
        cache=self.root/'names.json'
        def manifest(name):return json.dumps(dict(instances={uids[0]:dict(name=name)}),separators=(',',':')).encode()
        db.write_bytes(manifest('青竹'))
        self.assertTrue(ab.inspect_many(paths,9820,cache)[paths[0]]['named'])
        self.assertNotIn('untouched',cache.read_text('utf8'))
        self.assertNotIn(uids[0],cache.read_text('utf8'))
        real=Path.open
        def locked(p,*args,**kw):
            if p==db:raise PermissionError()
            return real(p,*args,**kw)
        with patch.object(Path,'open',locked):
            info=ab.inspect_many(paths,9820,cache)
            self.assertEqual(info[paths[0]]['name'],'青竹')
            self.assertTrue(info[paths[0]]['cached'])
            self.assertFalse(info[paths[1]]['cached'])
        db.write_bytes(manifest('青竹')+manifest('星河'))
        self.assertEqual(ab.inspect_many(paths,9820,cache)[paths[0]]['name'],'AstrBot')
        self.assertEqual(json.loads(cache.read_bytes()),{})
    def test_direct_info_and_bad_config(self):
        em,rk=self.plan().result['provider'][1:]
        em.update(embedding_api_base='http://localhost:8891')
        rk.update(rerank_api_base='http://localhost:8890')
        self.doc['provider']+=[em,rk]
        self.write()
        info=ab.instance_info(self.p,9820)
        self.assertEqual(info['direct'],(1024,(em['id'],rk['id'])))
        self.assertEqual(info['hash'],ab.checksum(self.raw))
        self.assertFalse(info['running'])
        rk['rerank_api_suffix']='/different'
        self.write()
        self.assertFalse(ab.instance_info(self.p,9820)['direct'])
        self.p.write_bytes(b'{}')
        self.assertTrue(ab.instance_info(self.p,9820)['problem'])
        self.assertEqual(self.p.read_bytes(),b'{}')
    def test_corrupt_backup(self):
        ab.apply(self.plan())
        original=self.p.read_bytes()
        next(ab.journal(self.p).glob('*.bak')).write_bytes(b'bad')
        with self.assertRaises(ValueError):ab.restore(self.p)
        self.assertEqual(original,self.p.read_bytes())

class Backend(BaseHTTPRequestHandler):
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.calls.append((self.path,body.get('model'),self.headers.get('Authorization')))
        if self.path=='/v1/rerank':out={'results':[{'index':i,'relevance_score':float(i)} for i in (1,0)]}
        else:out={'data':[{'embedding':[.0,.2,.7]}]}
        raw=json.dumps(out).encode()
        self.send_response(200)
        self.send_header('Content-Length',str(len(raw)))
        self.send_header('Content-Type','application/json')
        self.end_headers()
        self.wfile.write(raw)
    def log_message(self,*args):pass

class Gateway(Folder):
    def setUp(self):
        super().setUp()
        b=self.backend=ThreadingHTTPServer((eng.HOST,0),Backend)
        b.calls=[]
        threading.Thread(target=b.serve_forever,args=(.05,),daemon=True).start()
        self.addCleanup(b.server_close);self.addCleanup(b.shutdown)
        a=self.app=NS(library=NS(file=self.root/'library.json',entries={}),specs={},runtimes={},log=Mock(),ui_queue=queue.Queue(),_closing=False)
        pool=self.pool=d.Pool(a,NS(MODEL_ROOT=self.root,PERSONAL=False))
        pool.policy.data['profile']='eco'
        pool.ram=999999;pool.limits=lambda:0
        a.manager=NS(pool=pool,active=lambda rt:rt.state=='running',request=Mock(),busy=False)
        self.addCleanup(pool.dead.set)
        self.embed=self.add('ls_embed',r.EMBED)
        self.rank=self.add('ls_rank',r.RANK)
        self.g=gw.Gateway(a)
        self.g.port=port()
        self.g.start()
        self.addCleanup(self.g.close)
        self.cancel=threading.Event()
    def add(self,key,kind):
        s=spec(key,port());s.category=kind
        self.app.specs[key]=s
        rt=self.app.runtimes[key]=NS(spec=s,state='running',adopted=False)
        slot=rt.gate=d.Slot(self.pool,rt)
        self.pool.slots[key]=slot
        slot.owned=slot.alive=lambda:slot.ready
        def load():
            slot.loads+=1
            slot.port=self.backend.server_port
        slot.load=load
        return slot
    def test_wake_and_restart(self):
        g=self.g
        self.assertTrue(g.healthy())
        self.assertEqual(len(eng.request(g.port,'/v1/models')['data']),2)
        self.assertEqual(self.embed.loads,0)
        size=g.check_pair(self.models,self.cancel,Mock())
        self.assertEqual(size,3)
        self.assertEqual((self.embed.loads,self.rank.loads,self.pool.releases),(1,1,1))
        keys=list(self.app.specs)
        change=self.plan(size,g.port)
        self.assertTrue(g.connect(change,keys,self.cancel))
        g.close()
        for rt in self.app.runtimes.values():rt.state='stopped'
        new=gw.Gateway(self.app)
        self.addCleanup(new.close)
        new.restore()
        self.assertTrue(new.healthy())
        self.app.manager.request.assert_called_once_with(keys)
        self.assertEqual(new.last,str(self.p))
    def test_gateway_failure_rolls_back(self):
        g=self.g
        change=self.plan(3,g.port)
        self.running.return_value=True
        with self.assertRaises(ValueError):g.connect(change,list(self.app.specs),self.cancel)
        self.assertFalse(g.pref.exists())
        g.persist(False,['old'])
        old=g.pref.read_bytes()
        with self.assertRaises(ValueError):g.connect(change,list(self.app.specs),self.cancel)
        self.assertEqual(g.pref.read_bytes(),old)
        self.assertEqual(g.keys,['old'])
        self.assertFalse(g.resume)
        self.assertEqual(self.p.read_bytes(),self.raw)
        self.cancel.set()
        self.assertFalse(g.connect(change,[],self.cancel))
    def test_scope_and_ambiguity(self):
        def call(model,**headers):
            h=http.client.HTTPConnection(eng.HOST,self.g.port,timeout=5)
            try:
                h.request('POST','/v1/embeddings',json.dumps(dict(model=model)),{'Content-Type':'application/json',**headers})
                res=h.getresponse();res.read()
                return res.status
            finally:h.close()
        self.assertEqual(call('',Host='untrusted'),403)
        self.assertEqual(call('',Origin='https://example.org'),403)
        self.assertEqual(call('ls_rank'),503)
        self.add('ls_other',r.EMBED)
        self.assertEqual(call(''),409)
        self.assertFalse(self.backend.calls)
        self.assertEqual(call('ls_embed',Authorization='private'),200)
        self.assertEqual(self.backend.calls,[('/v1/embeddings','ls_embed',None)])
        self.embed.owned=lambda:False
        self.assertEqual(call('ls_embed'),503)
        self.assertEqual(len(self.backend.calls),1)
    def test_port_conflict(self):
        g=gw.Gateway(self.app)
        g.port=self.g.port
        with self.assertRaises(ValueError):g.start()
        self.assertTrue(self.g.healthy())
        g.port=self.rank.spec.port
        with self.assertRaises(ValueError):g.start()
    def test_idle_and_hot_concurrency(self):
        policy=self.pool.policy
        policy.data['profile']='auto'
        policy.edit('ls_embed',priority='低')
        self.assertLess(d.idle_seconds(self.embed),policy.seconds)
        for _ in range(3):
            with self.pool.lease(self.embed):pass
        self.assertGreater(d.idle_seconds(self.embed),policy.seconds)
        self.pool.loading=self.rank
        with self.pool.lease(self.embed,wait=1):pass
        self.pool.loading=None
        policy.save(minutes=1)
        self.assertEqual(d.idle_seconds(self.embed),60)
        self.embed.last-=61
        self.assertEqual(self.pool.sweep(),1)
        self.assertEqual(self.embed.heat,0)

if __name__=='__main__':unittest.main()
