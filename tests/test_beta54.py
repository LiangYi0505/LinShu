"""Offline integration checks for connection pickers. No live probes or user configuration."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from drawing import assets, connector, shelf
from toolbox import bridge, choices, panel


def fixture(p, home):
    lib = NS(file=home/'library.json', engines=NS(home=home/'runtime'), store=home/'models')
    p.app.library = lib
    p.storage = assets.Storage.from_library(lib)
    p.external = None
    p.notice, p.run, p.busy, p.error, p.status = Mock(), Mock(), False, False, ''
    m = panel.Panel(p)
    m.visible = True
    m.endpoint = connector.Endpoint(Path('E:/绘画/ComfyUI-aki/ComfyUI'), 8188, True)
    second = connector.Endpoint(Path('E:/绘画/轻量版/ComfyUI'), 8188, False)
    third = connector.Endpoint(Path('E:/绘画/工作室/ComfyUI'), 8190, False)
    m.endpoints = [m.endpoint, second, third]
    m.installations = {m.endpoint.root: ('绘世整合包', ''), second.root: ('便携版', ''),
                       third.root: ('已有安装', '请先从原启动器启动')}
    m.bots = [bridge.Bot(Path('E:/AstrBot')/tag/'core/data/cmd_config.json',
                         f'{name} · {tag} · {state}', state == '运行中')
              for name, tag, state in [('小林', 'c3e2078a', '运行中'), ('小林', '20c16d71', '未启动'),
                                      ('画室助手', '9bdd8ef3', '运行中')]]
    m.bot = m.bots[0]
    def plan(name, size, custom=False):
        route = {'workflow': {'1': {'inputs': {'width': size, 'height': size}}}}
        return connector.Plan(name, 'sd15', route, custom)
    m.selected = plan('SD 1.5 · 日常插画', 512)
    m.session = connector.Session(m.endpoint, 'ComfyUI', 0, {}, {},
                                  [m.selected, plan('水彩风景', 768, True)])
    m.profiles = {m.bot: dict(active=True, title=m.selected.title, port=8188, route=m.selected.route),
                  m.bots[-1]: {'problem': True}}
    return m


class Choices(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.m = fixture(NS(app=NS()), Path(tmp.name))

    def test_same_port_separate_installations(self):
        m = self.m
        with patch.object(choices.mp, 'show') as popup, patch.object(m.owner, 'start') as start:
            m.choose_endpoint()
            _, anchor, _, rows, current, pick, actions, _ = popup.call_args.args
            self.assertEqual(anchor, 'comfy-ep')
            self.assertIs(current, m.endpoint)
            self.assertEqual([r.status for r in rows], ['在线', '待启动', '需手动启动'])
            self.assertIn('原启动器', rows[-1].tip)
            self.assertEqual([a.key for a in actions], ['folder', 'address'])
            pick(rows[1].key)
            self.assertIs(m.endpoint, m.endpoints[1])
            start.assert_not_called()
            m.page.run.assert_not_called()
            api = choices.endpoint(m, connector.Endpoint(None, 8188, False))
            self.assertEqual(api.status, '离线')
            self.assertIn('8188', api.detail)

    def test_same_name_no_auto_binding(self):
        m = self.m
        with patch.object(choices.mp, 'show') as popup, patch.object(bridge, 'bind') as bind:
            m.choose_bot()
            rows, _, select, actions = popup.call_args.args[3:7]
            self.assertEqual(rows[0].title, rows[1].title)
            self.assertNotEqual(rows[0].detail, rows[1].detail)
            self.assertIn('已绑定', rows[0].detail)
            self.assertIn('插件需检查', rows[-1].detail)
            self.assertEqual(rows[1].status, '未启动')
            select(rows[1].key)
            with patch.object(panel.filedialog, 'askdirectory', return_value='') as ask:
                select(actions[0].key)
                ask.assert_called_once()
            self.assertIs(m.bot, m.bots[1])
            bind.assert_not_called()
            m.page.run.assert_not_called()

    def test_busy_block_and_workflow_anchor(self):
        m = self.m
        m.visible = False
        with patch.object(choices.mp, 'show') as popup, patch.object(m, 'choose') as choose:
            m.picker()
            self.assertEqual(popup.call_args.args[1], 'draw-model')
            rows, _, pick = popup.call_args.args[3:6]
            self.assertIn('768 × 768', rows[1].detail)
            self.assertEqual(rows[1].status, '导入工作流')
            m.page.busy = True
            pick(rows[1].key)
            m.choose_bot()
            choose.assert_not_called()
            popup.assert_called_once()

    def test_independent_and_manual_when_scan_empty(self):
        s = NS(p=self.m.page, roots={}, root=None, scan=Mock(), browse=Mock())
        with patch.object(choices.mp, 'show') as popup:
            shelf.Shelf.pick(s)
            rows, current, pick, actions = popup.call_args.args[3:7]
            self.assertEqual(rows[0].key, current)
            pick(actions[0].key)
            s.browse.assert_called_once()
            pick(actions[-1].key)
            self.assertFalse(s.independent)
            s.scan.assert_called_once_with(manual=None)


def preview():
    import tkinter as tk
    import studio, themes, frame_capture
    from PIL import Image
    out = Path('temp')
    out.mkdir(exist_ok=True)
    root = tk.Tk()
    root.overrideredirect(True)
    root.geometry('1030x734+10+10')
    root.hide_hint = root.hint = Mock()
    errors = []
    root.report_callback_exception = lambda cls, exc, tb: errors.append(exc)

    def click(widget, key):
        t = next(t for t in widget.targets if t[4] == key)
        for event in ('<ButtonPress-1>', '<ButtonRelease-1>'):
            widget.event_generate(event, x=t[0]+25, y=t[1]+16)
        root.update()

    def opened(key):
        p.canvas.draw()
        click(p.canvas, key)
        menu = p._popup_menu
        assert menu and menu.grab_current() is menu, errors
        menu.draw()
        root.update()
        assert 0 <= menu.winfo_y() <= p.winfo_height()-menu.h
        return menu

    def shot(key, name):
        menu = opened(key)
        img = frame_capture.render(root, str(out/name))
        x, y = menu.winfo_x(), menu.winfo_y()
        return img.crop((x, y, x+menu.w, y+menu.h))

    try:
        with tempfile.TemporaryDirectory() as tmp:
            themes.activate('sky', 'auto')
            p = studio.Page(root, lambda c: m.paint(c), True)
            m = fixture(p, Path(tmp))
            p.pack(fill='both', expand=True)
            root.update()
            root.focus_force()
            root.update()
            p.canvas.draw()
            root.update()
            frame_capture.render(root, str(out/'connections'))
            engine = shot('comfy-ep', 'engines')
            p._popup_menu.event_generate('<Escape>')
            root.update()
            assert not root.grab_current()
            plan = shot('comfy-plan', 'plans')
            click(p._popup_menu, 0)
            m.page.notice.assert_not_called()
            bot = shot('comfy-bot', 'bots')
            assert p._popup_menu.winfo_y() < 500
            click(p._popup_menu, 1)
            assert m.bot is m.bots[1] and not root.grab_current()
            sheet = Image.new('RGB', (max(engine.width, bot.width, plan.width)+32,
                                       engine.height+bot.height+plan.height+64), themes.palette.BASE)
            y = 16
            for img in (engine, bot, plan):
                sheet.paste(img, (16, y))
                y += img.height+16
            sheet.save(out/'choices54.png')
            menu = opened('mod-get')
            menu.event_generate('<ButtonPress-1>', x=-5, y=2)
            root.update()
            assert not root.grab_current()
            themes.activate('pine', 'auto')
            p.canvas.configure(bg=themes.palette.BASE)
            root.geometry('640x566+10+10')
            root.update()
            m.endpoints.extend(connector.Endpoint(None, port, True) for port in range(8200, 8210))
            menu = opened('comfy-ep')
            assert menu.search
            menu.search.insert(0, '8209')
            root.update()
            assert menu.visible[0].key is m.endpoints[-1]
            frame_capture.render(root, str(out/'dark54'))
            menu.search.delete(0, 'end')
            menu.search.insert(0, 'not found')
            menu.search.event_generate('<Return>')
            root.update()
            assert not menu.visible and p._popup_menu is menu
            with patch.object(m, 'manual_port') as manual:
                menu.search.event_generate('<Down>')
                assert menu.cursor == 0
                menu.search.event_generate('<Down>')
                menu.search.event_generate('<Return>')
                root.update()
                manual.assert_called_once()
            assert not root.grab_current() and not errors, errors
            print('OK: connection menus')
    finally:
        root.destroy()


if __name__ == '__main__':
    preview() if '--preview' in sys.argv else unittest.main()
