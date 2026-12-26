"""Reproducible, sequential local inference probes. Never persist requests or responses."""
import hashlib,json,math,statistics,time,io,wave
from pathlib import Path
import downloads,dispatch,managed,playground as pg,recognize as r

KINDS=(r.EMBED,r.RANK,r.JUDGE,r.CHAT,r.TTS)
COUNTS=(3,5,10)
def candidates(app,kind=None):
    return [k for k,s in app.specs.items() if s.final_category() in KINDS and
            (not kind or s.final_category()==kind) and dispatch.supported(s)
            and app.library.entries.get(k,{}).get('engine')!='external']

class Problem(ValueError):pass

class Local:
    def __init__(self,app,key,call):
        self.app=app;self.key=key;self.call=call
        self.rt=app.runtimes[key];self.spec=app.specs[key]
        self.gate=getattr(self.rt,'gate',None)
        self.item=app.library.entries.get(key,{})
        self.kind=self.spec.final_category()
        self.name=dispatch.model_id(self.spec)
        self.origin=('待唤醒' if not self.gate.ready else '已加载') if self.gate else '直连'
    def post(self,path,**body):
        self.call.check()
        rt=self.rt;g=self.gate;s=self.spec
        if (self.app.runtimes.get(self.key) is not rt or self.app.specs.get(self.key) is not s or
            rt.state!='running' or rt.adopted or not dispatch.supported(s) or getattr(rt,'gate',None) is not g):
            raise Problem('模型未由林枢运行，请先检查服务状态。')
        if g:
            if g.closing or not g.server or g.spec.port!=s.port or g.server.server_address[1]!=s.port or g.server.slot is not g:
                raise Problem('按需接口已变化，请重新启动模型。')
        elif not managed.local_listener(self.app.manager.host,rt.proc,s):
            raise Problem('端口归属已变化，请检查模型后重试。')
        if self.kind!=r.JUDGE:body.update(model=self.name)
        try:
            result=self.call.request(s.port,path,body)
        except InterruptedError:raise
        except Exception as ex:
            self.call.check()
            code=str(ex).split(' · ')[0]
            if code.startswith('HTTP ') and code[5:].isdigit():raise Problem(code+' · 请检查服务与模型参数。') from None
            raise Problem('本机请求失败，请检查内存、端口和运行日志。') from None
        self.call.check()
        return result

def need(ok):
    if not ok:raise Problem('模型响应格式或数值异常，请检查模型类型。')
def number(n):
    return type(n) in (int,float) and abs(n)<1e30 and math.isfinite(n)
def ordered(rows,n,field):
    need(isinstance(rows,list) and len(rows)==n and all(type(x) is dict for x in rows))
    if field=='embedding' and all('index' not in x for x in rows):return rows
    need(all(type(x.get('index')) is int for x in rows) and {x['index'] for x in rows}==set(range(n)))
    return sorted(rows,key=lambda x:x['index'])
def vectors(client,lines):
    data=client.post('/v1/embeddings',input=lines,encoding_format='float')
    need(type(data) is dict)
    rows=ordered(data.get('data'),len(lines),'embedding')
    out=[]
    for row in rows:
        v=row.get('embedding')
        need(type(v) is list and 0<len(v)<=65536 and (not out or len(v)==len(out[0])) and all(map(number,v)))
        norm=math.hypot(*v);need(norm>0)
        out.append([x/norm for x in v])
    return out

def rank(client,query,docs):
    data=client.post('/v1/rerank',query=query,documents=docs,top_n=len(docs))
    need(type(data) is dict)
    rows=ordered(data.get('results') or data.get('data'),len(docs),'score')
    scores=[row.get('relevance_score',row.get('score')) for row in rows]
    need(all(map(number,scores)))
    return scores

def probe(client):
    kind=client.kind
    if kind==r.EMBED:
        pair=vectors(client,['上海的天气怎么样？','今天上海晴朗，适合散步。'])
        return len(pair[0])
    if kind==r.RANK:
        return len(rank(client,'薄荷多久浇水？',['保持盆土湿润。','周末去图书馆。','咖啡豆经过烘焙。']))
    if kind==r.JUDGE:
        if client.item.get('judge_mode')=='fixed':
            data=client.post('/v1/classify',state=pg.guidance(kind,client.item)[2])
            need(isinstance(data.get('label'),str) and data['label'].strip() and type(data.get('scores')) is dict and
                 data['scores'] and all(map(number,data['scores'].values())))
        else:
            text='Will it rain tomorrow?' if client.item.get('judge_lang')=='en' else '明天会下雨吗？'
            options=['weather','chat'] if client.item.get('judge_lang','').startswith('en') else ['天气','闲聊']
            data=client.post('/v1/systemone',state=text,questions={'intent':dict(type='choice',instructions='判断意图',criteria={'0':options[0],'1':options[1]})})
            need(str(data['answers']['intent']['choice']) in ('0','1'))
        return 1
    if kind==r.CHAT:
        data=client.post('/v1/chat/completions',messages=[dict(role='user',content='只回答两个字：你好')],max_tokens=32,temperature=0,stream=False,chat_template_kwargs={'enable_thinking':False})
        value=data['choices'][0]['message']['content']
        need(type(value) is str and value.strip())
        return len(value)
    if kind==r.TTS:
        args={'instructions':pg.DESIGN['温柔女声']} if client.item.get('voice_design') else {'voice':'serena'}
        raw=client.post('/v1/audio/speech',input='林枢，欢迎你。',response_format='wav',**args)
        with wave.open(io.BytesIO(raw),'rb') as reader:
            n=reader.getnframes()
            need(0<n<reader.getframerate()*300 and len(reader.readframes(n))==n*reader.getsampwidth()*reader.getnchannels())
            return round(n*1000/reader.getframerate())
    raise Problem('此类型暂不支持实测。')

def ident(key):return hashlib.sha256(key.encode()).hexdigest()
def bench(client,n,notify):
    need(n in COUNTS)
    samples=[];outputs=[]
    for i in range(n+1):
        client.call.check()
        notify('首次请求 · 可能需要加载权重' if not i else f'连续请求  {i} / {n}',i,n+1)
        client.call.check()
        start=time.perf_counter()
        value=probe(client)
        samples.append(round((time.perf_counter()-start)*1000,3))
        outputs.append(value)
        client.call.check()
    if client.kind==r.EMBED:need(len(set(outputs))==1)
    return dict(id=ident(client.key),kind=client.kind,origin=client.origin,time=int(time.time()),samples=samples,output=outputs[0])

def median(row):return statistics.median(row['samples'][1:])
def ms(t):return f'{t/1000:.2f} s' if t>=1000 else f'{t:.1f} ms'
def stamp(row):return time.strftime('%m-%d %H:%M',time.localtime(row['time']))
def info(row):
    units={r.EMBED:' 维向量',r.RANK:' 条候选',r.CHAT:' 个回复字符',r.JUDGE:' 次分类',r.TTS:' ms 音频'}
    return str(row['output'])+units[row['kind']]
def summary(row):
    a=row['samples']
    return (f"林枢 · {row['kind']} · {stamp(row)} · {row['origin']}\n"
            f'首次 {ms(a[0])} · {info(row)}\n后续 {len(a)-1} 次 · 中位 {ms(median(row))} · 最慢 {ms(max(a[1:]))}\n'
            +' / '.join(map(ms,a[1:])))
def valid(row):
    return (type(row) is dict and set(row)=={'id','kind','time','samples','origin','output'} and
            type(row['id']) is str and len(row['id'])==64 and all(x in '0123456789abcdef' for x in row['id']) and
            row['kind'] in KINDS and row['origin'] in ('待唤醒','已加载','直连') and
            type(row['output']) is int and 0<row['output']<=1000000 and type(row['time']) is int and
            1<=row['time']<=4102444800 and type(row['samples']) is list and len(row['samples'])-1 in COUNTS and
            all(number(t) and 0<=t<=86400000 for t in row['samples']))

class History:
    def __init__(self,root):
        self.path=Path(root)/'linshu_benchmarks.json'
        self.rows=[];self.raw=None;self.warning=''
        if self.path.exists():
            try:
                if self.path.stat().st_size>128*1024:raise ValueError()
                self.raw=self.path.read_bytes()
                rows=json.loads(self.raw)
                if type(rows) is not list or len(rows)>40 or not all(map(valid,rows)):raise ValueError()
                self.rows=rows
            except Exception:self.warning='历史文件异常，本次仅在内存保留结果。'
    def save(self,rows):
        self.rows=rows[:40]
        if self.warning:return
        try:
            if (self.path.read_bytes() if self.path.exists() else None)!=self.raw:raise ValueError()
            raw=json.dumps(self.rows,ensure_ascii=False).encode()
            downloads.atomic(self.path,raw)
            self.raw=raw
        except (OSError,ValueError):self.warning='历史未写入，文件已变化或磁盘不可用。'
    def add(self,row):
        need(valid(row));self.save([row]+self.rows)
    def past(self,k):return [row for row in self.rows if row['id']==ident(k)]
