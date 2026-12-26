"""Test helper: render only an owned Tk window, including its Win32 non-client frame."""
from ctypes import byref,create_string_buffer,WinDLL,c_void_p,c_int,c_uint32,c_long,c_uint16,Structure,sizeof
from ctypes.wintypes import RECT,HWND,POINT,DWORD,HDC,BOOL
from PIL import Image
from window_style import native_handle

def render(win, name):
    hwnd=native_handle(win)
    user=WinDLL('user32',use_last_error=True)
    gdi=WinDLL('gdi32',use_last_error=True)
    dwm=WinDLL('dwmapi',use_last_error=True)
    def invoke(api,fun,restype,types,*args):
        f=getattr(api,fun)
        f.argtypes=types
        f.restype=restype
        return f(*args)
    box=RECT()
    assert invoke(user,'GetWindowRect',BOOL,[HWND,c_void_p],hwnd,byref(box))
    w,h=box.right-box.left, box.bottom-box.top
    class Bmp(Structure):
        _fields_=[('size',DWORD),('width',c_long),('height',c_long),('planes',c_uint16),('bits',c_uint16),
                  ('compression',DWORD),('image',DWORD),('x',c_long),('y',c_long),('used',DWORD),('important',DWORD)]
    bmp=Bmp(sizeof(Bmp),w,-h,1,32,0,w*h*4,0,0,0,0)
    src=invoke(user,'GetWindowDC',HDC,[HWND],hwnd)
    dc=invoke(gdi,'CreateCompatibleDC',HDC,[HDC],src)
    bitmap=invoke(gdi,'CreateCompatibleBitmap',c_void_p,[HDC,c_int,c_int],src,w,h)
    old=invoke(gdi,'SelectObject',c_void_p,[HDC,c_void_p],dc,bitmap)
    try:
        assert invoke(user,'PrintWindow',BOOL,[HWND,HDC,DWORD],hwnd,dc,2)
        invoke(gdi,'SelectObject',c_void_p,[HDC,c_void_p],dc,old)
        buf=create_string_buffer(w*h*4)
        assert invoke(gdi,'GetDIBits',c_int,[HDC,c_void_p,c_uint32,c_uint32,c_void_p,c_void_p,c_uint32],dc,bitmap,0,h,buf,byref(bmp),0)
        img=Image.frombytes('RGB',(w,h),buf.raw,'raw','BGRX')
    finally:
        invoke(gdi,'SelectObject',c_void_p,[HDC,c_void_p],dc,old)
        invoke(gdi,'DeleteObject',BOOL,[c_void_p],bitmap)
        invoke(gdi,'DeleteDC',BOOL,[HDC],dc)
        invoke(user,'ReleaseDC',c_int,[HWND,HDC],hwnd,src)
    visible=RECT()
    if invoke(dwm,'DwmGetWindowAttribute',c_long,[HWND,DWORD,c_void_p,DWORD],hwnd,9,byref(visible),sizeof(visible))==0:
        img=img.crop((visible.left-box.left,visible.top-box.top,visible.right-box.left,visible.bottom-box.top))
    img.save(name+'.png')
    print(name, img.size, 'titlebar',img.getpixel((int(img.width*.7),15)),flush=True)
    return img

