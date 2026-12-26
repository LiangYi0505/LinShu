"""Per-installation browser preference. No changes to Windows file associations."""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import webbrowser
from pathlib import Path
from tkinter import TclError, filedialog, messagebox
from urllib.parse import urlsplit

import downloads

TEST_URL = 'https://github.com/LiangYi0505/LinShu'
# SHOpenWithDialog: give the shell the actual URL, not a .url shortcut or a protocol name.
OAIF_EXEC = 0x04
OAIF_HIDE_REGISTRATION = 0x20
OAIF_FILE_IS_URI = 0x80


class OpenAsInfo(ctypes.Structure):
    _fields_=[('file',ctypes.c_wchar_p),('description',ctypes.c_wchar_p),('flags',ctypes.c_uint)]


def choose_app(url, owner=0):
    """The OS handles this one navigation. Never register an association or replay on cancel."""
    if not valid_url(url):
        raise ValueError('只支持 HTTP 或 HTTPS 网页。')
    if os.name!='nt':
        raise OSError('此功能需要 Windows。')
    dialog=ctypes.WinDLL('shell32').SHOpenWithDialog
    dialog.argtypes=[ctypes.c_void_p,ctypes.POINTER(OpenAsInfo)]
    dialog.restype=ctypes.c_long
    info=OpenAsInfo(url,None,OAIF_EXEC|OAIF_HIDE_REGISTRATION|OAIF_FILE_IS_URI)
    result=dialog(owner,ctypes.byref(info)) & 0xffffffff
    if result in (1,0x800704C7,0x80004004):
        return False
    if result:
        raise OSError(f'Windows 无法显示应用选择窗口（{result:08X}）。')
    return True


def local_exe(value):
    if not isinstance(value,str) or not value or len(value)>1024 or any(c in value for c in '\x00\n\r"'):
        return False
    p = Path(value)
    return (p.is_absolute() and not p.drive.startswith('\\') and '..' not in p.parts
            and p.suffix.lower()=='.exe' and ':' not in value[len(p.drive):])


def usable(value):
    if not local_exe(value):
        return False
    try:
        p = Path(value)
        if not p.is_file() or not local_exe(str(p.resolve(strict=True))):
            return False
        with p.open('rb') as f:
            return f.read(2)==b'MZ'
    except (OSError,ValueError,RuntimeError):
        return False


def valid_url(url):
    if not isinstance(url,str) or len(url)>16384 or any(ch in url for ch in '\r\n\t\x00"\\'):
        return False
    if not url.lower().startswith(('https://','http://')):
        return False
    try:
        parsed = urlsplit(url)
        return (bool(parsed.hostname) and not any(c.isspace() for c in parsed.netloc)
                and parsed.username is None and parsed.password is None and parsed.port!=0)
    except ValueError:
        return False


class Browser:
    def __init__(self,root):
        self.config = Path(root)/'linshu_browser.json'
        self.ask = False
        self.selected = ''
        self.warning = ''
        try:
            if self.config.stat().st_size>8192:
                raise ValueError()
            doc = json.loads(self.config.read_bytes())
            path = doc['executable']
            if doc['schema']!=1 or (path!='' and not local_exe(path)):
                raise ValueError()
            ask=doc.get('ask',False)
            if type(ask) is not bool or (ask and path):
                raise ValueError()
            self.ask = ask
            self.selected = path
        except FileNotFoundError:
            pass
        except (OSError,ValueError,TypeError,KeyError,RecursionError):
            self.warning = '浏览器设置读取失败，已暂时跟随系统。重新选择即可保存。'

    def select(self,value,*,ask=False):
        if type(ask) is not bool or (ask and value):raise ValueError("请选择一种打开方式。")
        if value!='' and not usable(value):
            raise ValueError('请选择本机已安装的浏览器 .exe 主程序，不要选快捷方式或安装包。')
        path = str(Path(value)) if value else ''
        data = json.dumps(dict(schema=1,executable=path,ask=ask),ensure_ascii=False,indent=2).encode()
        downloads.atomic(self.config,data)
        self.ask = ask
        self.selected = path
        self.warning = ''

    def launch(self,url,owner=0):
        if not valid_url(url):
            raise ValueError('只支持 HTTP 或 HTTPS 网页。')
        if self.ask:
            return choose_app(url,owner)
        if not self.selected:
            return webbrowser.open(url)
        if not usable(self.selected):
            raise FileNotFoundError('找不到已选浏览器。')
        # Pass the entire URL as one argument. Do not parse shell commands or
        # interpolate a URL into a command string, even for portable browsers.
        subprocess.Popen([self.selected,url],cwd=str(Path(self.selected).parent),shell=False,
                         stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                         close_fds=True)
        return True


def open_url(app,url):
    """True: opened, None: user cancelled, False: failed. Never retry a cancellation."""
    if not valid_url(url):
        if hasattr(app,'toast'):
            app.toast('网址无效，未打开。','error')
        return False
    browser = getattr(app,'link_browser',None)
    if isinstance(browser,Browser) and browser.ask:
        from window_style import native_handle
        try:
            owner=native_handle(app) if hasattr(app,'winfo_id') else 0
            return True if browser.launch(url,owner) else None
        except (OSError,AttributeError,TclError):
            if hasattr(app,'toast'):
                app.toast('无法打开 Windows 选择窗口，请在设置中选「跟随系统」或手动指定浏览器。','error')
            return False
    try:
        opened = browser.launch(url) if isinstance(browser,Browser) else webbrowser.open(url)
        if opened:
            return True
    except (OSError,ValueError,webbrowser.Error):
        pass
    if isinstance(browser,Browser) and browser.selected:
        if not messagebox.askyesno('打开网页','找不到指定的浏览器。可在「设置 → 打开链接的浏览器」重新选择。\n'
                                   '仅这一次用系统默认浏览器打开吗？',parent=app):
            return None
        try:
            if webbrowser.open(url):
                return True
        except (OSError,ValueError,webbrowser.Error):
            pass
    if hasattr(app,'toast'):
        app.toast('浏览器未打开，请在设置中更换浏览器。','error')
    return False


class Picker:
    """Inline, themed settings; installation checks are never done during painting."""
    def __init__(self,page):
        self.page = page
        self.pref = page.app.link_browser
        self.items = ('跟随系统','每次询问')
        self.refresh()

    def refresh(self):
        chosen = self.pref.selected
        self.index = 2 if chosen else 1 if self.pref.ask else 0
        self.custom = self.index==len(self.items)
        self.caption = Path(chosen).name if self.custom else self.items[self.index]
        self.issue = self.pref.warning
        if chosen and not usable(chosen):
            self.issue = '找不到 '+self.caption+'，请重新选择浏览器。'

    def choose(self,index):
        page = self.page
        if index==len(self.items):
            path = filedialog.askopenfilename(parent=page.app,title='选择浏览器的主程序（.exe）',
                                              filetypes=[('浏览器程序','*.exe')])
            if not path:
                return
        else:
            path = ''
        try:
            self.pref.select(path,ask=index==1)
        except (OSError,ValueError) as ex:
            page.app.toast(str(ex) if isinstance(ex,ValueError) else '浏览器设置保存失败，已保留原选择。','error')
            return
        self.refresh()
        page.canvas.schedule()
        page.app.toast('已选择「'+self.caption+'」')

    def test(self):
        open_url(self.page.app,TEST_URL)

    def height(self,width):
        return 146

    def draw(self,c,left,y,width):
        from functools import partial
        from themes import palette as P
        x,end = left+24,left+width-24
        h = self.height(width)
        c.rect(left,y,width,h,15,P.PANEL,P.LINE)
        self.page.section(c,x,y+32,'打开链接的浏览器','link',P.ACCENT,P.TINT)
        c.button(end-112,y+14,112,36,'browser-test',self.test,'link','测试打开',
                 tip='按当前设置打开林枢 GitHub 主页',bg=P.TINT,hover=P.TINT_HOVER,col=P.ACCENT,n=16,bold=True)
        if self.pref.ask:
            sub = '每次打开链接时，从 Windows 弹窗里选一个浏览器。按 Esc 取消。'
        elif self.custom:
            sub = '只在林枢中使用 '+self.caption+'。点击文件名可以更换。'
        else:
            sub = '直接用 Windows 默认浏览器打开。想自己选？点「每次询问」。'
        c.label(x,y+66,self.issue or sub,13,P.RED if self.issue else P.SUB,limit=end-x)

        # Keep the portable-browser escape hatch smaller than the two common choices.
        manual_w = min(160,(end-x-16)//3)
        main_w = (end-x-manual_w-16)//2
        tips = ('使用 Windows 默认浏览器','打开链接时由 Windows 列出可用应用',
                self.pref.selected or '便携浏览器不在系统列表里？手动选择它的 .exe 文件')
        for i,title in enumerate((*self.items,self.caption if self.custom else '手动指定…')):
            bx = x+i*(main_w+8)
            bw = main_w if i<2 else end-bx
            by = y+86
            selected = i==self.index
            key = 'browser-'+str(i)
            active = c.active==key
            color = P.ACCENT if selected else P.MAIN if active else P.SUB
            bg = (P.TINT_HOVER if active else P.TINT) if selected else (P.HOVER if active else P.FIELD)
            c.rect(bx,by,bw,36,9,bg,P.ACCENT_EDGE if selected else P.LINE)
            icon = 'check' if selected else 'folder' if i==2 else None
            if icon:
                c.icon(bx+17,by+18,icon,color,15)
            c.label(bx+bw//2+(8 if icon else 0),by+18,title,13,color,selected,'center',
                    limit=bw-(40 if icon else 14))
            c.hit(bx,by,bw,36,key,partial(self.choose,i),tips[i])
