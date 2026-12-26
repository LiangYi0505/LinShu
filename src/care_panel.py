"""Read-only inventory first. Mutations require a separate preview and explicit confirmation."""
from functools import partial
from pathlib import Path
from tkinter import filedialog,messagebox
import housekeeping as h,recognize as r,engines as e
from themes import palette as P

class Care:
    def __init__(self,tools):
        self.tools=tools;self.p=tools.p;self.app=tools.app;self.lib=self.p.lib
        self.result=None;self.extra=None;self.filter='全部';self.page=0
    def choose(self):
        folder=filedialog.askdirectory(title='发现其他目录中的本地权重（只读）',parent=self.app,mustexist=True)
        if folder:self.scan(extra=Path(folder))
    def scan(self,deep=False,extra=None):
        specs=dict(self.app.specs)
        self.p.error=self.lib.error
        def done(data):
            self.extra=extra;self.result=data
            self.show('全部')
        self.p.run('检查模型文件',lambda t,p:h.inspect(self.lib,specs,self.app.history,extra,t,p,deep),done)
    def show(self,tag,page=0):
        self.filter=tag;self.page=page
        self.p.canvas._wheel.reset();self.p.canvas.offset=0;self.p.paint()
    def available(self,move=False):
        if self.lib.error:raise ValueError(self.lib.error)
        if self.app.manager.busy or self.p.busy:raise ValueError('请等待上一项任务结束。')
        if any(j['state']!='已完成' for j in self.tools.snapshots()):raise ValueError('请先完成或移除未完成的下载任务。')
        keys=set(h.migration_plan(self.lib)) if move else set(self.lib.entries)
        if any(k in keys and self.app.manager.active(rt) for k,rt in self.app.runtimes.items()):
            raise ValueError('请先在主页停止相关自管模型（含待唤醒的监听）。')
    def change(self,title,body,work,move=False):
        try:
            self.available(move)
            if not messagebox.askokcancel(title,body,parent=self.app):return
            self.available(move)
        except Exception as ex:return self.app.toast(str(ex),'error')
        def done(_):
            self.app.rebuild();self.p.refresh_space();self.result=None
            self.app.toast(title+'成功')
            self.p.after_idle(self.scan)
        self.p.error=''
        self.p.run(title,work,done)
    def move(self):
        try:
            self.available(True)
            targets=h.migration_plan(self.lib)
            if not targets:raise ValueError('没有可迁移的自管模型。外部引用和原有服务保持原位。')
        except Exception as ex:return self.app.toast(str(ex),'error')
        where=filedialog.askdirectory(title='选择目标父目录，将创建独立模型库',parent=self.app,mustexist=True)
        if not where:return
        msg='从 '+str(self.lib.store)+'\n迁移至 '+where+' 下的新目录\n\n'+'\n'.join(p.name for p in list(targets.values())[:8])
        msg+=f'\n\n共 {len(targets)} 个自管模型。复制并逐文件校验后切换，保留原件用于回退，不更改端口或引用文件。'
        self.change('迁移模型库',msg,lambda t,p:h.migrate(self.lib,where,t,p),True)
    def restore(self):
        try:records=list(h.pending(self.lib))
        except Exception as ex:return self.app.toast(str(ex),'error')
        if not records:return self.app.toast('没有可恢复的记录。')
        def ask(path,item):
            move=item['kind']=='move'
            msg=('恢复原模型库，保留新目录：' if move else '从隔离区还原到：')+'\n'+item['source']+'\n\n如发现文件冲突或配置变动，将停止恢复。'
            self.change('恢复原位置',msg,lambda t,p:h.undo(self.lib,path,t),move)
        self.tools.menu([(('回退迁移 · ' if item['kind']=='move' else '还原 · ')+item['source'],partial(ask,path,item)) for path,item in records])
    def act(self,row):
        op=row['action'];path=row['path'];k=row['key']
        if op=='clean':
            names=list(row['archives'])
            msg=f"最多可释放 {r.human(row['amount'])}，仅删除 7 天前的运行环境安装包。\n{path}\n\n"+'\n'.join(names[:6])
            if len(names)>6:msg+=f'\n共 {len(names)} 项'
            msg+='\n\n删除后不能撤销，重装时可能需要重新下载。继续？'
            return self.change('清理安装缓存',msg,lambda t,p:h.clean_archives(self.lib,dict(self.app.specs),row,t,p))
        if op=='compare':
            paths='\n\n'.join(map(str,row['paths']))
            if messagebox.askyesno('重复文件 · SHA-256 一致',paths[:1200]+'\n\n复制全部路径？文件会保留。',parent=self.app):self.p.copy(paths)
        elif op=='archive':
            msg=f"{row['info']}\n{path}\n\n移至同盘隔离区，仍占用磁盘。可从「恢复」还原。"
            self.change('隔离缓存',msg,lambda t,p:h.archive(self.lib,dict(self.app.specs),row,t))
        elif op=='import':self.p.scan([str(path)])
        elif k in self.lib.entries:
            if op=='update':
                it=self.lib.entries[k]
                v=next((v for v in e.RECIPES if v['repo']==it.get('repo')),None)
                if v and v.get('rev')!=it.get('revision'):return self.p.download(v)
            self.p.detail(k)
        elif path:self.p.copy(str(path))
    def rows(self):
        return [v for v in (self.result or {}).get('rows',[]) if self.filter in ('全部',v['tag'])]
    def height(self):return 265+max(1,min(40,len(self.rows())))*90
    def draw(self,c,x,y,w):
        data=self.result;end=x+w;b=self.p.btn
        c.rect(x,y,w,143,15,P.PANEL,P.LINE)
        if data:
            title=r.human(data['total'])+'  ·  '+str(data['count'])+' 个权重文件'
            note='安装缓存可清理 '+r.human(data.get('cache_bytes',0))+'  ·  环境 '+r.human(data['runtime'])+'  ·  '+str(sum(v['tag']=='异常' for v in data['rows']))+' 项异常'
        else:title='模型管家';note='查找重复、异常、遗漏的权重和缓存'
        c.label(x+19,y+32,title,19,P.MAIN,True,limit=w-276)
        c.label(x+19,y+65,note,13,P.SUB,limit=w-265)
        b(c,end-249,y+23,111,'care-deep',partial(self.scan,True,self.extra),'shield','深度校验','tint')
        b(c,end-129,y+23,111,'care-scan',self.scan,'search','扫描模型','blue')
        b(c,x+16,y+89,133,'care-folder',self.choose,'folder','添加扫描目录')
        b(c,x+158,y+89,121,'care-move',self.move,'stack','迁移模型库')
        b(c,x+288,y+89,93,'care-undo',self.restore,'restart','恢复')
        c.label(end-17,y+107,'扫描只读 · 不自动删除',12,P.DIM,anchor='e',limit=w-414)
        y+=158
        if not data:
            c.label(x+8,y+23,'从「扫描模型」开始，或选择其他目录查找尚未收录的模型。',14,P.SUB,limit=w-16)
            c.label(x+8,y+53,'深度校验会逐一核对有匹配目录版本的自管文件，耗时较长。',13,P.DIM,limit=w-16)
            return
        tags=['全部']+list(dict.fromkeys(v['tag'] for v in data['rows']))
        def filters():
            self.tools.menu([(k+'  ·  '+str(sum(k in ('全部',v['tag']) for v in data['rows'])),partial(self.show,k)) for k in tags])
        rows=self.rows();start=self.page*40
        b(c,x,y,136,'care-filter',filters,None,self.filter+' ▾  '+str(len(rows)),'tint')
        c.label(x+152,y+18,str(self.extra or self.lib.store),12,P.SUB,limit=w-(380 if len(rows)>40 else 170))
        if self.page:b(c,end-204,y,94,'care-prev',partial(self.show,self.filter,self.page-1),None,'上一页')
        if start+40<len(rows):b(c,end-101,y,94,'care-next',partial(self.show,self.filter,self.page+1),None,'下一页')
        y+=50
        if not rows:c.label(x+10,y+26,'未发现权重，试试添加扫描目录。',14,P.SUB)
        for i,row in enumerate(rows[start:start+40]):
            tag=row['tag'];col=P.RED if tag=='异常' else P.SUN if tag in ('重复','可整理','可更新') else P.ACCENT
            c.rect(x,y,w,79,13,P.PANEL,P.LINE)
            c.label(x+17,y+23,tag,13,col,True)
            c.label(x+102,y+23,row['title'],14,P.MAIN,True,limit=w-251)
            c.label(x+17,y+53,row['info'],12,P.SUB,limit=w-161)
            c.hit(x+12,y+5,w-153,70,'care-info'+str(i),None,row['title']+'\n'+row['info']+'\n'+str(row['path'] or ''))
            action=row['action']
            name={'clean':'清理缓存','import':'识别导入','update':'另下新版','detail':'模型详情','archive':'隔离','compare':'对比路径'}.get(action,'复制路径')
            if action or row['path']:b(c,end-125,y+21,107,'care-act'+str(i),partial(self.act,row),None,name,'tint' if action else '')
            y+=90
