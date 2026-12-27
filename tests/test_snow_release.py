"""Offline verification of the pinned SnowLuma GitHub channel."""
from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch

import components as cm
import component_sources as cs
import component_panel as panel
import snow_release as sr


class Reply(io.BytesIO):
    def __init__(self,data,span=None):
        super().__init__(data if not span else data[span[0]:span[1]+1])
        self.status=206 if span else 200
        self.headers={'Content-Length':str(len(data))}
        if span:self.headers['Content-Range']=f'bytes {span[0]}-{span[1]}/{len(data)}'
    def geturl(self):return sr.url(sr.DEFAULT)


class Snow(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name).resolve()
        self.v=sr.DEFAULT
        self.cancel = threading.Event()
        self.report=Mock()

    def test_release_manifest(self):
        self.assertEqual(self.v,'2.4.4')
        self.assertEqual(set(sr.PACKAGES),{'2.4.3','2.4.4'})
        self.assertEqual(len(cm.pins()[self.v]),71)
        for version,(n,h) in sr.PACKAGES.items():
            self.assertIn(version,cm.VERSIONS)
            self.assertEqual(sr.url(version),f'https://github.com/JosephTian876/SnowLuma/releases/download/v{version}/SnowLuma-v{version}-win-x64.zip')
            self.assertGreater(n,40000000)
            self.assertRegex(h,r'^[0-9a-f]{64}$')
        with self.assertRaises(ValueError):sr.url('../2.4.4')
        self.assertEqual(cs.Sources(self.base).providers[0].id,'github')

    def get(self):return sr.fetch(self.base,self.v,self.cancel,self.report)

    @contextmanager
    def fake(self,body=b'windows-release'):
        with patch.dict(sr.PACKAGES,{self.v:(len(body),hashlib.sha256(body).hexdigest())}),patch.object(sr,'request') as req:
            req.side_effect=lambda url,span:Reply(body,span)
            yield req

    def test_segmented_download_and_reuse(self):
        with self.fake() as req,patch.object(sr,'BLOCK',3):
            p=self.get()
            self.assertEqual(p.read_bytes(),b'windows-release')
            self.assertEqual(req.call_count,5)
            req.reset_mock()
            self.assertEqual(p,self.get())
            req.assert_not_called()
            self.assertEqual(list(self.base.iterdir()),[p])

    def test_whole_reply(self):
        with self.fake() as req:
            req.side_effect=lambda *a,**kw:Reply(b'windows-release')
            self.assertEqual(self.get().read_bytes(),b'windows-release')

    def test_damaged(self):
        with self.fake() as req:
            req.side_effect=lambda *a,**kw:Reply(b'windows-releasE')
            with self.assertRaisesRegex(ValueError,'SHA-256'):self.get()
            self.assertFalse(list(self.base.iterdir()))

    def test_retry(self):
        with self.fake() as req:
            req.side_effect=[TimeoutError(),Reply(b'windows-release')]
            self.assertEqual(self.get().read_bytes(),b'windows-release')
            self.assertEqual(req.call_count,2)

    def test_cancel_during_transfer(self):
        with self.fake() as req,patch.object(sr,'BLOCK',3):
            self.report.side_effect=lambda title,n,size: self.cancel.set() if n else None
            with self.assertRaises(InterruptedError):self.get()
            self.assertFalse(list(self.base.iterdir()))

    def test_bad_offset(self):
        with self.fake() as req:
            req.side_effect=lambda *a,**kw:Reply(b'windows-release',(2,5))
            with self.assertRaisesRegex(ValueError,'分段'):self.get()
            self.assertFalse(list(self.base.iterdir()))

    def test_cancel(self):
        with self.fake() as req:
            self.report.side_effect=lambda *a:self.cancel.set()
            with self.assertRaises(InterruptedError):self.get()
            req.assert_not_called()
            self.assertFalse(list(self.base.iterdir()))

    def test_existing_unknown_zip(self):
        with self.fake() as req:
            p=self.base/sr.filename(self.v)
            p.write_bytes(b'unrelated')
            with self.assertRaisesRegex(ValueError,'同名文件'):self.get()
            self.assertEqual(p.read_bytes(),b'unrelated')
            req.assert_not_called()

    def test_official_release(self):
        n,h=sr.PACKAGES[self.v]
        data=dict(tag_name='v'+self.v,prerelease=False,draft=False,assets=[dict(name=sr.filename(self.v),size=n,digest='sha256:'+h,browser_download_url=sr.url(self.v))])
        with patch.object(sr,'request',side_effect=lambda *a:Reply(json.dumps(data).encode())):
            self.assertEqual(sr.latest(self.cancel,self.report),self.v)
            data['assets'][0]['size']=1
            with self.assertRaises(ValueError):sr.latest(self.cancel,self.report)
            data['tag_name']='v2.4.99'
            self.assertEqual(sr.latest(self.cancel,self.report),'2.4.99')
            with self.assertRaises(ValueError):sr.url('2.4.99')
            data['prerelease']=True
            with self.assertRaises(ValueError):sr.latest(self.cancel,self.report)

    def test_do_not_download_existing(self):
        page=Mock()
        page.installed_versions.return_value={self.v}
        panel.Center.github_action(page,self.v)
        page.job.assert_not_called()
        self.assertIn('无需重复下载',page.notice.call_args.args[0])
        page.store.error=''
        page.installed_versions.return_value={'2.4.3'}
        with patch.object(panel.messagebox,'askokcancel',return_value=False):
            panel.Center.github_action(page,self.v)
        page.job.assert_not_called()

