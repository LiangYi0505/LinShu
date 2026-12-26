"""Offline integration and scalability checks. No GPU, main library or real download needed."""

import hashlib
import io
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PIL import Image

import engines
import market_index
import model_feed
import model_search
import sign_feed
from drawing import assets, catalog, comfy, graphs, service


class Art(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.store = assets.Storage(self.root / 'runtime/draw', self.root / 'models/LinShu-Art')
        self.token = threading.Event()
        self.sd = catalog.IMAGES['sd15']

    def test_catalog(self):
        self.assertEqual(len(catalog.IMAGES), 14)
        self.assertEqual(
            catalog.filenames(catalog.IMAGES['moss'])[1:],
            catalog.filenames(catalog.IMAGES['moss_base'])[1:],
        )
        self.assertTrue(model_search.matches(catalog.IMAGES['moss'], 'MOSS 生图'))
        self.assertTrue(model_search.matches(catalog.IMAGES['minimax'], 'MiniMax 绘画'))
        self.assertEqual(len([v for v in catalog.LINKS if model_search.matches(v, 'deepseek 1214')]), 1)
        d = {'gpu': dict(name='NVIDIA', total=8192, free=5000), 'ram': 24000, 'store': 100000}
        self.assertEqual(catalog.level(self.sd, d)[0], 0)
        self.assertNotEqual(catalog.level(catalog.IMAGES['minimax'], d)[0], 0)

    def test_signed_additions_rollback(self):
        self.addCleanup(model_feed.activate, list(model_feed.BASE))
        cat = model_feed.Catalog(self.root)
        key = Ed25519PrivateKey.generate()
        extra = dict(catalog.DATA['images'][0], key='extra', graph='sd15')
        q = Obj(lock=threading.Lock(), snapshots=lambda: [])
        with patch.object(model_feed, 'PUBLIC', key.public_key().public_bytes_raw().hex()):
            obj, _, delta = cat.preview(sign_feed.sign([], 88, key, [extra]))
            self.assertEqual(len(delta), 1)
            cat.switch(q, obj)
            self.assertIn('extra', catalog.IMAGES)
            cat.switch(q, undo=True)
            self.assertNotIn('extra', catalog.IMAGES)
            for item in (
                dict(extra, graph='script'),
                dict(extra, cmd='cmd'),
                dict(extra, files=[dict(extra['files'][0], name='../oops.safetensors')]),
            ):
                with self.assertRaises(ValueError):
                    sign_feed.sign([], 89, key, [item])

    def test_all_graphs(self):
        for card in catalog.IMAGES.values():
            g = graphs.build(card, 'landscape', 321)
            self.assertEqual(g['9']['class_type'], 'PreviewImage')
            for node in g.values():
                for val in node['inputs'].values():
                    if isinstance(val, list):
                        self.assertIn(val[0], g)
            self.assertNotIn('SaveImage', str(g))
        g = graphs.build(self.sd, 'mountains', 33, image='reference.png', ratio='4:3')
        self.assertEqual(g['6']['class_type'], 'VAEEncode')
        self.assertEqual(g['7']['inputs']['denoise'], 0.65)
        self.assertEqual(g['13']['inputs']['width'], 640)
        with self.assertRaises(ValueError):
            graphs.build(catalog.IMAGES['moss'], 'city', 3, image='test.png')
        with self.assertRaises(ValueError):
            graphs.build(self.sd, '', 0)

    def test_partial_and_tamper(self):
        target = self.root / 'model.safetensors'
        digest = hashlib.sha256(b'test').hexdigest()

        def pull(url, path, *args, **kwargs):
            self.assertTrue(kwargs['resume'])
            if url == 'A':
                path.write_bytes(b'te')
                raise OSError('mirror offline')
            self.assertEqual(path.read_bytes(), b'te')
            path.write_bytes(b'test')

        with patch.object(engines, 'transfer', side_effect=pull) as calls:
            for _ in range(2):
                assets.obtain(target, ['A', 'B'], 4, digest, self.token, Mock())
            self.assertEqual(calls.call_count, 2)
            target.write_bytes(b'wrong')
            with self.assertRaises(ValueError):
                assets.obtain(target, ['A'], 4, digest, self.token, Mock())
            self.assertEqual(target.read_bytes(), b'wrong')

    def test_space_counts_partial_not_oversize(self):
        path = self.root / 'one.safetensors'
        partial = path.with_name(path.name + '.part')
        partial.write_bytes(b'tes')
        self.assertEqual(assets.occupied(path, 4), 3)
        self.assertEqual(assets.occupied(path, 2), 0)
        path.write_bytes(b'test')
        self.assertEqual(assets.occupied(path, 4), 4)

    def test_bad_archive_rejected(self):
        f = self.root / 'x.7z'
        f.write_bytes(b'7z')
        with patch.object(assets.subprocess, 'Popen') as spawn, self.assertRaises(ValueError):
            assets.unpack(f, self.store.engine, self.token)
        spawn.assert_not_called()

    def test_transport_and_privacy(self):
        stream = io.BytesIO()
        Image.new('RGB', (32, 24)).save(stream, 'PNG')
        task = str(uuid.uuid4())
        row = {'outputs': {'9': {'images': [dict(type='temp', filename='a b.png', subfolder='')]}}}
        client = comfy.Client(8188)
        with patch.object(
            client, 'request', side_effect=[{'prompt_id': task}, {task: row}, stream.getvalue()]
        ) as req:
            im = client.generate(graphs.build(self.sd, 'tree', 7), self.token, Mock())
            self.assertEqual(im.size, (32, 24))
            self.assertIn('a+b.png', req.call_args.args[0])
        with self.assertRaises(ValueError):
            comfy.Client(81)
        self.token.set()
        with patch.object(client, 'request') as req, self.assertRaises(InterruptedError):
            client.generate({}, self.token, Mock())
        req.assert_not_called()

    def test_external_never_installs_or_stops(self):
        with (
            patch.object(comfy.Client, 'checkpoints', return_value=['local.safetensors']),
            patch.object(comfy.Client, 'generate', return_value=Image.new('RGB', (32, 24))),
            patch.object(comfy, 'launch') as start,
        ):
            path, _ = service.render(
                self.store,
                self.sd,
                [],
                dict(prompt='tree', seed=7),
                self.token,
                Mock(),
                external=(8188, 'local.safetensors'),
            )
            self.assertTrue(path.is_file())
            self.assertFalse(self.store.engine.exists())
            start.assert_not_called()

    def test_cancel_publish(self):
        self.token.set()
        with self.assertRaises(InterruptedError):
            service.publish(Image.new('RGB', (32, 24)), self.store.outputs, self.token)
        self.assertEqual(list(self.store.outputs.iterdir()), [])

    def test_history_bounded(self):
        for i in range(40):
            (self.root / f'LS-{i:02d}.png').touch()
        paths = service.history(self.root)
        self.assertEqual(len(paths), 24)
        self.assertEqual(paths[0].name, 'LS-39.png')

    def test_virtual_window(self):
        data = [(dict(repo=str(i)), True, False) for i in range(800)]
        results = market_index.Results(data, (0, 0), 0, len(data), set(), False)
        self.assertEqual(results.height('6'), 122 * len(data) + 70)
        self.assertEqual(results.height(None), 122 * len(data))
        for y in [40, -350, -1121, -96000]:
            window = list(results.visible(y, -250, 900, '6'))
            self.assertLess(len(window), 12)
            self.assertTrue(window)
            for j, top, row in window:
                self.assertEqual(top, y + j * 122 + 70 * (j > 6))

    def test_deep_scroll_bounded(self):
        class Meter(list):
            reads = 0

            def __getitem__(self, key):
                if isinstance(key, slice):
                    raise AssertionError('viewport copied a prefix')
                self.reads += 1
                return super().__getitem__(key)

        data = Meter((dict(repo=str(i)), True, False) for i in range(10000))
        result = market_index.Results(data, (0, 0), 0, len(data), set(), False)
        shown = list(result.visible(-122 * 9900, 0, 720, '8567'))
        self.assertEqual(shown[0][0], 9899)
        self.assertLessEqual(data.reads, 8)

    def test_cached_rank_invalidation(self):
        page = Obj(
            nodes=Obj(choice='auto'),
            keywords=Obj(get=lambda: 'moss'),
            focus_kind=None,
            judge_family=None,
            gh_scope='all',
            fit_view='all',
            fit_time=1,
            fit_open=None,
            fit_data={},
            lib=Obj(entries={}),
        )
        idx = market_index.Index()
        first = idx.select(page)
        self.assertEqual(len(first.rows), 2)
        self.assertIs(idx.select(page), first)
        page.fit_open = 'repo'
        self.assertIs(idx.select(page), first)
        page.nodes.choice = 'gh'
        self.assertTrue(idx.select(page).other_nodes)
        self.assertIn('%26', market_index.online('a&b')[0][1])


if __name__ == '__main__':
    unittest.main()
