"""Local gateway telemetry, instance verification and bounded crash recovery."""
import time,threading,json,math,re,http.client
from pathlib import Path
from urllib.parse import quote
import psutil
import astrbot_link as ab,engines as eng

class Meter:
    """Aggregate completed calls only; no payloads, paths, tokens or prompts."""
    def __init__(self):
        self.lock=threading.Lock()
        self.reset()
    def reset(self):
        self.day=time.strftime('%Y-%m-%d')
        self.ok=self.failed=self.elapsed=self.last=0
    def record(self,ok,elapsed):
        with self.lock:
            if self.day!=time.strftime('%Y-%m-%d'):self.reset()
            if ok:self.ok+=1;self.elapsed+=max(0,elapsed)
            else:self.failed+=1
            self.last=time.time()
    def snapshot(self):
        with self.lock:
            if self.day!=time.strftime('%Y-%m-%d'):self.reset()
            return (self.ok,self.failed,round(1000*self.elapsed/self.ok) if self.ok else None,
                    time.strftime('%H:%M:%S',time.localtime(self.last)) if self.last else '—')

class Recovery:
    """A bounded series of attempts, reset by manual action or five stable minutes."""
    delays=(3,12,40)
    def __init__(self):self.reset()
    def reset(self):
        self.count=0;self.due=0;self.since=0;self.blocked=False;self.busy=False
    def failed(self,now):
        self.busy=False
        if self.since and now-self.since>=300:self.reset()
        self.since=0
        if self.blocked or self.due:return
        if self.count>=len(self.delays):self.blocked=True
        else:self.due=now+self.delays[self.count]
    def take(self,now):
        if not self.due or self.busy or now<self.due:return False
        self.count+=1;self.busy=True;self.due=0
        return True
    def success(self,now):
        self.due=0;self.busy=False;self.since=now
    def text(self):
        if self.blocked:return '已暂停 · 请手动重启'
        if self.busy:return f'恢复中 {self.count}/3'
        if self.due:return '待恢复 · '+str(max(0,math.ceil(self.due-time.monotonic())))+' 秒'
        return ''

def profile(change,keys,port):
    return dict(keys=list(keys),port=port,dimension=change.dimension,
                ids=[row[1] for row in change.actions],models=[row[3] for row in change.actions])

def valid_profile(row):
    return (isinstance(row,dict) and type(row.get('port'))==int and type(row.get('dimension'))==int
            and isinstance(row.get("keys"),list) and len(row["keys"]) in (1,2)
            and all(isinstance(row.get(k),list) and len(row[k])==len(row["keys"]) and all(isinstance(v,str) and v and len(v)<=256 and v.isprintable() for v in row[k]) for k in ('keys','ids','models')))

def protect_ports(models,paths,selected=None):
    """Refuse a conflicting launch if another running instance uses a direct provider."""
    for path in paths:
        if path==selected or not ab.running(path):continue
        try:_,doc=ab.read(path)
        except (ValueError,OSError):continue
        for kind,(model,port) in models.items():
            if not port:continue
            for row in doc['provider']:
                if (row.get('enable') is True and row.get('type')==ab.TYPES[kind][0]
                    and ab.local(row,kind,(port,)) and row.get(kind+'_model') and row[kind+'_model']!=model):
                    raise ValueError(f'运行中的另一个 AstrBot 实例在端口 {port} 使用不同模型。请先停止冲突实例，或使用独立端口。')

def binding(path,port,models,record=None,dimension=None):
    _,doc=ab.read(path)
    if record and (record['port']!=port or record['models']!=models):return '与接入档案不同'
    if record and dimension and record['dimension']!=dimension:return '向量维度已变化'
    if len(models) not in (1,2):return "未选择检索模型"
    direct_ports=[]
    for i,(kind,(tp,_)) in enumerate(ab.TYPES.items()):
        if i>=len(models):break
        rows=[v for v in doc['provider'] if v.get('enable') is True and v.get('type')==tp
              and v.get(kind+'_model')==models[i] and ab.local(v,kind,(port,))
              and (not record or v['id']==record['ids'][i])]
        if not rows:
            direct=8891 if kind=='embedding' else 8890
            if any(v.get('enable') is True and v.get('type')==tp and v.get(kind+'_model')==models[i] and ab.local(v,kind,(direct,)) for v in doc['provider']):
                if record:return '已切回直连 · 请核对档案'
                direct_ports.append(str(direct))
                continue
            return ('向量' if i==0 else '重排')+'未指向当前网关'
        if i==0:
            need=record['dimension'] if record else dimension
            if need and not any(str(v.get('embedding_dimensions'))==str(need) for v in rows):return '维度不符'
        elif not any(v.get('rerank_api_base','').rstrip('/').endswith(':'+str(port)) and v.get('rerank_api_suffix','/v1/rerank')=='/v1/rerank' for v in rows):
            return '重排后缀不符'
    if direct_ports:return ('已配置直连 · ' if len(direct_ports)==len(models) else '混合接入 · 直连 ')+ ' / '.join(direct_ports)
    return '地址与维度匹配' if record or dimension else '地址匹配 · 维度未验证'

def owner(path,port,local_client=None):
    core=path.parent.parent.resolve()
    for c in psutil.net_connections(kind='tcp4'):
        if not c.pid or not c.laddr or c.laddr.port!=port:continue
        if local_client is None:
            if c.status!=psutil.CONN_LISTEN or c.laddr.ip not in (eng.HOST,'0.0.0.0'):continue
        elif not c.raddr or tuple(c.raddr)!=local_client or c.status!=psutil.CONN_ESTABLISHED:continue
        try:
            p=psutil.Process(c.pid)
            if not p.name().lower().startswith(('python','astrbot','uvicorn')):continue
            cwd=Path(p.cwd()).resolve()
            prefix=str(core).replace('/','\\').casefold()+'\\'
            if cwd==core or core in cwd.parents or any(prefix in x.replace('/','\\').casefold() for x in p.cmdline()):return c.pid
        except (psutil.Error,OSError,ValueError):continue
    return None

def dashboard(path):
    _,d=ab.read(path)
    dash=d.get('dashboard') or {}
    port=dash.get('port')
    core=path.parent.parent.resolve()
    for proc in psutil.process_iter(['name']):
        try:
            if not (proc.info['name'] or '').lower().startswith(('python','astrbot','uvicorn')):continue
            cwd=Path(proc.cwd()).resolve()
            if cwd!=core and core not in cwd.parents:continue
            env=proc.environ()
            override=env.get('DASHBOARD_PORT') or env.get('ASTRBOT_DASHBOARD_PORT')
            if override and override.isdigit() and owner(path,int(override))==proc.pid:
                port=int(override);break
        except (psutil.Error,OSError,ValueError):pass
    if dash.get('enable') is False or not str(port).isdigit() or not 1<=int(port)<=65535:raise ValueError('当前实例未开启本机面板。')
    port=int(port)
    if not owner(path,port):raise ValueError('无法确认面板属于所选实例，请检查实例和端口。')
    return port

def request(path,port,key,endpoint,body=None):
    # Pin the connected peer before sending the temporary key. No proxies/redirects.
    conn=http.client.HTTPConnection(eng.HOST,port,timeout=180 if body else 8)
    try:
        conn.connect()
        if not owner(path,port,conn.sock.getsockname()):raise ValueError('面板进程不匹配，未发送凭据。')
        data=json.dumps(body,ensure_ascii=False).encode() if body else None
        conn.request('POST' if data else 'GET','/api/v1/knowledge-bases'+endpoint,data,
                     {'X-API-Key':key,'Content-Type':'application/json','Connection':'close'})
        response=conn.getresponse()
        if response.status in (401,403):raise ValueError('请使用该实例具有 kb 权限的 API 密钥。')
        if response.status!=200:raise ValueError(f'AstrBot 知识库接口返回 HTTP {response.status}。')
        result=json.loads(response.read(4194304))
        if not isinstance(result,dict) or result.get('status')!='ok' or not isinstance(result.get('data'),dict):
            raise ValueError('AstrBot 未完成检索，请检查知识库和提供商配置。')
        return result['data']
    except (http.client.HTTPException,OSError,json.JSONDecodeError,UnicodeError):
        raise ValueError('本机面板接口不可用，需支持 /api/v1 的 AstrBot。') from None
    finally:conn.close()

def retrieve(path,key,name,query,cancel):
    if not key.isascii() or not key.isprintable() or not 1<=len(key)<=1024:raise ValueError('密钥格式不正确。')
    if not name.strip() or not query.strip() or len(query)>1024:raise ValueError('请填写知识库名和简短的测试问题。')
    port=dashboard(path)
    for page in range(1,21):
        if cancel.is_set():raise InterruptedError('已取消知识库测试。')
        data=request(path,port,key,f'?page={page}&page_size=50')
        items=data.get('items')
        if not isinstance(items,list):raise ValueError('无法解析知识库列表。')
        row=next((x for x in items if isinstance(x,dict) and x.get('kb_name')==name),None)
        if row:
            ident=str(row.get('kb_id',''))
            if not re.fullmatch('[a-zA-Z0-9_-]{1,128}',ident) or row.get('init_error'):raise ValueError('知识库尚未就绪。')
            if cancel.is_set():raise InterruptedError('已取消。')
            result=request(path,port,key,'/'+quote(ident,safe='')+'/retrieve',dict(query=query,kb_names=[name],top_k=3))
            rows=result.get('results')
            if not isinstance(rows,list):raise ValueError('知识库没有返回有效结果列表。')
            return len(rows)
        if len(items)<50:break
    raise ValueError('未找到同名知识库，请检查名称或实例。')
