"""Read-only runtime explanations and opt-in startup, independent of Windows autorun."""
from datetime import datetime
from tkinter import messagebox

import links
import managed


def describe(app, key):
    rt = app.runtimes[key]
    gate = getattr(rt,'gate',None)
    usage = app.usage.get(key) or {}
    if rt.adopted:
        source = '外部服务 · 本次林枢只查看状态'
    elif gate:
        source = '林枢按需接口 · ' + gate.status
    elif managed.live(rt):
        source = '本次林枢启动 · 直连'
    else:
        source = '当前没有运行'
    lines = [rt.spec.ui_name(), source, '本机端口：'+str(rt.spec.port or '无')]
    if usage.get('pid') and (rt.adopted or managed.live(rt)) and (not gate or gate.ready):
        lines.append('进程：'+str(usage.get('process') or '未知')+'  ·  PID '+str(usage['pid']))
        if usage.get('created'):
            lines.append('进程启动：'+datetime.fromtimestamp(usage['created']).strftime('%m-%d %H:%M:%S'))
        if usage.get('parent'):
            lines.append('父进程：'+usage['parent']+'（仅供判断来源）')
        fmt=lambda k: str(round(usage[k]))+' MB' if usage.get(k) is not None else '未知'
        lines.append('内存 '+fmt('ram_mb')+'  ·  显存 '+fmt('vram_mb'))
    if gate and getattr(gate,'last_success',0):
        lines.append('最近调用：'+datetime.fromtimestamp(gate.last_success).strftime('%m-%d %H:%M:%S'))
    if rt.adopted:
        lines.append('无需再点启动。是否开机自启尚不确定，请到原启动器查看或停止。')
    elif gate:
        lines.append('端口就绪不代表权重已加载。空闲时可释放按需模型。')
    return '\n'.join(lines)


def show(app,key):
    if key not in app.runtimes:
        return
    messagebox.showinfo('运行说明',describe(app,key),parent=app)


def candidates(app):
    manager=app.manager
    pool=manager.pool
    if not pool or pool.policy.problem or pool.policy.data['profile']=='off':
        return []
    chosen=[]
    for k,s in app.specs.items():
        if pool.policy.rule(k).get('startup') is not True or not pool.handles(s):
            continue
        rt=app.runtimes[k]
        if rt.adopted or manager.active(rt) or k in app._path_issues:
            continue
        if any(j!=k and (manager.active(app.runtimes[j]) or j in chosen)
               and (links.collision(s,t) or links.incompatible(s,t)) for j,t in app.specs.items()):
            app.log('warn',s.name+' · 已跳过自动启用，保留现有服务。')
            continue
        chosen.append(k)
    return chosen


def resume(app,attempts=60):
    if app._closing or app.manager.closing or app.manager.stop_requested:
        return
    if app.manager.busy or getattr(app,'_paths_pending',False):
        if attempts:
            app.after(500,resume,app,attempts-1)
        return
    keys=candidates(app)
    if keys:
        app.manager.request(keys,switch=False)
