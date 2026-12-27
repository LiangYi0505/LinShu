"""Explicit, instance-scoped AstrBot v4 operations. No login storage or downloaded code in LinShu."""
from dataclasses import replace
import http.client
import json
import re
import time
import uuid

import agent_service as svc
import astrbot_link as ab
import companion as co


def check_target(report):
    path=report.path
    if path.resolve()!=path or co.stamp(path)!=report.stamp:
        raise ValueError('实例位置已变化，请重新检查。')
    return ab.read(path)[1]


def config(path,name):
    if name not in co.BY_NAME:raise ValueError('不在陪伴清单内。')
    return path.parent/'config'/(name+'_config.json')


def read_config(p):
    if p.resolve()!=p or not p.is_file() or p.stat().st_nlink!=1 or p.stat().st_size>4*1024**2:
        raise ValueError('插件设置文件不可用，未覆盖。')
    raw=p.read_bytes()
    try:
        if not isinstance(json.loads(raw,object_pairs_hook=ab.unique),dict):raise ValueError()
    except (ValueError,RecursionError):
        raise ValueError('插件设置格式不兼容，未覆盖。') from None
    return raw


def history(path):
    return ab.journal(path)/'companion'


def snapshot(report):
    """Only the four JSON settings. No account files, chat history or memory databases."""
    check_target(report)
    path=report.path
    files={}
    for name in co.BY_NAME:
        p=config(path,name)
        if p.exists():files[name]=read_config(p)
    if not files:return 0
    ab.safe_dir(ab.journal(path))
    root=ab.safe_dir(history(path))
    folder=root/(time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8])
    folder.mkdir()
    manifest={}
    for name,raw in files.items():
        item=folder/(name+'.bak')
        ab.atomic(item,raw)
        if read_config(item)!=raw:raise ValueError('备份校验失败，已停止。')
        manifest[name]=ab.checksum(raw)
    if any(read_config(config(path,n))!=b for n,b in files.items()):
        raise ValueError('备份时设置发生变化，请重新检查。')
    ab.atomic(folder/'index.json',ab.encode({'scope':ab.checksum(str(path).casefold().encode()),'files':manifest}))
    return len(files)


def backups(report):
    check_target(report)
    directory=history(report.path)
    if not directory.is_dir() or directory.resolve()!=directory:return []
    rows=[]
    scope=ab.checksum(str(report.path).casefold().encode())
    for folder in sorted(directory.iterdir(),reverse=True):
        if not re.fullmatch(r'\d{8}-\d{6}-[a-f0-9]{8}',folder.name):continue
        try:
            meta=read_config(folder/'index.json')
            data=json.loads(meta)
            if data.get('scope')!=scope or not isinstance(data.get('files'),dict):continue
            for name,digest in data['files'].items():
                if name not in co.BY_NAME:continue
                dest=config(report.path,name)
                if not dest.exists():continue
                current=ab.checksum(read_config(dest))
                if current!=digest:rows.append((folder.name,name,current))
        except (ValueError,OSError,RuntimeError):continue
        if len(rows)>=40:break
    return rows


def restore(report,selection):
    if ab.running(report.path):raise ValueError('先在启动器停止这个实例，再恢复设置。')
    if selection not in backups(report):raise ValueError('设置或备份已变化，请重新选择。')
    label,name,current=selection
    path=report.path
    folder=history(path)/label
    meta=json.loads(read_config(folder/'index.json'))
    raw=read_config(folder/(name+'.bak'))
    if meta['scope']!=ab.checksum(str(path).casefold().encode()) or ab.checksum(raw)!=meta['files'][name]:
        raise ValueError('备份校验失败，已保留当前设置。')
    p=config(path,name)
    old=read_config(p)
    if ab.checksum(old)!=current:raise ValueError('当前配置已变化，未覆盖。')
    snapshot(report)
    check_target(report)
    if ab.running(path):raise ValueError('实例已启动，未覆盖现有设置。')
    ab.atomic(p,raw,expected=old)
    if read_config(p)!=raw:raise ValueError('写入后校验失败，请检查备份。')
    return co.BY_NAME[name].title+'设置已恢复，恢复前的版本也已备份。'


class Session:
    """One operation, one loopback process. Never follow redirects or persist the supplied plugin key."""
    def __init__(self,report,key):
        check_target(report)
        if not report.automatic or ab.core_version(report.path.parent.parent)!=report.version or svc.dashboard(report.path)!=report.port:
            raise ValueError('需要已启动的本机 AstrBot 4.30+ HTTP 面板。也可以在面板手动安装。')
        if not key or not key.isascii() or not key.isprintable() or len(key)>1024:
            raise ValueError('请填写此实例的 plugin 权限 API 密钥。')
        self.pid=svc.owner(report.path,report.port)
        if not self.pid:raise ValueError('无法核对面板进程，请重新检查。')
        self.report=report
        self.key=key

    def request(self,plugin=None):
        target='/api/v1/plugins'
        data=None
        if plugin is not None:
            if co.BY_NAME.get(plugin.name)!=plugin:raise ValueError('插件来源不在内置清单。')
            target+='/install/github'
            data=ab.encode({'repository':plugin.repo,'download_url':plugin.archive})
        report=self.report
        check_target(report)
        conn=http.client.HTTPConnection(svc.eng.HOST,report.port,timeout=240 if data else 10)
        try:
            conn.connect()
            if svc.owner(report.path,report.port,conn.sock.getsockname())!=self.pid:
                raise ValueError('本机面板已切换，未发送密钥。')
            conn.request('POST' if data else 'GET',target,data,
                         {'X-API-Key':self.key,'Content-Type':'application/json','Connection':'close'})
            res=conn.getresponse()
            if res.status in (401,403):raise ValueError('请检查当前实例的密钥是否有 plugin 权限。')
            if res.status!=200:raise ValueError('面板返回 HTTP '+str(res.status)+'，可在 AstrBot 手动操作。')
            value=json.loads(res.read(4*1024*1024))
            if not isinstance(value,dict) or value.get('status')!='ok':
                raise ValueError('面板未完成操作，请在 AstrBot 查看插件日志和依赖。')
            return value.get('data')
        except (http.client.HTTPException,OSError,json.JSONDecodeError,UnicodeError,RecursionError):
            raise ValueError('面板未正常响应，请先刷新检查结果，不要重复安装。') from None
        finally:conn.close()

    def states(self):
        data=self.request()
        if not isinstance(data,list):raise ValueError('面板返回的插件列表格式不兼容。')
        live={}
        for row in data:
            if not isinstance(row,dict) or not isinstance(row.get('name'),str):
                raise ValueError('插件列表不完整，请在面板检查。')
            names={name.lower() for name in (row['name'],row.get('root_dir_name')) if isinstance(name,str)}
            for name in names:
                if name not in co.BY_NAME:continue
                if name in live:raise ValueError('存在同名插件，请在面板核对。')
                live[name]=row
        states=co.local_plugins(self.report.path,check_target(self.report))
        result=[]
        for s in states:
            info=live.get(s.plugin.name)
            if not info:
                result.append(s if s.missing else replace(s,live='未加载'))
                continue
            ver=str(info.get('version','')).lstrip('v')
            label='加载失败' if info.get('failed') else '已启用' if info.get('activated') is True else '未启用'
            if info['name'].lower()!=s.plugin.name or s.missing or s.version.lstrip('v')!=ver:label='版本待核对'
            result.append(replace(s,live=label))
        return tuple(result)


def run(report,key,plan,cancel,notify):
    """Install missing packages only; a failed/ambiguous POST is never retried automatically."""
    session=Session(report,key)
    states=session.states()
    if not plan:return states,'已向当前实例核对插件加载状态。'
    if tuple(plan)!=report.plan({p.name for p in plan}):
        raise ValueError('清单已过期，请重新检查。')
    if any(not s.missing for s in states if s.plugin in plan):
        raise ValueError('插件状态已变化，未覆盖已有安装。请重新检查。')
    if cancel.is_set():return states,'已取消。'
    notify('正在备份此实例已有的陪伴插件设置…')
    snapshot(report)
    count=0
    for plugin in plan:
        if cancel.is_set():break
        notify('正在准备 '+plugin.title+'  ·  '+str(count+1)+' / '+str(len(plan)))
        try:
            current=co.inspect(report.path)
            if (not current.automatic or current.stamp!=report.stamp or current.version!=report.version or current.port!=report.port
                    or plugin not in current.plan({plugin.name})):
                raise ValueError('实例或插件发生变化，请重新检查。')
            state=next(s for s in session.states() if s.plugin==plugin)
            if not state.missing:raise ValueError('插件已存在，不覆盖。')
            if cancel.is_set():break
            session.request(plugin)
            states=session.states()
            row=next(s for s in states if s.plugin==plugin)
            if row.status!='已启用' or row.version.lstrip('v')!=plugin.version:
                raise ValueError('请在面板检查版本、依赖及启用状态。')
            count+=1
        except ValueError as exc:
            raise ValueError('已完成 '+str(count)+' 项；'+plugin.title+'：'+str(exc)) from None
    return states,('已停止后续安装，' if count<len(plan) else '')+'已安装并核对 '+str(count)+' 项。'

