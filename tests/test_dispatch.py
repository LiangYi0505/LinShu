"""Deterministic, isolated regression suite. No model binaries or user configuration required."""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from concurrent.futures import ThreadPoolExecutor
import time,threading,unittest,tempfile,queue,socket,json,http.client
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import dispatch as d,managed,engines,accel
from ai_model_center import ModelSpec

def spec(k,port):
    return ModelSpec(key=k,name=k,port=port,cwd='.',category='对话模型',
        command=['llama-server.exe','-m',k+'.gguf','--host',engines.HOST,'--port',str(port),'-c','65536','-t','12'])
def port():
    with socket.socket() as sock:
        sock.bind((engines.HOST,0))
        return sock.getsockname()[1]

class Test(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        app=NS(log=Mock(),ui_queue=queue.Queue())
        self.pool=d.Pool(app,NS(MODEL_ROOT=t.name,PERSONAL=False))
        self.pool.policy.data['profile']='eco'
        self.pool.limits=lambda:0
        self.pool.ram=999999
        self.addCleanup(self.pool.dead.set)
    def slot(self,k):
        rt=NS(spec=spec(k,port()),_push_state=Mock(),proc=None)
        slot=d.Slot(self.pool,rt)
        self.pool.slots[k]=slot
        slot.alive=lambda:slot.ready
        def load():slot.loads+=1
        slot.load=load
        return slot
    def test_policy_and_small_machine(self):
        self.assertEqual(d.choose_profile(8192,8),'eco')
        self.assertEqual(d.choose_profile(32768,2),'eco')
        self.assertEqual(d.choose_profile(24576,8),'balanced')
        policy=self.pool.policy
        policy.save(minutes=1)
        policy.edit('m',mode='常驻',priority='高')
        p=d.Policy(policy.path.parent)
        self.assertEqual(p.seconds,60)
        self.assertEqual(p.rule('m')['mode'],'常驻')
        s=spec('m',8894)
        self.assertTrue(d.supported(s))
        self.assertIn('4096',d.adjusted(s,'eco').command)
        self.assertIn('65536',s.command)
        s.command.append('--api-key=not-used')
        self.assertFalse(d.supported(s))
        policy.path.write_text('bad')
        self.assertEqual(d.Policy(policy.path.parent).data['profile'],'off')
    def test_pin_and_busy(self):
        a,b=self.slot('a'),self.slot('b')
        with self.pool.lease(a):
            self.assertFalse(self.pool.sweep(True))
            with self.assertRaises(ValueError):a.close()
        self.pool.policy.edit('a',mode='常驻')
        self.assertEqual(self.pool.sweep(True),0)
        with self.assertRaises(ValueError):
            with self.pool.lease(b):pass
        self.assertTrue(a.ready)
        self.pool.policy.edit('a',mode='按需')
        with self.pool.lease(b):self.assertFalse(a.ready)
        self.assertEqual(self.pool.releases,1)
    def test_idle(self):
        a=self.slot('a')
        with self.pool.lease(a):pass
        a.last-=121
        self.assertEqual(self.pool.sweep(),1)
        self.assertFalse(a.ready)
        with self.pool.lease(a):self.assertEqual(a.loads,2)
    def test_priority_and_pressure(self):
        a,b,c=[self.slot(k) for k in 'abc']
        self.pool.policy.data['profile']='balanced'
        self.pool.policy.edit('a',priority='高')
        for slot in (a,b,c):
            with self.pool.lease(slot):pass
        self.assertTrue(a.ready)
        self.assertFalse(b.ready)
        self.assertTrue(c.ready)
        a.last-=60;c.last-=60
        self.pool.limits=lambda:9999999
        self.assertEqual(self.pool.sweep(),1)
        self.assertTrue(a.ready)
        self.assertFalse(c.ready)
    def test_serial_wake(self):
        a,b,c=[self.slot(k) for k in 'abc']
        self.pool.policy.edit('c',priority='高')
        order=[]
        def worker(x):
            with self.pool.lease(x,wait=4):
                order.append(x.key)
                self.assertEqual(sum(t.ready for t in [a,b,c]),1)
                time.sleep(.02)
        with ThreadPoolExecutor(4) as workers:
            with self.pool.lease(a):
                futures=[workers.submit(worker,x) for x in (b,c,c)]
                for _ in range(100):
                    if len(self.pool.waiters)==3:break
                    time.sleep(.01)
                self.assertEqual(len(self.pool.waiters),3)
            for f in futures:f.result(timeout=5)
        self.assertEqual(order,['c','c','b'])
        self.assertEqual(c.loads,1)
    def test_load_error_recovery(self):
        a=self.slot('a')
        a.load=Mock(side_effect=[ValueError('failed'),None])
        with self.assertRaises(ValueError):
            with self.pool.lease(a):pass
        self.assertFalse(a.active)
        self.assertIsNone(self.pool.loading)
        with self.pool.lease(a):self.assertTrue(a.ready)
    def test_http(self):
        class Reply(BaseHTTPRequestHandler):
            protocol_version='HTTP/1.1'
            def log_message(self,*args):pass
            def do_POST(self):
                data=self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(200)
                self.send_header('Content-Type','text/event-stream')
                self.send_header('Content-Length',str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        backend=ThreadingHTTPServer((engines.HOST,0),Reply)
        threading.Thread(target=backend.serve_forever,daemon=True).start()
        self.addCleanup(backend.server_close)
        self.addCleanup(backend.shutdown)
        a=self.slot('a')
        a.open()
        self.addCleanup(a.close)
        a.owned=lambda:True
        a.load=lambda:setattr(a,'port',backend.server_port)
        self.assertFalse(managed.probe(a.spec.port)['loaded'])
        self.assertTrue(managed.probe(a.spec.port,'/v1/models')['data'])
        self.assertFalse(a.ready)
        for i in range(2):
            con=http.client.HTTPConnection(engines.HOST,a.spec.port,timeout=4)
            con.request('POST','/v1/chat/completions',iter([b'data: ok\n\n',b'data: [DONE]\n\n']),encode_chunked=True)
            res=con.getresponse()
            self.assertEqual(res.status,200)
            self.assertEqual(res.read(),b'data: ok\n\ndata: [DONE]\n\n')
            con.close()
            for _ in range(100):
                if not a.active:break
                time.sleep(.01)
            self.assertEqual(self.pool.sweep(True),1)
        self.assertFalse(managed.probe(a.spec.port)['loaded'])
        self.assertEqual(a.requests,2)
        a.close()
        b=self.slot('b')
        b.spec.port=a.spec.port
        b.open()
        b.close()
if __name__=='__main__':unittest.main(verbosity=2)