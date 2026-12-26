"""Offline regression checks for existing installations and bot onboarding."""
import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch

import ai_model_center as ui
import components as cm
import component_panel
import engines
import links
import recognize as r
import starter


class Feedback(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.lib=NS(entries={},store=self.root)
        self.stop=threading.Event()

    def spec(self,key,kind):
        return NS(name=key,port=8891 if kind==r.EMBED else 8890,command=['engine'],final_category=lambda:kind)

    def test_old_pair_never_downloads(self):
        specs={'embedding':self.spec('embedding',r.EMBED),'reranker':self.spec('reranker',r.RANK)}
        rows=starter.plan(self.lib,specs)[:2]
        self.assertEqual([t['key'] for t in rows],list(specs))
        with patch.object(engines,'fetch') as fetch:
            self.assertEqual(starter.deploy(self.lib,specs,None,rows,self.stop,Mock()),[])
            fetch.assert_not_called()

    def test_only_missing_reranker(self):
        rows=starter.plan(self.lib,{'embedding':self.spec('embedding',r.EMBED)})[:2]
        self.assertEqual([t['kind'] for t in rows if t['new']],[r.RANK])
        self.assertTrue(rows[0]['valid'])
        self.assertFalse(rows[0]['new'])

    def test_manual_gguf_no_repo(self):
        self.lib.entries['custom']=dict(kind=r.EMBED,engine='gguf',path=str(self.root/'my.gguf'))
        s=self.spec('custom',r.EMBED)
        s.command=[]
        row=starter.plan(self.lib,{'custom':s})[0]
        self.assertEqual(row['key'],'custom')
        self.assertFalse(row['new'])
        self.assertFalse(row['valid'])

    def test_running_beats_inactive_and_broken(self):
        specs={k:self.spec(k,r.EMBED) for k in ('embedding',links.BIG)}
        self.assertEqual(starter.plan(self.lib,specs,active={'embedding'})[0]['key'],'embedding')
        self.assertEqual(starter.plan(self.lib,specs,issues={'embedding'},active={'embedding'})[0]['key'],links.BIG)

    def local_row(self):
        f=self.root/'Chinese'/'existing.gguf'
        f.parent.mkdir()
        f.write_bytes(b'fixture')
        row=starter.plan(self.lib,{})[0]
        row['recipe']=dict(row['recipe'],files=[dict(name=f.name,size=f.stat().st_size,
            sha256=hashlib.sha256(f.read_bytes()).hexdigest())])
        starter.reuse_files(self.root,[row])
        self.assertFalse(row['new'])
        self.assertEqual(row['local'],f)
        self.lib.preview=Mock(return_value=([{'engine':'gguf'}],None,[]))
        self.lib.install=Mock(return_value=[])
        return row

    def test_raw_file_verified_and_reused(self):
        row=self.local_row()
        starter.deploy(self.lib,{},None,[row],self.stop,Mock())
        self.assertEqual(self.lib.preview.call_args.args[0],[row['local']])
        self.assertFalse(self.lib.install.call_args.args[0][0]['copy'])

    def test_mismatched_local_no_download(self):
        row=self.local_row()
        row['local'].write_bytes(b'changed')
        events=starter.deploy(self.lib,{},None,[row],self.stop,Mock())
        self.assertFalse(events[0][0])
        self.lib.preview.assert_not_called()
        self.lib.install.assert_not_called()
        self.assertEqual(row['local'].read_bytes(),b'changed')

    def test_download_already_pending(self):
        rows=starter.plan(self.lib,{})
        active=starter.downloads.identity(rows[0]['recipe'])
        app=NS(manager=NS(busy=False),transfers=NS(snapshots=lambda:[dict(ref=active,state='下载中')]),toast=Mock())
        page=NS(app=app,busy=False,run=Mock())
        wiz=NS(p=page,rows=rows,refresh=Mock(),agent=NS(selected='test'))
        starter.Wizard.begin(wiz,pair_only=True)
        app.toast.assert_called_once()
        page.run.assert_not_called()

    def folder(self,name):
        path=self.root/name/'app'
        (path/'config').mkdir(parents=True)
        (path/'package.json').write_text(json.dumps(dict(name='@snowluma/runtime',version='2.4.2',main='index.mjs')))
        (path/'node.exe').write_bytes(b'fixture')
        (path/'index.mjs').touch()
        (path/'config/runtime.json').write_text(json.dumps(dict(webuiPort=5099,webuiHost=engines.HOST)))
        return path

    def test_existing_block_copy_and_no_launch(self):
        path=self.folder('SnowLuma2.4.2')
        base=self.root/'Components'
        before={p:p.read_bytes() for p in path.rglob('*') if p.is_file()}
        with patch('subprocess.Popen') as launch:
            self.assertEqual(cm.discover(self.root,base,{}),{path:'2.4.2'})
            with self.assertRaisesRegex(ValueError,'已有同版本'):
                cm.Store(self.root).plan(dict(version='2.4.2',path=self.root/'x.zip'),base,{},9820,Mock())
            self.assertFalse(base.exists())
            launch.assert_not_called()
        self.assertEqual(before,{p:p.read_bytes() for p in path.rglob('*') if p.is_file()})

    def test_external_directory_persisted_once(self):
        path=self.folder('custom')
        cm.remember(self.root,path)
        cm.remember(self.root,path)
        self.assertEqual(cm.remembered(self.root),[path])
        self.assertEqual(cm.discover(self.root,self.root/'Components',{}),{path:'2.4.2'})
        spec=NS(group='snowluma',cwd=str(path))
        self.assertFalse(cm.discover(self.root,self.root/'Components',{'old':spec}))

    def test_only_open_matching_instance(self):
        path=self.folder('custom')
        host=Mock()
        host.pid_listening_on.return_value=12
        proc=host.psutil.Process.return_value
        proc.cmdline.return_value=['node.exe','index.mjs']
        proc.cwd.return_value=str(path)
        proc.exe.return_value=str(self.root/'other/node.exe')
        with self.assertRaises(ValueError):cm.external_url(path,host)
        proc.exe.return_value=str(path/'node.exe')
        self.assertEqual(cm.external_url(path,host),f'http://{engines.HOST}:5099/')

    def test_select_installed_folder_does_not_import(self):
        path=self.folder('custom')
        page=Mock()
        with patch.object(cm,'inspect') as inspect:
            component_panel.Center.inspect(page,path.parent)
            work=page.job.call_args.args[1]
            self.assertEqual(work(self.stop,Mock())['existing'],path)
            inspect.assert_not_called()

    def test_window_default_and_exit(self):
        self.assertFalse(ui.exit_on_close(self.root))
        cfg=self.root/'linshu_window.json'
        cfg.write_text('{"exit_on_close":"false"}')
        self.assertFalse(ui.exit_on_close(self.root))
        app=Mock(exit_on_close=False,tray_ready=True)
        ui.App._on_close(app)
        app.withdraw.assert_called_once()
        app._quit_app.assert_not_called()
        page=NS(app=app,canvas=Mock())
        with patch.object(ui,'MODEL_ROOT',str(self.root)):
            ui.SettingsPage.set_close(page,True)
            self.assertTrue(ui.exit_on_close(self.root))
            ui.App._on_close(app)
            app._quit_app.assert_called_once()
            with patch.object(ui.downloads,'atomic',side_effect=OSError):
                ui.SettingsPage.set_close(page,False)
            self.assertTrue(app.exit_on_close and ui.exit_on_close(self.root))


if __name__=='__main__':unittest.main()
