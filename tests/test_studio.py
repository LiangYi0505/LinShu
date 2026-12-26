"""Offline adapter, cancellation, GPU policy and CPU fallback tests."""
import unittest,threading,tempfile,json,hashlib,io,http.client
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace as NS
from http.server import HTTPServer, BaseHTTPRequestHandler
import accel,engines,playground as p,recognize as r
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.est=dict(n=32,need=5000)
    def test_plan(self):
        self.assertEqual(accel.budget(self.est,dict(free=8000),'auto'),33)
        self.assertEqual(accel.budget(self.est,dict(free=8000),'cpu'),0)
        self.assertEqual(accel.budget(self.est,dict(free=1000),'auto'),0)
        self.assertTrue(0<accel.budget(self.est,dict(free=3000),'auto')<32)
        self.assertEqual(accel.budget(None,None,'gpu'),0)
    def test_device(self):
        gpu=accel.parse_devices('  Vulkan0: Sample (8100 MiB, 7188 MiB free)','llama-server.exe')[0]
        self.assertEqual(gpu['free'],7188)
        self.assertEqual(accel.offload('load_tensors: offloaded 30/33 layers to GPU'),'30/33')
        self.assertFalse(accel.offload('offloading 3 repeating layers'))
    def test_runtime_overrides(self):
        cmd=['llama-server.exe','-m','a.gguf','--port','8894','-ngl','99','--device=CUDA1','-c','65536']
        spec=NS(command=cmd[:],cwd='.')
        gpu=dict(id='CUDA0',free=9000,exe='bin/llama-server.exe')
        with patch('accel.estimate',return_value=self.est),patch('accel.devices',return_value=(gpu,'')),patch('accel.psutil.virtual_memory',return_value=NS(available=20000*accel.MB)):
            planned,_,retry=accel.launch(self.root,False,spec)
            self.assertTrue(retry)
            self.assertEqual(planned.count('-ngl'),1)
            self.assertIn('CUDA0',planned)
            self.assertEqual(planned[1:5],cmd[1:5])
            forced,_,retry=accel.launch(self.root,False,spec,True)
            self.assertEqual(forced[-2:],['-ngl','0'])
            accel.save_mode(self.root,'gpu')
            self.assertEqual(accel.read_mode(self.root),'gpu')
            gpu['free']=10
            with self.assertRaises(ValueError):accel.launch(self.root,False,spec)
            self.assertEqual(spec.command,cmd)
    def test_chat(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(self):
                req=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                assert req['stream'] and req['messages'][-1]['content']=='问题'
                self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
                for s in ['你','好']:
                    self.wfile.write(('data: '+json.dumps({'choices':[{'delta':{'content':s}}]})+'\n\n').encode())
                self.wfile.write(b'data: [DONE]\n\n')
        with HTTPServer((engines.HOST,0),Handler) as server:
            th=threading.Thread(target=server.serve_forever,daemon=True)
            th.start()
            try:
                out=[]
                s=NS(key='ls_chat',name='test',port=server.server_port,final_category=lambda:r.CHAT)
                result=p.Call().run(s,{},'问题',[],'','',out.append)
                self.assertEqual(result,('你好',None))
                self.assertEqual(out,['你','好'])
            finally:server.shutdown();th.join()
    def test_cancel(self):
        c=p.Call();c.cancel()
        with self.assertRaises(InterruptedError):c.request(80,'/',{})
    def test_adapters(self):
        c=p.Call()
        def run(kind,text,response):
            spec=NS(key='ls_model',port=9000,final_category=lambda:kind)
            with patch.object(c,'request',return_value=response):
                return c.run(spec,{},text,[],'serena','',None)[0]
        self.assertIn('0.00000',run(r.EMBED,'A\nB',{'data':[{'embedding':[1,0]},{'embedding':[0,1]}]}))
        s=run(r.RANK,'q\none\ntwo',{'results':[dict(index=0,score=.1),dict(index=1,score=.9)]})
        self.assertLess(s.index('two'),s.index('one'))
        self.assertIn('天气',run(r.JUDGE,'晴天\n聊天\n天气',{'answers':{'intent':dict(choice='1',confidence=.88)}}))
        with self.assertRaises(ValueError):run(r.EMBED,'a',{})
    def test_download(self):
        class Resp(io.BytesIO):
            def __init__(self,status,body):super().__init__(body);self.status=status
            def geturl(self):return 'https://example.org/'
            def getheader(self,key,default=None):return {'Content-Length':'6','Content-Range':'bytes 3-5/6'}.get(key,default)
        with patch('urllib.request.urlopen',side_effect=[Resp(200,b'abc'),Resp(206,b'def')]) as fetch:
            f=self.root/'sample'
            engines.transfer('https://example.org/',f,threading.Event(),lambda n:None,hashlib.sha256(b'abcdef').hexdigest(),size=6)
            self.assertEqual(f.read_bytes(),b'abcdef')
            self.assertEqual(fetch.call_args[0][0].get_header('Range'),'bytes=3-')
if __name__=='__main__':unittest.main(verbosity=2)