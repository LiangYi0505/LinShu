"""Offline routing, manifest integrity, and resume compatibility checks."""
import hashlib
import tempfile
import threading
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import download_nodes as dn
import downloads as dl
import inventory
import engines
import model_feed as feed
from test_nodes import Reply


class Routes(unittest.TestCase):
    def test_pinned_links_roundtrip(self):
        ms = [v for v in feed.BASE if dn.supports(v, 'ms')]
        self.assertGreaterEqual(len(ms), 50)
        self.assertGreaterEqual(sum(v.get('sources') == ['gh'] for v in feed.BASE), 4)
        for v in feed.BASE:
            feed.valid(v)
            for node in dn.DOMAINS:
                if not dn.supports(v, node):
                    continue
                for file in v['files']:
                    with self.subTest(repo=v['repo'], node=node, file=file['name']):
                        url = dn.link(v, node, file)
                        if node == 'ms':
                            self.assertRegex(url, r'/resolve/[a-f0-9]{40}/')
                        key, matches = dl.parse_link(url, feed.BASE)
                        self.assertEqual(key, node)
                        self.assertIn(v, matches)

    def test_cross_repository_filename(self):
        v = deepcopy(feed.BASE[0])
        mapped = v['source_files']['ms']
        mapped['repo'] = 'other/vendor'
        mapped['files'][0]['name'] = 'quant/model.gguf'
        feed.valid(v)
        url = dn.link(v, 'ms', v['files'][0])
        self.assertEqual(url, 'https://modelscope.cn/models/other/vendor/resolve/' +
                         mapped['rev'] + '/quant/model.gguf')
        self.assertEqual(dl.parse_link(url, [v]), ('ms', [v]))
        self.assertEqual(dl.identity(v), dl.identity(feed.BASE[0]))
        for wrong in (url.replace(mapped['rev'], 'b' * 40),
                      url.replace('quant/model.gguf', v['files'][0]['name']),
                      url.replace('other/vendor', v['repo'])):
            with self.assertRaises(ValueError):
                dl.parse_link(wrong, [v])

    def test_release_lookup(self):
        v = next(v for v in feed.BASE if v.get('github'))
        url = dn.link(v, 'gh', v['files'][0])
        self.assertEqual(dl.parse_link(v['github'].lower().split('/releases/')[0] +
                         '/releases/' + url.split('/releases/')[1], [v]), ('gh', [v]))
        for bad in (v['github'] + 'wrong.gguf', url.replace('/download/', '/download/wrong-')):
            with self.assertRaises(ValueError):
                dl.parse_link(bad, [v])

    def test_mapped_file_consistency(self):
        v = next(v for v in feed.BASE if 'ms' in v.get('source_files', {}) and
                 v['source_files']['ms']['files'][0].get('blob') and
                 v['source_files']['ms']['files'][0]['name'].endswith('.json'))
        files = v['source_files']['ms']['files']
        other = next(f for f in files[1:] if f['name'].endswith('.json'))
        weight = next(i for i, f in enumerate(files) if 'blob' not in f)
        for index, key, value in ((0, 'size', 1), (0, 'blob', '0' * 40),
                                  (0, 'name', other['name']), (0, 'name', '../config.json'),
                                  (0, 'name', 'config.txt'), (weight, 'sha256', '0' * 64)):
            with self.subTest(field=key, value=value):
                bad = deepcopy(v)
                bad['source_files']['ms']['files'][index][key] = value
                with self.assertRaises(ValueError):
                    feed.valid(bad)


class Compatibility(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = inventory.Library(Path(tmp.name).resolve())
        self.file = dict(name='a.gguf', size=8, sha256=hashlib.sha256(b'GGUF1234').hexdigest(), blob=None)
        self.old = dict(feed.BASE[0], size=8, files=[self.file], source_files={}, sources=['ms', 'hf'])
        self.current = dict(self.old, sources=['hf'])

    def restore(self, routes):
        old = dl.Queue(self.lib, [self.old])
        old.stopped = True
        ident = old.add(self.old, routes)
        old.action(ident, 'pause')
        folder = old.folder(old.jobs[0])
        folder.mkdir()
        (folder / '0.part').write_bytes(b'GGUF')
        old.close()
        new = dl.Queue(self.lib, [self.current])
        new.stopped = True
        self.addCleanup(new.close)
        return new, ident

    def test_removed_fallback_keeps_partial(self):
        q, ident = self.restore(['ms', 'hf'])
        self.assertEqual(q.jobs[0]['routes'], ['hf'])
        q.action(ident, 'start')
        with patch('urllib.request.urlopen', return_value=Reply(b'1234', 206, 'bytes 4-7/8')) as request:
            q.worker(q.jobs[0], threading.Event())
            self.assertEqual(request.call_args.args[0].get_header('Range'), 'bytes=4-')
            self.assertEqual(request.call_args.args[0].host, 'huggingface.co')
        self.assertEqual(q.jobs[0]['state'], dl.READY)

    def test_removed_fixed_source_requires_choice(self):
        q, ident = self.restore(['ms'])
        self.assertEqual(q.jobs[0]['routes'], ['ms'])
        self.assertIn('换源', q.jobs[0]['note'])
        with self.assertRaises(ValueError):
            q.action(ident, 'start')
        with self.assertRaises(ValueError):
            q.add(self.old, ['ms'])
        q.action(ident, 'start', ['hf'])
        self.assertEqual(q.jobs[0]['routes'], ['hf'])

    def test_small_file_needs_both_digests(self):
        body = b'{}'
        blob = hashlib.sha1(b'blob 2\x00' + body, usedforsecurity=False).hexdigest()
        f = dict(name='config.json', size=2, blob=blob, sha256=None)
        source = dict(repo='copy/local', rev='f' * 40,
                      files=[dict(f, local=f['name'], sha256='0' * 64)])
        v = dict(self.old, files=[f], size=2, source_files={'ms': source})
        with patch('urllib.request.urlopen', return_value=Reply(body)):
            with self.assertRaises(ValueError):
                engines.fetch(dict(v, _nodes=['ms']), self.lib.file.parent, threading.Event(), lambda *args: None)
        self.assertFalse((self.lib.file.parent / 'config.json').exists())
        q = dl.Queue(self.lib, [v])
        q.stopped = True
        q.add(v, ['ms'])
        with patch('urllib.request.urlopen', return_value=Reply(body)):
            q.worker(q.jobs[0], threading.Event())
        self.assertEqual(q.jobs[0]['state'], '失败')
        source['files'][0]['sha256'] = hashlib.sha256(body).hexdigest()
        with patch('urllib.request.urlopen', return_value=Reply(body)):
            q.worker(q.jobs[0], threading.Event())
        self.assertEqual(q.jobs[0]['state'], dl.READY, q.jobs[0]['note'])


if __name__ == '__main__':
    unittest.main()
