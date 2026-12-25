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

    def test_two_versions_of_same_browser_deduped(self):
        with patch.object(b,'registry_paths',return_value=[str(self.exe)]*2),patch.dict(b.os.environ,{},clear=True):
            self.assertEqual(b.installed(),[('Firefox',str(self.exe))])

    def test_manual_cancel_does_not_change_choice(self):
        page=Obj(app=self.app,canvas=Mock())
        with patch.object(b,'installed',return_value=[('Firefox',str(self.exe))]):
            picker=b.Picker(page)
        picker.choose(1)
        with patch.object(b.filedialog,'askopenfilename',return_value=''):
            picker.choose(2)
        self.assertEqual(self.browser.selected,str(self.exe))
        self.assertEqual(picker.index,1)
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


if __name__=='__main__':
    unittest.main()
