"""Inline drawing resource browser. Layout and filtering never access disk or the network."""
from __future__ import annotations

import os
import tkinter as tk
from functools import partial
from tkinter import messagebox
from pathlib import Path

from browser_links import open_url
import download_nodes as dn
import recognize as r
from ink import CJK, font
from themes import palette as P
from . import atelier as art, resources as lib, routes

ICONS = ('grid','cube','pulse','palette','edit','photo','stack','tools')

class ResourceView:
    def __init__(self,shelf):
        self.s=shelf
        self.p=p=shelf.p
        self.index=lib.Index(shelf.cards)
        self.scan=lib.Scan({},{})
        self.group='全部'
        self.sort='本机优先'
        self.fit=self.missing=False
        self.flow=self.family=None
        self.origin='models'
        self.alt=False
        self.q=tk.StringVar(p)
        self.entry=tk.Entry(p.canvas,textvariable=self.q,bd=0,highlightthickness=0,font=font(CJK,14,False))
        self.entry.bind('<Escape>',self.clear)
        self.entry.bind('<Return>',lambda _:p.canvas.focus_set())
        self.entry.bind('<MouseWheel>',lambda event:p.canvas.event_generate('<MouseWheel>',delta=event.delta))
        self.entry.bind('<FocusOut>',lambda _:p.canvas.schedule() if p.alive else None)
        self.q.trace_add('write',self.query)
        self.rows=[]
        self.saved_y=0

    def query(self,*_):
        c=self.p.canvas
        c._wheel.reset()
        c.offset=0
        c.schedule()

    def clear(self,*_):
        self.q.set('')
        self.p.canvas.focus_set()
        return 'break'

    def focus(self):
        if self.p.busy:return 'break'
        if self.flow or self.family:self.home()
        self.s.reset()
        self.editing=True
        self.p.canvas.draw()
        self.editing=False
        self.entry.focus_set()
        self.entry.selection_range(0,'end')
        return 'break'

    def home(self):
        self.flow=self.family=None
        self.alt=False
        self.origin='models'

    def change(self,field,value):
        setattr(self,field,value)
        self.s.reset()
        self.p.notice('')

    def reset_filters(self):
        self.clear()
        self.group='全部'
        self.sort='本机优先'
        self.fit=self.missing=False
        self.s.reset()
        self.p.notice('')

    def open_plan(self,no,alt=False):
        if self.p.busy:return
        self.origin=self.s.tab
        self.saved_y=self.p.canvas.offset if self.origin=='models' and not self.family else 0
        self.s.show('models')
        self.flow=no
        self.alt=alt and no in lib.ALT
        self.p.canvas.schedule()

    def family_view(self,k):
        self.saved_y=self.p.canvas.offset
        self.family=k
        self.s.reset()
        self.p.notice('')

    def back(self):
        if not (self.family or self.flow):return False
        previous=self.origin
        self.home()
        if previous!='models':self.s.show(previous)
        else:
            self.s.reset()
            self.p.canvas.offset=self.saved_y
            self.p.notice('')
        return True

    def workflows(self):
        self.p.menu([(k,k+'   '+a+'  ·  '+b) for k,(a,b,_) in art.NAMES.items()],self.open_plan)

    def source(self,path):
        part=self.index.files[path]
        p=self.p
        p.nodes.start(p.app)
        card=part.card
        def select(node):
            if node=='repo':return open_url(p.app,'https://huggingface.co/'+card['repo'])
            self.s.sources[path]=node
            p.notice('来源：'+dn.LABEL[node]+' · '+self.index.labels[path])
        chosen=self.s.sources.get(path,self.s.sources.get(card['key']))
        rows=routes.options(p.nodes,card,chosen)
        p.menu(rows+[('repo','查看上游与许可 ↗')],select)

    def start(self,paths,only_missing=False):
        if self.p.busy:return
        if not self.s.root:return self.s.browse()
        paths=list(dict.fromkeys(paths))
        if only_missing:paths=self.scan.pending(paths)
        paths=[k for k in paths if self.scan.files.get(k)!='服务可见']
        if not paths:return self.p.notice('所选文件已由 ComfyUI 提供，未重复下载。')
        try:
            batch=lib.jobs(self.index,paths,self.p.nodes,self.s.sources)
        except (KeyError,ValueError) as ex:return self.p.notice(str(ex),True)
        root=self.s.root
        need=sum(i.size for i,_ in batch if not self.scan.has(i.path))
        lines=[]
        for item,_ in batch:
            card=item.card
            pref=self.s.sources.get(item.path,self.s.sources.get(card['key']))
            order=routes.resolve(self.p.nodes,card,pref)
            lines.append(item.path+'\n  '+' → '.join(routes.SHORT[n] for n in order)+' · '+card['license'])
        msg='目标：'+str(root/'models')+'\n预计新增 '+r.human(need)+' · '+str(len(batch))+' 个文件\n\n'
        msg+='\n'.join(lines)+'\n\n逐个校验，不覆盖冲突文件。不安装节点，不更改工作流。'
        if not messagebox.askokcancel('确认校验与下载',msg,parent=self.p.app):return
        self.s.reset()
        self.p.run('准备绘图资源',partial(lib.install,root,batch),
                   lambda n:self.s.scan(str(n)+' 个文件校验完成 · 在 ComfyUI 刷新模型列表。'))

    def open_folder(self,path):
        if not self.s.root:return self.s.browse()
        dest=self.s.root/'custom_nodes'/path if path in lib.NODES else lib.location(self.s.root,path).parent
        while dest!=self.s.root and not dest.is_dir():dest=dest.parent
        try:os.startfile(str(dest))
        except OSError:self.p.notice('目录已变化，请重新检测。',True)

    def plugin(self,name):
        url='https://github.com/'+lib.NODES[name][0]
        def select(k):
            if k=='folder':return self.open_folder(name)
            if k=='canvas':return self.s.open_ui()
            if k=='site':return open_url(self.p.app,url)
            self.p.clipboard_clear()
            self.p.clipboard_append(name)
            self.p.notice('已复制节点名 · 在 ComfyUI 管理器中搜索并安装，重启后刷新。')
        self.p.menu([('copy','复制节点名 · 在管理器搜索'),('canvas','打开 ComfyUI 画布'),
                     ('site','项目主页与安装说明 ↗'),('folder','打开节点目录')],select)

    def hint(self):
        if self.flow in ('06','07'):return '这里切换的是下载清单。改为量化版后，在画布里也要选 GGUF 分支。'
        if self.flow:return '只补当前方案缺少的权重。扩展节点单独管理，不影响其他方案。'
        if self.family:return '以下是这款模型的基础文件和可选配件。下载配件不会自动改变画风。'
        if not self.s.root:return '先选 ComfyUI 目录。没有安装？可从「主模型」选择独立引擎方案。'
        gpu=self.s.hardware.get('gpu') or {}
        gb=round((gpu.get('total') or 0)/1024)
        no=self.index.recommend(self.scan,self.s.hardware)
        label={'00':'00 一句话出图 · 标准画幅','01':'01 轻绘 · 480P',
               'sd15':'SD 1.5 · 512 × 512'}[no]
        extra=' · 当前显存紧张，建议先释放显存' if gb and gpu.get('free',9999)<2048 else ''
        return (f'{gb} GB 显存  ·  ' if gb else '')+'建议先试 '+label+extra

    def recommend(self):
        k=self.index.recommend(self.scan,self.s.hardware)
        if k=='sd15':self.family_view(k)
        else:self.open_plan(k)

    def measure(self,w):
        if self.flow or self.family:
            self.groups=[]
            if self.flow:
                plan=self.index.plans[self.flow,self.alt]
                self.core=plan.required
                self.groups.append(('当前方案必需',self.core))
                if plan.plugins:self.groups.append(('所需扩展 · 在管理器中安装后重启',plan.plugins))
                if plan.extra:self.groups.append(('其他分支或可选增强 · 不自动下载',plan.extra))
                if plan.optional_plugins:self.groups.append(('画布或其他分支的节点',plan.optional_plugins))
            else:
                self.core=self.index.main[self.family].paths
                self.groups.append(('基础模型包',self.core))
                related=[e.key for e in self.index.related(self.family)]
                if related:self.groups.append(('可选配件 · 按需使用',related))
            return 230+117+sum(40+len(items)*78 for _,items in self.groups)+20
        self.rows=self.index.results(self.scan,self.s.hardware,self.group,self.q.get(),self.sort,self.missing,self.fit)
        self.cols=8 if w>=795 else 4
        self.toolbar=149 if self.cols==8 else 190
        return 230+self.toolbar+max(165,94*len(self.rows))+16

    def chip(self,c,x,y,w,key,title,fn,active=False,tip=''):
        c.button(x,y,w,33,key,None if self.p.busy else fn,None,title,tip=tip,sz=13,bold=active,
                 bg=P.ACCENT if active else P.PANEL,hover=P.ACTIVE if active else P.TINT_HOVER,
                 col=P.INK if active else P.SUB,edge=None if active else P.LINE)

    def bar(self,c,x,y,w,btn):
        end=x+w
        width=w-266
        c.rect(x,y,width,40,11,P.PANEL,P.EDGE)
        c.icon(x+20,y+20,'search',P.DIM,17)
        c.hit(x,y,width,40,'res-find',self.focus)
        e=self.entry
        e.configure(bg=P.PANEL,fg=P.MAIN,insertbackground=P.ACCENT,
                    selectbackground=P.ACCENT,selectforeground=P.INK,state='disabled' if self.p.busy else 'normal')
        if self.q.get() or self.p.focus_get()==e or getattr(self,'editing',False):
            c.create_window(x+39,y+20,window=e,width=width-80,height=27,anchor='w')
        else:
            c.label(x+38,y+20,'搜索名称、用途或文件名，例如「MOSS 四步」「动漫」',14,P.DIM,limit=width-104)
        if self.q.get():
            c.button(x+width-36,y+4,31,32,'res-clear',self.clear,'close',tip='清空搜索')
        else:c.label(x+width-14,y+20,'Ctrl F',12,P.DIM,anchor='e')
        btn(end-254,y+2,120,'res-byflow',self.workflows,'按工作流','','list')
        btn(end-124,y+2,124,'res-rec',self.recommend,'本机推荐','tint','chip')
        y+=54
        for i,g in enumerate(lib.GROUPS):
            row,col=divmod(i,self.cols)
            start=(w+7)*col//self.cols
            step=(w+7)*(col+1)//self.cols-start-7
            self.chip(c,x+start,y+row*41,step,'res-group-'+str(i),g,partial(self.change,'group',g),g==self.group)
        y+=43 if self.cols==8 else 84
        left=x
        for key,t,on,value,tip in [('sort','本机优先',self.sort=='本机优先','本机优先','已有文件和本机适用的方案优先'),
                                    ('sort','最新优先',self.sort=='最新优先','最新优先','按模型或来源仓库创建日期排序'),
                                    ('fit','仅看适配',self.fit,not self.fit,'主模型按硬件估算，配件按已检测的底模筛选'),
                                    ('missing','仅看缺失',self.missing,not self.missing,'显示本地尚未齐备的资源')]:
            self.chip(c,left,y,91,'res-'+t,t,partial(self.change,key,value),on,tip)
            left+=99
        c.label(end-3,y+17,f'{len(self.rows)} 项  ·  {sum(self.scan.ready(e) for e in self.rows)} 项已有',13,P.DIM,anchor='e',limit=w-407)

    def action(self,btn,end,y,path):
        if path in lib.NODES:
            btn(end-198,y,85,'loc-'+path,partial(self.open_folder,path),'目录' if self.s.root else '选目录','','folder')
            btn(end-105,y,91,'node-'+path,partial(self.plugin,path),'管理','tint','tools',lib.NODES[path][0])
            return
        part=self.index.files.get(path)
        if not part:
            btn(end-126,y,112,'loc-'+path,partial(self.open_folder,path),'检查目录','','folder',path)
            return
        override=self.s.sources.get(path,self.s.sources.get(part.card['key']))
        label=routes.SHORT[routes.selected(self.p.nodes,part.card,override)]
        btn(end-222,y,109,'src-'+path,partial(self.source,path),label,'','down','切换下载源或查看许可')
        state=self.scan.files.get(path)
        label='选目录' if not self.s.root else '定位' if state in ('服务可见','同名异常','读取失败') else '校验' if self.scan.has(path) else '下载'
        action=partial(self.open_folder,path) if label=='定位' else partial(self.start,[path])
        if state=='服务可见':label,action='已共享',None
        btn(end-105,y,91,'get-'+path,action,label,'tint',None,path)

    def card(self,c,x,y,w,btn,e):
        end=x+w
        main=e.group=='主模型'
        ready=self.scan.ready(e)
        c.rect(x,y,w,84,13,P.PANEL,P.LINE)
        c.rect(x+15,y+21,42,42,12,P.TINT)
        c.icon(x+36,y+42,ICONS[lib.GROUPS.index(e.group)],P.ACCENT,21)
        tx=x+71
        room=w-(416 if main and e.key in self.index.cards else 308)
        c.label(tx,y+26,e.name,15,P.MAIN,True,limit=room)
        c.hit(tx,y+6,room,34,'info-'+e.key,partial(self.family_view,e.key) if main and not self.p.busy else None,
              e.name+'  ·  '+e.desc+'\n'+'\n'.join(e.paths))
        if main:
            _,level=self.index.level(e,self.s.hardware)
            text='基础包已有' if ready else '还需 '+r.human(sum(self.index.files[t].size for t in self.scan.pending(e.paths)))
            if level=='显存偏低' and e.key in ('zimage','moss') and ready:
                level='可试标准画幅' if e.key=='zimage' else '可试 480P'
            desc=f'{text}  ·  建议 {e.vram} GB  ·  {level}'
            if room>475:desc+='  ·  '+e.desc
            if e.key in self.index.cards:
                label=routes.SHORT[routes.selected(self.p.nodes,self.index.cards[e.key],self.s.sources.get(e.key))]
                btn(end-227,y+24,116,'source-'+e.key,partial(self.s.source,self.index.cards[e.key]),label,'','down')
                if self.s.root:
                    action=partial(self.start,e.paths,not ready)
                    label='校验' if ready else '下载'
                else:action,label=partial(self.s.download,self.index.cards[e.key]),'去创作'
                btn(end-105,y+24,91,'install-'+e.key,action,label,'tint')
                bx=end-324
            else:
                bx=end-210
                btn(end-114,y+24,100,'install-'+e.key,partial(self.start,e.paths,not ready),
                    ('校验整组' if ready else '下载整组') if self.s.root else '选目录','tint')
            btn(bx,y+24,88,'related-'+e.key,partial(self.family_view,e.key),'配套','','stack',e.desc)
        else:
            if e.key in lib.NODES:
                mark=self.scan.nodes.get(e.key,'未发现' if self.s.root else '待检测')
            else:
                mark=self.scan.files.get(e.key) or (r.human(self.index.files[e.key].size) if e.key in self.index.files else '手动检查')
            desc=e.group+'  ·  '+mark+'  ·  '+e.desc
            self.action(btn,end,y+24,e.key)
        c.label(tx,y+57,desc,13,P.GREEN if ready and not main else P.SUB,limit=room)
        c.hit(tx,y+42,room,31,'desc-'+e.key,None,desc+'  ·  '+(e.date or ''))

    def detail(self,c,x,y,w,btn):
        end=x+w
        missing=self.scan.pending(self.core)
        size=sum(self.index.files[path].size for path in missing)
        c.rect(x,y,w,105,14,P.PANEL,P.LINE)
        btn(x+14,y+14,81,'res-back',self.back,'返回','','back')
        if self.flow:
            key=self.index.plans[self.flow,self.alt].model
            title=self.flow+' '+art.NAMES[self.flow][0]+'  /  '+lib.ABBR[key]
        else:
            key=self.family
            title=self.index.main[key].name
        c.label(x+110,y+32,title,16,P.MAIN,True,limit=w-(376 if self.flow and self.s.root else 290))
        note=(f'缺 {len(missing)} 项必需文件 · 约 {r.human(size)}' if missing else '必需文件已找到 · 可点校验核对内容')
        if not self.s.root:note='先选择 ComfyUI 目录，再检查本地文件。'
        elif self.flow:
            notready=sum(self.scan.nodes.get(n) not in ('目录已有','已加载') for n in self.index.plans[self.flow,self.alt].plugins)
            if notready:note+=f' · {notready} 个节点待处理'
        c.label(x+18,y+77,note,13,P.SUB if missing else P.GREEN,limit=w-248)
        if self.flow and self.s.root:
            if self.flow in art.DIRECT:
                do=partial(self.s.use,self.flow,self.alt)
                title='用它画'
            elif self.s.flows.get(self.flow,('未导入',))[0] in ('已导入','已有自定义版'):
                do=partial(self.s.canvas_tip,self.flow)
                title='去画布'
            else:
                do=partial(self.s.deploy,(self.flow,))
                title='导入画布'
            btn(end-256,y+14,96,'res-use',do,title,'tint')
        if self.flow and self.flow in lib.ALT:
            self.chip(c,end-211,y+60,193,'res-alt','改用 '+lib.ABBR[(lib.FLOW if self.alt else lib.ALT)[self.flow]],
                      partial(self.change,'alt',not self.alt))
        elif not self.flow:
            if self.family in self.index.cards and not self.s.root:
                btn(end-255,y+14,95,'res-native',partial(self.s.download,self.index.cards[self.family]),'独立创作','tint')
            match=[(no,no+' · '+art.NAMES[no][0]) for no in art.NAMES if self.family in (lib.FLOW[no],lib.ALT.get(no))]
            if match:
                btn(end-184,y+59,170,'res-flows',lambda:self.p.menu(match,lambda no:self.open_plan(no,lib.ALT.get(no)==key)),
                    '查看配套工作流','tint','list')
        title='一键补齐' if missing else '校验文件'
        action=partial(self.start,self.core,bool(missing))
        if not self.s.root:title,action='选择目录',self.s.browse
        btn(end-150,y+14,133,'res-fill',action,title,'main','down' if missing else 'check')
        y+=115
        for label,paths in self.groups:
            c.label(x+5,y+19,label+'  ·  '+str(len(paths)),14,P.SUB,True,limit=w-14)
            y+=40
            for path in paths:
                if -480<y<c.h+400:
                    node=path in lib.NODES
                    item=self.index.files.get(path)
                    name=self.index.labels.get(path,Path(path).name)
                    mark=self.scan.nodes.get(path,'未发现') if node else self.scan.files.get(path,'缺少' if item else '手动检查')
                    if not self.s.root:mark='待检测'
                    ok=mark in ('已加载','目录已有') if node else self.scan.has(path)
                    detail=lib.NODES[path][2] if node else path
                    if item:detail=r.human(item.size)+'  ·  '+path
                    c.rect(x,y,w,70,12,P.PANEL,P.LINE)
                    c.rect(x+13,y+19,82,32,9,P.TINT)
                    c.label(x+54,y+35,mark,12,P.GREEN if ok else P.ORANGE,True,'center')
                    c.label(x+108,y+22,name,14,P.MAIN,True,limit=w-350)
                    c.label(x+108,y+48,detail,12,P.SUB,limit=w-350)
                    c.hit(x+100,y+5,w-330,60,'path-'+path,None,name+'\n'+detail)
                    self.action(btn,end,y+17,path)
                y+=78

    def paint(self,c,x,y,w,btn):
        if self.flow or self.family:return self.detail(c,x,y,w,btn)
        self.bar(c,x,y,w,btn)
        y+=self.toolbar
        if not self.rows:
            c.rect(x,y,w,144,14,P.PANEL,P.LINE)
            c.label(x+w//2,y+40,'没有匹配的资源，试试减少筛选条件。',15,P.SUB,True,'center')
            btn(x+w//2-61,y+77,122,'res-reset',self.reset_filters,'重置筛选','tint','restart')
        for i,e in enumerate(self.rows):
            top=y+i*94
            if -500<top<c.h+400:self.card(c,x,top,w,btn,e)

