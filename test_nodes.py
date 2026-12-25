"""Offline checks for pinned links, fallback, integrity, cancellation and timing."""
import hashlib,io,threading,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import download_nodes as dn
import engines as e

class Reply(io.BytesIO):
    def __init__(self,body,status=200,span=None):
        super().__init__(body)
        self.status=status
        self.span=span
    def getheader(self,name,default=None):
        return {'Content-Range':self.span,'Content-Length':str(len(self.getvalue()))}.get(name,default)
    def geturl(self):return 'https://github.com/test'

class Suite(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name)
        self.n=dn.Nodes(self.root,e.RECIPES)
        self.token=threading.Event()
        self.events=[]
        self.r=dict(self.n.sample,source_files={},sources=['gh','hf','mirror','ms'],size=4,
                    files=[dict(name='a.gguf',size=4,sha256=hashlib.sha256(b'GGUF').hexdigest(),blob=None)])
    def fetch(self,*routes):
        e.fetch(dict(self.r,_nodes=routes),self.root,self.token,lambda *p:self.events.append(p))
    def test_priorities(self):
        self.n.results=dict(gh=20,hf='失败',ms=300,mirror=200)
        self.assertEqual(self.n.routes(self.r),['gh','mirror','ms','hf'])
        self.assertEqual(self.n.routes(e.RECIPES[0]),['mirror','ms','hf'])
        self.assertEqual(self.n.routes(dict(e.RECIPES[0],sources=['hf','mirror'])),['mirror','hf'])
        self.n.choose('gh')
        self.assertEqual(dn.Nodes(self.root,e.RECIPES).choice,'gh')
        self.assertEqual(self.n.routes(self.r),['gh'])
        with self.assertRaises(ValueError):self.n.routes(e.RECIPES[0])
        self.n.path.write_text('[]')
        self.assertEqual(dn.Nodes(self.root,e.RECIPES).choice,'auto')
    def test_manifest(self):
        for r in e.RECIPES:
            self.assertTrue(r['project'].startswith('https://github.com/'))
            self.assertEqual(r['size'],sum(f['size'] for f in r['files']))
            for k in self.n.routes(r):
                for f in r['files']:
                    url=dn.link(r,k,f)
                    self.assertTrue(url.startswith('https://'+dn.DOMAINS[k]+'/'))
                    mapping=r.get('source_files',{}).get(k)
                    expected=next(item['name'] for item in mapping['files'] if item['local']==f.get('local',f['name'])) if mapping else f['name']
                    self.assertTrue(url.endswith('/'+expected))
                    self.assertTrue(f.get('sha256') or f.get('blob'))
                    if k=='gh':
                        self.assertIn('/releases/download/',url)
                        self.assertIn('/releases/tag/',dn.page(r,k))
                        self.assertEqual(len(f['sha256']),64)
    def test_declared_source_revisions(self):
        recipe=dict(self.r,sources=['hf','mirror'],source_files={
            'mirror':{'repo':'example/verified-copy','rev':'a'*40,
                      'files':[{'local':'a.gguf','name':'weights/a.gguf','size':4,
                                'sha256':hashlib.sha256(b'GGUF').hexdigest()}]}})
        self.assertTrue(dn.supports(recipe,'mirror'))
        self.assertEqual(dn.link(recipe,'mirror',recipe['files'][0]),
                         'https://hf-mirror.com/example/verified-copy/resolve/'+'a'*40+'/weights/a.gguf')
        self.assertEqual(dn.page(recipe,'mirror'),'https://hf-mirror.com/example/verified-copy')
        bad=dict(recipe,source_files={'mirror':{'repo':'example/verified-copy','rev':'a'*40,
            'files':[{'local':'a.gguf','name':'../a.gguf','size':4,
                      'sha256':hashlib.sha256(b'GGUF').hexdigest()}]}})
        with self.assertRaises(ValueError):dn.link(bad,'mirror',bad['files'][0])
    def test_github_availability(self):
        entries=e.RECIPES
        self.assertEqual(len([v for v in entries if dn.supports(v,'gh')]),11)
        gh_only=[v for v in entries if self.n.order(v)==['gh']]
        self.assertEqual(len(gh_only),4)
        for v in gh_only:
            self.assertTrue(dn.page(v,'auto').startswith('https://github.com/'))
            for k in ('hf','mirror','ms'):
                with self.assertRaises(ValueError):dn.link(v,k,v['files'][0])
        for v in entries:
            if not dn.supports(v,'gh'):
                self.assertEqual(dn.page(v,'gh'),v['project'])
                with self.assertRaises(ValueError):dn.link(v,'gh',v['files'][0])
    def test_probe(self):
        probe_recipe=dict(self.r,size=64,files=[dict(name='a.gguf',size=64,
            sha256=hashlib.sha256(b'GGUF'+bytes(60)).hexdigest(),blob=None)])
        span='bytes 0-63/64'
        with patch('urllib.request.urlopen',return_value=Reply(b'GGUF'+bytes(60),206,span)) as mock:
            self.assertIsInstance(dn.probe(probe_recipe,'gh'),int)
            self.assertEqual(mock.call_args.args[0].get_header('Range'),'bytes=0-63')
        with patch('urllib.request.urlopen',return_value=Reply(bytes(64),206,span)):
            self.assertIn('异常',dn.probe(probe_recipe,'ms'))
    def test_corruption_fallback(self):
        with patch('urllib.request.urlopen',side_effect=[Reply(b'FAKE'),Reply(b'GGUF')]) as mock:
            self.fetch('gh','ms')
            self.assertEqual(mock.call_count,2)
        self.assertEqual((self.root/'a.gguf').read_bytes(),b'GGUF')
        self.assertIn('魔搭',self.events[-1][0])
    def test_timeout_fallback(self):
        with patch('urllib.request.urlopen',side_effect=[TimeoutError(),Reply(b'GGUF')]):
            self.fetch('mirror','hf')
        self.assertEqual(self.events[-1][1:],(4,4))
    def test_range_growth(self):
        body=b'GGUF'+bytes(2*e.SIZE)
        def reply(req,**kwargs):
            a,b=map(int,req.get_header('Range')[6:].split('-'))
            return Reply(body[a:b+1],206,f'bytes {a}-{b}/{len(body)}')
        with patch('urllib.request.urlopen',side_effect=reply) as get:
            path=self.root/'range.gguf'
            e.transfer('https://github.com/demo',path,self.token,lambda n:None,hashlib.sha256(body).hexdigest(),size=len(body))
            self.assertEqual(path.read_bytes(),body)
            self.assertEqual(get.call_count,3)
    def test_bad_span(self):
        with patch('urllib.request.urlopen',return_value=Reply(b'GGUF',206,'bytes 0-3/100')):
            with self.assertRaises(ValueError):self.fetch('gh')
    def test_fixed(self):
        with patch('urllib.request.urlopen',return_value=Reply(b'xxxx')) as mock:
            with self.assertRaises(ValueError):self.fetch('gh')
            self.assertEqual(mock.call_count,1)
        self.assertFalse((self.root/'a.gguf').exists())
    def test_cancel(self):
        with patch('urllib.request.urlopen',side_effect=InterruptedError()) as mock:
            with self.assertRaises(InterruptedError):self.fetch('ms','gh')
            self.assertEqual(mock.call_count,1)
if __name__=='__main__':unittest.main(verbosity=2)
