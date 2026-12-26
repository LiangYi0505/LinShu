"""Inline experiments in Studio. All Tk calls stay on the owner thread."""
from functools import partial
from tkinter import messagebox
import queue,threading
import retrieval_panel,lab_work as work,playground as pg,links,recognize as r
from themes import palette as P

class Panel:
    def __init__(self,lab):
        self.lab=lab;self.app=lab.app;self.mode='single'
        self.call=None;self.note='';self.error='';self.progress=0
        self.history=work.History(self.app.library.file.parent)
        self.key=None;self.count=3;self.index=0
        self.search=retrieval_panel.Search(self)
    def name(self,k):return links.LABEL.get(k,self.app.specs[k].name)
    def models(self,kind=None):
        return sorted(work.candidates(self.app,kind),key=lambda k:(self.app.runtimes[k].state!='running',k not in links.COMMON))
    def select(self,mode):
        if self.mode==mode or not self.lab.can_leave():return
        self.lab.stop_audio()
        self.mode=mode;self.error=self.note=''
        if mode=='search':
            self.search.select()
            if self.search.data:self.error=self.search.data['error']
        else:self.search.input.place_forget();self.search.scroll.place_forget()
        if mode=='speed':
            keys=self.models()
            if self.lab.key in keys:self.key=self.lab.key
            if self.key not in keys:self.key=next(iter(keys),None)
            self.index=0
        self.lab.canvas.focus_set();self.lab.canvas.schedule()
    def header(self,c,x,w):
        end=x+w
        for i,(key,text) in enumerate([('single','单项体验'),('speed','性能实测'),('search','检索实验室')]):
            active=self.mode==key
            c.button(x+i*103,20,96,36,'mode-'+key,partial(self.select,key),None,text,
                     bg=P.TINT if active else P.BASE,hover=P.TINT_HOVER,
                     col=P.ACCENT if active else P.SUB,bold=active,sz=15)
        self.app.guide.button(c,end,38)
        if w>=676:self.lab.btn(c,end-336,20,110,'accel',self.app.open_hardware,'gpu','硬件评估')
        self.lab.btn(c,end-214,20,114,'hub',self.app.open_hub,'plus','导入模型')
        if self.mode=='single':return False
        for widget in (self.lab.out,self.lab.scroll,self.lab.input):widget.place_forget()
        if self.mode=='search':self.search.draw(c,x,w)
        else:self.draw(c,x,w)
        return True
    def cancel(self):
        if self.call:
            self.call.cancel();self.note='正在取消 · 已提交的模型启动任务不会被强制中止'
            self.lab.canvas.schedule()
    def execute(self,keys,task,done):
        app=self.app;lab=self.lab
        if self.call:return
        if app.manager.busy:return app.toast('请等待服务操作完成。')
        if any(getattr(app.runtimes[k],'adopted',False) and app.runtimes[k].state=='running' for k in keys):
            return app.toast('请选择由林枢启动的本机模型。','error')
        missing=[k for k in keys if app.runtimes[k].state!='running']
        if missing and not app.manager.request(missing):return
        job=self.call=pg.Call()
        self.error='';self.note='启动模型 · 正在检查端口' if missing else '准备本地请求'
        self.progress=0;lab.canvas.schedule()
        events=queue.SimpleQueue()
        def notify(s,i,n):events.put(('progress',(s,i/n)))
        def worker():
            try:
                clients=[work.Local(app,k,job) for k in keys]
                result=task(clients,notify)
                job.check()
                events.put(('ok',result))
            except work.Problem as ex:events.put(('error',str(ex)))
            except Exception:events.put(('error','请求未完成，请检查运行日志和模型响应格式。'))
        def finish():
            self.call=None
            if job.stop.is_set():self.note='本次任务已取消，未写入结果。'
            lab.canvas.schedule()
        def poll():
            if not lab.alive or self.call is not job:return
            while not events.empty():
                kind,data=events.get_nowait()
                if kind=='progress':
                    if not job.stop.is_set():self.note,self.progress=data;lab.canvas.schedule()
                    continue
                self.note=''
                try:
                    if not job.stop.is_set():
                        if kind=='ok':done(data)
                        else:self.error=data
                finally:finish()
                return
            lab.after(55,poll)
        def start():
            if not lab.alive or self.call is not job:return
            if job.stop.is_set():return finish()
            if app.manager.busy:lab.after(120,start);return
            if any(app.runtimes[k].state!='running' for k in keys):
                self.note=''
                self.error=('重排未启动。可在「重排」选择不使用重排，再试一次。' if len(keys)>1 and app.runtimes[keys[0]].state=='running'
                            else '启动未完成，请检查端口、内存或服务冲突。')
                return finish()
            threading.Thread(target=worker,name='local-experiment',daemon=True).start()
            lab.after(50,poll)
        lab.after(30,start)
    def pick(self):
        def change(k):
            self.key=k;self.index=0;self.note=self.error='';self.lab.canvas.schedule()
        import model_picker as mp
        rows=[mp.model(self.app,k,self.name(k),self.app.specs[k].final_category()) for k in self.models()]
        mp.show(self.lab,'bench-pick','选择测试模型',rows,self.key,change,icon='pulse')
    def history_menu(self):
        def choose(i):self.index=i;self.lab.canvas.schedule()
        self.lab.menu([(i,work.stamp(row)+'    '+work.ms(work.median(row))+'   ·   '+row['origin']) for i,row in enumerate(self.history.past(self.key))],choose)
    def rounds(self):
        def set_count(n):self.count=n;self.lab.canvas.schedule()
        self.lab.menu([(n,'首次 + '+str(n)+' 次连续请求') for n in work.COUNTS],set_count)
    def run(self):
        n=self.count
        def done(row):
            self.history.add(row);self.index=0;self.note='实测完成 · 未更改调度策略'
        self.execute([self.key],lambda clients,notify:work.bench(clients[0],n,notify),done)
    def clear(self):
        if self.call:return
        if messagebox.askyesno('清空记录','仅清空当前模型的性能实测记录？',parent=self.app):
            self.history.save([v for v in self.history.rows if v['id']!=work.ident(self.key)])
            self.index=0;self.note='';self.lab.canvas.schedule()
    def copy(self,s):
        self.app.clipboard_clear();self.app.clipboard_append(s);self.app.toast('已复制')
    def draw(self,c,x,w):
        b=self.lab.btn;end=x+w;k=self.key
        c.label(x,91,'本机性能实测',21,P.MAIN,True)
        c.label(x,122,'固定短样本，依次发送请求。首次可能包含权重加载，后续取中位数，越低越快。',13,P.SUB,limit=w)
        if not k:
            c.rect(x,152,w,183,16,P.PANEL,P.LINE)
            c.label(x+24,194,'还没有可实测的本地模型',18,P.MAIN,True)
            c.label(x+24,228,'支持林枢管理的向量、重排、判断、对话与语音合成模型，跳过桥接和外部服务。',13,P.SUB,limit=w-42)
            b(c,x+24,266,142,'bench-browse',partial(self.app.open_hub,'market'),'cube','推荐模型','main')
            return
        rows=self.history.past(k)
        s=self.app.specs[k];running=self.app.runtimes[k].state=='running'
        c.rect(x,147,w,114,15,P.PANEL,P.LINE)
        if not self.call:
            b(c,end-317,165,120,'bench-runs',self.rounds,'down',f'首次 + {self.count} 次','tint')
            b(c,end-186,165,165,'bench-run',self.run,'play','开始实测' if running else '启动并实测','main')
        else:b(c,end-155,165,136,'bench-cancel',self.cancel,'close','取消实测','tint')
        c.label(x+20,183,self.name(k),16,P.MAIN,True,limit=w-388)
        if not self.call:
            c.icon(end-350,183,'down',P.ACCENT,18)
            c.hit(x+14,157,w-344,51,'bench-pick',self.pick,'切换受管模型 · '+self.name(k))
        info=s.final_category()+'  ·  端口 '+str(s.port)+'  ·  '+('运行中' if running else '将启动服务，实测结束后按原调度策略运行')
        c.label(x+20,229,self.error or self.note or info,13,P.RED if self.error else P.SUB,limit=w-42)
        if self.call:
            c.rect(x+20,246,w-40,4,2,P.LINE)
            if self.progress:c.rect(x+20,246,(w-40)*self.progress,4,2,P.ACCENT)
        y=280
        if not rows:
            c.rect(x,y,w,204,15,P.PANEL,P.LINE)
            c.icon(x+w//2,y+54,'pulse',P.ACCENT,32)
            c.label(x+w//2,y+104,'首次延迟  /  连续中位  /  最慢请求',17,P.MAIN,True,'center')
            c.label(x+w//2,y+142,'测试完成后显示每次用时，并与上次同模型的记录对比。',13,P.SUB,False,'center')
            c.label(x,y+235,self.history.warning or '仅在本机保留最近 40 组数值，不记录测试文本、回复或音频。',13,P.SUB,limit=w)
            return
        row=rows[self.index];a=row['samples'];mid=work.median(row)
        prev=next((v for v in rows[self.index+1:] if len(v['samples'])==len(a) and v['kind']==row['kind']),None)
        trend='暂无同轮次对照'
        if prev and work.median(prev):
            d=mid/work.median(prev)-1
            trend=f'较上次{"慢" if d>0 else "快"} {abs(d):.1%}' if abs(d)>.001 else '与上次持平'
        cw=(w-24)//3
        for i,(title,val,detail) in enumerate([('首次请求',a[0],row['origin']+' · '+work.info(row)),('后续中位数',mid,trend),('后续最慢',max(a[1:]),'最快 '+work.ms(min(a[1:])))]):
            left=x+i*(cw+12)
            c.rect(left,y,cw,111,13,P.TINT if i==1 else P.PANEL,P.LINE)
            c.label(left+18,y+22,title,13,P.SUB)
            c.label(left+18,y+54,work.ms(val),22,P.ACCENT if i==1 else P.MAIN,True)
            c.label(left+18,y+87,detail,12,P.SUB,limit=cw-29)
        y+=125
        c.rect(x,y,w,121,13,P.PANEL,P.LINE)
        c.label(x+18,y+23,'后续请求   ·   '+work.stamp(row),14,P.MAIN,True)
        c.label(end-18,y+23,'仅对比本机同类短样本，不代表模型质量',12,P.SUB,False,'e')
        bw=(w-36)/(len(a)-1)
        for i,v in enumerate(a[1:]):
            h=max(3,round(41*v/(max(a[1:]) or 1)));left=x+18+bw*i
            c.rect(left+6,y+87-h,bw-12,h,4,P.ACCENT if v<=mid*1.1 else P.SUN)
            c.label(left+bw/2,y+103,work.ms(v),11,P.SUB,False,'center',limit=bw-4)
        y+=134
        if not self.call:
            b(c,x,y,130,'bench-history',self.history_menu,'down','历史 · '+str(len(rows)),'tint')
            b(c,end-244,y,121,'bench-copy',partial(self.copy,work.summary(row)),'copy','复制报告')
            b(c,end-113,y,113,'bench-clear',self.clear,'close','清空记录')
        if self.history.warning:c.label(x+143,y+18,self.history.warning,12,P.RED,limit=w-401)
