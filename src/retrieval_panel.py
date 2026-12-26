"""Side-by-side question, passages and ranking comparison in the existing lab page."""
from functools import partial
from tkinter import filedialog,messagebox,Scrollbar
import recognize as r,lab_work as work,retrieval as lab
from themes import palette as P

class Search:
    def __init__(self,owner):
        self.owner=owner;self.page=owner.lab;self.app=owner.app
        self.embed=self.rank=None
        self.limit=5;self.data=None;self.order='final';self.offset=0
        self.input=self.page.box(14)
        self.input.configure(wrap='char')
        self.scroll=Scrollbar(self.page,command=self.input.yview,width=10,bd=0,highlightthickness=0)
        def scroll_view(a,b):
            self.scroll.set(a,b)
            if self.page.alive and self.owner.mode=='search' and (float(a)>0 or float(b)<1)!=bool(self.scroll.place_info()):self.page.canvas.schedule()
        self.input.configure(yscrollcommand=scroll_view)
        self.input.bind('<Control-Return>',self.run)
        self.input.bind('<<Modified>>',self.edited)
        self.input.edit_modified(False)
        self.started=False
    def edited(self,event=None):
        if not self.page.alive or not self.input.edit_modified():return
        self.input.edit_modified(False)
        if not self.owner.call:self.reset()
    def reset(self):
        self.data=None;self.offset=0;self.order='final'
        self.owner.error=self.owner.note=''
        self.page.canvas.schedule()
    def select(self):
        if self.started:return
        self.started=True
        for role,kind in [('embed',r.EMBED),('rank',r.RANK)]:
            keys=self.owner.models(kind)
            setattr(self,role,self.page.key if self.page.key in keys else next(iter(keys),None))
        self.replace(lab.EXAMPLE)
    def replace(self,text):
        if self.owner.call:return
        current=self.input.get('1.0','end-1c')
        if current and current not in lab.SAMPLES and current!=text and not messagebox.askokcancel('替换草稿','替换当前问题和片段？',parent=self.app):return
        self.input.delete('1.0','end');self.input.insert('1.0',text)
        self.input.edit_reset();self.input.edit_modified(False);self.input.yview_moveto(0)
        self.reset()
    def example(self):
        self.page.menu(list(enumerate(['图书遗失 · 区分丢书和丢证','航班转机 · 区分误机原因','出差打车 · 区分发票与报销','住宿标准 · 区分住宿和补贴'])),lambda i:self.replace(lab.SAMPLES[i]))
    def browse(self):
        name=filedialog.askopenfilename(parent=self.app,title='打开问题和候选片段',filetypes=[('UTF-8 文本','*.txt *.md')])
        if not name:return
        try:self.replace(lab.load_text(name))
        except work.Problem as ex:self.app.toast(str(ex),'error')
        except OSError:self.app.toast('无法读取文件，请检查路径和权限。','error')
    def pick(self,role):
        kind=r.EMBED if role=='embed' else r.RANK
        keys=self.owner.models(kind)
        def change(key):
            if key=='@browse':return self.app.open_hub('market',kind)
            setattr(self,role,key);self.reset()
        import model_picker as mp
        rows=[mp.model(self.app,k,self.owner.name(k)) for k in keys]
        if role=='rank':
            rows.insert(0,mp.Row(None,'不使用重排','只看向量检索的结果'))
        actions=[mp.Row('@browse','浏览推荐模型','stack')]
        title,icon=('选择向量模型','stack') if role=='embed' else ('选择重排模型','rank')
        mp.show(self.page,'rag-'+role,title,rows,getattr(self,role),change,actions,icon)
    def top(self):
        def change(n):self.limit=n;self.reset()
        self.page.menu([(n,'召回前 '+str(n)+' 段') for n in (2,3,5,8,10)],change)
    def run(self,event=None):
        o=self.owner
        if o.call or o.mode!='search':return 'break'
        if not self.embed:
            self.app.open_hub('market',r.EMBED)
            return 'break'
        try:parsed=lab.parse(self.input.get('1.0','end-1c'))
        except work.Problem as ex:
            o.error=str(ex);self.page.canvas.schedule();return 'break'
        self.reset()
        keys=[self.embed]+([self.rank] if self.rank else [])
        n=self.limit
        def done(data):
            self.data=data;o.error=data['error']
        o.execute(keys,lambda clients,notify:lab.search(clients,parsed,n,notify),done)
        if o.call:self.input.configure(state='disabled')
        return 'break'
    def order_by(self,order):
        self.order=order;self.offset=0;self.page.canvas.schedule()
    def turn(self,offset):
        self.offset=offset;self.page.canvas.schedule()
    def draw(self,c,x,w):
        o=self.owner;b=self.page.btn;end=x+w;busy=bool(o.call)
        if not busy and self.input.cget('state')=='disabled':self.input.configure(state='normal')
        c.label(x,90,'检索实验室',21,P.MAIN,True)
        c.label(x+132,92,'在本机试跑向量召回与重排，不写入 AstrBot 或知识库。',13,P.SUB,limit=w-255)
        if not busy:b(c,end-116,73,116,'rag-pack',partial(self.app.open_hub,'starter','scene'),'stack','一键配置','tint')
        gap=12;cw=(w-124)//2
        for i,(role,title,default) in enumerate([('embed','向量','选择或下载模型'),('rank','重排','不使用重排')]):
            key=getattr(self,role);left=x+(cw+gap)*i
            c.rect(left,126,cw,55,11,P.PANEL,P.LINE)
            c.label(left+15,153,title,13,P.ACCENT,True)
            shown=o.name(key) if key else default
            c.label(left+59,153,shown,14,P.MAIN,True,limit=cw-104)
            if not busy:
                c.icon(left+cw-22,153,'down',P.SUB,16)
                c.hit(left,126,cw,55,'rag-'+role,partial(self.pick,role),shown+' · 点击选择模型')
        if not busy:b(c,end-99,135,99,'rag-top',self.top,'down','前 '+str(self.limit)+' 段')
        else:c.label(end-55,153,'前 '+str(self.limit)+' 段',14,P.SUB,True,'center')
        left=int(w*.42);right=x+left+gap;rw=end-right
        top=195;bottom=c.h-86
        c.rect(x,top,left,bottom-top,14,P.PANEL,P.LINE)
        c.rect(right,top,rw,bottom-top,14,P.PANEL,P.LINE)
        c.label(x+16,top+24,'问题与片段',15,P.MAIN,True)
        if not busy:
            for j,(key,label,fn) in enumerate([('sample','示例',self.example),('import','导入',self.browse),('clear','清空',partial(self.replace,''))]):
                c.button(x+left-160+j*50,top+9,49,31,'rag-'+key,fn,None,label,col=P.ACCENT)
        c.label(x+16,top+54,'首行问题，其后每行一段；★ 标记预期答案。',12,P.SUB,limit=left-30)
        c.rect(x+16,top+76,left-32,1,0,P.LINE)
        self.input.place(x=x+16,y=top+87,width=left-32,height=bottom-top-103)
        if self.input.yview()!=(0.,1.):self.scroll.place(x=x+left-14,y=top+87,width=10,height=bottom-top-103)
        else:self.scroll.place_forget()
        if self.data:self.results(c,right,top,rw,bottom)
        else:
            middle=(top+bottom)//2
            c.icon(right+rw/2,middle-52,'search',P.ACCENT,32)
            c.label(right+rw/2,middle,'检索中' if busy else '比较重排前后的位置',16,P.MAIN,True,'center')
            hint='按需唤醒可能需要一些时间' if busy else '先用示例试试，也可以换成自己的文本'
            c.label(right+rw/2,middle+32,hint,13,P.SUB,False,'center',limit=rw-35)
            if busy:
                c.rect(right+34,middle+65,rw-68,5,2,P.LINE)
                if o.progress:c.rect(right+34,middle+65,(rw-68)*o.progress,5,2,P.ACCENT)
        tip='Ctrl + Enter  ·  最多 40 段，每段 280 字  ·  仅在当前页面保留'
        if self.data:
            d=self.data
            tip=f"{d['dimension']} 维  ·  向量 {work.ms(d['vector_ms'])}"
            if d['ranked']:tip+='  ·  重排 '+work.ms(d['rank_ms'])
            tip+='  ·  分数不是概率'
        c.label(x,bottom+42,o.error or o.note or tip,13,P.RED if o.error else P.SUB,limit=w-(310 if self.data else 183))
        if busy:b(c,end-141,bottom+23,141,'rag-stop',o.cancel,'close','取消请求','tint')
        else:
            if self.data:b(c,end-296,bottom+23,125,'rag-copy',lambda:o.copy(lab.report(self.data)),'copy','复制结果')
            launch=any(self.app.runtimes[k].state!='running' for k in (self.embed,self.rank) if k)
            action='选择向量模型' if not self.embed else '启动并检索' if launch else '开始检索'
            b(c,end-159,bottom+23,159,'rag-run',self.run,'search',action,'main')
    def results(self,c,x,y,w,bottom):
        data=self.data;end=x+w
        c.label(x+16,y+26,lab.outcome(data),14,P.ACCENT if data['after'] or not data['before'] else P.SUN,True,limit=w-178)
        if data['ranked']:
            for i,(key,title) in enumerate([('position','向量'),('final','重排后')]):
                active=self.order==key
                c.button(end-158+i*74,y+10,69,32,'rag-view-'+key,partial(self.order_by,key),None,title,
                         bg=P.TINT if active else P.PANEL,col=P.ACCENT if active else P.SUB,bold=active)
        start=y+54
        count=max(2,(bottom-start-44)//75)
        rows=sorted(data['rows'],key=lambda v:v[self.order])
        self.offset=min(self.offset,((len(rows)-1)//count)*count)
        for i,row in enumerate(rows[self.offset:self.offset+count]):
            top=start+i*75
            star=row['id']==data['expected']
            c.rect(x+14,top,w-28,1,0,P.LINE)
            c.label(x+16,top+22,'#'+str(row[self.order]),14,P.ACCENT,True)
            text=('★ ' if star else '')+row['text']
            c.label(x+55,top+22,text[:85],14,P.MAIN,star,limit=w-70)
            detail=f"片段 {row['id']+1}  ·  余弦 {row['cos']:.4f}"
            if data['ranked']:detail+=f"  ·  重排 {row['rerank']:.4f}"
            c.label(x+55,top+49,detail,12,P.SUB,limit=w-139)
            if data['ranked']:
                change=row['position']-row['final']
                c.label(end-18,top+49,('↑ '+str(change) if change>0 else '↓ '+str(-change) if change else '不变'),12,
                        P.GREEN if change>0 else P.SUN if change else P.DIM,True,'e')
            c.hit(x+12,top+3,w-25,66,'rag-line'+str(i),partial(self.owner.copy,row['text']),row['text']+'\n点击复制片段')
        c.label(x+16,bottom-23,f"第 {self.offset+1}–{min(self.offset+count,len(rows))} 条  ·  共 {len(rows)} 条",12,P.SUB)
        if self.offset:c.button(end-157,bottom-39,68,30,'rag-prev',partial(self.turn,self.offset-count),None,'上一页',col=P.ACCENT)
        if self.offset+count<len(rows):c.button(end-85,bottom-39,68,30,'rag-next',partial(self.turn,self.offset+count),None,'下一页',col=P.ACCENT)
