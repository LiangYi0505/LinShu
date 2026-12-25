"""Per-installation browser preference. No changes to Windows file associations."""
from __future__ import annotations

import json
import os
import re
import subprocess
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox
from urllib.parse import urlsplit

import downloads

TEST_URL = 'https://github.com/LiangYi0505/LinShu'
NAMES = {
    'chrome.exe': 'Chrome', 'msedge.exe': 'Edge', 'firefox.exe': 'Firefox',
    'brave.exe': 'Brave', 'vivaldi.exe': 'Vivaldi', 'opera.exe': 'Opera',
    'browser.exe': 'Yandex', '360se.exe': '360 安全浏览器', '360chrome.exe': '360 极速浏览器',
    '360chromex.exe': '360 极速 X', 'qqbrowser.exe': 'QQ 浏览器', 'sogouexplorer.exe': '搜狗浏览器',
    'thorium.exe': 'Thorium', 'librewolf.exe': 'LibreWolf', 'waterfox.exe': 'Waterfox',
    'floorp.exe': 'Floorp', 'zen.exe': 'Zen', 'arc.exe': 'Arc', 'centbrowser.exe': 'Cent',
    'chromium.exe': 'Chromium', 'firefoxportable.exe': 'Firefox 便携版',
    'googlechromeportable.exe': 'Chrome 便携版', 'maxthon.exe': '傲游',
}
COMMON = (
    'Google/Chrome/Application/chrome.exe', 'Microsoft/Edge/Application/msedge.exe',
    'Mozilla Firefox/firefox.exe', 'BraveSoftware/Brave-Browser/Application/brave.exe',
    'Vivaldi/Application/vivaldi.exe', 'Yandex/YandexBrowser/Application/browser.exe',
    'Tencent/QQBrowser/QQBrowser.exe',
)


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


def registry_paths():
    """Use only executable paths, never launch a registry command or its arguments."""
    if os.name!='nt':
        return
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
            for base,is_command in [(r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths',False),
                                    (r'SOFTWARE\Clients\StartMenuInternet',True)]:
                try:
                    with winreg.OpenKey(hive,base,0,winreg.KEY_READ|view) as group:
                        keys = list(NAMES) if not is_command else [
                            winreg.EnumKey(group,i) for i in range(min(100,winreg.QueryInfoKey(group)[0]))]
                        for key in keys:
                            try:
                                sub = key+r'\shell\open\command' if is_command else key
                                with winreg.OpenKey(group,sub,0,winreg.KEY_READ|view) as entry:
                                    value,kind = winreg.QueryValueEx(entry,'')
                                if kind not in (winreg.REG_SZ,winreg.REG_EXPAND_SZ):
                                    continue
                                value = os.path.expandvars(value).strip()
                                match = re.match(r'^(?:"([^"]+\.exe)"|(.+?\.exe))(?:\s|$)',value,re.I)
                                if match:
                                    yield match.group(1) or match.group(2)
                            except OSError:
                                continue
                except OSError:
                    continue


def installed():
    choices = {}
    found = list(registry_paths())
    for base in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA'):
        if os.environ.get(base):
            found.extend(str(Path(os.environ[base])/p) for p in COMMON)
    for path in found:
        key = Path(path).name.lower()
        if key not in NAMES or key in choices:
            continue
        if key=='browser.exe' and 'yandex' not in path.lower():
            continue
        if usable(path):
            choices[key] = str(Path(path))
    return [(label,choices[k]) for k,label in NAMES.items() if k in choices]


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
        self.selected = ''
        self.warning = ''
        try:
            if self.config.stat().st_size>8192:
                raise ValueError()
            doc = json.loads(self.config.read_bytes())
            path = doc['executable']
            if doc['schema']!=1 or (path!='' and not local_exe(path)):
                raise ValueError()
            self.selected = path
        except FileNotFoundError:
            pass
        except (OSError,ValueError,TypeError,KeyError,RecursionError):
            self.warning = '浏览器设置读取失败，已暂时跟随系统。重新选择即可保存。'

    def select(self,value):
        if value!='' and not usable(value):
            raise ValueError('请选择本机已安装的浏览器 .exe 主程序，不要选快捷方式或安装包。')
        path = str(Path(value)) if value else ''
        data = json.dumps(dict(schema=1,executable=path),ensure_ascii=False,indent=2).encode()
        downloads.atomic(self.config,data)
        self.selected = path
        self.warning = ''

    def launch(self,url):
        if not valid_url(url):
            raise ValueError('只支持 HTTP 或 HTTPS 网页。')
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
    """One action for local WebUIs, official releases and model source links."""
    if not valid_url(url):
        if hasattr(app,'toast'):
            app.toast('网址无效，未打开。','error')
        return False
    browser = getattr(app,'link_browser',None)
    try:
        if isinstance(browser,Browser):
            if browser.launch(url):
                return True
        elif webbrowser.open(url):
            return True
    except (OSError,ValueError,webbrowser.Error):
        pass
    if isinstance(browser,Browser) and browser.selected:
        if not messagebox.askyesno('打开网页','所选浏览器不可用，可在「设置 → 打开链接的浏览器」重新选择。\n'
                                   '仅这一次用系统默认浏览器打开吗？',parent=app):
            return False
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
        self.items = [('跟随系统',''),*installed()]
        self.refresh()

    def refresh(self):
        chosen = self.pref.selected
        self.index = next((i for i,(_,path) in enumerate(self.items)
                           if os.path.normcase(path)==os.path.normcase(chosen)),len(self.items))
        self.custom = self.index==len(self.items)
        self.caption = Path(chosen).name if self.custom else self.items[self.index][0]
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
            path = self.items[index][1]
        try:
            self.pref.select(path)
        except (OSError,ValueError) as ex:
            page.app.toast(str(ex) if isinstance(ex,ValueError) else '浏览器设置保存失败，已保留原选择。','error')
            return
        self.refresh()
        page.canvas.schedule()
        page.app.toast('已选择 '+self.caption+' · 下次打开链接立即生效')

    def test(self):
        open_url(self.page.app,TEST_URL)

    def height(self,width):
        columns = min(6,max(3,(width-40)//139))
        return 102+44*((len(self.items)+columns)//columns)

    def draw(self,c,left,y,width):
        from functools import partial
        from themes import palette as P
        x,end = left+24,left+width-24
        h = self.height(width)
        c.rect(left,y,width,h,15,P.PANEL,P.LINE)
        self.page.section(c,x,y+32,'打开链接的浏览器','link',P.ACCENT,P.TINT)
        c.button(end-112,y+14,112,36,'browser-test',self.test,'link','测试打开',
                 tip='用选中的浏览器打开林枢 GitHub 主页',bg=P.TINT,hover=P.TINT_HOVER,col=P.ACCENT,n=16,bold=True)
        sub = self.issue or '只影响林枢打开的 WebUI、ComfyUI 画布和网页，不更改系统默认浏览器。'
        c.label(x,y+66,sub,13,P.RED if self.issue else P.SUB,limit=end-x)
        options = self.items+[(self.caption if self.custom else '其他浏览器…',self.pref.selected if self.custom else '')]
        columns = min(6,max(3,(width-40)//139),len(options))
        for i,(title,path) in enumerate(options):
            row,col = divmod(i,columns)
            bx = x+(end-x+8)*col//columns
            bw = x+(end-x+8)*(col+1)//columns-8-bx
            by = y+86+row*44
            selected = i==self.index
            key = 'browser-'+str(i)
            custom = i==len(self.items)
            active = c.active==key
            color = P.ACCENT if selected else P.MAIN if active else P.SUB
            bg = (P.TINT_HOVER if active else P.TINT) if selected else (P.HOVER if active else P.FIELD)
            c.rect(bx,by,bw,36,9,bg,P.ACCENT_EDGE if selected else P.LINE)
            icon = 'check' if selected else 'folder' if custom else None
            if icon:
                c.icon(bx+17,by+18,icon,color,15)
            c.label(bx+bw//2+(8 if icon else 0),by+18,title,13,color,selected,'center',
                    limit=bw-(40 if icon else 14))
            tip = path or ('手动选择浏览器的 .exe 主程序' if custom else '使用 Windows 的默认浏览器')
            c.hit(bx,by,bw,36,key,partial(self.choose,i),tip)
