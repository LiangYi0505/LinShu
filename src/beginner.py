"""Opt-in local chat bundles. Reuse the normal installer and its serial API tests."""
from functools import partial
import shutil

import download_nodes as dn
import downloads,local_resources
import machine_fit
import recognize as r
import starter
import setup_choices
import scenes
from tkinter import messagebox


def plan(lib, specs, issues, recipe, nodes, app=None):
    if recipe['kind'] != r.CHAT or starter.CATALOG.get(recipe['repo']) != recipe:
        raise ValueError('模型目录已变化，请重新选择对话模型。')
    key = next((k for k, v in lib.entries.items() if v.get('repo') == recipe['repo']), None)
    item = lib.entries.get(key, {})
    valid = bool(key and key not in issues and key in specs and item.get('passed') and
                 item.get('enabled') and item.get('kind') == r.CHAT and specs[key].port and
                 specs[key].command and specs[key].final_category() == r.CHAT)
    chat = dict(kind=r.CHAT, recipe=recipe, title='本地聊天', name=recipe['name'],
                key=key, new=key is None, valid=valid)
    rows = [chat, *starter.plan(lib,specs,True,issues)]
    if app is not None:
        rows.extend(scenes.resolve(app,('asr','tts'),0,True))
        if recipe['family']=='角色扮演':
            # Keep both optional. Reuse existing services before suggesting any download.
            intent,mood=scenes.resolve(app,('intent','mood'),1,True)
            if rows[3]['new']:rows[3]=intent
            rows.append(mood)
    for row in rows:
        v = row['recipe']
        if row['new']:
            row['routes'] = nodes.routes(v) if dn.supports(v,nodes.choice) else nodes.order(v)
            row['bytes'] = v['size']
            row['source'] = dn.LABEL[row['routes'][0]]+' · '+v['license']
        else:
            row['bytes'] = 0
            row['source'] = '复用已配置服务' if row['valid'] else '已有记录，需单独修复'
    return rows


def selected(rows, choices):
    keys = set(choices)
    if 'rank' in keys and 'kb' not in keys:raise ValueError('加强排序需要先勾选知识库检索。')
    choices_by_id=dict(zip(('kb','rank','judge','asr','tts','mood'),rows[1:]))
    if not keys<=choices_by_id.keys():
        raise ValueError('配套选项已变化。')
    return [rows[0]] + [row for key,row in choices_by_id.items() if key in keys]


def preflight(page, rows):
    queue = page.app.transfers.snapshots()
    pending = {j['ref'] for j in queue if j['state']!='已完成'}
    if page.lib.error:
        raise ValueError(page.lib.error)
    for row in rows:
        if row['new'] and downloads.identity(row['recipe']) in pending:
            raise ValueError(row['name']+' 已有下载任务，请先在下载中心处理。')
        if not row['new'] and not row['valid'] and not row.get('local') and not row.get('verified'):
            raise ValueError(row['name']+' 已有未就绪记录，请先在模型详情修复，未修改原配置。')
    page.refresh_space()
    need = sum(t['bytes'] for t in rows)
    reserve = sum(max(0,j['total']-j['done']) for j in queue if j['state'] in downloads.ACTIVE)
    modes={scenes.runtime(t['recipe']) for t in rows if not t['valid']}
    extra=sum(scenes.EXTRA[k]*r.SIZE for k in modes if not page.lib.engines.ready(k))
    if extra:
        home=page.lib.engines.home.resolve()
        if home.anchor.lower()==page.lib.store.resolve().anchor.lower():
            need+=extra
        elif shutil.disk_usage(home.anchor).free<extra:
            raise ValueError('运行环境所在盘请留出 '+r.human(extra)+'。')
    if need+reserve+128*r.SIZE>page.free:
        raise ValueError('剩余空间不足，已计入正在下载的任务和运行环境。')


def open_setup(page, recipe, *, return_to_chat=False):
    if page.busy or page.app.manager.busy:
        return page.app.toast('请先等待当前操作完成。')
    app=page.app
    try:
        rows=plan(page.lib,app.specs,app._path_issues,recipe,page.nodes,app)
    except (OSError, ValueError, KeyError) as exc:
        return app.toast(str(exc),'error')
    return local_resources.preflight(page,[recipe] if rows[0]['new'] else [],
        lambda found:confirm_setup(page,recipe,rows,found,return_to_chat))


def confirm_setup(page,recipe,rows,found,return_to_chat=False):
    app=page.app
    try:
        local_resources.apply(rows,found,page.lib.entries,app)
        for row in rows:
            if not row['new'] and row['bytes']:
                row.update(bytes=0,source='已有相同文件 · 原地检测',verified=True)
        chat,embed,rank,judge,asr,tts,*extra=rows
        fit=machine_fit.evaluate(recipe,page.fit_data) if page.fit_time else None
        hint=(fit.label+' · '+fit.reason) if fit else '尚未完成硬件评估'
        options=[
            ('kb','知识库检索 · 从资料中找答案',embed['name']+' · '+embed['source'],embed['bytes']),
            ('rank','加强排序 · 会同时选中检索',rank['name']+' · '+rank['source'],rank['bytes']),
            ('judge','意图分类 · 给插件判断问题类型',
             judge['name']+' · '+judge['source']+'。首次需另留 3 GiB 运行环境。',judge['bytes'])]
        if extra:
            mood=extra[0]
            detail=mood['name']+' · '+mood['source']
            if mood['new'] and not page.lib.engines.ready('judge'):
                detail+=' · 与意图分类共用 ONNX 环境，合计另留 3 GiB'
            options.insert(0,('mood','识别台词情绪 · 供插件使用，不改变角色回复',detail,mood['bytes']))
        for row,caption in ((asr,'语音转文字'),(tts,'文字朗读')):
            mode=row['role']
            detail=row['name']+' · '+row['source']
            if row['new'] and not page.lib.engines.ready(mode):
                detail+=' · 环境另留 '+str(scenes.EXTRA[mode]//1024)+' GiB'
            options.append((mode,caption,detail,row['bytes']))
        keys=setup_choices.choose(app,'一键配置',recipe['name'],
            '只聊天？直接点下方「一键配置」。\n'+chat['source']+' · '+hint+
            '\n逐个安装并测试。配套是独立接口，不会自动接管聊天或 AstrBot。'+
            '\n模型位置：'+str(page.lib.store)+'\n首选不可用时自动换源。运行环境另计。',
            options,chat['bytes'],'一键配置')
        if keys is None:
            if return_to_chat and app.content_page is page and not app._closing:
                app.after_idle(lambda:app.open_quick_start('chat') if app.content_page is page and not app._closing else None)
            return
        rows=selected(rows,keys)
    except (OSError, ValueError, KeyError) as exc:
        return app.toast(str(exc),'error')
    return local_resources.preflight(page,[t['recipe'] for t in rows[1:] if t['new']],
        lambda hits:start_selected(page,recipe,rows,keys,hits))


def start_selected(page,recipe,rows,keys,hits):
    app=page.app
    chat=rows[0]
    try:
        local_resources.apply(rows,hits,page.lib.entries,app)
        for t in rows:
            if not t['new'] and t['bytes']:t.update(bytes=0,verified=True)
        preflight(page,rows)
        if hits:
            lines=['沿用 '+v['name'] if not v['new'] else '下载 '+v['name'] for v in rows]
            if not messagebox.askokcancel('已找到本机配套','\n'.join(lines)+'\n\n实际需下载 '+r.human(sum(t['bytes'] for t in rows))+'，继续配置？',parent=app):return
    except (OSError, ValueError, KeyError) as exc:
        return app.toast(str(exc),'error')
    def next_step():
        key=chat.get('installed') or chat['key']
        if page.quit_pending or app._closing or app.content_page is not page or key not in app.specs:
            return
        tip='\n检索已就绪。要接入机器人，打开「首页 → 连接机器人 → 让 AstrBot 查资料」。' if 'kb' in keys else ''
        if messagebox.askyesno('模型已就绪','现在打开聊天体验？'+tip,parent=app):
            app.open_lab(key)
    if all(row['valid'] for row in rows):
        return next_step()
    def done(events):
        app.rebuild()
        for ok,msg in events:
            app.log('ok' if ok else 'err',msg)
        errors=[s for ok,s in events if not ok]
        key=chat.get('installed') or chat['key']
        ready=key in app.specs and app.library.entries.get(key,{}).get('passed')
        state='失败' if errors else '已完成'
        note='已停止，之前安装好的模型仍可使用。' if page.cancel.is_set() else (
              '部分功能未就绪：'+errors[0] if errors else '配置完成，点「开始聊天」试试。')
        app.setup_result=dict(id='last-setup',name=recipe['name'],recent=True,state=state,
                              note=note,key=key if ready else None,total=0,done=0)
        if page.cancel.is_set():
            app.toast('已停止，保留已完成的模型。')
        elif errors:
            raise ValueError('部分配置失败，已保留完成项：'+'；'.join(errors))
        else:
            app.toast('配置完成，可在体验页开始聊天。')
            app.after_idle(next_step)
    work=partial(starter.deploy,page.lib,dict(app.specs),page.host,rows)
    app.setup_result=None
    page.run('一键配置 · '+recipe['name'],work,done)
