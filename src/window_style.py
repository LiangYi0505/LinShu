"""Native Windows frames for Linshu. Preserve OS drag/resize, snap, shadow and system menu."""
import ctypes
from ctypes import wintypes
import os
import sys
import tkinter as tk

import customtkinter as ctk
from themes import palette as P

# DWM COLORREF is 0x00BBGGRR, not a web RGB integer.
def colorref(rgb):
    return int.from_bytes(bytes.fromhex(rgb.lstrip('#')), byteorder='little')

DARK_MODE = 20
BORDER_COLOR = 34
CAPTION_COLOR = 35
TEXT_COLOR = 36
def frame_colors(colors=None):
    base,main,line=colors or (P.BASE,P.MAIN,P.LINE)
    return {CAPTION_COLOR: colorref(base), TEXT_COLOR: colorref(main),
            BORDER_COLOR: colorref(line)}

def native_handle(window):
    """Tk's client HWND is not the frame. GA_ROOT, unlike GA_ROOTOWNER, stops at this dialog."""
    ancestor = ctypes.WinDLL('user32').GetAncestor
    ancestor.argtypes = (wintypes.HWND, wintypes.UINT)
    ancestor.restype = wintypes.HWND
    client = window.winfo_id()
    return ancestor(client, 2) or client

def paint_frame(window,colors=None):
    if sys.platform != 'win32':
        return
    try:
        if not window.winfo_exists():
            return
        hwnd = native_handle(window)
        setter = ctypes.WinDLL('dwmapi').DwmSetWindowAttribute
        setter.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
        setter.restype = ctypes.c_long

        def put(attribute, number):
            value = wintypes.DWORD(number)
            return setter(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)) == 0

        flag=int(not P.light)
        dark=put(DARK_MODE, flag) or put(19, flag)  # older Windows 10 builds
        accepted = {}
        if sys.getwindowsversion().build >= 22000:
            for attr, value in frame_colors(colors).items():
                accepted[attr] = put(attr, value)
        window._native_frame_status = hwnd, dark, accepted
    except (tk.TclError, OSError, AttributeError):
        # If desktop composition is unavailable, leave the system frame intact.
        return

def install_frame(window):
    if sys.platform != 'win32':
        return
    def mapped(event):
        if event.widget is window:
            paint_frame(window)
    # Tk may replace the frame HWND when an owned window becomes transient or is restored.
    window.bind('<Map>', mapped, add='+')
    window.after_idle(paint_frame, window)

class PanelDialog(ctk.CTkToplevel):
    # CTk normally styles an early, temporary HWND and runs update() inside its constructor.
    # Set the colors on the final transient frame instead, without the hide/show cycle.
    _deactivate_windows_window_header_manipulation = True

    def __init__(self, master, **options):
        super().__init__(master, **options)
        self.transient(master)
        if sys.platform == 'win32':
            self.iconbitmap(os.path.join(os.path.dirname(__file__), 'linshu.ico'))
        install_frame(self)

