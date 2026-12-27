"""Local QQ companion setup. The four plugins and their data stay owned by AstrBot."""
from dataclasses import dataclass
from pathlib import Path
import json
import re
import http.client
import time
from urllib.parse import urlsplit
import psutil

from packaging.specifiers import SpecifierSet
from packaging.version import Version, InvalidVersion
import astrbot_link as ab
import agent_service as svc

LAUNCHER='https://github.com/AstrBotDevs/AstrBot-Launcher/releases/latest'
DOCS='https://docs.astrbot.app/'


@dataclass(frozen=True)
class Plugin:
    name: str
    repo: str
    version: str
    requires: str
    revision: str
    title: str
    description: str
    guide: str

    @property
    def archive(self):
        return self.repo.replace('github.com/', 'codeload.github.com/')+'/zip/'+self.revision

    def supported(self, version):
        try:
            return Version(version) in SpecifierSet(self.requires)
        except InvalidVersion:
            return False


PLUGINS=(
    Plugin('astrbot_plugin_private_companion', 'https://github.com/menglimi/astrbot_plugin_private_companion',
           '7.6.9', '>=4.27.2', '8436f618c56d3be7ec22e87fcdefa98544a490e6',
           '陪伴小屋','管理角色、作息和主动联系',
           '在 AstrBot 的「插件扩展 → 陪伴小屋」打开首次引导。\n\n'
           '① 先用 QQ 给机器人发一条私聊。找不到窗口时，私聊发送 companion_bind，核对机器人账号和主要陪伴对象。\n\n'
           '② 共享启动模型跟随 AstrBot 当前文本模型，不必再下载一个。选择人格，再设置称呼和关系。\n\n'
           '③ 主动联系按需开启，先设免打扰时间。私聊发送「陪伴 状态」查看角色状态。'),
    Plugin('astrbot_plugin_memory_companion', 'https://github.com/menglimi/astrbot_plugin_memory_companion',
           '2.7.0', '>=4.27,<5', 'cc2759a82aab91f3d6347f897f8c14f88e9883f1',
           '记忆面板','让角色记住称呼、偏好和共同经历',
           '在「记忆面板」核对当前角色和聊天对象。基础记忆可以先用，不要求本地向量模型。\n\n'
           '需要语义检索时再打开向量索引，选择已有 Embedding 提供商。重排选 auto，没有排序服务时可回退基础检索。\n\n'
           '私聊说一件易核对的偏好，之后再询问，结合面板中的记录检查。不要用清空记忆来排查问题。'),
    Plugin('astrbot_plugin_map_companion', 'https://github.com/JosephTian876/astrbot_plugin_map_companion',
           '1.3.1', '>=4.24.2', '60905e5bb52a7f17970631984f657780fe007390',
           '陪伴地图','为角色增加住处、场景和互动',
           '在「陪伴地图 → 快速开始」选择世界模板。默认公寓就能用，所在城市可以留空。\n\n'
           '性能一般选平面模式（flat），只想聊天选纯文字（text），不需要显卡或额外的绘画模型。\n\n'
           '联动时在地图中递一杯热饮，再回陪伴小屋核对角色动态。'),
    Plugin('astrbot_plugin_video_watch', 'https://github.com/mofei-114/astrbot_plugin_video_watch',
           '1.5.6', '>=4.27.2', '7370348ee69dbac8f7b2e1d3490dc04654a67170',
           '我会陪你刷视频','与角色一起看 B 站或抖音视频',
           '在插件面板先选一个平台，按该插件的引导完成登录和浏览器环境准备。\n\n'
           '先私聊发一条可访问的视频链接。需要理解画面时，在插件配置中选择可用的视觉模型。\n\n'
           '主动刷片、评论互动与账号授权均由你在插件中单独决定。陪伴小屋可按角色作息参与判断。'),
)
BY_NAME={p.name:p for p in PLUGINS}
BASIC=frozenset(p.name for p in PLUGINS[:2])
QQ_TYPES={'aiocqhttp','qq_official','qq_official_webhook'}
VERSION=re.compile(r'v?\d+\.\d+(?:\.\d+)?(?:[-+.][a-zA-Z0-9.-]+)?')


def candidates(last, extra, cache, manual=''):
    """Do not read other instances' provider settings to display a picker."""
    requested=None
    if manual:
        root=ab.instance_folder(manual)
        if root:
            extra=(*extra,root)
        else:
            try:
                requested=ab.candidate(manual)
            except ValueError:
                requested=ab.pending_path(manual)
                if not requested:raise
            extra=(*extra,requested)
    paths=ab.discover(last,pending=True,extra=extra)
    if manual and root:
        matches=[p for p in paths if root in p.parents]
        if not matches:raise ValueError('目录中还没有机器人，请先在启动器中创建实例。')
        if len(matches)==1:requested=matches[0]
    try:
        old=json.loads(cache.read_bytes()) if cache.stat().st_size<=131072 else {}
    except (ValueError,OSError,RecursionError):
        old={}
    choices={}
    for path in paths:
        core=path.parent.parent
        tag=core.parent.name[:8] if core.name=='core' else core.name
        name=ab.launcher_name(path)
        cached=old.get(ab.checksum(str(path).casefold().encode())) if isinstance(old,dict) else None
        if not name and isinstance(cached,str) and cached.isprintable() and 0<len(cached)<=64:
            name=cached+'（缓存）'
        choices[path]=(name or 'AstrBot')+' · '+tag
    if requested and requested not in choices:raise ValueError('未找到指定实例。')
    return choices,requested


@dataclass(frozen=True)
class State:
    plugin: Plugin
    version: str=''
    issue: str=''
    live: str=''

    @property
    def older(self):
        try:return bool(self.version and Version(self.version)<Version(self.plugin.version))
        except InvalidVersion:return False

    @property
    def missing(self):
        return not (self.version or self.issue or self.live)

    @property
    def status(self):
        if self.issue:return self.issue
        if self.live:return self.live
        return '已安装' if self.version else '未安装'


def local_plugins(path, doc):
    """Match the package id, not a translated display name. Never import a plugin."""
    base=path.parent/'plugins'
    found={}
    if base.resolve()!=base or (base.exists() and not base.is_dir()):raise ValueError('插件目录是链接，请在 AstrBot 面板检查。')
    for folder in base.iterdir() if base.is_dir() else ():
        name=folder.name.lower()
        if not folder.is_dir() and name not in BY_NAME:continue
        fp=folder/'metadata.yaml'
        try:
            if fp.resolve()!=fp or not fp.is_file() or fp.stat().st_size>131072:
                if name in BY_NAME:found[name]=State(BY_NAME[name],issue='目录待检查')
                continue
            fields=dict(re.findall(r"""(?m)^(name|repo|version):[ \t]*['"]?([^'"\s#]+)""",
                                   fp.read_text('utf-8-sig')))
        except (OSError,UnicodeError,RuntimeError):
            if name in BY_NAME:found[name]=State(BY_NAME[name],issue='目录待检查')
            continue
        ident=fields.get('name','').lower()
        if name in BY_NAME and ident!=name:found[name]=State(BY_NAME[name],issue='名称不符')
        if ident not in BY_NAME:continue
        plugin=BY_NAME[ident]
        ver=fields.get('version','')
        repo=fields.get('repo','').rstrip('/').removesuffix('.git').casefold()
        issue=''
        if ident in found:issue='存在多份'
        elif repo and repo!=plugin.repo.casefold():issue='来源不同'
        elif (folder/'main.py').resolve()!=folder/'main.py' or not (folder/'main.py').is_file():issue='缺少入口'
        elif not VERSION.fullmatch(ver):issue='版本未知'
        elif ident in (doc.get('disabled_plugins') or []):issue='配置已禁用'
        elif isinstance(doc.get('plugin_set'),list) and not {'*',ident}.intersection(doc['plugin_set']):
            issue='未在启用列表'
        found[ident]=State(plugin,ver if VERSION.fullmatch(ver) else '',issue)
    return tuple(found.get(p.name,State(p)) for p in PLUGINS)


def active_providers(doc):
    sources={i.get('id'):i for i in doc.get('provider_sources',[]) if i.get('id')}
    for item in doc['provider']:
        source=sources.get(item.get('provider_source_id') or item.get('source_id'),{})
        if item.get('enable',True) is not True or source.get('enable',True) is not True:continue
        kind=item.get('provider_type') or source.get('provider_type')
        if kind=='chat_completion' and doc['provider_settings'].get('enable') is False:continue
        if kind in ('chat_completion','embedding','rerank','decision','text_to_speech'):
            yield kind,{**source,**item}


def providers(doc):
    return {kind for kind,_ in active_providers(doc)}


@dataclass(frozen=True)
class Report:
    path: Path
    version: str
    running: bool
    port: int
    qq: bool
    models: frozenset
    states: tuple
    stamp: tuple
    tls: bool=False

    @property
    def address(self):
        if not self.port:return ''
        return ('https' if self.tls else 'http')+'://'+svc.eng.HOST+':'+str(self.port)+'/'

    @property
    def automatic(self):
        return bool(self.port and not self.tls and self.version and Version(self.version) in SpecifierSet('>=4.30,<5'))

    def plan(self, choices):
        return tuple(s.plugin for s in self.states if s.plugin.name in choices and s.missing
                     and s.plugin.supported(self.version))


def stamp(path):
    core=path.parent.parent
    return tuple((p.stat().st_dev,p.stat().st_ino) for p in (core,path.parent))


def inspect(path):
    if ab.pending_path(path)==path:raise ValueError('请在启动器里先启动一次这个机器人，再点重新检查。')
    _,doc=ab.read(path)
    version=ab.core_version(path.parent.parent)
    live=ab.running(path)
    port=0
    if live:
        try:port=svc.dashboard(path)
        except (ValueError,OSError,PermissionError):pass
    dash=doc.get('dashboard') or {}
    ssl=dash.get('ssl') or {}
    tls=bool(ssl.get('enable')) if isinstance(ssl,dict) else bool(ssl)
    qq=any(isinstance(p,dict) and p.get('type') in QQ_TYPES and p.get('enable') is True
           for p in doc.get('platform') or ())
    return Report(path,version,live,port,qq,frozenset(providers(doc)),local_plugins(path,doc),stamp(path),tls)



def listener_summary(doc,pid,connections):
    """A listening socket is not proof of a working model or QQ login."""
    ports={int(str(t['ws_reverse_port'])) for t in doc.get('platform') or []
           if isinstance(t,dict) and t.get('enable') is True and t.get('type')=='aiocqhttp'
           and re.fullmatch(r'[0-9]{1,5}',str(t.get('ws_reverse_port'))) and 0<int(t['ws_reverse_port'])<=65535}
    listen={c.laddr.port for c in connections if c.status==psutil.CONN_LISTEN and c.pid==pid}
    clients={c.laddr.port for c in connections if c.status==psutil.CONN_ESTABLISHED and c.pid==pid}
    local={c.laddr.port for c in connections if c.status==psutil.CONN_LISTEN and
           c.laddr.ip in (svc.eng.HOST,'localhost','0.0.0.0','::','::1')}
    lines=[]
    for port in sorted(ports):
        state='有连接，仍需试聊' if port in clients else '等待桥接，请启动或检查已有桥接' if port in listen else '未监听，检查 QQ 适配器'
        lines.append(f'OneBot {port}：'+state)
    if not ports:lines.append('未检测到启用的反向 OneBot 端口。使用官方 QQ 时直接试聊即可。')
    labels={'embedding':'向量检索','rerank':'重排','decision':'决策','chat_completion':'对话','text_to_speech':'朗读'}
    seen=set()
    for kind,item in active_providers(doc):
        raw=item.get(kind+'_api_base') or item.get('api_base')
        if not isinstance(raw,str):continue
        try:
            url=urlsplit(raw)
            if url.hostname not in (svc.eng.HOST,'localhost','::1') or url.scheme not in ('http','https'):continue
            port=url.port or (443 if url.scheme=='https' else 80)
        except ValueError:continue
        if (kind,port) in seen:continue
        seen.add((kind,port))
        lines.append(f'{labels[kind]} {port}：'+('端口已开' if port in local else '未监听，需要时启动对应服务'))
    return lines


def probe(report):
    """One verified local public GET; no login, chat request or model wakeup."""
    path=report.path
    if not report.port or report.tls:
        raise ValueError('请先启动本机 HTTP 面板并重新检查。HTTPS 面板请从启动器打开验证。')
    if stamp(path)!=report.stamp or svc.dashboard(path)!=report.port:
        raise ValueError('实例或端口已变化，请重新检查。')
    _,doc=ab.read(path)
    conn=http.client.HTTPConnection(svc.eng.HOST,report.port,timeout=4)
    try:
        conn.connect()
        pid=svc.owner(path,report.port,conn.sock.getsockname())
        if not pid:raise ValueError('面板进程不匹配，请重新检查。')
        start=time.monotonic()
        conn.request('GET','/api/stat/versions',headers={'Connection':'close'})
        resp=conn.getresponse()
        if resp.status!=200:raise ValueError(f'版本接口返回 HTTP {resp.status}，请在启动器检查面板。')
        payload=json.loads(resp.read(65536))
        ms=round((time.monotonic()-start)*1000)
    except (OSError,http.client.HTTPException,json.JSONDecodeError,UnicodeError,RecursionError):
        raise ValueError('面板版本接口未正常响应，请确认实例已启动。') from None
    finally:conn.close()
    data=payload.get('data') if isinstance(payload,dict) and payload.get('status')=='ok' else None
    version=str(data.get('astrbot_version','')) if isinstance(data,dict) else ''
    if not VERSION.fullmatch(version):raise ValueError('没有收到有效的 AstrBot 版本信息。')
    if report.version and version.lstrip('v')!=report.version.lstrip('v'):
        raise ValueError('运行中的版本与磁盘版本不一致，请先在启动器重启此实例。')
    result=[f'AstrBot {version} · {report.port}：HTTP 200，{ms} ms']
    try:result.extend(listener_summary(doc,pid,psutil.net_connections(kind='tcp')))
    except (psutil.Error,OSError):result.append('系统未返回端口状态。')
    return result
