"""One-click preflight, install and Agent connection guide for local Windows users."""
import time,shutil,threading,downloads,local_resources
import agent_panel,scenes
from functools import partial
from pathlib import Path
from tkinter import messagebox
import inventory,engines as eng,recognize as r,links,managed,download_nodes as dn
from themes import palette as P

PACK=(
 (r.EMBED,'向量检索','CompendiumLabs/bge-small-zh-v1.5-gguf',links.BIG,'把知识库切片转换成向量，找到相关段落'),
 (r.RANK,'结果重排','sabafallah/bge-reranker-base-Q4_K_M-GGUF',links.QRE,'把最相关的段落排在前面，减少无关上下文'),
 (r.JUDGE,'意图判断','MoritzLaurer/mDeBERTa-v3-base-mnli-xnli','laya','从指定标签中选择意图，供自定义插件使用'))
CATALOG={v['repo']:v for v in eng.RECIPES}

def plan(lib,specs,prefer=True,issues=(),active=()):
    rows=[]
    for kind,title,repo,original,desc in PACK:
        v=CATALOG[repo]
        same=[k for k,it in lib.entries.items() if it.get('repo')==repo and it.get('kind')==kind]
        pool=list(same)
        if prefer:
            pool=[original]+list(scenes.LEGACY.get({r.EMBED:'embed',r.RANK:'rank'}.get(kind,''),()))+same
            pool.extend(k for k,it in lib.entries.items() if it.get('kind')==kind and
                        it.get('engine') and r.mode(it) and (kind!=r.JUDGE or it.get('judge_mode')=='choice'))
        def ready(k):
            s=specs.get(k)
            item=lib.entries.get(k)
            return bool(k not in issues and s and s.command and s.port and s.final_category()==kind
                        and (item is None or (item.get('enabled') and item.get('passed'))))
        valid_keys=[k for k in dict.fromkeys(pool) if ready(k)]
        key=next((k for k in valid_keys if k in active),next(iter(valid_keys),None))
        if not key:
            # A manually imported GGUF can be tested in place, even without a repo ID.
            local=[k for k in pool if k in lib.entries and k not in issues and
                   lib.entries[k].get('engine')=='gguf' and lib.entries[k].get('path')]
            key=next(iter(local),next(iter(same),None))
        spec=specs.get(key)
        valid=bool(key and ready(key))
        rows.append(dict(kind=kind,title=title,repo=repo,desc=desc,recipe=v,key=key,
                         spec=spec,valid=valid,new=not key,name=spec.name if spec else v['name']))
    return rows

def connection(row):
    s=row['spec'];kind=row['kind']
    base=s.base_url().rstrip('/')
    return dict(base=base+'/v1' if kind==r.EMBED else base,route=eng.ROUTE.get(kind,'/v1/systemone'),
                model=links.PROVIDER_IDS.get(s.key,s.key if s.key.startswith('ls_') else s.name),
                provider={r.EMBED:'OpenAI Embedding',r.RANK:'VLLM Rerank',r.JUDGE:'自定义插件'}[kind])

def text_for(row):
    v=connection(row);kind=row['kind']
    if kind==r.JUDGE:
        return ('意图判断（自定义插件，非对话提供商）\nPOST '+v['base']+v['route']+
                '\n{"state":"明天会下雨吗？","questions":{"intent":{"type":"choice","instructions":"判断意图","criteria":{"0":"天气","1":"聊天"}}}}\n读取 answers.intent.choice')
    return (v['provider']+'\nAPI Base: '+v['base']+'\n模型 ID: '+v['model']+
        ('\n维度模式: never（不传 dimensions）' if kind==r.EMBED else '\nAPI 后缀: '+v['route'])+
        '\n密钥: 本机服务无鉴权，必填时填 local')

def reuse_files(root,rows):
    found=local_resources.find(root,{},[v['recipe'] for v in rows if v['new']],threading.Event(),lambda *args:None)
    local_resources.apply(rows,found,{})


def local_item(lib,row,known,token,status):
    path=row['local']
    v=row['recipe']
    item=v['files'][0]
    if path.resolve(strict=True)!=path or not path.is_relative_to(lib.store) or path.stat().st_size!=item['size']:
        raise ValueError('本地文件已变化，请重新选择。')
    try:downloads.pinned(path,item,token,tick=lambda n:status('复核本机文件',n,item['size']))
    except ValueError:raise ValueError('本地模型校验不符，未覆盖，也未重新下载。请检查 '+str(path)) from None
    items,_,_=lib.preview([path],known,token,status)
    if len(items)!=1 or items[0].get('duplicate') or items[0].get('engine')!='gguf':
        raise ValueError('本地文件已收录或格式不匹配，请在模型库查看。')
    items[0].update(kind=row['kind'],repo=v['repo'],revision=v.get('rev',''),name=v['name'],copy=False)
    if v.get('context'):items[0]['catalog_ctx']=v['context']
    return items


def deploy(lib,specs,host,rows,token,report):
    """Serialize trials to avoid overlapping loads. Persist completed rows on cancel or failure."""
    known=dict(specs)
    events=[]
    for i,row in enumerate(rows):
        if token.is_set():break
        if row['valid']:continue
        stage=None
        prefix=f"{i+1}/{len(rows)} · {row['title']} · "
        def status(text,n=0,total=0):report(prefix+text,n,total)
        try:
            if row.get('local'):
                items=local_item(lib,row,known,token,status)
            elif row['key']:
                it=lib.entries.get(row['key'])
                if not it or not r.mode(it) or not Path(it['path']).is_file() or it['kind']!=row['kind']:
                    raise ValueError('已有记录的文件或分类不匹配，请在模型详情中检查原记录')
                items=[dict(it,selected=True,duplicate=False,copy=False)]
            else:
                items,stage,_=lib.preview([],known,token,status,dict(row['recipe'],_nodes=row['routes']))
                if len(items)!=1 or r.mode(items[0]) not in ('llama','judge','tts','asr','emotion'):raise ValueError('权重结构不正确')
                if items[0]['duplicate']:raise ValueError('已存在相同权重，请检查已收录模型或改选复用')
            result=lib.install(items,stage,True,host,known,token,status)
            if not result:break
            k,_,msg,ok=result[0]
            if k in lib.entries:known[k]=host.ModelSpec(**lib.spec(lib.entries[k]))
            if not ok:raise ValueError(msg)
            row['installed']=k
            events.append((True,row['title']+'：'+msg))
        except InterruptedError:break
        except Exception as ex:
            events.append((False,row['title']+'：'+str(ex)[:250]))
        finally:inventory.discard(stage)
    return events

class Wizard:
    def __init__(self,page):
        self.p=page
        self.prefer=True
        self.report={}
        self.note=''
        self.refresh()
        self.agent=agent_panel.Panel(self)
    def refresh(self):
        active={k for k,rt in self.p.app.runtimes.items() if rt.state=='running' and not rt.adopted}
        self.rows=plan(self.p.lib,self.p.app.specs,self.prefer,self.p.app._path_issues,active)
        k=getattr(self,'preferred_embed',None)
        if k in self.p.app.specs and k not in self.p.app._path_issues:
            spec=self.p.app.specs[k]
            if spec.command and spec.port and spec.final_category()==r.EMBED:
                self.rows[0].update(key=k,spec=spec,valid=True,new=False,name=spec.name)
        agent=getattr(self,'agent',None)
        if self.prefer and agent and agent.tab in ('connect','health','monitor'):
            hints=agent.hints.get(agent.selected,{})
            saved=agent.g.profiles.get(str(agent.selected))
            for i,(row,kind) in enumerate(zip(self.rows,('embedding','rerank'))):
                key=next((k for k,v in links.PROVIDER_IDS.items() if v==hints.get(kind)),None)
                if saved and i<len(saved['keys']) and (not hints.get(kind) or hints[kind]==saved['models'][i]):
                    key=saved['keys'][i]
                s=self.p.app.specs.get(key)
                if s and s.final_category()==row['kind'] and s.command and s.port and key not in self.p.app._path_issues:
                    row.update(key=key,spec=s,valid=True,new=False,name=s.name)
        if agent and agent.active_pair and all(t['key'] in self.p.app.specs and self.p.app.specs[t['key']]==t['spec'] for t in agent.active_pair):
            self.rows[:len(agent.active_pair)]=agent.active_pair
        self.size=sum(t['recipe']['size'] for t in self.rows if t['new'])
        self.ready=all(t['valid'] for t in self.rows)
    def toggle(self):
        self.prefer=not self.prefer
        self.report={};self.note=''
        self.refresh();self.p.paint()
    def can_run(self):
        return all(t['valid'] and self.p.app.runtimes[t['key']].state=='running' for t in self.rows)
    def begin(self,pair_only=False):
        p=self.p;app=p.app
        if app.manager.busy or p.busy:return app.toast('请等待上一项操作完成')
        self.refresh()
        count=getattr(self.agent,'selected_count',lambda:2)() if pair_only else len(self.rows)
        rows=[dict(t) for t in (self.rows[:count] if pair_only else self.rows)]
        if pair_only:
            if getattr(app,'_paths_pending',False):
                return app.toast('正在核对已有模型，请稍后重试。')
        pending=local_resources.pending(rows,app.transfers)
        if pending:return app.toast(pending,'error')
        target=self.agent.selected if pair_only else None
        def checked(found):
            if pair_only and (target!=self.agent.selected or self.agent.tab!='connect' or count!=self.agent.selected_count()):return
            try:local_resources.apply(rows,found,p.lib.entries,app)
            except ValueError as ex:return app.toast(str(ex),'error')
            self.confirm_rows(rows,pair_only)
        return local_resources.preflight(p,[t['recipe'] for t in rows if t['new']],checked)
    def confirm_rows(self,rows,pair_only):
        p=self.p;app=p.app
        count=len(rows)
        size=sum(t['recipe']['size'] for t in rows if t['new'])
        target=self.agent.selected if pair_only else None
        if pair_only and all(t['valid'] for t in rows):return self.agent.connect(direct=self.agent.direct())
        if self.ready:
            if self.can_run():return self.test()
            if messagebox.askokcancel('启动本地服务','启动下列尚未运行的服务？不修改端口或停止其他模型。\n\n'+'\n'.join(t['name'] for t in rows),parent=app):
                self.launch()
            return
        if p.lib.error:return app.toast(p.lib.error,'error')
        for t in rows:
            if t['new']:
                v=t['recipe']
                t['routes']=p.nodes.routes(v) if dn.supports(v,p.nodes.choice) else p.nodes.order(v)
            elif not t['valid'] and t['key'] in app.runtimes and app.manager.active(app.runtimes[t['key']]):
                return app.toast('请先停止待修复的模型：'+t['name'],'error')
        p.refresh_space()
        needs_env=not pair_only and not rows[-1]['valid'] and not p.lib.engines.ready('judge')
        if size and size+128*r.SIZE>p.free:return app.toast('模型目录空间不足，请先更换存储位置。','error')
        if needs_env:
            home=p.lib.engines.home.resolve()
            space=shutil.disk_usage(home.anchor).free
            weights=size if p.lib.store.resolve().anchor.lower()==home.anchor.lower() else 0
            if space<weights+3*1024**3:return app.toast('判断环境所在磁盘请另留 3 GB 空间。','error')
        lines=[('沿用 ' if t['valid'] else '原地使用 ' if t.get('local') else '重新测试 ' if not t['new'] else '下载 ')+t['name']+
               (' · '+dn.LABEL[t['routes'][0]]+' · '+t['recipe']['license'] if t['new'] else '') for t in rows]
        prompt='\n'.join(lines)+'\n\n模型下载：'+r.human(size)+'\n保存位置：'+str(p.lib.store)
        if needs_env:prompt+='\n将从 Python 安装源与 PyPI 准备独立 ONNX 环境，另预留 3 GB。'
        prompt+='\n无对应权重的节点自动换源。顺序安装和测试，全部就绪后启动所选服务。\n不下载对话大模型，不修改 AstrBot。'
        if pair_only:
            details=[]
            for t in rows:
                verb='沿用' if t['valid'] else ('下载 '+r.human(t['recipe']['size']) if t['new'] else '复用本地文件' if t.get('local') else '重新测试')
                details.append(t['title']+' · '+verb+'：'+t['name']+('\n'+str(t['local']) if t.get('local') else ''))
            prompt='只用于知识库查资料，不安装 SnowLuma，不替换聊天模型。\n\n'+'\n'.join(details)
            prompt+=('\n\n共需下载 '+r.human(size)+'，保存到 '+str(p.lib.store) if size else '\n\n不下载模型。')
            prompt+='\n完成后会启动并测试服务。现在继续吗？'
        if not messagebox.askokcancel('确认准备知识库' if pair_only else '轻量方案 · 确认配置',prompt,parent=app):
            return
        self.report={};self.note=''
        snapshot=dict(app.specs)
        def work(token,report):return deploy(p.lib,snapshot,p.host,rows,token,report)
        def done(events):
            for ok,s in events:app.log('ok' if ok else 'err',s)
            app.rebuild();self.refresh()
            bad=[s for ok,s in events if not ok]
            if p.cancel.is_set():
                self.note='已取消，保留已完成的模型。再次配置可继续。'
                if pair_only:self.agent.notice(self.note)
            elif bad:p.error='；'.join(bad)
            elif pair_only:
                if not self.agent.alive() or not target or target!=self.agent.selected or p.quit_pending:return
                if all(t['valid'] for t in self.rows[:count]):
                    self.agent.connect(direct=self.agent.direct())
                else:self.agent.notice('模型未就绪，请到「模型准备」检查。',True)
            elif self.ready:self.launch()
            else:self.note='部分模型待处理，可重新配置。'
        p.run('准备轻量模型',work,done)
    def launch(self):
        p=self.p;app=p.app
        keys=[t['key'] for t in self.rows if not app.manager.active(app.runtimes[t['key']])]
        for k in keys:
            for old,rt in app.runtimes.items():
                if old!=k and app.manager.active(rt) and (links.collision(app.specs[k],rt.spec) or links.incompatible(app.specs[k],rt.spec)):
                    return app.toast('现有服务有冲突，未停止或替换：'+rt.spec.name,'error')
        if not keys:return self.test()
        if not app.manager.request(keys):return
        self.note='正在启动服务，稍后自动验证接口…'
        def watch():
            if not p.alive or p.screen!='starter':return
            p.paint()
            if app.manager.busy:p.after(250,watch)
            elif not self.can_run():self.note='有服务尚未启动，请查看运行日志或释放端口。';p.paint()
            else:self.test()
        p.after(300,watch)
    def test(self):
        p=self.p
        if not self.can_run():return p.app.toast('请等服务启动完成')
        def work(token,report):
            results={}
            for t in self.rows:
                if token.is_set():break
                cfg=connection(t)
                report('正在验证 · '+t['title'])
                try:
                    if t['key']=='laya':
                        body=dict(state='明天天气如何？',questions={'intent':dict(type='choice',instructions='判断意图',criteria={'0':'天气','1':'聊天'})})
                        ans=eng.request(t['spec'].port,cfg['route'],body,90)['answers']['intent']
                        if 'choice' not in ans:raise ValueError('缺少判断结果')
                        msg='意图接口正常'
                    else:
                        msg=eng.verify(dict(kind=t['kind'],port=t['spec'].port,id=cfg['model'],judge_mode='choice'))
                    results[t['kind']]=(True,msg)
                except Exception as ex:results[t['kind']]=(False,str(ex)[:160])
            return results
        def done(rows):
            self.report=rows
            self.note='三个接口验证通过，可复制下方参数。' if len(rows)==3 and all(v[0] for v in rows.values()) else '验证未全部通过，查看各服务状态与日志。'
            p.paint()
        p.run('测试本地接口',work,done)
    def draw(self,c,x,y,w):
        p=self.p;app=p.app;end=x+w
        ready=self.ready
        title='验证接口' if ready and self.can_run() else '一键启动' if ready else '一键配置'
        c.rect(x,y,w,115,15,P.PANEL,P.ACCENT_EDGE)
        c.icon(x+36,y+36,'stack',P.ACCENT,24)
        c.label(x+63,y+34,'本地检索助手',19,P.MAIN,True)
        c.label(x+220,y+35,'搭配云端对话 API 使用，不替换主模型',13,P.SUB,limit=w-400)
        p.btn(c,end-157,y+18,135,'starter-run',self.begin,'play' if ready else 'download',title,'blue')
        c.rect(x+20,y+68,w-40,1,0,P.LINE)
        c.button(x+18,y+74,145,33,'starter-toggle',self.toggle,'check' if self.prefer else 'cube',
                 '优先复用已有' if self.prefer else '独立轻量方案',col=P.ACCENT,bg=P.TINT,tip='点击切换。独立方案使用新的空闲端口，不会改动已有配置。')
        info=self.note or (('需下载 '+r.human(self.size)+'   ·   ' if self.size else '无需重复下载   ·   ')+str(p.lib.store))
        c.label(x+178,y+91,info,13,P.SUB,limit=w-202)
        y+=131
        for i,t in enumerate(self.rows):
            kind=t['kind'];key=t['key']
            running=t['valid'] and app.runtimes[key].state=='running'
            c.rect(x,y,w,126,14,P.PANEL,P.LINE)
            p.glyph(c,x+17,y+19,kind)
            c.label(x+76,y+28,t['title'],16,P.MAIN,True)
            c.label(x+164,y+28,t['name'],14,P.SUB,limit=w-323)
            state=('已启动' if running else '已配置') if t['valid'] else r.human(t['recipe']['size']) if t['new'] else '待重试'
            c.label(end-23,y+28,state,14,P.GREEN if running else P.SUB,True,'e')
            status=self.report.get(kind) if running else None
            info=(('验证通过 · ' if status[0] else '未通过 · ')+status[1]) if status else t['desc']
            c.label(x+76,y+55,info,13,P.RED if status and not status[0] else P.SUB,limit=w-110)
            if status:c.hit(x+74,y+40,w-100,26,'test-tip'+str(i),None,info)
            if t['valid']:
                v=connection(t)
                c.label(x+25,y+94,v['provider']+'    '+v['base']+(v['route'] if kind==r.JUDGE else ''),13,P.ACCENT,limit=w-365)
                if kind!=r.JUDGE:
                    p.btn(c,end-335,y+76,100,'copy-base'+str(i),partial(p.copy,v['base']),'copy','地址','',v['base'])
                    p.btn(c,end-226,y+76,100,'copy-id'+str(i),partial(p.copy,v['model']),'copy','模型 ID','',v['model'])
                p.btn(c,end-117,y+76,96,'copy-card'+str(i),partial(p.copy,text_for(t)),'copy','参数','tint',text_for(t))
            else:
                c.label(x+76,y+94,'自动选空闲端口     /     '+('CPU · ONNX 运行环境' if kind==r.JUDGE else '内置 GGUF 引擎')+'     /     安装后测试',13,P.DIM,limit=w-105)
            y+=138
        c.rect(x,y,w,287,14,P.PANEL,P.LINE)
        c.label(x+22,y+30,'AstrBot 知识库',17,P.MAIN,True)
        c.label(x+166,y+30,'同一台 Windows 电脑  ·  不改云端对话配置',13,P.SUB,limit=w-344)
        p.btn(c,end-158,y+13,137,'copy-guide',partial(self.agent.select,'connect'),'link','自动接入','tint')
        for j,(title,tip) in enumerate([
            ('01   打开面板','在服务提供商中添加嵌入和重排。以下地址仅供同机使用，Docker 内的本机地址指向容器。'),
            ('02   向量检索','选 OpenAI Embedding，粘贴地址（含 /v1）和模型 ID。密钥必填时填 local，维度选不传。'),
            ('03   结果重排','选 VLLM Rerank，地址不含 /v1，后缀填 /v1/rerank。填入模型 ID，再点测试。'),
            ('04   连接知识库','新建测试知识库，绑定向量和重排服务，导入一段文字并提问。更换向量模型后需重建索引。'),
            ('05   意图判断','自定义插件用 POST 调用，点「参数」复制示例。不是聊天接口，也不会自动接管角色回复。')]):
            cy=y+75+41*j
            c.label(x+23,cy,title,13,P.MAIN,True)
            c.label(x+145,cy,tip,13,P.SUB,limit=w-159)
            c.hit(x+144,cy-17,w-158,34,'starter-tip'+str(j),None,tip)
    def copy_all(self):
        self.p.copy('林枢 · 本机接入参数（仅限同一台 Windows 主机）\n\n'+'\n\n'.join(map(text_for,(row for row in self.rows if row['valid']))))
