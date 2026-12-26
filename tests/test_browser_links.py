"""No network access, real user preference writes or browser starts in this suite."""
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch
import tempfile
import unittest

import browser_links as b


class BrowserTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.browser=b.Browser(self.root)
        self.app=Obj(link_browser=self.browser,toast=Mock())
        self.exe=self.root/'便携 浏览器'/'firefox.exe'
        self.exe.parent.mkdir()
        self.exe.write_bytes(b'MZfixture')
        self.url='https://example.org/search?query=%E7%94%BB%E5%9B%BE&a=1'
        for attr in ('subprocess.Popen','webbrowser.open','messagebox.askyesno'):
            handle=patch('browser_links.'+attr)
            setattr(self,attr.partition('.')[2],handle.start())
            self.addCleanup(handle.stop)

    def test_fresh_config_uses_os(self):
        self.assertTrue(b.open_url(self.app,self.url))
        self.open.assert_called_once_with(self.url)
        self.Popen.assert_not_called()
        self.assertFalse(self.browser.config.exists())

    def test_explicit_browser_persists_and_resets(self):
        self.browser.select(str(self.exe))
        restored=b.Browser(self.root)
        self.assertEqual(restored.selected,str(self.exe))
        self.assertTrue(restored.launch(self.url))
        self.assertEqual(self.Popen.call_args.args,([str(self.exe),self.url],))
        self.assertFalse(self.Popen.call_args.kwargs['shell'])
        self.open.assert_not_called()
        restored.select('')
        self.assertEqual(b.Browser(self.root).selected,'')
        self.assertTrue(restored.launch(self.url))
        self.open.assert_called_once_with(self.url)

    def test_failure_preserves_current(self):
        self.browser.select(str(self.exe))
        old=self.browser.config.read_bytes()
        with patch.object(b.downloads,'atomic',side_effect=OSError):
            with self.assertRaises(OSError):
                self.browser.select('')
        self.assertEqual(self.browser.selected,str(self.exe))
        self.assertEqual(self.browser.config.read_bytes(),old)

    def test_unknown_file_or_broken_prefs(self):
        for path in ('browser.exe',str(self.exe)+' --new-window',str(self.exe.with_suffix('.cmd')),
                     str(self.exe.parent/'missing.exe'),r'\\server\test\browser.exe'):
            with self.assertRaises(ValueError):
                self.browser.select(path)
        self.browser.config.write_text('{"schema":1,"executable":false}')
        self.assertTrue(b.Browser(self.root).warning)
        self.assertEqual(b.Browser(self.root).selected,'')

    def test_missing_browser_requires_one_time_consent(self):
        self.browser.select(str(self.exe))
        self.exe.unlink()
        self.askyesno.return_value=False
        self.assertFalse(b.open_url(self.app,self.url))
        self.open.assert_not_called()
        self.askyesno.return_value=True
        self.assertTrue(b.open_url(self.app,self.url))
        self.open.assert_called_once_with(self.url)
        self.assertEqual(b.Browser(self.root).selected,str(self.exe))

    def test_web_urls_only(self):
        for url in ('','file:///C:/abc','--new-window','javascript:void(0)','https://',
                    'https://user@example.org/', 'http://example.org:70000','https://example.org/\nfoo',
                    'https://example.org/"something'):
            self.assertFalse(b.open_url(self.app,url))
        self.open.assert_not_called()
        self.Popen.assert_not_called()
        self.askyesno.assert_not_called()

    def test_native_picker_persists_cancel_does_not_fall_back(self):
        page=Obj(app=self.app,canvas=Mock())
        picker=b.Picker(page)
        self.assertEqual(picker.items,('跟随系统','每次询问'))
        picker.choose(1)
        self.assertTrue(b.Browser(self.root).ask)
        with patch.object(b,'choose_app',return_value=False) as choose:
            self.app.toast.reset_mock()
            self.assertIsNone(b.open_url(self.app,self.url))
            self.app.toast.assert_not_called()
            choose.assert_called_once_with(self.url,0)
            choose.side_effect=OSError()
            self.assertFalse(b.open_url(self.app,self.url))
        self.open.assert_not_called()
        self.Popen.assert_not_called()
        self.askyesno.assert_not_called()
        picker.choose(0)
        self.assertFalse(b.Browser(self.root).ask)

    def test_native_dialog_arguments_and_cancel(self):
        with patch.object(b.ctypes,'WinDLL') as dll:
            fn=dll.return_value.SHOpenWithDialog
            fn.return_value=0
            self.assertTrue(b.choose_app(self.url,123))
            owner,pointer=fn.call_args.args
            self.assertEqual(owner,123)
            info=b.ctypes.cast(pointer,b.ctypes.POINTER(b.OpenAsInfo)).contents
            self.assertEqual(info.file,self.url)
            self.assertEqual(info.flags,0xA4)
            fn.return_value=0x800704C7
            self.assertFalse(b.choose_app(self.url))
            fn.return_value=0x80070057
            with self.assertRaises(OSError):b.choose_app(self.url)
            with self.assertRaises(ValueError):b.choose_app('file:///tmp/test')
            self.assertEqual(fn.call_count,3)

    def test_legacy_config_and_switching_modes(self):
        import json
        data=json.dumps(dict(schema=1,executable=str(self.exe))).encode()
        self.browser.config.write_bytes(data)
        legacy=b.Browser(self.root)
        self.assertFalse(legacy.ask)
        self.assertEqual(legacy.selected,str(self.exe))
        self.assertEqual(legacy.config.read_bytes(),data)
        with self.assertRaises(ValueError):
            legacy.select(str(self.exe),ask=True)
        legacy.select('',ask=True)
        with patch.object(b.downloads,'atomic',side_effect=OSError):
            with self.assertRaises(OSError):legacy.select('')
        self.assertTrue(legacy.ask)
        self.assertTrue(b.Browser(self.root).ask)
        legacy.select(str(self.exe))
        self.assertFalse(b.Browser(self.root).ask)

    def test_ask_always_uses_owner_and_original_link(self):
        self.browser.select('',ask=True)
        self.app.winfo_id=Mock()
        with patch('window_style.native_handle',return_value=123),patch.object(b,'choose_app',return_value=True) as choose:
            for url in (self.url,'http://127.0.0.1:8188/'):
                self.assertTrue(b.open_url(self.app,url))
                choose.assert_called_with(url,123)
            self.assertFalse(b.open_url(self.app,'file:///C:/abc'))
            self.assertEqual(choose.call_count,2)
        self.open.assert_not_called()
        self.Popen.assert_not_called()

    def test_cancel_does_not_copy_or_start_waiting(self):
        from component_panel import Center
        from hub_ui import HubPage
        self.browser.select('',ask=True)
        page=Mock(app=self.app,root=self.root,waiting=False,before={'old'},diagnosis='old')
        page.sources.get.return_value=(self.url,'Ab12')
        with patch.object(b,'choose_app',return_value=False) as choose:
            Center.share(page,'quark')
            HubPage.download_ollama(page)
            self.assertEqual(choose.call_count,2)
        self.assertFalse(page.waiting)
        self.assertEqual(page.before,{'old'})
        self.assertEqual(page.diagnosis,'old')
        page.notice.assert_not_called()
        page.copy.assert_not_called()
        page.clipboard_clear.assert_not_called()
        page.clipboard_append.assert_not_called()
        self.app.toast.assert_not_called()

    def test_manual_cancel_does_not_change_choice(self):
        page=Obj(app=self.app,canvas=Mock())
        self.browser.select(str(self.exe))
        picker=b.Picker(page)
        with patch.object(b.filedialog,'askopenfilename',return_value=''):
            picker.choose(2)
        self.assertEqual(self.browser.selected,str(self.exe))
        self.assertEqual(picker.index,2)
        picker.test()
        self.assertEqual(self.Popen.call_args.args[0],[str(self.exe),b.TEST_URL])

    def test_bridge_and_comfy_use_saved_preference(self):
        import component_panel
        from drawing.shelf import Shelf
        from toolbox import engine
        self.browser.select(str(self.exe))
        app=self.app
        app.manager=Mock(pending=set())
        ui=Mock(app=app,web_timer=None,alive=True)
        spec=Mock(port=5100)
        spec.ui_name.return_value='SnowLuma'
        spec.base_url.return_value='http://localhost:5100'
        app.specs={'bridge':spec}
        app.runtimes={'bridge':Obj(state='running',adopted=False,spec=spec,proc=Mock())}
        with patch('managed.local_listener',return_value=True):
            component_panel.Center.open_web(ui,'bridge')
        self.assertEqual(self.Popen.call_args.args[0],[str(self.exe),spec.base_url()])
        Shelf.open_ui(Obj(port=8188,p=Obj(app=app,modules=Obj(owner=Obj(port=None)))))
        self.assertEqual(self.Popen.call_args.args[0],[str(self.exe),f'http://{engine.HOST}:8188/'])
        self.open.assert_not_called()
        self.browser.select('',ask=True)
        ui.notice.reset_mock()
        with patch('managed.local_listener',return_value=True),patch.object(b,'choose_app',return_value=False):
            component_panel.Center.open_web(ui,'bridge')
        ui.notice.assert_called_with('已取消打开 WebUI。')


if __name__=='__main__':
    unittest.main()
