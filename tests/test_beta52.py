"""Offline coverage for single-provider setup and content-based reuse."""
from pathlib import Path
from types import SimpleNamespace as NS
import hashlib,tempfile,threading,unittest
from unittest.mock import Mock,patch
import test_agent,agent_service as svc,agent_panel,gateway,astrbot_link as ab
import local_resources as local,starter,scenes,task_center,model_picker,engines
import test_model_picker,inventory


class SingleProvider(test_agent.Folder):
    def test_light_profile_retains_other_providers_and_undo(self):
        original=self.plan()
        self.doc['provider'].append(original.result['provider'][-1])
        self.write()
        change=ab.plan(self.p,9820,dict(embedding=self.models['embedding']),1024)
        self.assertEqual(len(change.actions),1)
        self.assertTrue(ab.apply(change))
        after=ab.read(self.p)[1]
        self.assertEqual(after['provider'][:2],self.doc['provider'])
        self.assertEqual(after['knowledge'],self.doc['knowledge'])
        row=svc.profile(change,['model'],9820)
        self.assertTrue(svc.valid_profile(row))
        self.assertIn('匹配',svc.binding(self.p,9820,row['models'],row))
        self.assertTrue(ab.restore(self.p))
        self.assertEqual(self.p.read_bytes(),self.raw)

    def test_invalid_profiles(self):
        for n in (0,1,2,3):
            row=dict(port=9820,dimension=300,keys=['a']*n,ids=['b']*n,models=['c']*n)
            self.assertEqual(svc.valid_profile(row),n in (1,2))
            self.assertFalse(svc.valid_profile(dict(row,models=[])))
        for val in ({},{'rerank':('r',8890)},{**self.models,'bad':None}):
            with self.assertRaises(ValueError):ab.plan(self.p,9820,val,1024)
        self.assertEqual(self.p.read_bytes(),self.raw)

    def test_choice_is_per_instance(self):
        panel=agent_panel.Panel.__new__(agent_panel.Panel)
        panel.tab='connect';panel.guided=True;panel.active_pair=None;panel.selected=self.p
        panel.details={};panel.rank_choices={};panel.g=NS(profiles={})
        panel.page=NS(busy=False,paint=Mock());panel.working=panel.scanning=panel.preview=False
        self.assertEqual(panel.selected_count(),1)
        panel.toggle_rank()
        self.assertEqual(panel.selected_count(),2)
        panel.selected='another'
        self.assertEqual(panel.selected_count(),1)
        panel.details['another']=dict(hints=dict(embedding='e',rerank='r'))
        self.assertEqual(panel.selected_count(),2)
        panel.g.profiles['another']=dict(keys=['key'])
        self.assertEqual(panel.selected_count(),1)
        panel.guided=False;panel.tab='monitor'
        self.assertEqual(panel.selected_count(),1)
        self.assertEqual(scenes.roles('kb',()),['embed'])


class GatewayOne(unittest.TestCase):
    def test_real_gateway_light_restore(self):
        fixture=test_agent.Gateway('test_wake_and_restart')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        g=fixture.g
        models={'embedding':fixture.models['embedding']}
        size=g.check_pair(models,fixture.cancel,Mock())
        self.assertEqual((size,fixture.embed.loads,fixture.rank.loads),(3,1,0))
        change=ab.plan(fixture.p,g.port,models,size)
        self.assertTrue(g.connect(change,['ls_embed'],fixture.cancel))
        g.close()
        for rt in fixture.app.runtimes.values():rt.state='stopped'
        resumed=gateway.Gateway(fixture.app)
        self.addCleanup(resumed.close)
        resumed.restore()
        self.assertEqual(resumed.profiles[str(fixture.p)]['keys'],['ls_embed'])
        fixture.app.manager.request.assert_called_once_with(['ls_embed'])


class Reuse(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.file=self.root/'文件夹'/'renamed.gguf'
        self.file.parent.mkdir()
        self.file.write_bytes(b'abcde')
        self.item=dict(name='expected.gguf',size=5,sha256=hashlib.sha256(b'abcde').hexdigest())
        self.recipe=dict(repo='local/test',files=[self.item])
        self.stop=threading.Event()

    def scan(self,entries=None):
        return local.find(self.root,entries or {},[self.recipe],self.stop,Mock())

    def test_same_size_wrong_name_pass_over(self):
        (self.root/self.item['name']).write_bytes(b'abcdf')
        found=self.scan()
        self.assertEqual(found,{'local/test':(self.file,None)})
        row=dict(recipe=self.recipe,new=True)
        local.apply([row],found,{})
        self.assertFalse(row['new'])
        self.assertEqual(row['local'],self.file)
        self.assertEqual(self.file.read_bytes(),b'abcde')

    def test_wrong_digest_and_cancel(self):
        self.file.write_bytes(b'xxxxx')
        self.assertFalse(self.scan())
        (self.root/self.item['name']).write_bytes(b'xxxxx')
        with self.assertRaisesRegex(ValueError,'同名'):self.scan()
        self.stop.set()
        with self.assertRaises(InterruptedError):self.scan()

    def test_shallow_and_no_multifile(self):
        deep=self.file.parent/'extra'
        deep.mkdir()
        self.file.rename(deep/'elsewhere.gguf')
        self.assertFalse(self.scan())
        self.assertIsNone(local.single(dict(files=[self.item,self.item])))
        self.assertIsNone(local.single(dict(files=[dict(self.item,sha256=None)])))

    def test_registered_path(self):
        row=dict(recipe=self.recipe,new=True,kind='one',name='demo')
        entries={'x':dict(engine='gguf',kind='one',path=str(self.file))}
        found=self.scan(entries)
        self.assertEqual(found['local/test'][1],'x')
        local.apply([row],found,entries)
        self.assertEqual(row['key'],'x')
        self.assertFalse(row['new'])

    def test_preflight_no_side_effects_after_navigation(self):
        app=NS(manager=NS(busy=False))
        page=NS(lib=NS(store=self.root,entries={}),app=app,screen='market',busy=False,alive=True,
                quit_pending=False,cancel=self.stop,after_idle=lambda fn:fn())
        page.run=lambda label,work,done:done(work(self.stop,Mock()))
        cb=Mock()
        app.content_page=None
        local.preflight(page,[self.recipe],cb)
        cb.assert_not_called()
        app.content_page=page
        local.preflight(page,[self.recipe],cb)
        cb.assert_called_once_with({'local/test':(self.file,None)})

    def test_resource_report_read_only(self):
        library=inventory.Library(self.root)
        with patch('components.discover',return_value={'x':'ok'}),patch('toolbox.engine.candidates',return_value={self.root:None}),patch('toolbox.engine.edition',return_value='绘世整合包'):
            before=set(self.root.rglob('*'))
            result=local.describe(library,{},())
            self.assertEqual(before,set(self.root.rglob('*')))
            self.assertIn('未登记',result[0])
            self.assertIn('另找到 1',result[1])
            self.assertIn('绘世 1',result[2])

    def test_download_redirects_to_registered_file(self):
        import hub_ui
        entry=dict(engine='gguf',path=str(self.file))
        app=NS(manager=NS(busy=False),toast=Mock())
        page=NS(lib=NS(store=self.root,entries={'x':entry}),app=app,screen='market',busy=False,alive=True,
                quit_pending=False,cancel=self.stop,after_idle=lambda fn:fn(),detail=Mock(),confirm_download=Mock())
        page.run=lambda label,work,done:done(work(self.stop,Mock()))
        app.content_page=page
        hub_ui.HubPage.download(page,self.recipe)
        page.detail.assert_called_once_with('x')
        page.confirm_download.assert_not_called()
        self.file.write_bytes(b'12345')
        hub_ui.HubPage.download(page,self.recipe)
        page.confirm_download.assert_called_once_with(self.recipe,None)

    def test_picker_and_failures(self):
        app=test_model_picker.library()
        v=engines.RECIPES[0]
        app.library.entries['qwen35']=dict(engine='gguf',repo=v['repo'],revision=v['rev'])
        self.assertIn('全显存约',model_picker.model(app,'qwen35','q').detail)
        app.runtimes['qwen35'].adopted=True
        self.assertNotIn('显存',model_picker.model(app,'qwen35','q').detail)
        for note,word in [('HTTP Error 429','限流'),('CUDA out of memory','显存'),('WinError 10048','端口')]:
            self.assertIn(word,task_center.failure(dict(note=note)))

