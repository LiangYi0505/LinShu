"""Isolated regressions for the integrated Beta features."""
import unittest,time,json,threading,tempfile,queue
from unittest.mock import patch,Mock
from types import SimpleNamespace as NS
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import agent_service as svc,astrbot_link as ab,engines as eng,dispatch as d
from test_dispatch import port,spec
import test_agent as agent

class Services(agent.Folder):
    def test_profiles(self):
        change=self.plan()
        meta=svc.profile(change,['ls_embed','ls_rank'],9820)
        self.assertTrue(svc.valid_profile(meta))
        self.assertNotIn('untouched',json.dumps(meta))
        ab.apply(change)
        self.assertEqual(svc.binding(self.p,9820,meta['models'],meta),'地址与维度匹配')
        self.assertIn('维度已变化',svc.binding(self.p,9820,meta['models'],meta,2560))
        self.assertIn('不同',svc.binding(self.p,9820,list(reversed(meta['models'])),meta))
    def test_kb_read(self):
        class Service(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def send(self,data):
                if self.headers.get('X-API-Key')!='trial':return self.send_error(403)
                body=json.dumps(dict(status='ok',data=data)).encode()
                self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
            def do_GET(self):
                self.send(dict(items=[dict(kb_name='测试',kb_id='1_2')]))
            def do_POST(self):
                if self.path!='/api/v1/knowledge-bases/1_2/retrieve':return self.send_error(404)
                req=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if req['kb_names']!=['测试']:return self.send_error(400)
                self.send(dict(results=[dict(text='private')]))
        b=ThreadingHTTPServer((eng.HOST,0),Service)
        threading.Thread(target=b.serve_forever,args=(.05,),daemon=True).start()
        self.addCleanup(b.server_close);self.addCleanup(b.shutdown)
        with patch.object(svc,'dashboard',return_value=b.server_port),patch.object(svc,'owner',return_value=1) as verify:
            call=lambda k:svc.retrieve(self.p,k,'测试','问题',threading.Event())
            self.assertEqual(call('trial'),1)
            with self.assertRaisesRegex(ValueError,'kb'):call('wrong')
            verify.return_value=None
            with self.assertRaisesRegex(ValueError,'未发送'):call('trial')
    def test_limits(self):
        g=svc.Recovery()
        for n in (1,2,3):
            g.failed(100*n)
            self.assertFalse(g.take(100*n+1))
            self.assertTrue(g.take(100*n+50))
            self.assertFalse(g.take(100*n+51))
        g.failed(390)
        self.assertTrue(g.blocked)
        g.reset();g.success(1);g.failed(305)
        self.assertFalse(g.blocked)
    def test_metrics(self):
        m=svc.Meter()
        m.record(True,.35);m.record(False,2)
        self.assertEqual(m.snapshot()[:3],(1,1,350))
        m.day='previous'
        self.assertEqual(m.snapshot()[:3],(0,0,None))
    def test_rewarm(self):
        app=NS(log=Mock(),ui_queue=queue.Queue())
        pool=d.Pool(app,NS(MODEL_ROOT=self.root,PERSONAL=False))
        pool.limits=lambda:0;pool.ram=999999
        rt=NS(spec=spec('ls_demo',port()))
        slot=d.Slot(pool,rt)
        pool.slots[slot.key]=slot
        slot.ready=True
        slot.load=Mock()
        pool.sweep()
        self.assertTrue(slot.recovery.due)
        slot.recovery.due=time.monotonic()-1
        pool.sweep()
        for _ in range(100):
            if slot.ready:break
            time.sleep(.02)
        self.assertTrue(slot.ready)
        self.assertEqual(slot.load.call_count,1)
        pool.dead.set()

import scenes,recognize as r
class SceneTests(unittest.TestCase):
    def setUp(self):
        self.data=dict(available=14000,ram=24000,cores=8,mode='cpu',profile='balanced',gpu=None,store=50000,runtime=50000,same=True,ready=set())
        self.app=NS(library=NS(entries={}),specs={},runtimes={},manager=NS(active=lambda rt:rt.state=='running'),_path_issues={})
    def test_catalog(self):
        for preset in scenes.PRESETS:
            roles=scenes.roles(preset,scenes.NAMES)
            for tier in range(3):
                rows=scenes.resolve(self.app,roles,tier,True)
                self.assertEqual(len(rows),len(roles))
                self.assertTrue(all(t['new'] and t['kind']==t['recipe']['kind'] for t in rows))
                self.assertGreater(scenes.budget(rows,self.data)['bytes'],0)
        self.assertNotIn('chat',scenes.roles('rp',()))
        self.assertNotIn('chat',scenes.roles('kb',()))
        self.assertEqual(scenes.roles('custom',{'rank','embed'}),['embed','rank'])
    def test_resource_guards(self):
        rows=scenes.resolve(self.app,['embed','rank'],0,True)
        plan=scenes.budget(rows,self.data)
        self.assertEqual(plan['extra'],64)
        self.assertFalse(plan['problem'])
        self.assertEqual(scenes.suggest(dict(self.data,cores='?'),[plan]*3),0)
        self.assertEqual(scenes.suggest(dict(self.data,available=3100),[plan]*3),0)
        self.assertTrue(scenes.budget(rows,dict(self.data,store=223))['problem'])
        self.assertTrue(scenes.budget(rows,dict(self.data,same=False,runtime=0))['problem'])
        self.assertTrue(scenes.budget([],self.data)['problem'])
    def test_live_precedence(self):
        import links
        for k in ('embedding',links.BIG):
            s=spec(k,8891);s.category=r.EMBED
            self.app.specs[k]=s
            self.app.runtimes[k]=NS(adopted=False,state='running' if k=='embedding' else 'stopped')
        selected=scenes.resolve(self.app,['embed'],2,True)
        self.assertEqual(selected[0]['key'],'embedding')
        self.assertEqual(scenes.budget(selected,self.data)['bytes'],0)
        self.assertTrue(scenes.resolve(self.app,['embed'],2,False)[0]['new'])
        self.app.runtimes['embedding'].adopted=True
        self.assertEqual(scenes.resolve(self.app,['embed'],2,True)[0]['key'],links.BIG)

import load_control as lc
class LoadTests(agent.Folder):
    def setUp(self):
        super().setUp()
        self.pool=d.Pool(NS(log=Mock(),ui_queue=queue.Queue()),NS(MODEL_ROOT=self.root,PERSONAL=False))
        self.policy=self.pool.policy
        self.policy.detected='fast'
        self.control=self.pool.control
        self.addCleanup(self.pool.dead.set)
    def test_hysteresis(self):
        for i in range(3):
            self.control.sample(8500,1600,2000,99,False,100+i)
        self.assertEqual(self.pool.capacity,1)
        self.control.sample(8200,1600,2300,5,False,115)
        self.assertEqual(self.pool.capacity,1)
        self.control.sample(8200,1600,2300,5,False,120)
        self.assertEqual(self.pool.capacity,3)
        self.control.sample(4000,1500,550,10,False,130)
        self.assertEqual(self.control.pressure,'显存紧张')
        self.control.sample(1550,1500,2000,10,False,131)
        self.assertEqual(self.control.pressure,'内存紧张')
        self.policy.save(profile='balanced')
        self.assertEqual(self.pool.capacity,2)
    def test_game_delay(self):
        self.policy.save(game='auto')
        self.control.sample(6000,1000,None,14,True,50)
        self.assertTrue(self.control.active)
        self.control.sample(6000,1000,None,14,False,60)
        self.assertTrue(self.control.active)
        self.control.sample(6000,1000,None,14,False,65)
        self.assertFalse(self.control.active)
        with self.assertRaises(ValueError):self.policy.save(games=['relative.exe'])
        with self.assertRaises(ValueError):self.policy.save(game='bad')
        self.assertEqual(d.Policy(self.root).data['game'],'auto')
    def test_game_pins(self):
        self.policy.save(game='on',minutes=30)
        pool=self.pool
        for key in ('ls_pin','ls_free'):
            slot=d.Slot(pool,NS(spec=spec(key,port())))
            pool.slots[key]=slot
            slot.ready=True;slot.alive=lambda:True;slot.last-=35
        self.policy.edit('ls_pin',mode='常驻')
        self.assertEqual(pool.capacity,2)
        self.assertEqual(d.idle_seconds(slot),30)
        slot.active=True
        self.assertEqual(pool.sweep(),0)
        slot.active=False
        self.assertEqual(pool.sweep(),1)
        self.assertTrue(pool.slots['ls_pin'].ready)
        self.policy.save(game='off')
        self.assertEqual(d.idle_seconds(slot),1800)
    def test_conflicting_instance(self):
        self.running.return_value=True
        em=self.plan().result['provider'][1]
        em['embedding_api_base']='http://localhost:8891/v1'
        self.doc['provider'].append(em)
        self.write()
        svc.protect_ports(self.models,[self.p])
        self.models['embedding']=('other',8891)
        with self.assertRaisesRegex(ValueError,'8891'):svc.protect_ports(self.models,[self.p])
        self.running.return_value=False
        svc.protect_ports(self.models,[self.p])
    def test_one_shot_restore(self):
        import gateway
        app=NS(library=NS(file=self.root/'library.json'),specs={},runtimes={},log=Mock(),_closing=False)
        for key in ('laya','unlisted','embedding'):
            s=spec(key,port())
            app.specs[key]=s
            app.runtimes[key]=NS(spec=s,state='stopped')
        app.manager=NS(pool=self.pool,busy=False,active=lambda rt:False,request=Mock())
        g=gateway.Gateway(app)
        g.restore(['laya','unlisted','embedding','embedding'])
        app.manager.request.assert_called_once_with(['laya','embedding'])
        self.assertFalse(g.enabled)

if __name__=='__main__':unittest.main()
