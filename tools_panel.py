"""Model workspace tabs hosted by the existing hub; workers return via HubPage.run."""
from functools import partial
from tkinter import messagebox
from ink import font,CJK
import machine_fit as mf
import time,tkinter as tk
import feed_panel,care_panel,inventory,downloads as dl,download_nodes as dn,recognize as r,engines as e
from themes import palette as P

TABS=[('downloads','下载中心','down'),('care','模型管家','stack'),('feed','目录更新','restart')]

def rate(n):
    return (f'{n/1024:.0f} KB' if 0<n<r.SIZE else r.human(n))+'/s'

def duration(s):
    if s<60:return str(int(s))+' 秒'
    if s<3600:return str(int(s/60))+' 分钟'
    return f'{s/3600:.1f} 小时'

class Tools:
    def __init__(self,page):
        self.p=page;self.app=page.app;self.q=self.app.transfers
        self.tab='downloads';self.filter='全部';self.jobs=[];self.timer=None
        self.prompt=False;self.care=care_panel.Care(self);self.feed=feed_panel.Feed(self)
    def select(self,k):
        p=self.p
        if p.busy:return
        self.dismiss()
        self.tab=k;p.error=''
        if k=='feed':self.feed.open()
        p.canvas._wheel.reset();p.canvas.offset=p.canvas.limit=0
        self.jobs=self.q.snapshots()
        if not self.timer:self.timer=p.after(450,self.tick)
        p.paint()
    def tick(self):
        self.timer=None
        p=self.p
        if not p.alive or p.screen!='tools':return
        self.timer=p.after(600,self.tick)
        if p.busy or self.tab!='downloads':return
        fresh=self.q.snapshots()
        if self.jobs!=fresh or any(t['state']=='下载中' for t in fresh):
            self.jobs=fresh
            if not self.prompt:p.canvas.schedule()
        if not self.prompt and not self.app.manager.busy and not self.app._closing and self.app._visible and not self.app.grab_current():
            for t in self.jobs:
                if t['state']==dl.READY and t['auto']:
                    self.install(t,True)
                    break
    def tabs(self,c,x,y,w):
        for i,(key,label,ic) in enumerate(TABS):
            width=min(151,(w-16)//3)
            on=self.tab==key
            c.button(x+i*(width+8),y,width,35,'tool-'+key,partial(self.select,key),ic,label,
                     bg=P.TINT if on else P.BASE,col=P.ACCENT if on else P.SUB,hover=P.TINT_HOVER,bold=on)
    def enqueue(self,v):
        try:
            self.q.add(v,v['_nodes'])
            self.filter='全部'
            self.p.go('tools','downloads')
        except Exception as ex:self.app.toast(str(ex),'error')
    def menu(self,items):
        self.p.menu([(fn,title) for title,fn in items],lambda fn:fn())
    examples=(
        ('中文向量','https://hf-mirror.com/CompendiumLabs/bge-small-zh-v1.5-gguf'),
        ('中文情绪','https://huggingface.co/Johnson8187/Chinese-Emotion-Small'),
        ('轻量对话','https://modelscope.cn/models/unsloth/Qwen3-0.6B-GGUF'),
        ('多款模型','https://github.com/Arnoldnuo/pagelens-models'))
    def paste(self):
        p=self.p
        if self.prompt or p.busy:return
        if not hasattr(self,'url'):
            self.url=tk.StringVar(p,'')
            self.field=tk.Entry(p.canvas,bd=0,highlightthickness=0,relief='flat',font=font(CJK,14,False),
                                textvariable=self.url,exportselection=False)
            self.field.bind('<Return>',lambda _:self.recognize())
            self.field.bind('<MouseWheel>',p.canvas.wheel)
            self.url.trace_add('write',self.edited)
        self.prompt=True
        self.url.set('')
        p.canvas._wheel.reset()
        p.canvas.offset=0
        p.canvas.draw()
        self.field.focus_set()
    def dismiss(self):
        if self.prompt:
            self.prompt=False
            self.field.master.focus_set()
            self.url.set('')
            self.p.canvas._wheel.reset()
            self.p.canvas.offset=0
            self.p.canvas.schedule()
    def edited(self,*args):
        self.matches=[];self.selected=None;self.issue='';self.route=None
        self.p.canvas.schedule()
    def fill(self,value=None):
        if value is None:
            try:value=self.p.clipboard_get()
            except tk.TclError:value=''
            if not value.strip():
                self.edited();self.issue='剪贴板里没有文字，请先复制模型仓库地址。';return
        self.url.set(value.strip()[:4097])
        self.field.selection_clear();self.field.icursor('end');self.field.xview(0)
        self.recognize()
    def recognize(self):
        self.edited()
        url=self.url.get().strip()
        if not url:self.issue='请粘贴模型地址，或点击下方示例。';return
        if len(url)>4096 or any(ch.isspace() for ch in url):
            self.issue='请一次只填写一个完整的网址，不要附带说明文字。';return
        if url.lower().startswith('https://pan.baidu.com/'):
            self.issue='这里识别模型仓库。SnowLuma 网盘链接请在「组件中心 → 网盘设置」填写。';return
        try:self.node,self.matches=dl.parse_link(url,e.RECIPES)
        except ValueError as ex:
            self.issue=str(ex) if str(ex).startswith(('请','已识别')) else '地址格式有误，请复制浏览器地址栏中的完整网址。'
            return
        if len(self.matches)==1:self.pick(self.matches[0])
        self.p.canvas.focus_set()
    def pick(self,v):
        order=self.p.nodes.order(v)
        if not order:
            self.issue='暂时没有可用的下载节点。';self.p.canvas.schedule();return
        self.route=self.node if dn.supports(v,self.node) else None
        self.selected=v
        self.p.refresh_space();self.p.sync_fit()
        if not self.p.fit_time or time.monotonic()-self.p.fit_time>60:self.p.scan_machine()
        self.p.canvas.scroll(0)
        self.p.canvas.schedule()
    def link_sources(self,v):
        def choose(key):
            if self.prompt and self.selected is v and dn.supports(v,key):
                self.route=key
                self.p.canvas.schedule()
        items=[]
        for node in self.p.nodes.order(v):
            result=self.p.nodes.results.get(node)
            label=str(result)+' ms' if type(result) is int else result or '未测速'
            items.append((node,('✓  ' if self.route==node else '    ')+dn.LABEL[node]+' · '+label))
        self.p.menu(items,choose)
    def confirm_link(self,v):
        if not self.prompt or self.selected is not v or self.p.busy:return
        if self.route is None:return self.link_sources(v)
        if not dn.supports(v,self.route) or v not in e.RECIPES:
            self.edited();self.issue='模型目录已更新，请重新识别。';return
        self.p.scan(recipe=dict(v,_nodes=[self.route]))
    def link_height(self):
        if self.selected:return 495
        return 288+max(1,len(self.matches))*74 if self.matches else 370
    def link_card(self,c,x,y,w):
        p=self.p;end=x+w
        c.rect(x,y,w,208,15,P.PANEL,P.LINE)
        c.rect(x+20,y+18,40,40,11,P.TINT)
        c.icon(x+40,y+38,'link',P.ACCENT,22)
        c.label(x+74,y+28,'识别模型链接',18,P.MAIN,True)
        c.label(x+74,y+53,'只查本地模型目录，确认前不会下载。',13,P.SUB,limit=w-207)
        p.btn(c,end-115,y+19,94,'url-back',self.dismiss,'back','返回')
        c.rect(x+20,y+77,w-158,44,10,P.FIELD,P.ACCENT_EDGE)
        c.icon(x+42,y+99,'link',P.ACCENT,17)
        self.field.configure(bg=P.FIELD,fg=P.MAIN,insertbackground=P.ACCENT,selectbackground=P.ACCENT,selectforeground=P.INK)
        c.create_window(x+61,y+99,anchor='w',width=max(40,w-288),height=28,window=self.field)
        if self.url.get():
            c.button(end-185,y+82,37,34,'url-clear',self.paste_again,'close',tip='清空链接')
        else:
            c.button(end-214,y+82,68,34,'url-paste',self.fill,None,'粘贴',col=P.ACCENT,hover=P.TINT_HOVER)
        p.btn(c,end-126,y+81,106,'url-go',self.recognize,'search','识别','blue')
        c.label(x+20,y+144,'支持 Hugging Face、HF-Mirror、魔搭和 GitHub 的仓库页或权重文件链接。',13,P.SUB,limit=w-40)
        c.label(x+20,y+179,'试一试',13,P.SUB)
        step=min(116,(w-94)//4)
        for i,(title,url) in enumerate(self.examples):
            c.button(x+81+i*step,y+164,step-7,30,'url-demo'+str(i),partial(self.fill,url),None,title,tip=url,
                     bg=P.TINT,hover=P.TINT_HOVER,col=P.ACCENT)
        y+=222
        if not self.matches or self.issue:
            c.rect(x,y,w,111,14,P.PANEL,P.LINE)
            c.label(x+20,y+26,'没有匹配结果' if self.issue else '应该复制哪种链接？',15,P.RED if self.issue else P.MAIN,True)
            msg=self.issue or '打开模型主页，复制浏览器地址栏里的网址。例如：'
            c.label(x+20,y+55,msg,13,P.SUB,limit=w-40)
            if self.issue:
                c.hit(x+16,y+36,w-32,34,'url-reason',None,msg)
                c.button(x+13,y+73,104,30,'url-feed',partial(self.select,'feed'),None,'更新模型目录',col=P.ACCENT)
                c.button(x+128,y+73,100,30,'url-market',partial(p.go,'market'),None,'浏览推荐模型',col=P.ACCENT)
            else:
                c.label(x+20,y+84,self.examples[0][1],13,P.ACCENT,limit=w-40)
                c.hit(x+15,y+68,w-30,33,'url-try',partial(self.fill,self.examples[0][1]),'点击填入并识别')
            return
        v=self.selected
        if not v:
            c.label(x+4,y+19,f'匹配到 {len(self.matches)} 款模型，选择一款查看详情',14,P.MAIN,True)
            for i,item in enumerate(self.matches):
                top=y+42+i*74
                c.rect(x,top,w,65,12,P.PANEL,P.LINE)
                c.label(x+18,top+21,item['name'],15,P.MAIN,True,limit=w-148)
                c.label(x+18,top+45,item['kind']+'  ·  '+r.human(item['size']),13,P.SUB)
                p.btn(c,end-111,top+14,94,'url-pick'+str(i),partial(self.pick,item),None,'查看详情','tint')
            return
        fit=mf.evaluate(v,p.fit_data)
        c.rect(x,y,w,239,15,P.PANEL,P.LINE)
        c.icon(x+30,y+32,'check',P.GREEN,20)
        c.label(x+50,y+32,v['name'],17,P.MAIN,True,limit=w-180)
        c.label(end-20,y+32,r.human(v['size']),16,P.ACCENT,True,'e')
        route=('下载源：'+dn.LABEL[self.route] if self.route else dn.LABEL[self.node]+' 无直链，请选下载源')
        c.label(x+20,y+67,v['kind']+'   ·   '+route+'   ·   '+v['license'],13,P.SUB,limit=w-40)
        status='正在评估本机资源…' if p.fit_busy else fit.label+'  ·  '+fit.route+'  ·  '+fit.reason
        c.label(x+20,y+96,status,13,P.MAIN,limit=w-40)
        c.hit(x+16,y+80,w-32,31,'url-fit',None,status+'  ·  '+fit.memory+'  ·  '+fit.disk)
        c.label(x+20,y+125,'下载至  '+str(p.lib.store),13,P.SUB,limit=w-40)
        c.hit(x+16,y+109,w-32,29,'url-path',None,str(p.lib.store))
        c.label(x+20,y+154,'已开启自动安装与测试，可能额外下载运行环境。' if self.q.auto else '下载后校验文件，再由你确认安装。',13,P.SUN if self.q.auto else P.SUB,limit=w-40)
        c.rect(x+20,y+178,w-40,1,0,P.LINE)
        if len(self.matches)>1:p.btn(c,x+20,y+190,112,'url-more',self.recognize,'back','重新选择')
        if self.route:
            p.btn(c,end-288,y+190,116,'url-route',partial(self.link_sources,v),'down','换下载源','tint')
            p.btn(c,end-162,y+190,142,'url-confirm',partial(self.confirm_link,v),'down','确认下载','blue')
        else:
            p.btn(c,end-162,y+190,142,'url-route',partial(self.link_sources,v),'down','选下载源','blue')
    def paste_again(self):
        self.url.set('');self.field.focus_set()
    def configure(self,**changes):
        try:self.q.settings(**changes);self.p.paint()
        except Exception as ex:self.app.toast(str(ex),'error')
    def options(self):
        q=self.q
        menu=[(('✓  ' if q.parallel==i else '')+str(i)+' 个并行任务',partial(self.configure,parallel=i)) for i in (1,2,3)]
        menu+=[(('✓  ' if q.limit==i else '')+('限速 '+str(i)+' MB/s' if i else '不限速'),partial(self.configure,limit=i)) for i in (0,1,2,5,10,20,50)]
        menu.append(('改为手动安装' if q.auto else '新任务自动安装并测试',partial(self.configure,auto=not q.auto)))
        self.menu(menu)
    def switch(self,j):
        v=self.q.get(j)
        if not v:return self.app.toast('目录已变化，请重新选择。','error')
        routes=self.p.nodes.order(v)
        choices=[('自动优选并继续',partial(self.action,j,'start',routes))]
        for k in routes:
            choices.append((dn.LABEL[k]+' · 继续',partial(self.action,j,'start',[k])))
        self.menu(choices)
    def action(self,j,op,routes=None):
        try:
            if op=='forget' and not messagebox.askokcancel('移除任务','移除该任务和对应下载缓存？\n不会删除已安装模型。',parent=self.app):return
            self.q.action(j['id'],op,routes)
            self.jobs=self.q.snapshots();self.p.paint()
        except Exception as ex:self.app.toast(str(ex),'error')
    def install(self,row,auto=False):
        p=self.p
        if p.busy or self.app.manager.busy:return self.app.toast('请等待服务操作完成。')
        if not auto and self.q.get(row) is None:return self.app.toast('目录已变化，请重新选择。','error')
        try:j,v=self.q.claim(row['id'])
        except Exception as ex:
            if auto:
                try:
                    with self.q.lock:
                        next(t for t in self.q.jobs if t['id']==row['id'])['auto']=False
                        self.q.save()
                except Exception:pass
            return self.app.toast(str(ex),'error')
        specs=dict(self.app.specs)
        def work(token,report):
            stage=None
            try:
                def prepare(dest,t,cb):self.q.materialize(j,v,dest,t,cb)
                items,stage,why=p.lib.preview([],specs,token,report,v,prepared=prepare)
                if not auto:
                    self.q.complete(j,False,'已校验 · 等待确认安装')
                    return items,stage,why
                if len(items)!=1 or not r.mode(items[0]):raise ValueError('需手动检查分类后安装')
                if items[0]['duplicate']:raise ValueError('已收录相同权重，可移除本次下载任务。')
                result=p.lib.install(items,stage,True,p.host,specs,token,report)
                if not result:raise InterruptedError('已取消安装')
                key,name,note,ok=result[0]
                self.q.complete(j,key in p.lib.entries,'测试通过' if ok else '已入库 · 请在详情重测')
                return result
            except Exception as ex:
                self.q.complete(j,False,str(ex) or '安装已取消')
                if not auto:inventory.discard(stage)
                raise
            finally:
                if auto:inventory.discard(stage)
        def done(result):
            if auto:
                self.app.rebuild();self.jobs=self.q.snapshots()
                p.error='' if result[0][3] else result[0][2]
            else:
                p.items,p.stage,p.reason=result
                p.go('preview');p.from_download=j
        p.error=''
        p.run('复核下载并安装' if auto else '校验下载内容',work,done)
    def choose(self,k):
        self.filter=k;self.p.canvas.offset=0;self.p.paint()
    def visible(self):
        def group(j):
            s=j['state']
            return '进行中' if s in dl.ACTIVE else '已完成' if s=='已完成' else '待处理'
        rows=[j for j in self.jobs if self.filter in ('全部',group(j))]
        return sorted(rows,key=lambda j:0 if group(j)=='进行中' else 2 if group(j)=='已完成' else 1)
    def height(self):
        if self.prompt:return self.link_height()
        if self.tab=='feed':return self.feed.height()
        if self.tab=='care':return self.care.height()
        return 205+max(1,len(self.visible()))*126
    def draw(self,c,x,y,w):
        if self.prompt:return self.link_card(c,x,y,w)
        if self.tab=='feed':return self.feed.draw(c,x,y,w)
        if self.tab=='care':return self.care.draw(c,x,y,w)
        p=self.p;end=x+w;q=self.q
        c.rect(x,y,w,122,15,P.PANEL,P.LINE)
        speed=sum(j['speed'] for j in self.jobs if j['state']=='下载中' and time.monotonic()-j['tick']<3)
        c.label(x+20,y+29,rate(speed),21,P.MAIN,True)
        c.label(x+20,y+63,f'{q.parallel} 路并行  ·  '+(str(q.limit)+' MB/s' if q.limit else '不限速')+'  ·  '+('自动安装' if q.auto else '手动安装'),13,P.SUB,limit=w-306)
        p.btn(c,end-275,y+18,132,'paste-url',self.paste,'link','粘贴链接','tint')
        p.btn(c,end-133,y+18,113,'dl-settings',self.options,'settings','设置')
        tip=q.problem or ('停留在本页可自动安装新任务。' if q.auto else '下载可在后台继续；退出后保留断点。')+'  ·  模型盘可用 '+r.human(p.free)
        c.label(x+20,y+96,tip,13,P.RED if q.problem else P.SUB,limit=w-38)
        y+=135
        for i,name in enumerate(('全部','进行中','待处理','已完成')):
            on=self.filter==name
            c.button(x+i*86,y,80,33,'dl-filter'+str(i),partial(self.choose,name),None,name,bg=P.TINT if on else P.BASE,col=P.ACCENT if on else P.SUB,hover=P.TINT_HOVER)
        p.btn(c,end-125,y,125,'dl-market',partial(p.go,'market'),'cube','推荐模型','blue')
        y+=49
        if not self.visible():
            c.rect(x,y,w,120,15,P.PANEL,P.LINE)
            c.icon(x+44,y+57,'down',P.ACCENT,24)
            c.label(x+80,y+42,'这里还没有任务',16,P.MAIN,True)
            c.label(x+80,y+75,'在推荐模型中选择下载，或粘贴目录收录的模型链接。',13,P.SUB,limit=w-100)
        for j in self.visible():
            ident=j['id'];state=j['state']
            current=state in dl.ACTIVE
            speed=j['speed'] if time.monotonic()-j['tick']<3 else 0
            ratio=min(1,max(0,j['done']/j['total']))
            col=P.GREEN if state=='已完成' else P.RED if state=='失败' else P.ACCENT
            c.rect(x,y,w,114,14,P.PANEL,P.LINE)
            c.label(x+19,y+26,j['name'],15,P.MAIN,True,limit=w-330)
            c.label(end-220,y+26,state,13,col,True,anchor='e')
            tw=w-245
            c.rect(x+20,y+49,tw,6,3,P.LINE)
            if ratio:c.rect(x+20,y+49,max(5,tw*ratio),6,3,col)
            c.label(end-165,y+52,f'{ratio:.0%}',13,P.SUB,anchor='e')
            info=r.human(j['done'])+' / '+r.human(j['total'])+'  ·  '+dn.LABEL.get(j['node'],'自动')
            if current and speed:info+='  ·  '+rate(speed)+'  ·  约 '+duration((j['total']-j['done'])/speed)
            c.label(x+20,y+77,info,12,P.SUB,limit=w-191)
            c.label(x+20,y+96,j['note'],12,P.RED if state=='失败' else P.DIM,limit=w-191)
            c.hit(x+15,y+9,w-178,98,'dl-info'+ident,None,j['name']+'\n'+j['note']+'\n'+j['store'])
            if current:p.btn(c,end-141,y+36,121,'pause'+ident,partial(self.action,j,'pause'),'moon','暂停')
            elif state not in ('安装中',):
                if state==dl.READY:p.btn(c,end-143,y+14,124,'use'+ident,partial(self.install,j),'play','安装','blue')
                elif state in ('已暂停','失败'):
                    p.btn(c,end-143,y+14,64,'resume'+ident,partial(self.action,j,'start'),None,'继续','tint')
                    p.btn(c,end-74,y+14,55,'route'+ident,partial(self.switch,j),None,'换源')
                p.btn(c,end-143,y+63,124,'forget'+ident,partial(self.action,j,'forget'),'close','移除任务')
            y+=126
