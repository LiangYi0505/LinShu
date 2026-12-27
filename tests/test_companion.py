"""Offline companion wizard tests. Only temporary instances and a loopback test server."""
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

import companion as co
import companion_install as ci

P=co.PLUGINS


def instance(root,**extra):
    path=root/'core/data/cmd_config.json'
    (path.parent/'config').mkdir(parents=True)
    (path.parent.parent/'pyproject.toml').write_text('version = "4.30.5"')
    doc=dict(config_version=6,provider=[],provider_settings={},platform=[])
    doc.update(extra)
    path.write_bytes(co.ab.encode(doc))
    return path.resolve()


def put(path,p,folder=None,version=None):
    base=path.parent/'plugins'/(folder or p.name)
    base.mkdir(parents=True)
    (base/'metadata.yaml').write_text(f'name: {p.name}\nrepo: {p.repo}\nversion: "v{version or p.version}"\n')
    (base/'main.py').touch()
    return base


class Setup(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.a=instance(self.root/'first')
        self.b=instance(self.root/'second')
        self.running=self.enterContext(patch.object(co.ab,'running',return_value=False))
        self.report=co.inspect(self.a)

    def test_instances(self):
        put(self.b,P[0])
        with patch.object(co.ab,'discover',return_value=[self.a,self.b]),patch.object(co.ab,'read',side_effect=AssertionError):
            choices,target=co.candidates(None,[],self.root/'cache')
            self.assertEqual(list(choices),[self.a,self.b])
            self.assertIsNone(target)
            self.assertEqual(co.candidates(None,[],self.root/'cache',self.b.parent)[1],self.b)
        self.assertTrue(co.inspect(self.a).states[0].missing)
        self.assertFalse(co.inspect(self.b).states[0].missing)

    def test_manifest(self):
        for p in P:
            self.assertRegex(p.archive,r'^https://codeload\.github\.com/[\w-]+/'+p.name+'/zip/[a-f0-9]{40}$')
            self.assertTrue(p.supported('v4.30.5'))
        self.assertEqual(self.report.plan(co.BASIC),P[:2])
        self.assertFalse(replace(self.report,version='').plan(co.BASIC))
        self.assertFalse(replace(self.report,port=8080,tls=True).automatic)
        self.assertFalse(replace(self.report,port=8080,version='v4.29.1').automatic)

    def test_capabilities(self):
        c=instance(self.root/'third',provider=[dict(id='chat',provider_source_id='a'),dict(id='r',provider_type='rerank',enable=False),
            dict(id='vec',provider_type='embedding',source_id='off')],provider_sources=[
                dict(id='a',provider_type='chat_completion',key='not-in-output'),dict(id='off',enable=False)],
            platform=[dict(type='aiocqhttp',enable=True)])
        report=co.inspect(c)
        self.assertNotIn('not-in-output',repr(report))
        self.assertTrue(report.qq)
        self.assertEqual(report.models,{'chat_completion'})

    def test_older_duplicate_and_incomplete(self):
        put(self.a,P[0],version='7.4.0')
        self.assertTrue(co.inspect(self.a).states[0].older)
        put(self.a,P[0],'other')
        put(self.a,P[1]).joinpath('main.py').unlink()
        (self.a.parent/'plugins'/P[2].name).mkdir()
        report=co.inspect(self.a)
        self.assertEqual(report.plan(co.BY_NAME),P[3:])
        self.assertEqual([s.status for s in report.states[:3]],['存在多份','缺少入口','目录待检查'])

    def test_disabled_not_missing(self):
        put(self.a,P[0])
        s=co.local_plugins(self.a,{'disabled_plugins':[P[0].name]})[0]
        self.assertEqual(s.status,'配置已禁用')
        self.assertFalse(s.missing)

    def test_recovery(self):
        cfg=ci.config(self.a,P[0].name)
        cfg.write_bytes(b'{"x":1}')
        other=cfg.parent/'other.json'
        other.write_bytes(b'{}')
        before=self.a.read_bytes()
        self.assertEqual(ci.snapshot(self.report),1)
        self.assertEqual(ci.backups(self.report),[])
        cfg.write_bytes(b'{"x":2}')
        row,=ci.backups(self.report)
        shutil.copytree(ci.history(self.a),ci.history(self.b))
        ci.config(self.b,P[0].name).write_bytes(cfg.read_bytes())
        self.assertEqual(ci.backups(co.inspect(self.b)),[])
        with self.assertRaises(ValueError):ci.restore(co.inspect(self.b),row)
        self.running.return_value=True
        with self.assertRaises(ValueError):ci.restore(self.report,row)
        self.running.return_value=False
        ci.restore(self.report,row)
        self.assertEqual(cfg.read_bytes(),b'{"x":1}')
        self.assertEqual(self.a.read_bytes(),before)
        self.assertEqual(other.read_bytes(),b'{}')
        self.assertEqual(len(ci.backups(self.report)),1)

    def test_tamper(self):
        cfg=ci.config(self.a,P[2].name)
        cfg.write_bytes(b'{}')
        ci.snapshot(self.report)
        cfg.write_bytes(b'{"n":1}')
        row,=ci.backups(self.report)
        (ci.history(self.a)/row[0]/(row[1]+'.bak')).write_bytes(b'{"n":3}')
        with self.assertRaises(ValueError):ci.restore(self.report,row)
        self.assertEqual(cfg.read_bytes(),b'{"n":1}')

    def server(self):
        case=self
        self.posts=[]
        self.requests=[]
        self.rows=[]
        self.status=200
        self.cancel=threading.Event()
        self.fail=False
        self.pause=False
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def reply(self,data,status=200):
                case.requests.append(self.path)
                self.send_response(status if self.headers.get('X-API-Key')== (None if self.path=='/api/stat/versions' else 'temporary') else 403)
                self.end_headers()
                self.wfile.write(co.ab.encode({'status':'ok','data':data}))
            def do_GET(self):
                self.reply(case.rows,case.status)
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                case.posts.append(data)
                if case.fail:return self.reply(None,500)
                p=next(p for p in P if data['repository']==p.repo)
                put(case.a,p)
                case.rows.append(dict(name=p.name,version=p.version,activated=True,failed=False))
                if case.pause:case.cancel.set()
                self.reply({})
        server=HTTPServer((ci.svc.eng.HOST,0),Handler)
        self.addCleanup(server.server_close)
        thread=threading.Thread(target=server.serve_forever,args=(.03,),daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.running.return_value=True
        self.enterContext(patch.object(ci.svc,'dashboard',return_value=server.server_port))
        self.owner=self.enterContext(patch.object(ci.svc,'owner',return_value=123))
        self.report=co.inspect(self.a)

    def deploy(self,plan):
        return ci.run(self.report,'temporary',plan,self.cancel,lambda msg:None)

    def test_install_only_missing_selected(self):
        put(self.a,P[0],version='7.4.0')
        self.server()
        self.rows.append(dict(name=P[0].name,version='7.4.0',activated=False))
        states,msg=self.deploy(self.report.plan(co.BASIC))
        self.assertEqual(self.posts,[{'repository':P[1].repo,'download_url':P[1].archive}])
        self.assertEqual(self.requests.count('/api/v1/plugins/install/github'),1)
        self.assertEqual([s.status for s in states],['未启用','已启用','未安装','未安装'])
        self.assertFalse((self.b.parent/'plugins').exists())
        self.assertNotIn('temporary',msg)

    def test_changed_after_preview(self):
        self.server()
        put(self.a,P[0])
        with self.assertRaises(ValueError):self.deploy(P[:1])
        self.assertFalse(self.posts)

    def test_live_probe(self):
        self.server()
        self.rows={'astrbot_version':'4.30.5'}
        self.assertIn('HTTP 200',co.probe(self.report)[0])
        self.assertEqual(self.requests,['/api/stat/versions'])
        self.rows={'astrbot_version':'4.30.0'}
        with self.assertRaisesRegex(ValueError,'不一致'):co.probe(self.report)

    def test_bridge_and_ports(self):
        from types import SimpleNamespace as NS
        doc=dict(platform=[dict(type='aiocqhttp',enable=True,ws_reverse_port='6199')],provider_settings={},
                 provider=[dict(id='model',provider_type='embedding',embedding_api_base='http://localhost:8891/v1')])
        addr=NS(ip='localhost',port=6199)
        tcp=[NS(pid=8,status='LISTEN',laddr=addr),NS(pid=9,status='ESTABLISHED',laddr=addr)]
        lines=co.listener_summary(doc,8,tcp)
        self.assertIn('等待桥接',lines[0])
        self.assertIn('8891：未监听',lines[1])
        tcp.append(NS(pid=8,status='ESTABLISHED',laddr=addr))
        self.assertIn('有连接',co.listener_summary(doc,8,tcp)[0])

    def test_wrong_peer(self):
        self.server()
        self.owner.side_effect=[123,124]
        with self.assertRaisesRegex(ValueError,'未发送'):self.deploy(P[:1])
        self.assertFalse(self.requests)

    def test_permission_or_redirect(self):
        self.server()
        for code in (403,302):
            self.status=code
            with self.assertRaises(ValueError):self.deploy(P[:1])
        self.assertEqual(len(self.requests),2)
        self.assertFalse(self.posts)

    def test_cancel_remaining(self):
        self.server()
        self.pause=True
        self.deploy(P)
        self.assertEqual(len(self.posts),1)

    def test_failed_post_not_retried(self):
        self.server()
        self.fail=True
        with self.assertRaisesRegex(ValueError,'已完成 0'):self.deploy(P)
        self.assertEqual(len(self.posts),1)

    def test_verify_only(self):
        put(self.a,P[0])
        self.server()
        self.rows.append(dict(name=P[0].name,version=P[0].version,activated=True,failed=True))
        self.assertEqual(self.deploy(())[0][0].status,'加载失败')
        self.assertFalse(self.posts)

