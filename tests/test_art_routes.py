"""Offline checks of source selection. No Tk windows, installed models or servers."""

import tempfile
import threading
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

import download_nodes as dn
import engines
from drawing import assets, catalog, routes
from drawing.panel import Drawing


class DrawingSources(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.nodes = dn.Nodes(self.root, engines.RECIPES)
        self.nodes.results = {'hf': 155, 'mirror': 14, 'ms': 51, 'gh': 10}
        self.card = catalog.IMAGES['moss']
        self.page = Obj(nodes=self.nodes, menu=Mock(), app=Mock())

    def test_real_assets_are_pinned_across_repositories(self):
        for v in catalog.DATA['images']:
            card = catalog.IMAGES[v['key']]
            if 'ms' not in card['sources']:
                self.assertEqual(card['sources'], ['hf','mirror'])
                self.assertEqual(card['graph'], 'sd15')
                for f in card['files']:
                    self.assertIn('/resolve/'+card['rev']+'/',dn.link(card,'hf',f))
                continue
            spec = card['source_files']['ms']
            self.assertEqual(len(spec['files']), len(card['files']))
            for f in card['files']:
                path = dn.link(card, 'ms', f)
                self.assertTrue(path.startswith('https://modelscope.cn/models/'))
                self.assertIn('/resolve/' + spec['rev'] + '/', path)
                self.assertNotIn('master', path)
                alt = next(a for a in spec['files'] if a['local'] == f['name'])
                self.assertEqual((alt['size'], alt['sha256']), (f['size'], f['sha256']))

    def test_incomplete_or_mismatched_source_is_rejected(self):
        raw = dict(catalog.DATA['images'][1], graph='moss', key='experimental')
        for changes in (
            lambda s: s.update(rev='master'),
            lambda s: s['files'].pop(),
            lambda s: s['files'][0].update(name='../test.safetensors'),
            lambda s: s['files'][0].update(local=s['files'][1]['local']),
            lambda s: s['files'][0].update(sha256='a' * 64),
            lambda s: s['files'][0].update(size=10),
        ):
            row = deepcopy(raw)
            changes(row['source_files']['ms'])
            with self.assertRaises(ValueError):
                catalog.cards([row])

    def test_legacy_card_has_no_invented_ms_repository(self):
        row = dict(catalog.DATA['images'][0], graph='sd15', key='legacy')
        row.pop('source_files')
        row.pop('price_status')
        card = catalog.cards([row])['legacy']
        self.nodes.choice = 'ms'
        self.assertEqual(routes.resolve(self.nodes, card), ['mirror', 'hf'])
        with self.assertRaises(ValueError):
            routes.resolve(self.nodes, card, 'ms')

    def test_override_is_per_card_not_global(self):
        self.nodes.choice = 'hf'
        self.assertEqual(routes.resolve(self.nodes, self.card), ['hf'])
        self.assertEqual(routes.resolve(self.nodes, self.card, 'auto'), ['mirror', 'ms', 'hf'])
        self.assertEqual(routes.resolve(self.nodes, self.card, 'ms'), ['ms'])
        self.assertEqual(self.nodes.choice, 'hf')
        self.assertFalse(self.nodes.path.exists())

    def test_hub_menu_selects_without_starting_a_download(self):
        drawing = Mock(busy=False)
        self.page.app.open_drawing.return_value = drawing
        routes.source_menu(self.page, self.card)
        items, choose = self.page.menu.call_args.args
        labels = dict(items)
        self.assertEqual(set(labels), {'auto', 'hf', 'mirror', 'ms', 'license'})
        self.assertIn('51 ms', labels['ms'])
        self.assertIn(self.card['source_files']['ms']['rev'][:8], labels['ms'])
        choose('ms')
        self.page.app.open_drawing.assert_called_once_with('moss')
        drawing.select_source.assert_called_once_with('ms')
        drawing.install.assert_not_called()

    def test_quantized_reference_opens_a_page_only(self):
        card = next(v for v in catalog.LINKS if v.get('quantized') and 'ms' in v['sources'])
        routes.source_menu(self.page, card)
        items, choose = self.page.menu.call_args.args
        self.assertEqual(set(dict(items)), {'hf', 'mirror', 'ms'})
        with patch('browser_links.webbrowser.open') as browser:
            choose('ms')
            browser.assert_called_once_with('https://modelscope.cn/models/' + card['repo'])
        self.page.app.open_drawing.assert_not_called()

    def test_install_uses_confirmed_order_even_if_latency_changes(self):
        panel = Obj(
            busy=False, external=None, card=self.card, routes=Mock(return_value=['ms', 'hf']),
            prepare=Mock(return_value=True), background=Mock(), storage=Mock(),
        )
        Drawing.install(panel)
        panel.routes.assert_called_once()
        panel.prepare.assert_called_once_with(True, ['ms', 'hf'], ())
        self.assertEqual(panel.background.call_args.args[1].keywords['extras'], ())
        _, task, _ = panel.background.call_args.args
        self.assertEqual(task.args, (self.card, ['ms', 'hf']))

    def test_storage_accepts_ms_as_only_source(self):
        storage = assets.Storage(self.root / 'runtime', self.root / 'weights')
        card = catalog.IMAGES['sd15']
        with (
            patch.object(assets.Storage, 'ready', return_value=True),
            patch.object(assets.shutil, 'disk_usage', return_value=Obj(free=2**42)),
            patch.object(assets, 'obtain') as obtain,
        ):
            storage.ensure(card, ['ms'], threading.Event(), Mock())
        obtain.assert_called_once()
        self.assertEqual(obtain.call_args.args[1], [dn.link(card, 'ms', card['files'][0])])


if __name__ == '__main__':
    unittest.main()
