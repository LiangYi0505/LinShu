"""Signed model catalog preview, independent from application updates."""
from tkinter import messagebox,filedialog
from functools import partial
import model_feed as feed,engines as e,recognize as r
from themes import palette as P

def label(obj):return '第 '+str(feed.version(obj))+' 版' if obj else '内置版'

class Feed:
    def __init__(self,tools):
        self.tools=tools;self.app=tools.app;self.p=tools.p
        self.feed=self.app.catalog;self.proposal=None;self.page=0
        self.source='';self.delta=[];self.note=''
    def open(self):
        if self.proposal or self.note or self.feed.floor:return
        try:self.present(self.feed.preview(feed.read_file(feed.BUNDLE)),'随包目录')
        except Exception:self.note='随包目录不可用，请检查在线更新。'
    def present(self,result,source):
        self.proposal,rows,self.delta=result
        self.page=0;self.source=source
        self.note=source+'  ·  '+label(self.proposal)+'  ·  已通过数字签名校验'
        if self.proposal==self.feed.current:
            self.note=source+'与当前目录一致。'
            self.proposal=None
    def preview(self,filename=None):
        self.p.error=''
        def work(t,report):
            raw=feed.read_file(filename) if filename else feed.fetch(t)
            r.check(t);return self.feed.preview(raw)
        self.p.run('核对模型目录签名',work,lambda result:self.present(result,'离线文件' if filename else 'GitHub'))
    def browse(self):
        filename=filedialog.askopenfilename(title='导入签名的 model-index.json',parent=self.app,filetypes=[('模型目录','*.json')])
        if filename:self.preview(filename)
    def apply(self,undo=False):
        name=label(self.feed.previous if undo else self.proposal)
        title='回退目录' if undo else '应用目录'
        msg='确认切换到'+name+'？\n\n只更新推荐列表，不会下载、移动或替换已安装的权重，也不会调整服务或端口。'
        if not messagebox.askokcancel(title,msg,parent=self.app):return
        try:self.feed.switch(self.tools.q,self.proposal,undo)
        except Exception as ex:
            self.p.error=str(ex);self.p.paint();return
        self.p.nodes.sample=next(v for v in e.RECIPES if v.get('github'))
        self.p.error='';self.tools.care.result=None
        self.page=0;self.proposal=None;self.delta=[]
        self.note='已切换到'+name+'，推荐模型已刷新。'
        self.app.toast(self.note);self.p.paint()
    def turn(self,n):
        self.page=n;self.p.canvas.offset=0;self.p.paint()
    def height(self):return 329+max(1,min(24,len(self.delta)))*84
    def draw(self,c,x,y,w):
        b=self.p.btn;end=x+w;obj=self.feed.current
        c.rect(x,y,w,158,16,P.PANEL,P.LINE)
        c.label(x+20,y+31,'推荐目录  ·  '+label(obj),19,P.MAIN,True,limit=w-298)
        c.label(x+20,y+64,f'{len(e.RECIPES)} 款模型 + {len(feed.art.IMAGES)} 套绘画方案  ·  {feed.REPO}',13,P.SUB,limit=w-295)
        b(c,end-271,y+20,117,'feed-file',self.browse,'folder','导入目录')
        b(c,end-145,y+20,126,'feed-web',self.preview,'restart','检查更新','blue')
        c.label(x+20,y+103,'更新只改变推荐列表，不替换已装模型。',13,P.SUB,limit=w-201)
        c.label(x+20,y+132,'随包目录和签名文件可离线使用。',12,P.DIM,limit=w-201)
        b(c,end-145,y+89,126,'feed-local',partial(self.preview,feed.BUNDLE),'stack','随包目录','tint')
        y+=173
        c.rect(x,y,w,100,15,P.PANEL,P.LINE)
        c.label(x+18,y+28,self.feed.error or self.note or '当前目录可用，点击「检查更新」手动联网。',14,P.SUN if self.feed.error else P.MAIN,True,limit=w-180)
        if self.proposal:
            desc='  ·  '.join(k+' '+str(sum(tag==k for tag,v in self.delta)) for k in ('新增','变更','移出'))
            b(c,end-143,y+31,125,'feed-apply',self.apply,'check','应用目录','blue')
        elif obj:
            desc='可回退至'+label(self.feed.previous)+'，不影响模型文件。'
            b(c,end-143,y+31,125,'feed-back',partial(self.apply,True),'restart','回退目录')
        else:desc='检查时仅下载目录文件，预览后由你决定是否应用。'
        c.label(x+18,y+65,desc,13,P.SUB,limit=w-179)
        y+=111
        if not self.delta:
            b(c,x,y+8,137,'feed-market',partial(self.p.go,'market'),'cube','推荐模型','tint')
            return
        c.label(x+6,y+20,'变更预览',14,P.MAIN,True)
        if self.page:b(c,end-207,y,95,'feed-prev',partial(self.turn,self.page-1),None,'上一页')
        if (self.page+1)*24<len(self.delta):b(c,end-103,y,95,'feed-next',partial(self.turn,self.page+1),None,'下一页')
        y+=47
        for i,(tag,v) in enumerate(self.delta[self.page*24:(self.page+1)*24]):
            c.rect(x,y,w,74,12,P.PANEL,P.LINE)
            c.label(x+17,y+23,tag,13,P.ACCENT if tag!='移出' else P.SUN,True)
            c.label(x+72,y+23,v['name'],15,P.MAIN,True,limit=w-194)
            c.label(end-19,y+23,r.human(v['size']),13,P.SUB,anchor='e')
            c.label(x+17,y+51,v['kind']+'  ·  '+v['repo']+'  ·  '+v['rev'][:10],12,P.SUB,limit=w-37)
            c.hit(x+4,y,w-8,72,'feed-row'+str(i),None,v['repo']+'\n'+v['rev']+'\n'+v['license'])
            y+=84
