"""Regression checks: no live model command or user configuration write."""
import ctypes
import copy
import tempfile
import traceback
from pathlib import Path
from unittest.mock import patch
import ai_model_center as m

tmp = tempfile.TemporaryDirectory()
m.CONFIG_FILE = str(Path(tmp.name)/'draft.json')
m.ctk.deactivate_automatic_dpi_awareness()
ctypes.windll.shcore.SetProcessDpiAwareness(1)
m.App._build_tray = lambda self:None
m.App.start_watch = lambda self:None
samples = {
    'alpha': m.ModelSpec(key='alpha',name='test-model',display_name='本地测试',
            category='排序模型',command=['C:\\my files\\bin.exe','--path','C:\\my files\\model','--flag','a"b',''],
            cwd='C:\\my files',port=3210,env={'EXAMPLE':'one'},conflicts=['beta']),
    'beta': m.ModelSpec(key='beta',name='test-bridge',display_name='桥接',
            category=m.BRIDGE,command=['node','bridge'],is_bridge=True,webui_password='test-only')
}
m.specs_from_catalog = lambda root=None:copy.deepcopy(samples)
a = m.App()
failures = []
done = False

def fail(*exc):
    traceback.print_exception(*exc)
    failures.append('callback')
    a.after(100,a.destroy)

a.report_callback_exception = fail

def click(canvas,key):
    x,y,x2,y2,*_ = next(t for t in canvas.targets if t[4]==key)
    for event in ('<ButtonPress-1>','<ButtonRelease-1>'):
        canvas.event_generate(event,x=int((x+x2)/2),y=int((y+y2)/2))

def steps():
    global done
    yield 240
    d = a.open_config('alpha')
    yield 300
    assert d.parse_command(d.cmd_default)==samples['alpha'].command
    assert d.snapshot()==d.baseline
    assert d.address()==samples['alpha'].base_url()
    for raw in ['','""','a "unbalanced']:
        try:
            d.parse_command(raw)
            raise AssertionError('invalid command accepted')
        except ValueError:
            pass
    d.port.set('123456')
    click(d.canvas,'save')
    yield 100
    assert d.invalid==d.e_port and not Path(m.CONFIG_FILE).exists()
    d.port.set('4567')
    d.alias.set('更改别名')
    yield 90
    assert d.address().endswith(':4567')
    click(d.canvas,'category')
    yield 90
    assert d.picker is not None and d.picker.winfo_ismapped()
    click(d.picker,m.BRIDGE)
    yield 90
    assert d.v_category.get()==m.BRIDGE
    click(d.canvas,'高级选项')
    yield 220
    assert d.e_pwd.winfo_ismapped() and d.e_pwd.cget('show')
    click(d.canvas,'reveal')
    yield 50
    assert not d.e_pwd.cget('show')
    d.t_env.replace('1.0','end-1c','{"broken":}')
    yield 90
    click(d.canvas,'save')
    yield 110
    assert d.invalid==d.t_env and not Path(m.CONFIG_FILE).exists()
    d.t_env.replace('1.0','end-1c','{"X":"test"}')
    yield 90
    click(d.canvas,'format')
    yield 80
    assert '\n' in d.t_env.get('1.0','end-1c')
    with patch.object(m.messagebox,'askyesno',return_value=True):
        click(d.canvas,'reset')
    yield 100
    assert d.baseline==d.snapshot()
    click(d.canvas,'常规配置')
    yield 90
    click(d.canvas,'expand')
    for attempt in range(20):
        yield 40
        if d.e_cmd.winfo_ismapped() and d.e_cmd.winfo_height()>300:break
    assert d.expanded and d.e_cmd.winfo_height()>300
    d.close()
    yield 210
    click(d.canvas,'toggle')
    d.alias.set('已编辑')
    yield 90
    with patch.object(m,'save_config',side_effect=OSError('test')):
        d._save()
    yield 90
    assert a.specs['alpha']==samples['alpha'] and d.winfo_exists()
    assert d.message.startswith('未保存')
    click(d.canvas,'save')
    yield 120
    assert not d.winfo_exists()
    assert Path(m.CONFIG_FILE).is_file()
    assert a.specs['alpha'].command==samples['alpha'].command
    assert a.specs['alpha'].display_name=='已编辑'
    assert not a.specs['alpha'].hide_window
    assert a.specs['alpha'].conflicts==['beta']
    assert a.specs['beta'].webui_password==samples['beta'].webui_password
    d = a.open_config('beta')
    d.switch(1)
    yield 180
    assert d.e_pwd.cget('show') and d.e_pwd.get()==samples['beta'].webui_password
    d.alias.set('改名')
    d._save()
    assert a.specs['beta'].webui_password==samples['beta'].webui_password
    print('PASS: fields, category, bridge, JSON, format, cancel/reset, command, port, save, disk error, reload')
    done = True
    a.destroy()

flow=steps()
def step():
    try:
        a.after(next(flow),step)
    except StopIteration:
        pass
a.after(60,step)
a.after(14000,a.destroy)
a.mainloop()
tmp.cleanup()
assert done and not failures

