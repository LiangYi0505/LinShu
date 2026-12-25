"""Offline integration fixtures, no QQ client, network or real service starts."""
import json,hashlib,tempfile,threading,unittest,zipfile
from pathlib import Path
from unittest.mock import Mock,patch
from types import SimpleNamespace as NS
import components as c,component_sources as sources,links,log_views
from ai_model_center import ModelSpec

def fixture(version='2.4.2'):
    files={'node.exe':b'not executable','index.mjs':b'test fixture','native/core.node':b'native',
           'client/index.html':b'client','EULA.md':b'fixture terms','PRIVACY.md':b'fixture only',
           'package.json':json.dumps(dict(name='@snowluma/runtime',main='index.mjs',version=version)).encode(),
           'release.json':json.dumps(dict(version=version,target='win32-x64')).encode()}
    return files,{version:{n:[len(b),hashlib.sha256(b).hexdigest()] for n,b in files.items()}}

class Source(unittest.TestCase):
    def test_manifest(self):
        self.assertEqual(set(c.VERSIONS),set(c.pins()))
        self.assertTrue({'2.4.3','2.4.2','2.3.2'}<=set(c.VERSIONS))
        self.assertGreater(c.version_order('2.4.10'),c.version_order('2.4.3'))
        self.assertEqual(len(c.pins()['2.4.3']),71)
        for v,files in c.pins().items():
            self.assertIn(v,c.VERSIONS)
            self.assertTrue({'node.exe','index.mjs','EULA.md','PRIVACY.md','package.json','release.json'}<=set(files))
            self.assertFalse(any(n.startswith(('config/','logs/','data/')) or n.endswith('.bat') for n in files))
    def test_baidu(self):
        url='https://pan.baidu.com/s/demo'
        self.assertEqual(sources.baidu('链接：'+url+' 提取码：abcd'),(url+'?pwd=abcd','abcd'))
        self.assertEqual(sources.baidu(url),(url,''))
        for bad in ('http://pan.baidu.com/s/1','https://pan.baidu.com.example.net/s/1',url+'/other',url+'?pwd=abc',url+'?pwd=abcd 提取码: xxxx'):
            with self.assertRaises(ValueError):sources.baidu(bad)
    def test_quark(self):
        url='https://pan.quark.cn/s/demo123?pwd=Ab12'
        self.assertEqual(sources.quark(r'https\://pan.quark.cn/s/demo123?pwd=Ab12'),(url,'Ab12'))
        self.assertEqual(sources.quark('夸克分享：'+url+' 提取码：Ab12'),(url,'Ab12'))
        for bad in ('https://pan.quark.cn.evil/s/demo','https://pan.baidu.com/s/demo','https://pan.quark.cn/s/demo?pwd=abc'):
            with self.assertRaises(ValueError):sources.quark(bad)
    def test_dynamic_share_channels(self):
        with tempfile.TemporaryDirectory() as d:
            s=sources.Sources(d)
            item=s.add_channel('阿里云盘','www.alipan.com')
            self.assertEqual(item.host,'www.alipan.com')
            url='https://www.alipan.com/s/AbCd12?pwd=Xy12'
            self.assertEqual(sources.share_link(url,item.id,s.shares),(url,'Xy12'))
            s.configure(url,item.id)
            again=sources.Sources(d)
            self.assertEqual(again.get(item.id),(url,'Xy12'))
            self.assertEqual(again.get('baidu'),('',''))
            for host in ('http://evil.com','evil.com/path','localhost:8080','*.example.com','pan.quark.cn'):
                with self.assertRaises(ValueError):again.add_channel('坏渠道',host)
            body=json.loads(again.channels_path.read_text(encoding='utf-8'))
            self.assertEqual(body['channels'],[{'id':item.id,'label':'阿里云盘','host':'www.alipan.com'}])
    def test_settings(self):
        with tempfile.TemporaryDirectory() as d:
            s=sources.Sources(d);other=sources.Sources(d)
            s.configure('https://pan.baidu.com/s/demo?pwd=abcd')
            with self.assertRaises(ValueError):other.configure('')
            self.assertEqual(sources.Sources(d).code,'abcd')
            s.configure('https://pan.quark.cn/s/demo123?pwd=Ab12','quark')
            check=sources.Sources(d)
            self.assertEqual(check.code,'abcd')
            self.assertEqual(check.get('quark'),('https://pan.quark.cn/s/demo123?pwd=Ab12','Ab12'))
            self.assertEqual(json.loads(check.raw),{'schema':2,'shares':{'baidu':'https://pan.baidu.com/s/demo?pwd=abcd','quark':'https://pan.quark.cn/s/demo123?pwd=Ab12'}})
            check.configure('','quark')
            self.assertTrue(check.url)
            s=sources.Sources(d)
            s.configure('')
            self.assertEqual(sources.Sources(d).url,'')
            inbox=sources.inbox(d,True)
            (inbox/'incomplete.zip.part').write_bytes(b'bytes')
            z=inbox/'package.zip';z.write_bytes(b'zip')
            self.assertEqual(list(sources.arrivals(d)),[z])

class Install(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve()
        self.data=self.root/'Data';self.data.mkdir()
        self.store=c.Store(self.data)
        self.base=self.root/'Components';self.base.mkdir()
        self.folder=self.base/'SnowLuma/2.4.2'
        self.bind=lambda port:(port!=5101,'')
        self.token = threading.Event()
        self.files,pins=fixture()
        pin=patch.object(c,'pins',return_value=pins);pin.start();self.addCleanup(pin.stop)
        self.path=self.root/'snow.zip'
        self.write()
    def write(self,extra=None):
        with zipfile.ZipFile(self.path,'w',compression=zipfile.ZIP_DEFLATED) as z:
            for n,b in self.files.items():z.writestr('包/app/'+n,b)
            for n,b in {'data/account.db':b'never copy','config/password.json':b'demo','launcher.bat':b'never execute'}.items():
                z.writestr('包/app/'+n,b)
            if extra:z.writestr(extra,b'bad')
    def info(self):return c.inspect(self.path,self.token,Mock())
    def install(self,preview=None,accepted=True):
        return self.store.install(preview or self.info(),self.base,5102,{},9820,self.bind,self.token,Mock(),accepted=accepted)
    def test_preview_keeps_disk_clean(self):
        self.base.rmdir()
        folder,port=self.store.plan(self.info(),self.base,{},9820,self.bind)
        self.assertEqual((folder,port),(self.folder,5102))
        self.assertFalse(self.base.exists())
        self.install()
        self.assertTrue(self.folder.is_dir())
    def test_success(self):
        with patch('subprocess.Popen') as launch:
            k=self.install()
            launch.assert_not_called()
        loaded=c.Store(self.data)
        self.assertFalse(loaded.error)
        s=loaded.specs(ModelSpec)[k]
        self.assertEqual(s.port,5102)
        self.assertTrue(s.is_bridge)
        self.assertEqual(links.validate(s,{k:s}),'')
        self.assertEqual(log_views.channel(k,s),log_views.SNOW)
        self.assertFalse((self.data/'manager_config.json').exists())
        self.assertEqual(c.verify(s,self.token)['version'],'2.4.2')
        self.assertEqual({q.relative_to(self.folder).as_posix() for q in self.folder.rglob('*') if q.is_file()},set(self.files)|{'config/runtime.json'})
        self.assertNotIn('never copy',loaded.path.read_text())
        with self.assertRaises(ValueError):self.install()
        (self.folder/'index.mjs').write_bytes(b'changed')
        with self.assertRaises(ValueError):c.verify(s,self.token)
    def test_folder(self):
        src=self.root/'dir'
        for name,b in self.files.items():
            f=src/'app'/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(b)
        info=c.inspect(src,self.token,Mock())
        self.assertEqual(info['count'],len(self.files))
        with self.assertRaises(ValueError):self.store.plan(info,self.base,{'old':NS(group='snowluma',cwd=str(src/'app'),port=5100)},9820,self.bind)
        self.install(info)
    def test_cancel(self):
        info=self.info();self.token.set()
        with self.assertRaises(InterruptedError):self.install(info)
        self.assertFalse(self.folder.exists())
    def test_decline(self):
        with self.assertRaises(ValueError):self.install(accepted=False)
        self.assertFalse(self.store.path.exists())
    def test_zip(self):
        for name in ('../../untrusted','包/app/NODE.exe','con','bad:ads'):
            self.write(name)
            with self.assertRaises(ValueError):self.info()
        self.files.pop('node.exe');self.write()
        with self.assertRaises(ValueError):self.info()
    def test_tamper(self):
        info=self.info();self.files['index.mjs']=b'broken';self.write()
        with self.assertRaises(ValueError):self.install(info)
        self.assertFalse(self.folder.exists())
        self.assertFalse(self.store.path.exists())
    def test_conflict(self):
        info=self.info();self.bind=lambda port:(True,'')
        with self.assertRaises(ValueError):self.install(info)
        self.store.path.write_bytes(b'other')
        with self.assertRaises(ValueError):self.install(info)
        self.assertEqual(self.store.path.read_bytes(),b'other')
    def test_failed_commit(self):
        real=c.downloads.atomic
        def fail(p,b):
            if p==self.store.path:raise PermissionError()
            return real(p,b)
        with patch.object(c.downloads,'atomic',side_effect=fail):
            with self.assertRaises(PermissionError):self.install()
        self.assertFalse(self.folder.exists())
        self.assertFalse(list(self.folder.parent.iterdir()))
        self.assertFalse(self.store.path.exists())
    def test_243_coexists(self):
        self.install()
        original=(self.folder/'package.json').read_bytes()
        self.files,manifest=fixture('2.4.3')
        self.write()
        with patch.object(c,'pins',return_value=manifest):
            info=self.info()
            old=self.store.specs(ModelSpec)
            folder,port=self.store.plan(info,self.base,old,9820,self.bind)
            self.assertEqual(port,5103)
            self.assertEqual(folder.name,'2.4.3')
            with patch('subprocess.Popen') as run:
                k=self.store.install(info,self.base,port,old,9820,self.bind,self.token,Mock(),accepted=True)
                run.assert_not_called()
            specs=c.Store(self.data).specs(ModelSpec)
            self.assertEqual(len(specs),2)
            self.assertEqual(c.verify(specs[k],self.token)['version'],'2.4.3')
            self.assertEqual(log_views.channel(k,specs[k]),log_views.SNOW)
            self.assertEqual(links.validate(specs[k],specs),'')
            self.assertEqual((self.folder/'package.json').read_bytes(),original)
    def test_newer_unlisted(self):
        self.files,_=fixture('2.99.99');self.write()
        with self.assertRaisesRegex(ValueError,'2.99.99.*2.4.3'):self.info()
        self.assertFalse(self.store.path.exists())
    def test_lite(self):
        self.files.pop('node.exe');self.write()
        with self.assertRaisesRegex(ValueError,'Lite'):self.info()
    def test_no_overwrite(self):
        self.folder.mkdir(parents=True)
        marker=self.folder/'marker';marker.write_text('keep')
        with self.assertRaises(ValueError):self.install()
        self.assertEqual(marker.read_text(),'keep')

    def test_managed_port(self):
        k=self.install()
        specs=self.store.specs(ModelSpec)
        path=self.folder/'config/runtime.json'
        doc=json.loads(path.read_bytes())
        doc['extra']='preserve'
        path.write_text(json.dumps(doc))
        for port in [5100,5201,5101,5111]:
            with self.assertRaises(ValueError):
                self.store.change_port(specs[k],port,specs,5111,self.bind)
        previous=path.read_bytes()
        atomic=c.downloads.atomic
        def fail(p,b):
            if p==self.store.path:raise OSError('write failed')
            atomic(p,b)
        with patch.object(c.downloads,'atomic',side_effect=fail):
            with self.assertRaises(OSError):
                self.store.change_port(specs[k],5107,specs,9820,self.bind)
        self.assertEqual(previous,path.read_bytes())
        self.store.change_port(specs[k],5107,specs,9820,self.bind)
        new=c.Store(self.data).specs(ModelSpec)[k]
        self.assertEqual(new.port,5107)
        self.assertEqual(c.verify(new,self.token)['version'],'2.4.2')
        self.assertEqual(json.loads(path.read_bytes())['extra'],'preserve')


class WebUI(unittest.TestCase):
    def setUp(self):
        import component_panel as panel
        self.panel=panel
        self.page=Mock(alive=True,web_timer=None)
        self.page.app.manager.busy=False
        self.page.app.manager.pending=set()
        self.page.app.manager.active.side_effect=lambda rt:rt.state=='running'
        self.page.app.specs={}
        self.page.app.runtimes={}
        for v,k,port in [('2.3.2','snowluma',5099),('2.4.2',links.BR,5100),('2.4.3',c.key('2.4.3'),5101)]:
            s=c.make_spec(v,Path('C:/mock')/v,port,ModelSpec)
            s.key=k
            self.page.app.specs[k]=s
            self.page.app.runtimes[k]=NS(spec=s,state='stopped',adopted=False,proc=Mock())
        launch=patch('browser_links.webbrowser.open',return_value=True)
        self.open=launch.start()
        self.addCleanup(launch.stop)

    def test_unrelated_port(self):
        for k,rt in self.page.app.runtimes.items():
            rt.state='running'
            with patch('managed.local_listener',return_value=False):
                self.panel.Center.open_web(self.page,k)
            self.open.assert_not_called()
        self.page.app.start_model.assert_not_called()

    def test_all_versions(self):
        with patch('managed.local_listener',return_value=True):
            for k,rt in self.page.app.runtimes.items():
                rt.state='running'
                self.panel.Center.open_web(self.page,k)
                self.open.assert_called_once_with(rt.spec.base_url())
                self.open.reset_mock()
        self.page.app.start_model.assert_not_called()

    def test_decline_or_wait(self):
        k=links.BR
        with patch('component_panel.messagebox.askyesno',return_value=False):
            self.panel.Center.open_web(self.page,k)
        self.page.app.start_model.assert_not_called()
        self.open.assert_not_called()
        self.page.app.runtimes[c.key('2.4.3')].state='running'
        self.page.app.start_model.return_value=False
        self.panel.Center.open_web(self.page,k)
        self.page.after.assert_not_called()
        def start(k):
            self.page.app.manager.pending.add(k)
            return True
        self.page.app.start_model.side_effect=start
        self.panel.Center.open_web(self.page,k)
        self.open.assert_not_called()
        self.page.app.runtimes[k].state='running'
        self.page.app.manager.pending.clear()
        with patch('managed.local_listener',return_value=True):
            self.page.after.call_args.args[1]()
        self.open.assert_called_once_with(self.page.app.specs[k].base_url())

