"""Offline release metadata, onboarding and opt-in Windows installer regression."""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import io,hashlib,subprocess,sys,tempfile,threading,unittest,os,time
import inventory,starter,updates
from app_version import VERSION,REPO

class Delivery(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()

    def test_origin(self):
        self.assertEqual(updates.repo_id('https://github.com/Example/LinShu.git'),'Example/LinShu')
        if REPO:self.assertEqual(updates.repo_id(REPO),REPO)
        self.assertEqual(len(updates.rank(VERSION)),4)
        for bad in ('http://github.com/user/proj','user/proj/extra','../test','bad:r/user'):
            with self.assertRaises(ValueError):updates.repo_id(bad)
        for bad in ('v1.00.0','2','v1.2.-1','v1.2.9-beta'):
            with self.assertRaises(ValueError):updates.version(bad)

    def test_beta_feed(self):
        repo='LiangYi0505/LinShu'
        def rel(tag,preview=True):
            name='LinShu-Setup-'+tag[1:]+'-x64.exe'
            return dict(tag_name=tag,prerelease=preview,assets=[dict(name=name,size=200,digest='sha256:'+'a'*64,
                browser_download_url='https://github.com/'+repo+'/releases/download/'+tag+'/'+name)])
        self.assertGreater(updates.rank('1.11.0-beta.10'),updates.rank('1.11.0-beta.9'))
        first=rel('v1.11.0-beta.1')
        second=rel('v1.11.0-beta.2')
        newest=rel('v1.11.0-beta.12')
        stable=rel('v1.11.0',False)
        later=rel('v1.11.1-beta.1')
        rows=[newest,dict(later,draft=True),second,first,dict(tag_name='v2.0.0-rc.1')]
        pick=lambda entries,v:updates.select_release(repo,entries,v)
        for old in ['1.11.0-beta.47', '1.11.0-beta.54']:
            self.assertEqual(pick(rows+[rel('v1.0.0',False)],old)['tag'], 'v1.0.0')
        self.assertIsNone(pick([rel('v1.0.0',False),newest], '1.0.0'))
        self.assertEqual(pick(rows,'1.11.0-beta.1')['tag'],newest['tag_name'])
        self.assertEqual(pick(rows+[stable],'1.11.0-beta.12')['tag'],stable['tag_name'])
        self.assertIsNone(pick([first],'1.11.0-beta.1'))
        self.assertIsNone(pick([later,stable],'1.11.0'))
        for entries in ([],[dict(later,draft=True)],[dict(tag_name='v8.0.0-beta.0')],[dict(second,assets=[])]):
            with self.assertRaises(ValueError):pick(entries,'1.11.0-beta.1')
        import json
        with patch.object(updates,'open_url',return_value=io.BytesIO(json.dumps([rel('v20000.0.0-beta.1')]).encode())) as request:
            self.assertIn('beta.1',updates.check(repo,'1.11.0-beta.1')['name'])
            request.assert_called_once_with('https://api.github.com/repos/LiangYi0505/LinShu/releases?per_page=100')

    def test_assets(self):
        pkg=b'MZ-test-data'
        sha=hashlib.sha256(pkg).hexdigest()
        tag='v20000.0.1'
        name='LinShu-Setup-'+tag[1:]+'-x64.exe'
        repo='Example/LinShu'
        asset=dict(name=name,browser_download_url='https://github.com/'+repo+'/releases/download/'+tag+'/'+name,
                   size=len(pkg),digest='sha256:'+sha)
        body=dict(tag_name=tag,assets=[asset])
        self.assertIsNone(updates.select_release(repo,[dict(tag_name='v'+VERSION)]))
        for value in [dict(body,prerelease=True),dict(body,draft=True),
                      dict(body,assets=[dict(asset,digest='')]),
                      dict(body,assets=[dict(asset,browser_download_url='https://example.org/'+name)])]:
            with self.assertRaises(ValueError):updates.stable(repo,value)
        info=updates.stable(repo,body)
        token=threading.Event()
        with patch.object(updates,'open_url',side_effect=lambda url:io.BytesIO(pkg)):
            path=updates.fetch(info,self.root,lambda n:None,token)
            with self.assertRaises(ValueError):
                updates.fetch(dict(info,sha='0'*64),self.root,lambda n:None,token)
            token.set()
            with self.assertRaises(InterruptedError):
                updates.fetch(info,self.root,lambda n:None,token)
        self.assertEqual(path.read_bytes(),pkg)
        self.assertEqual(list(self.root.iterdir()),[path])

    def test_portable_and_install(self):
        with patch.object(sys,'frozen',True,create=True),patch.object(sys,'executable',str(self.root/'林枢.exe')),patch.dict(os.environ,LOCALAPPDATA=str(self.root)):
            (self.root/'public.edition').touch()
            self.assertEqual(inventory.location(),(self.root/'LinShu',False))
            (self.root/'LinShu.install').touch()
            self.assertEqual(inventory.location(),(self.root/'Data',False))

    def test_pack(self):
        lib=NS(entries={})
        rows=starter.plan(lib,{})
        self.assertTrue(len(rows)==3 and all(i['new'] for i in rows))
        specs={}
        for i,(kind,title,repo,original,desc) in enumerate(starter.PACK):
            specs[original]=NS(key=original,port=9987+i,command=['engine'],name=title,
                final_category=lambda k=kind:k,base_url=lambda n=i:'http://127.0.0.1:'+str(9987+n))
        rows=starter.plan(lib,specs)
        self.assertTrue(all(i['valid'] for i in rows))
        self.assertTrue(all(i['new'] for i in starter.plan(lib,specs,False)))
        self.assertTrue(starter.plan(lib,specs,issues={'laya'})[2]['new'])
        self.assertTrue(starter.connection(rows[0])['base'].endswith('/v1'))
        self.assertFalse(starter.connection(rows[1])['base'].endswith('/v1'))
        self.assertIn('/v1/rerank',starter.text_for(rows[1]))
        self.assertIn('/v1/systemone',starter.text_for(rows[2]))
        self.assertEqual(starter.CATALOG['Johnson8187/Chinese-Emotion-Small']['runtime'],'emotion')

def installer():
    dist=Path(__file__).resolve().parents[1]/'dist'
    setup=dist/('LinShu-Setup-'+VERSION+'-x64.exe')
    expected=hashlib.sha256((dist/'林枢·松间.exe').read_bytes()).digest()
    assert os.name=='nt' and setup.is_file()
    with tempfile.TemporaryDirectory(prefix='LinShu-test-') as tmp:
        base=Path(tmp).resolve()
        folder=base/'空库 安装'
        def run(exe,args,end,ok=True):
            cmd=subprocess.list2cmdline([str(exe),'/S',*args])+end
            p=subprocess.run(cmd,executable=str(exe),timeout=100,cwd=base,creationflags=subprocess.CREATE_NO_WINDOW)
            assert (p.returncode==0)==ok,(cmd,p.returncode)
        def install(update=False,ok=True):
            run(setup,['/SANDBOX']+(['/UPDATE'] if update else []),' /D='+str(folder),ok)
            if ok:
                assert marker.read_text()=='LinShu:'+('.'.join(map(str,updates.rank(VERSION))))
                assert hashlib.sha256(main.read_bytes()).digest()==expected
                assert (folder/'icon.ico').is_file() and (folder/'icon.png').is_file()
        marker=folder/'LinShu.install'
        main=folder/'林枢.exe'
        remove=folder/'卸载林枢.exe'
        folder.mkdir()
        keep=folder/'do-not-replace'
        keep.write_bytes(b'keep')
        install(ok=False)
        assert keep.read_bytes()==b'keep' and not main.exists()
        keep.unlink()
        install()
        note=folder/'Data'/'model-config.json'
        note.write_bytes(b'{"port":9444}')
        marker.write_text('LinShu:65535.0.0')
        install(update=True,ok=False)
        for future in ('1.0.1.65535', '1.11.0.55', '1.11.0.65535'):
            if tuple(map(int, future.split('.'))) > updates.rank(VERSION):
                marker.write_text('LinShu:'+future)
                install(update=True,ok=False)
                assert note.read_bytes()==b'{"port":9444}'
        marker.write_text('LinShu:1.11.0.47')
        install(update=True)
        marker.write_text('LinShu:1.11.0.54')
        main.write_bytes(b'previous test binary')
        install(update=True)
        prev=folder/'Rollback'/'林枢.previous.exe'
        assert prev.read_bytes()==b'previous test binary'
        assert note.read_bytes()==b'{"port":9444}'
        run(remove,[],'')
        for i in range(500):
            if not remove.exists() and not main.exists():break
            time.sleep(0.05)
        time.sleep(0.25)
        assert not main.exists() and not remove.exists() and prev.is_file() and note.is_file()
        install()
        assert note.read_bytes()==b'{"port":9444}'
        print('PASS: nonempty folder protection, setup, reject downgrade, update, rollback copy, uninstall, reinstall, Data preserved')

if __name__=='__main__':
    if '--installer' in sys.argv:installer()
    else:unittest.main()
