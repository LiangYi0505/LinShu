"""Hardware-aware, reversible selection of local recipes; deployment uses the normal importer."""
from functools import partial
from pathlib import Path
from tkinter import messagebox
import time,math,agent_service as svc
import recognize as r,engines as e,machine_fit as mf,links,managed,gateway as gw,download_nodes as dn,astrbot_link as ab
from themes import palette as P
from model_search import INTENT,HORIZON,HORIZON_BASE

NAMES={'embed':'向量检索','rank':'结果重排','intent':'意图判断','mood':'情绪识别','tts':'语音合成','asr':'语音识别','chat':'本机对话'}
KINDS=dict(zip(NAMES,(r.EMBED,r.RANK,r.JUDGE,r.JUDGE,r.TTS,r.ASR,r.CHAT)))
PRESETS={
    'rp':('角色扮演',('embed','rank','intent','mood','tts'),'沿用已有主模型。均衡档支持中文多情绪识别，需由客户端调用。'),
    'kb':('私人知识库',('embed',),'默认只用向量检索。资料较多时，点下方「结果重排」再加一个排序模型。'),
    'voice':('语音聊天',('asr','intent','tts'),'识别、判断和合成接口。对话主模型由你的客户端提供。'),
    'local':('本地助手',('chat','intent','embed','rank'),'本机对话与检索。工具执行和模型路由需要客户端支持。'),
    'custom':('自定义',(),'自由组合功能。点击清单中的选项添加或移除。')}
TIERS=('轻量','均衡','质量')
CAT={
'embed':('CompendiumLabs/bge-small-zh-v1.5-gguf','Qwen/Qwen3-Embedding-0.6B-GGUF','Qwen/Qwen3-Embedding-4B-GGUF'),
'rank':('sabafallah/bge-reranker-base-Q4_K_M-GGUF','Voodisss/Qwen3-Reranker-0.6B-GGUF-llama_cpp','Mungert/Qwen3-Reranker-4B-GGUF'),
'chat':('unsloth/Qwen3-0.6B-GGUF','unsloth/Qwen3-1.7B-GGUF','unsloth/Qwen3-4B-GGUF'),
'intent':(INTENT,INTENT,'MoritzLaurer/mDeBERTa-v3-base-mnli-xnli'),
'mood':('onnx-community/multilingual-sentiment-analysis-ONNX',HORIZON,HORIZON_BASE),
'tts':('Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice','Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice','Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice'),
'asr':('Systran/faster-whisper-tiny','Systran/faster-whisper-small','wolfofbackstreet/faster-whisper-belle-whisper-large-v3-turbo-zh-ct2-int8')}
LEGACY={'embed':(links.BIG,'embedding'),'rank':(links.QRE,'reranker'),'intent':('laya',),'tts':('tts_06b','tts')}
EXTRA={'llama':64,'judge':3072,'emotion':4096,'asr':3072,'tts':8192}
def recipe(role,tier):
    items=[v for v in e.RECIPES if v['repo']==CAT[role][tier] and v['kind']==KINDS[role]]
    return min(items,key=lambda v:v['size'])
def runtime(v):
    return {r.TTS:'tts',r.ASR:'asr',r.JUDGE:v.get('runtime','judge')}.get(v['kind'],'llama')
def roles(preset,custom):
    selected=custom if preset=='custom' else PRESETS[preset][1]
    return [k for k in NAMES if k in selected]
def resolve(app,roles,tier,reuse):
    rows=[]
    for role in roles:
        v=recipe(role,tier)
        entries=app.library.entries
        same=[k for k,it in entries.items() if it.get('repo')==v['repo'] and it.get('kind')==v['kind']]
        compatible=[]
        if reuse:
            compatible+=list(LEGACY.get(role,()))
            for k,it in entries.items():
                if it.get('kind')!=v['kind'] or not it.get('passed'):continue
                if role=='intent' and it.get('judge_mode')!='choice':continue
                if role=='mood' and it.get('repo') not in (*CAT['mood'],'Johnson8187/Chinese-Emotion-Small'):continue
                if role=='tts' and it.get('repo') not in CAT['tts']:continue
                if role=='chat' and it.get('repo') not in CAT['chat']:continue
                compatible.append(k)
        def ready(k):
            s=app.specs.get(k)
            item=entries.get(k)
            return bool(s and k not in app._path_issues and s.command and s.port and s.final_category()==v['kind']
                        and (not item or (item.get('enabled') and item.get('passed'))) and not app.runtimes[k].adopted)
        choices=list(dict.fromkeys(compatible+same))
        pool=[k for k in choices if ready(k)]
        # Current services take precedence over spending disk or switching ports.
        def priority(k):
            return (not app.manager.active(app.runtimes[k]),k not in same,k not in ('embedding','reranker','tts_06b') if tier==0 else False)
        key=min(pool,key=priority) if pool else same[0] if same else None
        s=app.specs.get(key)
        valid=ready(key)
        actual=next((m for m in e.RECIPES if m['repo']==entries.get(key,{}).get('repo') and m['name']==entries[key].get('name')),None)
        if valid and key in links.PROVIDER_IDS:
            actual=recipe(role,{'embedding':1,links.BIG:2,links.QRE:1,'reranker':1}[key])
        if valid and key in ('tts','tts_06b'):actual=recipe(role,2 if key=='tts' else 0)
        rows.append(dict(role=role,kind=v['kind'],title=NAMES[role],recipe=v,actual=actual or v,repo=v['repo'],
                         key=key,spec=s,valid=valid,new=not key,name=s.name if s else v['name']))
    return rows

def budget(rows,data):
    sizes=sum(t['recipe']['size'] for t in rows if t['new'])
    envs={runtime(t['recipe']) for t in rows if not t['valid']}-data['ready']
    engine=sum(EXTRA[k] for k in envs)
    space=math.ceil(sizes/mf.MB)+(128 if sizes else 0)
    fits=[]
    for t in rows:
        v=t['actual']
        info=data if not t['valid'] else dict(data,store=10**8,runtime=10**8,ready={runtime(v)})
        fits.append(mf.evaluate(v,info))
    reason=''
    if not rows:reason='至少选择一项功能'
    elif space+(engine if data['same'] else 0)>(data['store'] or 0):reason='模型盘空间不足'
    elif not data['same'] and engine>(data['runtime'] or 0):reason='运行盘空间不足'
    elif data.get('profile')=='off' and sum(f.need for f in fits)+1024>(data.get('available') or 0):reason='直连合计内存不足，建议开启按需调度'
    else:
        for t,f in zip(rows,fits):
            if not t['valid'] and f.level>=2:reason=t['title']+' · '+f.label;break
    return dict(bytes=sizes,extra=engine,problem=reason,fits=fits)
def suggest(data,plans):
    cores=data.get('cores') if isinstance(data.get('cores'),int) else 2
    free=data.get('available') or 0
    gpu=(data.get('gpu') or {}).get('free',0) or 0
    ceiling=2 if (free>=12500 or (free>=8200 and gpu>=5700)) and cores>=6 else 1 if free>=5100 and cores>=4 else 0
    if data['profile']=='eco':ceiling=0
    for i in reversed(range(ceiling+1)):
        if not plans[i]['problem'] and all(f.level==0 for f in plans[i]['fits']):return i
    return next((i for i in range(ceiling+1) if not plans[i]['problem']),0)

class Scenes:
    def __init__(self,panel):
        self.panel=panel;self.p=panel.page;self.app=panel.app
        self.preset='kb';self.custom={'embed'}
        self.tier=None;self.reuse=True;self.auto=False
        self.results={};self.rows=[];self.note='';self.summary=None
        self.recommended=0
    def refresh(self,frozen=None):
        self.p.sync_fit()
        roles_=roles(self.preset,self.custom)
        variants=[resolve(self.app,roles_,i,self.reuse) for i in range(3)]
        budgets=[budget(items,self.p.fit_data) for items in variants]
        self.recommended=suggest(self.p.fit_data,budgets)
        self.index=frozen if frozen is not None else self.recommended if self.tier is None else self.tier
        self.rows=variants[self.index]
        self.summary=budgets[self.index]
        if not self.has_embedding():self.auto=False
    def has_embedding(self):return any(t['role']=='embed' for t in self.rows)
    def change(self,field,value):
        if self.panel.working or self.p.busy:return
        if field=='preset' and value=='custom' and self.preset!='custom':self.custom=set(PRESETS[self.preset][1])
        if field=='role':
            if self.preset!='custom':self.custom=set(PRESETS[self.preset][1])
            self.preset='custom'
            self.custom.symmetric_difference_update([value])
        else:setattr(self,field,value)
        self.results={};self.note='';self.p.error=''
        self.refresh();self.p.paint()
    def begin(self):
        a=self.app;p=self.p;panel=self.panel
        if self.panel.working or p.busy or a.manager.busy or p.fit_busy or panel.scanning:return a.toast('请等待当前操作完成','error')
        self.refresh()
        if p.lib.error:return a.toast(p.lib.error,'error')
        import local_resources
        path=panel.selected if self.auto else None
        if self.auto and not path:return panel.menu()
        rows=[dict(t) for t in self.rows]
        pending=local_resources.pending(rows,a.transfers)
        if pending:return a.toast(pending,'error')
        confirmed_index=self.index
        def checked(found):
            if panel.tab!='scene' or (path and panel.selected!=path):return
            try:local_resources.apply(rows,found,p.lib.entries,a)
            except ValueError as ex:return a.toast(str(ex),'error')
            self.confirm_rows(rows,path,confirmed_index)
        return local_resources.preflight(p,[t['recipe'] for t in rows if t['new']],checked)
    def confirm_rows(self,rows,path,confirmed_index):
        import starter
        a=self.app;p=self.p;panel=self.panel
        summary=budget(rows,p.fit_data)
        if summary['problem']:return a.toast(summary['problem'],'error')
        for t in rows:
            if t['new']:
                v=t['recipe'];t['routes']=p.nodes.routes(v) if dn.supports(v,p.nodes.choice) else p.nodes.order(v)
            elif not t['valid'] and t['key'] in a.runtimes and a.manager.active(a.runtimes[t['key']]):
                return a.toast('请先检查已运行的模型：'+t['name'],'error')
        problem=self.conflict(rows)
        if problem:return a.toast(problem,'error')
        prompt='\n'.join(('沿用 ' if t['valid'] else '下载 ' if t['new'] else '原地使用 ' if t.get('local') else '重新测试 ')+t['name']+(' · '+t['recipe']['license'] if t['new'] else '') for t in rows)
        prompt+='\n\n模型下载 '+r.human(summary['bytes'])+'，环境预留 '+mf.gb(summary['extra'])+'\n'+str(p.lib.store)
        prompt+='\n顺序安装、校验并启动以上服务。已完成的项目可复用。'
        if path:prompt+='\n接入实例：'+str(path)+'\n接口验证后另行预览，只写入选中的检索服务。'
        if not messagebox.askokcancel('部署 · '+PRESETS[self.preset][0],prompt,parent=a):return
        self.note='';self.results={};p.error=''
        snapshot=dict(a.specs)
        instances=tuple(panel.choices)
        def work(token,report):
            models={kind:(gw.alias(t['spec']),t['spec'].port) for kind,role in (('embedding','embed'),('rerank','rank')) for t in rows if t['role']==role and t['valid']}
            if models:svc.protect_ports(models,instances or ab.discover(panel.g.last),path)
            if path:
                ab.read(path)
                if ab.running(path):raise ValueError('请先停止目标 AstrBot 实例；也可关闭联动，仅部署本地模型。')
            return starter.deploy(p.lib,snapshot,p.host,rows,token,report)
        def done(events):
            a.rebuild()
            self.refresh(confirmed_index)
            if not p.cancel.is_set() and all(ok for ok,_ in events):
                for t in rows:
                    if not t['valid'] and t.get('installed') in a.specs:
                        k=t['installed'];s=a.specs[k]
                        t.update(valid=True,new=False,key=k,spec=s,name=s.name)
                self.rows=rows
                self.summary=budget(rows,p.fit_data)
            bad=[msg for ok,msg in events if not ok]
            if bad:p.error='；'.join(bad)[:600]
            if p.cancel.is_set() or bad or not all(t['valid'] for t in self.rows):
                self.note='已保留完成项，处理错误后可再次部署。'
                return
            self.launch(path)
        p.run('正在部署场景',work,done)
    def conflict(self,rows):
        a=self.app;keys=[t['key'] for t in rows if t['valid']]
        error=links.plan_error(keys,a.specs) if keys else ''
        if error:return error
        for k in keys:
            if a.runtimes[k].adopted:return '外部服务不会被接管。'
            for other,rt in a.runtimes.items():
                if other!=k and a.manager.active(rt) and (links.collision(a.specs[k],rt.spec) or links.incompatible(a.specs[k],rt.spec)):
                    return '与已运行的 '+rt.spec.name+' 冲突，未停止原服务。'
        return ''
    def launch(self,path):
        p=self.p;a=self.app;panel=self.panel
        rows=self.rows[:]
        problem=self.conflict(rows)
        if problem:p.error=problem;return
        pending=[t['key'] for t in rows if not a.manager.active(a.runtimes[t['key']])]
        if pending and not a.manager.request(pending):p.error='暂时无法启动场景。';return
        panel.working=True
        self.note='等待模型就绪…'
        def poll():
            if not panel.alive():return
            if a.manager.busy:p.after(180,poll);return
            panel.working=False
            if not all(t['key'] in a.runtimes and a.runtimes[t['key']].state=='running' and not a.runtimes[t['key']].adopted for t in rows):
                p.error='部分服务未就绪，已保留完成项，请检查运行日志。';self.note='';p.paint();return
            self.verify(rows,path)
        p.after(160,poll)
    def verify(self,rows,path):
        p=self.p;panel=self.panel
        def work(token,report):
            result={}
            for t in rows:
                if token.is_set():break
                report('验证 · '+t['title'])
                key=t['key'];spec=t['spec']
                try:
                    if key=='laya':
                        body=dict(state='明天的天气',questions={'intent':dict(type='choice',instructions='判断意图',criteria={'0':'天气','1':'聊天'})})
                        if 'choice' not in e.request(spec.port,'/v1/systemone',body,90)['answers']['intent']:raise ValueError()
                    else:
                        item=dict(p.lib.entries.get(key,{}))
                        item.update(kind=t['kind'],port=spec.port,id=gw.alias(spec))
                        e.verify(item)
                    result[t['role']]=True
                except Exception:result[t['role']]=False
            return result
        def done(result):
            self.results=result
            if len(result)!=len(rows) or not all(result.values()) or p.cancel.is_set():
                self.note='验证未全部通过，请检查运行日志或重新部署。';return
            self.note=f'已完成 · {len(rows)} 个接口验证通过'
            if path and path==panel.selected:
                panel.select('connect')
                panel.connect([t for t in rows if t['role'] in ('embed','rank')])
        p.run('实测场景服务',work,done)
    def height(self):
        return 688+max(1,len(self.rows))*55
    def draw(self,c,x,y,w):
        p=self.p;end=x+w
        if self.summary is None:self.refresh()
        d=p.fit_data
        c.rect(x,y,w,276,15,P.PANEL,P.LINE)
        c.label(x+20,y+28,'选择用途',18,P.MAIN,True)
        p.btn(c,end-139,y+10,120,'scene-refresh',p.scan_machine,'restart','检测中' if p.fit_busy else '重新检测','tint')
        step=(w-30)//5
        for i,(key,(name,_,desc)) in enumerate(PRESETS.items()):
            p.btn(c,x+18+i*step,y+59,step-7,'scene-'+key,partial(self.change,'preset',key),None,name,'blue' if self.preset==key else '',desc)
        c.label(x+20,y+118,PRESETS[self.preset][2],13,P.SUB,limit=w-37)
        c.rect(x+19,y+141,w-38,1,0,P.LINE)
        c.label(x+20,y+168,'运行偏好',15,P.MAIN,True)
        info=str(d.get('cores') or '—')+' 核   ·   可用内存 '+mf.gb(d.get('available'))+'   ·   空闲显存 '+mf.gb((d.get('gpu') or {}).get('free'))
        c.label(end-20,y+168,info,12,P.SUB,anchor='e',limit=w-152)
        step=(w-30)//4
        for i,name in enumerate(('智能 · '+TIERS[self.recommended],*TIERS)):
            v=i-1 if i else None
            p.btn(c,x+18+step*i,y+191,step-8,'tier-'+str(i),partial(self.change,'tier',v),None,name,'tint' if self.tier!=v else 'blue')
        c.label(x+20,y+250,'档位决定缺少时下载的模型。复用优先匹配已运行的服务，不修改全局调度设置。',12,P.SUB,limit=w-40)
        y+=290
        n=max(1,len(self.rows))
        c.rect(x,y,w,145+n*55,15,P.PANEL,P.LINE)
        c.label(x+20,y+29,'模型清单',17,P.MAIN,True)
        p.btn(c,end-160,y+11,141,'scene-reuse',partial(self.change,'reuse',not self.reuse),'restart','优先复用已有' if self.reuse else '按推荐选型','tint')
        picked={t['role'] for t in self.rows}
        step=(w-30)//7
        for i,(k,text) in enumerate(NAMES.items()):
            p.btn(c,x+18+i*step,y+63,step-5,'pick-'+k,partial(self.change,'role',k),None,text,'tint' if k in picked else '','点击添加或移除')
        yy=y+115
        if not picked:c.label(x+21,yy+28,'点击上方任意功能开始配置。',14,P.SUB)
        for row,fit in zip(self.rows,self.summary['fits']):
            c.rect(x+20,yy,w-40,1,0,P.LINE)
            c.label(x+20,yy+27,row['title'],13,P.SUB)
            c.label(x+110,yy+27,row['name'],14,P.MAIN,True,limit=w-338)
            note='复用 :'+str(row['spec'].port) if row['valid'] else r.human(row['recipe']['size']) if row['new'] else '重新测试'
            c.label(end-125,yy+27,note,13,P.SUB,anchor='e')
            tested=self.results.get(row['role'])
            tag=('通过' if tested else '未通过') if tested is not None else '已配置' if row['valid'] else fit.label
            color=P.GREEN if tested or (tested is None and (row['valid'] or not fit.level)) else P.SUN
            c.label(end-21,yy+27,tag,13,color,True,anchor='e')
            c.hit(x+18,yy,w-35,53,'scene-info-'+row['role'],None,row['name']+'  ·  '+(fit.reason if not row['valid'] else note))
            yy+=55
        y+=160+n*55
        c.rect(x,y,w,207,15,P.PANEL,P.LINE)
        c.label(x+20,y+28,'下载 '+r.human(self.summary['bytes'])+'   ·   环境预留 '+mf.gb(self.summary['extra']),15,P.MAIN,True,limit=w-38)
        c.label(x+20,y+56,str(p.lib.store),12,P.SUB,limit=w-40)
        if self.has_embedding():
            p.btn(c,x+18,y+76,156,'scene-auto',partial(self.change,'auto',not self.auto),'link','联动 AstrBot' if self.auto else '仅部署到本机','blue' if self.auto else 'tint','点击切换接入方式')
            if self.auto:
                p.btn(c,x+184,y+76,w-204,'scene-instance',self.panel.menu,'down',self.panel.choices.get(self.panel.selected,'选择 AstrBot 实例')[:28],'tint')
            else:c.label(x+187,y+94,'点击左侧可同时接入 AstrBot。',13,P.SUB,limit=w-210)
        else:c.label(x+20,y+94,'选上向量检索，就能接入 AstrBot 知识库。',13,P.SUB,limit=w-40)
        p.btn(c,x+18,y+133,166,'scene-deploy',self.begin,'play','部署并接入' if self.auto else '一键部署','blue')
        note=self.note or self.summary['problem'] or '试运行后再启用。语音、判断由客户端或插件调用。'
        c.label(x+197,y+151,note,13,P.SUN if self.summary['problem'] else P.SUB,limit=w-219)
        c.hit(x+188,y+125,w-203,50,'scene-note',None,note)
