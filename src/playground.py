"""Local-only model playground adapters. No history is sent to disk."""
import http.client,io,json,math,threading,socket,wave,uuid
from pathlib import Path
from engines import HOST,ROUTE
import recognize as r,links,managed
from recognize import CHAT,TTS,ASR,EMBED,RANK,JUDGE

TASKS={CHAT:('对话','chat','开始对话','请用一句话介绍春天。'),
 TTS:('语音合成','wave','合成语音','欢迎来到林枢。让我们一起听听春天的声音。'),
 ASR:('语音识别','mic','开始转写',''),
 EMBED:('相似度','stack','计算相似度','小猫在窗台上晒太阳。\n一只猫正趴在窗边享受阳光。'),
 RANK:('重排','rank','开始排序','如何养护薄荷？\n薄荷喜欢充足的阳光与湿润的土壤。\n咖啡豆需要烘焙。\n薄荷盆栽要定期修剪。'),
 JUDGE:('判断','shield','判断意图','明天北京会下雨吗？\n天气查询\n日常聊天\n写作请求')}
DESIGN={'温柔女声':'自然温和的女声，语速适中，吐字清晰。','沉稳男声':'沉稳的成年男声，音调偏低，放松自然。','明快活泼':'明快活泼的女声，语调轻快，带有笑意。','新闻播报':'清晰专业的新闻播报男声，节奏均匀。'}
VOICES=['serena','vivian','ryan','aiden','dylan','eric','ono_anna','sohee','uncle_fu']
HELP={CHAT:'输入消息，Ctrl + Enter 发送',TTS:'输入要朗读的文字，最多 2000 字',ASR:'选择录音文件，完成后可复制文字',EMBED:'输入两段文字，每段一行',RANK:'首行输入问题，以下每行一条候选文本',JUDGE:'首行输入待判断的内容，以下每行一个意图'}
def guidance(kind,item):
    """Action, field hint and a runnable example for the selected model."""
    default=TASKS[kind]
    from model_search import HORIZON,INTENT,HORIZON_BASE
    if kind==CHAT and 'roleplay' in item.get('repo','').lower():
        return '开始对话','先说人设和场景，再写你的台词','你是经营深夜书店的朋友，用两句中文接戏，不替我说话。推门进来时，我低声说：“今天有点累，能在这里坐一会儿吗？”'
    if kind==JUDGE and item.get('repo') in (HORIZON,HORIZON_BASE):
        return '识别情绪','输入一句话，可同时识别多种情绪','终于又见到你了！我好开心，又有点紧张。'
    if kind==JUDGE and item.get('repo')==INTENT:
        return '判断意图','首行填台词，再写几个选项，每行一个','我今天有点难过，能陪我聊聊天吗？\n寻求安慰\n询问天气\n告别'
    if kind!=JUDGE or item.get('engine')!='judge':return default[2],HELP[kind],default[3]
    family=item['judge_family']
    if item.get('runtime')=='emotion':
        return '识别情绪','中文八类情绪 · 输入一句话，无需填写选项','太好了！终于等到你回来，我好开心呀！'
    if item['judge_mode']=='fixed':
        example={'内容审核':'Thank you for helping me today!','模型路由':'简要解释一下光合作用。'}.get(family,'这家店的服务很细心，下次还会再来！')
        return '开始判断',family+' · 输入一段'+('英文' if item['judge_lang']=='en' else '文字')+'，无需选项',example
    if item['judge_lang']=='en':return '开始判断','首行输入英文内容，以下每行一个英文选项','Will it rain tomorrow?\nweather\nsports\ntravel'
    if item['judge_lang']=='en_label':return '开始判断','首行输入内容，以下每行一个英文选项','帮我写一个 Python 排序函数。\nprogramming\ntranslation\nmusic'
    return '开始判断','首行输入内容，以下每行一个选项（2–20 项）',default[3]

class Call:
    def __init__(self):
        self.stop=threading.Event()
        self.con=None
        self.sock=None
    def cancel(self):
        self.stop.set()
        try:
            if self.sock:self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:pass
    def check(self):
        if self.stop.is_set():raise InterruptedError('已取消')
    def request(self,port,path,body,ctype='application/json',stream=None):
        self.check()
        con=http.client.HTTPConnection(HOST,int(port),timeout=180)
        self.con=con
        if isinstance(body,dict):body=json.dumps(body,ensure_ascii=False).encode()
        try:
            con.connect()
            self.sock=con.sock
            self.check()
            con.request('POST',path,body,{'Content-Type':ctype})
            res=con.getresponse()
            if res.status!=200:
                raise ValueError('HTTP '+str(res.status)+' · '+res.read(600).decode('utf8','replace'))
            typ=res.getheader('Content-Type','')
            if stream and ('event-stream' in typ or 'ndjson' in typ):
                parts=[];length=0
                while True:
                    self.check()
                    raw=res.readline(1024**2)
                    if not raw:break
                    line=raw.decode('utf8').strip()
                    if line.startswith('data:'):line=line[5:].strip()
                    if line=='[DONE]':break
                    if not line.startswith('{'):continue
                    data=json.loads(line)
                    if data.get('error'):raise ValueError(str(data['error'])[:320])
                    choices=data.get('choices') or [{}]
                    v=(choices[0].get('delta') or data.get('message') or {}).get('content') or ''
                    if v:
                        length+=len(v)
                        if length>100000:raise ValueError('返回内容过长')
                        parts.append(v);stream(v)
                    if data.get('done'):break
                if not parts:raise ValueError('未收到回答，请缩短对话后重试。')
                return ''.join(parts)
            raw=res.read(64*1024**2+1)
            self.check()
            if len(raw)>64*1024**2:raise ValueError('响应超过 64 MB')
            if raw.startswith(b'RIFF'):return raw
            return json.loads(raw)
        finally:
            self.sock=None
            con.close()
    def run(self,s,item,text,history,voice,audio,emit):
        kind=s.final_category()
        port=s.port
        name=item.get('name') if item.get('engine')=='external' else s.key if s.key.startswith('ls_') else s.name
        if s.key=='qwen35':name=links.options(s.command,'-m','--model')[0]
        name=links.PROVIDER_IDS.get(s.key,name)
        ollama=item.get('protocol')=='Ollama' or s.key=='ollama-qwen25'
        path=ROUTE.get(kind)
        def post(**data):return self.request(port,path,dict(model=name,**data))
        if len(text)>32000:raise ValueError('内容过长，请拆分后重试。')
        lines=[v.strip() for v in text.splitlines() if v.strip()]
        if kind==CHAT:
            content=text
            if item.get('_image'):
                import vision
                if not vision.enabled(item) or ollama:
                    raise ValueError('本模型未启用本地看图。')
                self.check()
                content=vision.content(item['_image'],text)
            messages=[*history[-12:],dict(role='user',content=content)]
            body=dict(model=name,messages=messages,stream=True)
            if not ollama:body.update(max_tokens=512,chat_template_kwargs={'enable_thinking':False})
            result=self.request(port,'/api/chat' if ollama else path,body,stream=emit)
            if not isinstance(result,str):
                result=(result['message'] if ollama else result['choices'][0]['message'])['content']
                emit(result)
            if not result.strip():raise ValueError('模型返回空文本')
            return result,None
        if kind==TTS:
            if len(text)>2000:raise ValueError('请缩短到 2000 字以内。')
            params={'instructions':DESIGN.get(voice,DESIGN['温柔女声'])} if item.get('voice_design') else {'voice':voice}
            wav=post(input=text,response_format='wav',**params)
            with wave.open(io.BytesIO(wav),'rb') as f:
                duration=f.getnframes()/f.getframerate()
                if not duration:raise ValueError('未收到音频')
                return f'合成完成   ·   {duration:.2f} 秒   /   {f.getframerate()} Hz   /   {voice}\n\n{text}',wav
        if kind==ASR:
            if not audio:raise ValueError('请先选择录音文件')
            p=Path(audio)
            if not 0<p.stat().st_size<25*1024**2-2048:raise ValueError('请选择小于 25 MB 的音频')
            boundary=uuid.uuid4().hex
            pre=f'--{boundary}\r\nContent-Disposition: form-data; name="model"\r\n\r\n{name}\r\n--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="audio{p.suffix}"\r\nContent-Type: application/octet-stream\r\n\r\n'
            body=pre.encode()+p.read_bytes()+f'\r\n--{boundary}--\r\n'.encode()
            data=self.request(port,path,body,'multipart/form-data; boundary='+boundary)
            return data['text'].strip() or '没有识别出语音，请换一段录音。',None
        if kind==EMBED:
            if len(lines)!=2:raise ValueError('需要两段文字，请每行输入一段。')
            if ollama:v=self.request(port,'/api/embed',dict(model=name,input=lines))['embeddings']
            else:v=[t['embedding'] for t in post(input=lines)['data']]
            a,b=v
            if not a or len(a)!=len(b):raise ValueError('向量维度不一致')
            norm=math.hypot(*a)*math.hypot(*b)
            if not norm:raise ValueError('收到空向量')
            score=sum(x*y for x,y in zip(a,b))/norm
            if not math.isfinite(score):raise ValueError('不是有效向量')
            return f'余弦相似度    {score:.5f}     ·     {len(a)} 维\n\nA    {lines[0]}\nB    {lines[1]}\n\n越接近 1，语义越相似。此数值不是概率。',None
        if kind==JUDGE and item.get('engine')=='judge':
            if len(text)>16000:raise ValueError('输入过长，请缩短到 16000 字以内。')
            if item.get('judge_mode')=='fixed':
                result=self.request(port,'/v1/classify',dict(state=text))
                rows=sorted(result['scores'].items(),key=lambda v:-v[1])
                if 'labels' in result:
                    tags='、'.join(result['labels']) or '没有明显情绪'
                    return '情绪识别    ·    '+tags+'\n\n各项独立打分，可同时出现。以下是得分最高的五项：\n'+'\n'.join(f'{k}    {v:.1%}' for k,v in rows[:5]),None
                return item.get('judge_family','判断结果')+'    ·    '+result['label']+'\n\n'+'\n'.join(f'{k}    {v:.1%}' for k,v in rows),None
            if any(len(v)>120 for v in lines[1:]):raise ValueError('每个选项请控制在 120 字以内。')
        if not 3<=len(lines)<=21:raise ValueError('请输入第一行内容，再添加 2 至 20 个选项，每项一行。')
        if kind==RANK:
            docs=lines[1:]
            data=post(query=lines[0],documents=docs)
            rows=data.get('results') or data.get('data') or []
            scores=[(float(x.get('relevance_score',x.get('score'))),int(x['index'])) for x in rows]
            if not scores or any(not math.isfinite(v) or not 0<=i<len(docs) for v,i in scores):raise ValueError('排序响应无效')
            return '相关性排序    ·    '+lines[0]+'\n\n'+'\n\n'.join(f'{j:02}     {v:.5f}     {docs[i]}' for j,(v,i) in enumerate(sorted(scores,key=lambda x:-x[0]),1)),None
        if kind==JUDGE:
            options={str(i):v for i,v in enumerate(lines[1:])}
            body=dict(state=lines[0],questions={'intent':dict(type='choice',instructions='选择最符合这段话意图的类别',criteria=options)})
            a=self.request(port,'/v1/systemone',body)['answers']['intent']
            key=str(a['choice'])
            conf=a.get('confidence')
            return '判断结果    '+options.get(key,key)+(f'    ·    置信度 {conf:.1%}' if isinstance(conf,(float,int)) else '')+'\n\n'+lines[0],None
        raise ValueError('该类型暂无体验接口')
