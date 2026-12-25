"""Offline regression checks for the standalone inventory. No existing library is used."""
import json, tempfile, threading, unittest, zipfile, socket
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from http.server import HTTPServer,BaseHTTPRequestHandler
import inventory as inv
import engines as eng
import recognize as rec
import links

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.lib=inv.Library(self.root)
        self.cancel=threading.Event()
        self.report=lambda *a:None

    def archive(self,items):
        p=self.root/'源文件.zip'
        with zipfile.ZipFile(p,'w') as f:
            for name,value in items:f.writestr(name,value)
        return p

    def preview(self,p):return self.lib.preview([p],{},self.cancel,self.report)

    def test_zip_paths(self):
        for invalid in ('../out.bin','/abs.bin','C:/data/model.bin',r'folder\..\out.bin','AUX.bin','test:alt.bin','x. /a.bin'):
            with self.subTest(path=invalid),self.assertRaises(ValueError):
                self.preview(self.archive([(invalid,b'x')]))
        with self.assertRaises(ValueError):
            self.preview(self.archive([('a.BIN',b'x'),('A.bin',b'y')]))
        self.assertFalse(list(self.lib.store.iterdir()))

    def test_insufficient_space(self):
        p=self.archive([('w/model.bin',b'data')])
        with patch.object(rec.shutil,'disk_usage',return_value=SimpleNamespace(free=0)):
            with self.assertRaisesRegex(ValueError,'空间不足'):self.preview(p)
        self.assertFalse(list(self.lib.store.iterdir()))
        self.assertTrue(p.is_file())

    def test_cancel_during_extraction(self):
        p=self.archive([('a/model.bin',bytes(3*rec.SIZE))])
        self.report=lambda *a:self.cancel.set() if a[1] else None
        with self.assertRaises(InterruptedError):self.preview(p)
        self.assertTrue(p.exists())
        self.assertFalse(list(self.lib.store.iterdir()))
        self.assertFalse(self.lib.file.exists())

    def test_import_and_dedupe(self):
        p=self.archive([('A-whisper/model.safetensors',b'a'),('A-whisper/run.py',b'exit()'),
                        ('B-reranker/model.safetensors',b'b'),('C/model.bin',b'a')])
        rows,stage,_=self.preview(p)
        self.assertEqual([r['duplicate'] for r in rows],[False,False,True])
        self.assertFalse(list(stage.rglob('run.py')))
        rows[1]['selected']=False
        result=self.lib.install(rows,stage,False,None,{},self.cancel,self.report)
        inv.discard(stage)
        self.assertEqual(len(result),1)
        k=result[0][0]
        saved=inv.Library(self.root).entries[k]
        self.assertEqual(saved['kind'],rec.ASR)
        self.assertFalse(saved['enabled'])
        self.assertTrue(self.preview(Path(saved['path']))[0][0]['duplicate'])
        self.lib.remove(k)
        self.assertEqual(Path(saved['path']).read_bytes(),b'a')
        self.assertTrue(p.exists())

    def test_non_destructive_reference(self):
        p=self.root/'chat.safetensors'
        p.write_bytes(b'local')
        rows,stage,_=self.preview(p)
        self.assertIsNone(stage)
        self.lib.install(rows,stage,False,None,{},self.cancel,self.report)
        self.assertEqual(Path(self.lib.entries[rows[0]['id']]['path']),p)
        self.lib.remove(rows[0]['id'])
        self.assertEqual(p.read_bytes(),b'local')

    def test_partial_weights(self):
        p=self.root/'chat-00001-of-00002.gguf'
        p.write_bytes(b'GGUF')
        it=self.preview(p)[0][0]
        self.assertIn('分片',it['why'])
        self.assertFalse(rec.mode(it))
        p.write_bytes(b'version https://git-lfs.github.com/spec/v1')
        self.assertIn('Git LFS',self.preview(p)[0][0]['why'])

    def test_corrupt_and_stale_inventory(self):
        self.lib.file.write_text('bad')
        broken=inv.Library(self.root)
        self.assertTrue(broken.error)
        with self.assertRaises(ValueError):broken.commit({})
        with self.assertRaises(ValueError):self.lib.commit({})
        self.assertEqual(self.lib.file.read_text(),'bad')

    def test_reserved_port(self):
        with socket.socket() as sock:
            sock.bind((eng.HOST,0))
            port=sock.getsockname()[1]
            used={9000,9001,9002}
            actual=inv.allocate(used)
            self.assertNotIn(actual,[9000,9001,9002,port,*links.PORTS.values()])
            self.assertIn(actual,used)

    def test_external_listing(self):
        class API(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_GET(self):
                obj={'/api/tags':{'models':[{'name':'test-ollama'}]},
                     '/v1/models':{'data':[{'id':'test-openai'}]}}[self.path]
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(obj).encode())
        with HTTPServer((eng.HOST,0),API) as server:
            worker=threading.Thread(target=server.serve_forever,daemon=True)
            worker.start()
            try:
                port=server.server_port
                self.assertEqual(eng.external(port,'Ollama'),['test-ollama'])
                self.assertEqual(eng.external(port,'OpenAI 兼容'),['test-openai'])
                self.lib.connect(port,'Ollama','test-ollama',rec.CHAT)
                item=next(iter(self.lib.entries.values()))
                self.assertEqual(self.lib.spec(item)['command'],[])
                with self.assertRaises(ValueError):self.lib.connect(port,'Ollama','test-ollama',rec.CHAT)
            finally:
                server.shutdown()
                worker.join()

if __name__=='__main__':unittest.main(verbosity=2)
