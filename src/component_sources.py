"""Local share-site and package adapters; remote sites only navigate, never execute commands."""
import json,re
from typing import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from downloads import atomic
import recognize as r

@dataclass(frozen=True)
class Source:
    id:str
    label:str
    kind:str
    # Future direct providers return a ZIP; component inspection remains the sole installer.
    fetch:Callable|None=None

@dataclass(frozen=True)
class Share:
    id:str
    label:str
    host:str
    pattern:str

# Built-ins are defaults. Additional share-site definitions live under Data, not in code.
SHARES=(Share('baidu','百度网盘','pan.baidu.com',r'https://pan\.baidu\.com/s/[A-Za-z0-9_-]+(?:\?[A-Za-z0-9_=&%.-]*)?'),
        Share('quark','夸克网盘','pan.quark.cn',r'https://pan\.quark\.cn/s/[A-Za-z0-9_-]+(?:\?[A-Za-z0-9_=&%.-]*)?'))
PROVIDERS=tuple(Source(s.id,s.label,'share') for s in SHARES)+(Source('zip','选择 ZIP','file'),Source('folder','选择目录','directory'))
_BUILTIN={s.id:s for s in SHARES}

def _share(ident,label,host):
    ident=str(ident).strip().lower();label=str(label).strip();host=str(host).strip().lower().rstrip('.')
    if not re.fullmatch(r'[a-z][a-z0-9_-]{1,31}',ident) or ident in _BUILTIN:raise ValueError('渠道 ID 格式无效或与内置渠道冲突。')
    if not label or len(label)>32 or any(ord(ch)<32 for ch in label):raise ValueError('渠道名称需为 1–32 个可显示字符。')
    if len(host)>253 or not re.fullmatch(r'(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+',host):
        raise ValueError('请输入不含协议、端口和路径的完整域名，例如 pan.example.com。')
    return Share(ident,label,host,r'https://'+re.escape(host)+r'/s/[A-Za-z0-9_-]+(?:\?[A-Za-z0-9_=&%.-]*)?')

def share_link(text,provider,shares=None):
    by_id={s.id:s for s in (SHARES if shares is None else shares)}
    if provider not in by_id:raise ValueError('分享渠道不可用。')
    info=by_id[provider]
    value=text.strip().replace('https\\://','https://')
    match=re.search(info.pattern,value,re.I)
    if not match:raise ValueError(f'请粘贴 {info.label} /s/ 分享链接，可包含 4 位提取码。')
    raw=match.group()
    if match.end()<len(value) and value[match.end()] not in ' \\n\\r\\t，。、；）)]}':raise ValueError('分享链接格式不正确。')
    u=urlsplit(raw)
    if u.scheme!='https' or u.netloc.casefold()!=info.host or u.username or u.password or u.port:
        raise ValueError('分享链接域名或协议不匹配。')
    if not re.fullmatch(r'/s/[A-Za-z0-9_-]+/?',u.path):raise ValueError('分享链接路径不正确。')
    pwd=parse_qs(u.query,keep_blank_values=True).get('pwd',[''])[0]
    other=re.search(r'提取码\s*[:：]?\s*([A-Za-z0-9]{4})(?![A-Za-z0-9])',value)
    if not pwd and other:pwd=other.group(1)
    if pwd and not re.fullmatch('[A-Za-z0-9]{4}',pwd):raise ValueError('提取码应为 4 位字母或数字。')
    if other and pwd!=other.group(1):raise ValueError('链接和文字中的提取码不一致。')
    return 'https://'+info.host+u.path.rstrip('/')+('?pwd='+pwd if pwd else ''),pwd

def baidu(text):return share_link(text,'baidu')
def quark(text):return share_link(text,'quark')

class Sources:
    def __init__(self,root):
        self.root=Path(root);self.path=self.root/'linshu_sources.json';self.channels_path=self.root/'linshu_channels.json';self.error='';self.channel_error=''
        self.shares=list(SHARES);self._load_channels()
        self.raw=None;self.entries={}
        if self.path.exists():
            try:
                if self.path.stat().st_size>8192 or r.linked(self.path):raise ValueError()
                self.raw=self.path.read_bytes();doc=json.loads(self.raw)
                if doc.get('schema')==1 and set(doc)=={'schema','snowluma'}:
                    value=doc['snowluma']
                    if value:self.entries['baidu']=share_link(value,'baidu',self.shares)[0]
                elif doc.get('schema')==2 and set(doc)=={'schema','shares'} and isinstance(doc['shares'],dict):
                    if not set(doc['shares'])<={s.id for s in self.shares}:raise ValueError()
                    for key,value in doc['shares'].items():
                        if not isinstance(value,str):raise ValueError()
                        if value:self.entries[key]=share_link(value,key,self.shares)[0]
                else:raise ValueError()
            except Exception:self.error='渠道配置异常，已保留原文件。本地下载仍可用。'
    def get(self,provider):
        try:return share_link(self.entries.get(provider,''),provider,self.shares) if self.entries.get(provider) else ('','')
        except ValueError:return '',''
    def configure(self,text,provider='baidu'):
        if provider not in {s.id for s in self.shares}:raise ValueError('分享渠道不可用。')
        url,code=share_link(text,provider,self.shares) if text else ('','')
        if self.error or (self.path.read_bytes() if self.path.exists() else None)!=self.raw:
            raise ValueError('渠道配置有变化，请重新打开组件中心。')
        entries=dict(self.entries)
        if url:entries[provider]=url
        else:entries.pop(provider,None)
        body=json.dumps(dict(schema=2,shares=entries),ensure_ascii=False,sort_keys=True).encode()
        atomic(self.path,body)
        self.raw=body;self.entries=entries
        return url,code
    def _load_channels(self):
        if not self.channels_path.exists():return
        try:
            if self.channels_path.stat().st_size>16384 or r.linked(self.channels_path):raise ValueError()
            doc=json.loads(self.channels_path.read_bytes())
            if doc.get('schema')!=1 or set(doc)!={'schema','channels'} or not isinstance(doc['channels'],list) or len(doc['channels'])>30:raise ValueError()
            ids=set()
            for row in doc['channels']:
                if not isinstance(row,dict) or set(row)!={'id','label','host'}:raise ValueError()
                item=_share(row['id'],row['label'],row['host'])
                if item.id in ids or item.host in {s.host for s in self.shares}:raise ValueError()
                ids.add(item.id);self.shares.append(item)
        except Exception:self.channel_error='自定义渠道配置异常，已忽略；内置渠道仍可用。'
    @property
    def providers(self):return tuple(Source(s.id,s.label,'share') for s in self.shares)+(Source('zip','选择 ZIP','file'),Source('folder','选择目录','directory'))
    def add_channel(self,label,host):
        label=label.strip();host=host.strip().lower()
        ident='custom-'+(re.sub(r'[^a-z0-9_-]+','-',host.split('.')[0]).strip('-_')[:20] or 'source')
        base=ident;idx=2;existing={s.id for s in self.shares}
        while ident in existing:ident=f'{base}-{idx}';idx+=1
        item=_share(ident,label,host)
        if item.host in {s.host for s in self.shares}:raise ValueError('这个域名已经由一个渠道使用。')
        if len(self.shares)>=32:raise ValueError('最多支持 30 个自定义渠道。')
        rows=[dict(id=s.id,label=s.label,host=s.host) for s in self.shares if s.id not in _BUILTIN]
        rows.append(dict(id=item.id,label=item.label,host=item.host))
        atomic(self.channels_path,json.dumps(dict(schema=1,channels=rows),ensure_ascii=False,indent=2).encode())
        self.shares.append(item);return item
    @property
    def url(self):return self.get('baidu')[0]
    @property
    def code(self):return self.get('baidu')[1]

def inbox(root,create=False):
    p=Path(root)/'Downloads'/'SnowLuma'
    if p.drive.startswith('\\\\'):raise ValueError('接收目录不能为链接或网络路径。')
    # resolve() also expands normal Windows 8.3 aliases (e.g. ADMINI~1), so
    # compare actual reparse-point attributes instead of rejecting valid paths.
    for item in (p,*p.parents):
        if item.exists() and r.linked(item):raise ValueError('接收目录不能为链接或网络路径。')
    if create:p.mkdir(exist_ok=True,parents=True)
    return p
def arrivals(root):
    folder=inbox(root)
    if not folder.is_dir():return {}
    result={}
    for p in folder.iterdir():
        if p.suffix.lower()!='.zip' or r.linked(p) or not p.is_file():continue
        st=p.stat()
        if 0<st.st_size<=1024*r.SIZE:result[p]=(st.st_size,st.st_mtime_ns)
        if len(result)>=100:break
    return result
