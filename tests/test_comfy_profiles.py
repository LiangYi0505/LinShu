"""Offline checks: profile separation, loss of an engine, artwork and plugin consent."""
import json
from pathlib import Path
from types import SimpleNamespace as Obj
import tempfile
import unittest
from unittest.mock import Mock, patch

from drawing import assets, catalog, connector, graphs
from toolbox import engine, flows, panel, plugins


class Profiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.lib = Obj(file=self.root/'library.json', engines=Obj(home=self.root/'data/runtime'),
                       store=self.root/'models')
        self.store = assets.Storage.from_library(self.lib)
        self.path = self.store.home/'modules.json'
        self.catalog = plugins.Catalog(self.path)
        self.profiles = plugins.Profiles(self.catalog)
        self.aki = connector.Endpoint(self.root/'aki/ComfyUI', 8188, False)
        self.portable = connector.Endpoint(self.root/'official/ComfyUI', 8210, False)
        self.plan = connector.Plan('导入 · 秋叶', 'sd15',
             flows.route(graphs.build(catalog.IMAGES['sd15'], 'private prompt', 123)), True)

    def app(self):
        return panel.Panel(Obj(app=Obj(library=self.lib,art_transfer=Obj(snapshots=lambda:[])), background=Mock(), storage=self.store, external=None, menu=Mock(),
                               inputs=[], steps=Mock(), run=Mock(), refresh=Mock(), notice=Mock()))

    def test_legacy_keeps_port_when_switching_to_new_install(self):
        self.catalog.set_port('comfyui', 8244)
        self.catalog.set_instance('comfyui', 'local', {'root':str(self.aki.root), 'plan':'legacy'})
        self.profiles.remember(self.portable, self.plan, True)
        saved = plugins.Profiles(plugins.Catalog(self.path))
        self.assertEqual(saved.lookup(self.aki)['port'], 8244)
        self.assertEqual(saved.lookup(self.aki)['plan'], 'legacy')
        self.assertEqual(saved.active()['port'], 8210)
        self.assertEqual(saved.active()['plan'], self.plan.title)

    def test_import_revalidation_and_output_privacy(self):
        self.profiles.remember(self.aki, self.plan, True)
        self.profiles.remember(self.portable, enabled=True)
        saved = plugins.Profiles(plugins.Catalog(self.path))
        self.assertEqual(saved.imported(self.aki), self.plan)
        self.assertIsNone(saved.imported(self.portable))
        doc = next((self.path.parent/'workflows').glob('*.json'))
        self.assertNotIn('private prompt', doc.read_text('utf8'))
        doc.write_bytes(b'{"bad":"workflow"}')
        self.assertIsNone(saved.imported(self.aki))

    def test_same_port_and_api_have_independent_slots(self):
        api = connector.Endpoint(None, 8188, True)
        other = connector.Endpoint(self.portable.root, 8188, True)
        for ep in (self.aki, api, other):
            self.profiles.remember(ep)
        self.assertEqual(len(self.profiles.records()), 3)
        self.assertEqual(self.profiles.lookup(api)['root'], '')
        self.assertEqual(self.profiles.lookup(other)['root'], str(other.root))

    def test_saved_offline_root_does_not_auto_switch_or_attach(self):
        self.profiles.remember(self.aki, self.plan, True)
        m = self.app()
        online = connector.Endpoint(self.portable.root, 8188, True)
        m.found(([online, self.aki], [], {}, {}))
        self.assertEqual(m.endpoint, self.aki)
        m.page.run.assert_not_called()
        m.found(([online], [], {}, {}))
        self.assertIsNone(m.endpoint)
        self.assertEqual(m.prefs.active()['root'], str(self.aki.root))
        m.page.run.assert_not_called()

    def test_ambiguous_api_port_does_not_borrow_directory(self):
        api = connector.Endpoint(None, 8188, True)
        self.profiles.remember(api, self.plan, True)
        m = self.app()
        m.found(([connector.Endpoint(self.aki.root, 8188, True)], [], {}, {}))
        m.page.run.assert_not_called()
        self.assertIsNone(m.endpoint.root)
        self.assertFalse(m.endpoint.online)
        self.assertEqual(m.prefs.active()['root'], '')

    def test_changed_graph_preserves_prior_slot(self):
        self.profiles.remember(self.aki, self.plan, True)
        m = self.app()
        changed = connector.Plan(self.plan.title, 'sd15', {'workflow':{}}, True)
        session = connector.Session(self.aki, '1.0', 0, {}, {}, [changed])
        m.endpoint = self.aki
        m.activate(self.plan)
        m.connected((session, False))
        self.assertIsNone(m.page.external)
        self.assertIsNone(m.selected)
        self.assertEqual(m.prefs.active()['digest'], flows.digest(self.plan.route))
        with patch.object(panel.choices, 'show') as show:
            m.picker()
            self.assertEqual(show.call_args.args[1], 'comfy-plan')
            self.assertIs(show.call_args.args[3][0].key, changed)
            self.assertEqual(show.call_args.args[5], m.choose)

    def test_engine_selection_does_not_bind_bot(self):
        m = self.app()
        session = connector.Session(self.aki, '1.0', 0, {}, {}, [self.plan])
        with patch.object(panel.bridge, 'bind') as bind:
            m.connected((session, False))
            self.assertEqual(m.page.external.port, 8188)
            m.select_endpoint(self.portable)
            self.assertIsNone(m.page.external)
            self.assertIsNone(m.session)
            self.assertEqual(m.port, 8210)
            self.assertEqual(m.prefs.lookup(self.aki)['plan'], self.plan.title)
            bind.assert_not_called()

    def test_download_actions_require_consent_and_do_not_start(self):
        m = self.app()
        with patch.object(panel.filedialog, 'askdirectory', return_value=str(self.root)), \
                patch.object(panel.messagebox, 'askokcancel', return_value=False), \
                patch.object(panel.assets.Storage, 'ensure_engine') as install:
            m.install_engine()
            self.assertEqual(m.store.engine.parent, self.root)
            self.assertFalse(m.store.engine.exists())
            m.page.run.assert_not_called()
            install.assert_not_called()
            m.page.background.assert_not_called()
        with patch('webbrowser.open') as web:
            with patch.object(panel.choices, 'show') as show:
                m.get_engine()
            self.assertEqual(show.call_args.args[1], 'mod-get')
            rows, choose = show.call_args.args[3], show.call_args.args[5]
            self.assertEqual({r.key for r in rows}, {'folder','location','install','official','aki'})
            choose('official')
            web.assert_called_once_with('https://github.com/Comfy-Org/ComfyUI/releases')
            choose('aki')
            self.assertEqual(web.call_args.args[0], 'https://space.bilibili.com/12566101')

    def test_isolation_requires_flags(self):
        root = self.aki.root
        (root/'comfy').mkdir(parents=True)
        (root.parent/'绘世启动器.exe').touch()
        self.assertEqual(engine.edition(root), '绘世整合包')
        self.assertIn('Python',engine.isolation(root))
        (root.parent/'python').mkdir()
        (root.parent/'python/python.exe').touch()
        self.assertIn('隔离',engine.isolation(root))


if __name__ == '__main__':
    unittest.main()
