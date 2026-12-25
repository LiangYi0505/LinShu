"""In-memory retrieval lab. Results keep the original line number even for identical texts."""
import time,math
from pathlib import Path
import lab_work as work

SAMPLES=["我把图书馆的书弄丢了怎么办？\n图书馆每周一闭馆。\n借书证遗失后请及时挂失。\n图书逾期归还要扣信用分。\n★借阅资料丢失须补购同版或按规定赔偿。\n新书推荐在二楼大厅。\n图书馆内请保持安静。","如果是航空公司导致我错过转机，怎么办？\n从机场乘大巴去市区约一小时。\n个人原因误机后需要重新购票。\n到达中转站后，跟随转机标记走。\n★前序航班晚点导致衔接失败，航司免费改签。\n机票不可随意转让给其他旅客。\n航站楼之间有免费的接驳车。","公司能给我报销打车的钱吗？\n公司楼下有出租车停靠点。\n打车软件可以开具电子发票。\n报销餐费必须提供发票。\n★员工出差乘坐出租车可凭票报销。\n上下班建议优先选择公交。\n周五下午可办理费用报销。","出差住酒店，最多报销多少？\n出差补贴每天一百元。\n酒店退房时间为中午十二点。\n报销请在周五前提交。\n★异地公务住宿费上限为每晚四百元。\n出差前请提交审批申请。\n公司附近有两家酒店。"]
EXAMPLE=SAMPLES[0]

def parse(text):
    lines=[s.strip() for s in text.splitlines() if s.strip()]
    if not 3<=len(lines)<=41:raise work.Problem('第一行写问题，后面每行一个片段，共 2–40 段。')
    question,*docs=lines
    if len(question)>160:raise work.Problem('问题不能超过 160 字。')
    expected=None
    for i,doc in enumerate(docs):
        if doc.startswith('★'):
            if expected is not None:raise work.Problem('只标记一个预期命中片段。')
            expected=i
            docs[i]=doc[1:].strip()
        if not 1<=len(docs[i])<=280:raise work.Problem(f'片段 {i+1} 需要 1–280 字，请拆分后重试。')
    return question,docs,expected

def load_text(path):
    p=Path(path)
    if p.suffix.lower() not in ('.txt','.md') or not p.is_file():raise work.Problem('请选择 UTF-8 的 TXT 或 Markdown 文件。')
    with p.open('rb') as f:raw=f.read(65537)
    if len(raw)>65536 or b'\0' in raw:raise work.Problem('请使用 64 KB 以内的纯文本。')
    try:return raw.decode('utf-8-sig')
    except UnicodeError:raise work.Problem('请将文本另存为 UTF-8。') from None

def search(clients,parsed,limit,notify):
    q,docs,expected=parsed
    emb=clients[0];n=len(docs);top=min(limit,n)
    emb.call.check()
    start=time.perf_counter()
    notify('正在计算问题向量',0,n+2)
    vector=work.vectors(emb,[q])[0]
    scores=[]
    for i in range(0,n,2):
        emb.call.check()
        notify(f'向量召回  ·  {i} / {n} 段',i+1,n+2)
        for row in work.vectors(emb,docs[i:i+2]):
            if len(row)!=len(vector):raise work.Problem('向量维度不一致，请检查所选模型。')
            scores.append(max(-1.,min(1.,math.fsum(a*b for a,b in zip(row,vector)))))
    ordered=sorted(range(n),key=lambda i:-scores[i])
    selected=ordered[:top]
    rows=[dict(id=i,text=docs[i],position=j+1,cos=scores[i],rerank=None) for j,i in enumerate(selected)]
    cut=time.perf_counter()
    problem='';ranked=False
    if len(clients)>1:
        emb.call.check()
        notify(f'正在重排前 {top} 段',n+1,n+2)
        try:
            values=work.rank(clients[1],q,[docs[i] for i in selected])
            for row,value in zip(rows,values):row['rerank']=value
            rows.sort(key=lambda row:-row['rerank'])
            ranked=True
        except InterruptedError:raise
        except Exception:
            emb.call.check()
            problem='重排失败，保留向量结果。请检查运行日志或减少召回条数。'
    emb.call.check()
    for pos,row in enumerate(rows):row['final']=pos+1
    return dict(rows=rows,dimension=len(vector),expected=expected,total=n,ranked=ranked,
                before=ordered.index(expected)+1 if expected is not None else None,
                after=next((v['final'] for v in rows if v['id']==expected),None),
                vector_ms=(cut-start)*1000,rank_ms=(time.perf_counter()-cut)*1000,error=problem)

def outcome(data):
    if data['expected'] is None:return f"召回 {len(data['rows'])} / {data['total']} 段"
    old=data['before'];new=data['after']
    if not new:return f'预期片段排第 {old}，未召回'
    if not data['ranked']:return f'预期片段排第 {old}'
    return f'预期片段  #{old} → #{new}'

def report(data):
    lines=[outcome(data),f"{data['dimension']} 维  ·  向量 {work.ms(data['vector_ms'])}"]
    if data['ranked']:lines.append('重排 '+work.ms(data['rank_ms']))
    if data['error']:lines.append(data['error'])
    for v in data['rows']:
        head=f"#{v['final']}  片段 {v['id']+1} · 余弦 {v['cos']:.4f}"
        if data['ranked']:head+=f"（原 #{v['position']}） · 重排 {v['rerank']:.4f}"
        lines.extend((head,v['text']))
    return '\n'.join(lines)
