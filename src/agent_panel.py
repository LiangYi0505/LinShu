"""Integrated local Agent connection, scoped checks, and opt-in repairs."""
from functools import partial
import threading,queue,tkinter as tk,shutil,time
import agent_service as svc,scenes,recognize as r
from tkinter import messagebox,filedialog,simpledialog
import astrbot_link as ab,gateway as gw,links,managed
from themes import palette as P
from ink import font,CJK

class Panel:
    def __init__(self,wizard):
        self.w=wizard
        self.page=p=wizard.p
        self.app=p.app
        self.g=self.app.gateway
        self.tab='models'
        self.scenes=scenes.Scenes(self)
        self.manual=set()
        self.choices={}
        self.details={}
        self.advanced=False
        self.guided=False
        self.rank_choices={}
        self.plan_details=False
        self.preview=None
        self.connected=None
        self.selected=None
        self.scan_id=0
        self.scanning=False
        self.result=''
        self.health=[]
        self.hints={}
        self.monitor_id=0;self.monitor=[];self.checked={};self.retrieval={}
        self.active_pair=None
        self.working=False
        self.bad=False
        self.measured=''
    def alive(self):
        return self.page.alive and self.page.screen=='starter' and getattr(self.page,'wizard',None) is self.w
    def notice(self,msg,bad=False):
        self.result=msg;self.bad=bad
        self.app.log('warn' if bad else 'info',msg)
        self.page.paint()
    def height(self):
        if self.tab=='scene':return self.scenes.height()
        if self.tab=='models':return 881
        if self.tab=='monitor':return 634
        if self.tab=='connect':
            if self.preview:return 476
            if self.guided:
                if self.connected:return 416
                return 578 if self.selected else 321+max(1,len(self.choices))*76
            return 482+max(1,len(self.choices))*74+int(self.advanced)*183
        return 242+max(1,len(self.health))*75
    def select(self,tab):
        if self.page.busy or self.working:return
        self.preview=None
        self.scan_id+=1
        self.scanning=False
        if self.tab!=tab:self.result='';self.bad=False;self.connected=None
        if tab!='connect':
            for path in list(self.choices):
                if self.details[path].get('pending'):
                    self.choices.pop(path);self.details.pop(path);self.hints.pop(path,None)
                    if self.selected==path:self.selected=None
        if tab in ('models','scene'):self.active_pair=None
        self.monitor_id+=1
        self.tab=tab
        if tab=='scene':
            self.scenes.refresh()
            if not self.page.fit_time or time.monotonic()-self.page.fit_time>60:self.page.scan_machine()
        self.w.refresh()
        self.page.error=''
        c=self.page.canvas
        c._wheel.reset();c.offset=c.limit=0
        self.page.paint()
        if tab in ('connect','scene') and not self.choices:self.scan()
        elif tab=='connect':self.wait_for_instance()
        if tab=='health':self.diagnose()
        if tab=='monitor':
            if not self.choices:self.scan()
            self.watch(self.monitor_id)
    def manage(self):
        if self.working or self.page.busy or self.preview:return
        self.guided=False
        self.advanced=True
        self.page.paint()
    def tabs(self,c,x,y,w):
        if self.guided:
            stage=2 if self.connected else 1 if self.preview else 0
            for i,name in enumerate(('准备服务','确认接入','开始使用')):
                left=x+i*132
                active=i==stage
                c.rect(left,y+6,24,24,12,P.ACCENT if active else P.TINT)
                if i<stage:c.icon(left+12,y+18,'check',P.ACCENT,15)
                else:c.label(left+12,y+18,str(i+1),13,P.INK if active else P.ACCENT,True,'center')
                c.label(left+34,y+18,name,14,P.MAIN if active else P.SUB,active)
            if not self.preview and not self.working:
                self.page.btn(c,x+w-120,y,120,'agent-details',self.manage,'grid','高级管理','tint')
            return
        bw=min(142,(w-32)//5)
        for i,(tab,name,ic) in enumerate((('scene','场景方案','cube'),('models','模型准备','stack'),('connect','知识库接入','link'),('monitor','服务监控','pulse'),('health','诊断修复','pulse'))):
            on=self.tab==tab
            c.button(x+i*(bw+8),y,bw,34,'agent-'+tab,partial(self.select,tab),ic if bw>=121 else None,name,
                     col=P.ACCENT if on else P.SUB,bg=P.TINT if on else P.BASE,hover=P.TINT_HOVER,bold=on)
    def async_read(self,fn,done):
        self.scan_id+=1
        ident=self.scan_id
        self.scanning=True
        q=queue.SimpleQueue()
        def thread():
            try:q.put((fn(),None))
            except Exception as ex:q.put((None,str(ex)))
        def wait():
            if not self.alive() or ident!=self.scan_id:return
            if q.empty():self.page.after(100,wait);return
            value,error=q.get()
            self.scanning=False
            if error:self.notice(error,True)
            else:done(value)
            self.page.paint()
        threading.Thread(target=thread,daemon=True,name='agent-check').start()
        self.page.after(90,wait)
    def inspect(self,p):
        return ab.instance_info(p,self.g.port)
    def remember(self,path,data):
        self.details[path]=data
        self.hints[path]=data['hints']
        state='待初始化' if data.get('pending') else '需检查' if data['problem'] else '运行中' if data['running'] else '未运行'
        name=data['name']+('（上次识别）' if data.get('cached') else '')
        self.choices[path]='  ·  '.join(filter(None,(name,data.get('version'),data['short'],state)))
    def selected_count(self):
        if self.active_pair:return len(self.active_pair)
        saved=self.g.profiles.get(str(self.selected))
        if self.tab in ('monitor','health') and saved:return len(saved['keys'])
        if not self.guided:return 2
        if self.selected in self.rank_choices:return self.rank_choices[self.selected]
        if saved:return len(saved['keys'])
        info=self.details.get(self.selected,{})
        return 2 if info.get('direct') or all(k in info.get('hints',{}) for k in ab.TYPES) else 1
    def toggle_rank(self):
        if self.page.busy or self.working or self.preview or self.scanning or self.active_pair:return
        self.rank_choices[self.selected]=3-self.selected_count()
        self.result=self.page.error=''
        self.bad=False
        self.page.paint()
    def direct(self):
        detail=self.details.get(self.selected,{})
        pair=self.w.rows[:self.selected_count()]
        return bool(detail.get('direct') and all(
            t['valid'] and t['spec'].port==port and gw.alias(t['spec'])==detail['hints'].get(kind)
            for t,kind,port in zip(pair,ab.TYPES,(8891,8890))))
    def scan(self,requested=None):
        if self.working or self.page.busy or self.scanning or self.preview:return
        extra=tuple(self.g.profiles.copy())+tuple(self.manual)
        cache=self.app.library.file.parent/'linshu_instance_names.json'
        def get():
            found=ab.discover(self.g.last,pending=self.tab=='connect',extra=extra)
            return ab.inspect_many(found,self.g.port,cache)
        def done(choices):
            old=self.selected
            was_single=len(self.choices)==1
            self.choices.clear();self.details.clear();self.hints.clear()
            for path,data in choices.items():self.remember(path,data)
            if requested in choices:target=requested
            elif requested is not None:target=None
            elif old in choices and not (self.guided and was_single and len(choices)>1):target=old
            elif old is None and len(choices)==1:target=next(iter(choices))
            else:target=None
            self.choose(target)
            if requested is not None and target is None:
                self.notice('所选目录没有可用实例，请确认启动器的数据目录。',True)
            if self.tab=='connect':self.wait_for_instance()
        self.async_read(get,done)
        self.page.paint()
    def wait_for_instance(self):
        # Timers may update the list but must never start models, apply, or discard a preview.
        ident=self.scan_id
        def idle():
            return (self.alive() and ident==self.scan_id and self.tab=='connect' and not
                (self.working or self.page.busy or self.preview or self.connected or self.bad or self.page.error))
        def tick():
            if not idle():return
            info=self.details.get(self.selected,{})
            if not self.choices or (info.get('running') and not self.direct()):return self.scan()
            details=self.details.copy()
            q=queue.SimpleQueue()
            def watch():
                try:q.put(ab.needs_refresh(details))
                except OSError:q.put(False)
            def check():
                if not idle():return
                if q.empty():self.page.after(200,check)
                elif q.get():self.scan()
                else:self.page.after(3000,tick)
            threading.Thread(target=watch,daemon=True,name='instance-watch').start()
            self.page.after(200,check)
        self.page.after(3000,tick)
    def refresh_instance(self,path):
        def done(result):
            self.remember(path,result)
            self.w.refresh()
        self.async_read(lambda:self.inspect(path),done)
    def choose(self,path):
        if self.working or self.page.busy:return
        if self.scanning and self.tab=='connect':return
        if self.scanning:self.scanning=False;self.scan_id+=1
        self.monitor=[]
        self.active_pair=None
        self.preview=self.connected=None
        if self.guided and path!=self.selected:self.rewind()
        self.selected=path;self.result='';self.measured='';self.bad=False
        if self.tab=='monitor':
            self.monitor_id+=1
            self.page.after(30,partial(self.watch,self.monitor_id))
        self.page.error=''
        self.w.refresh()
        self.page.paint()
    def browse(self):
        if self.working or self.page.busy or self.preview:return
        directory=filedialog.askdirectory(parent=self.app,title='选择启动器目录、实例、core 或 data 文件夹')
        if not directory or self.working or self.page.busy:return
        try:
            root=ab.instance_folder(directory)
            if root:
                paths=ab.discover_folder(root,pending=self.tab=='connect')
                if not paths:raise ValueError('没有找到实例。请先在启动器里创建一个机器人。')
                self.manual.add(root)
                self.selected=None
                path=paths[0] if len(paths)==1 else None
            else:
                path=(ab.pending_path(directory) if self.tab=='connect' else None) or ab.candidate(directory)
                self.manual.add(path)
            self.scan_id+=1;self.scanning=False
            self.scan(path)
        except Exception as ex:self.notice(str(ex),True)
    def menu(self):
        if self.working or self.page.busy or (self.scanning and not self.choices):return
        if not self.choices:return self.browse()
        menu=tk.Menu(self.page,tearoff=False,bg=P.PANEL,fg=P.MAIN,activebackground=P.TINT,activeforeground=P.ACCENT,font=font(CJK,14,False))
        for path,label in self.choices.items():menu.add_command(label=label,command=partial(self.choose,path))
        menu.add_separator()
        menu.add_command(label='手动选择文件夹',command=self.browse)
        try:menu.tk_popup(*self.page.winfo_pointerxy())
        finally:menu.grab_release();menu.destroy()
    def port(self):
        if self.working or self.page.busy:return
        if self.g.enabled:return self.notice('请先关闭网关，再更换端口。',True)
        n=simpledialog.askinteger('网关监听端口','只更改统一网关，原模型端口保持不变。\n更换后需要重新接入客户端。',parent=self.app,minvalue=1024,maxvalue=65535,initialvalue=self.g.port)
        if n is None:return
        if n in links.PORTS.values() or n in {s.port for s in self.app.specs.values()} or not self.page.host.port_bindable(n)[0]:
            return self.notice('端口已占用或已分配，请换一个。',True)
        old=self.g.port
        try:
            self.g.port=n;self.g.persist(False)
            self.measured=''
            self.notice('已保存新网关端口，请重新接入客户端。')
        except Exception as ex:
            self.g.port=old;self.notice(str(ex),True)
    def toggle(self):
        if self.app.manager.busy or self.working:return self.notice('请等当前任务完成。',True)
        try:
            if self.g.enabled:
                self.g.persist(False,self.g.keys)
                self.g.close()
                self.notice('已关闭网关，独立端口和 AstrBot 配置保持不变。')
            else:
                self.g.start()
                try:self.g.persist(True,self.g.keys)
                except Exception:self.g.close();raise
                self.notice('已开启，随林枢启动。只转发已启用的本机服务。')
        except Exception as ex:self.notice(str(ex),True)
    def pair(self):
        self.w.refresh()
        pair=self.w.rows[:self.selected_count()]
        if not all(t['valid'] for t in pair):raise ValueError('请先准备所选的检索模型。')
        return pair
    def conflicts(self):
        rows=self.w.rows[:self.selected_count()]
        return [rt.spec for k,rt in self.app.runtimes.items()
                if self.app.manager.active(rt) and any(t['valid'] and t['key']!=k and
                (links.collision(t['spec'],rt.spec) or links.incompatible(t['spec'],rt.spec)) for t in rows)]
    def show_running(self):
        self.app.select_cat(self.page.host.LIVE)
    def test_direct(self):
        if not self.direct():return self.notice('请重新扫描，确认本机模型。',True)
        self.connect(direct=True)
    def connect(self,selected_pair=None,direct=False):
        if self.scanning:return self.notice('正在检测实例，请稍等。')
        if not self.selected:return self.notice('请先点选要使用的 AstrBot。',True)
        info=self.details.get(self.selected,{})
        if info.get('problem'):return self.notice(info['problem'],True)
        if self.working or self.page.busy or self.app.manager.busy:return
        if selected_pair:self.active_pair=selected_pair;self.w.refresh()
        try:pair=selected_pair or self.pair()
        except ValueError as ex:return self.notice(str(ex),True)
        self.page.error=''
        path=self.selected
        hints=self.hints.get(path,{})
        instances=tuple(self.choices)
        self.preview=self.connected=None
        self.result='';self.measured=''
        def check(cancel,report):
            report('确认 AstrBot 实例与配置格式')
            svc.protect_ports({kind:(gw.alias(t['spec']),t['spec'].port) for kind,t in zip(ab.TYPES,pair)},instances,path)
            if ab.checksum(ab.read(path)[0])!=info.get('hash'):raise ValueError('配置已变化，请重新扫描。')
            if hints!=ab.hints(path,self.g.port):raise ValueError('实例模型已更改，请重新扫描后选择。')
            if direct and (not info.get('direct') or any(gw.alias(t['spec'])!=hints.get(kind) or t['spec'].port!=port for t,kind,port in zip(pair,ab.TYPES,(8891,8890)))):raise ValueError('直连模型已变化，请重新扫描。')
            if not direct and ab.running(path):raise ValueError('该 AstrBot 正在运行。请先停止这个实例，再点击接入。')
            return True
        def next_step(ok):
            if not self.page.cancel.is_set() and self.alive() and path==self.selected:self.launch(pair,path,direct)
        self.page.run('检查接入条件',check,next_step)
    def launch(self,pair,path=None,direct=False):
        app=self.app
        if self.working or app.manager.busy or self.page.busy:return
        try:
            keys=[t['key'] for t in pair]
            for k in keys:
                if app.runtimes[k].adopted:raise ValueError('检测到外部服务，请使用「复制参数」直连，不会接管外部进程。')
                for key,rt in app.runtimes.items():
                    if key!=k and app.manager.active(rt) and (links.collision(app.specs[k],rt.spec) or links.incompatible(app.specs[k],rt.spec)):
                        raise ValueError('已有冲突服务：'+rt.spec.name+'。未停止或替换它。')
            if not direct:self.g.start()
            pending=[k for k in keys if not app.manager.active(app.runtimes[k])]
            if pending and not app.manager.request(pending):raise ValueError('服务暂不能启动，请查看运行日志。')
        except Exception as ex:return self.notice(str(ex),True)
        self.working=True
        self.notice('正在启动本地检索服务，请稍候。')
        def wait():
            if not self.alive():return
            if app.manager.busy:self.page.after(180,wait);return
            self.working=False
            if not all(k in app.runtimes and app.runtimes[k].state=='running' and not app.runtimes[k].adopted for k in keys):
                return self.notice('有模型未启动，请打开诊断修复或运行日志。',True)
            if direct:self.validate_direct(pair,path)
            else:self.validate(pair,path)
        self.page.after(180,wait)
    def validate_direct(self,pair,path):
        info=self.details[path]
        dim,ids=info['direct']
        models={kind:(gw.alias(t['spec']),t['spec'].port) for kind,t in zip(ab.TYPES,pair)}
        def work(cancel,report):
            keys={key for key,_,_,_ in gw.available(self.g)}
            if not all(t['key'] in keys for t in pair):raise ValueError('仅测试林枢管理的本机模型。')
            size=gw.verify_pair(models,(8891,8890),cancel,report)
            if size!=dim:raise ValueError(f'实测 {size} 维，配置为 {dim} 维。请检查向量模型，未修改知识库。')
            if ab.checksum(ab.read(path)[0])!=info['hash']:raise ValueError('配置已变化，请重新扫描。')
            return size
        def done(size):
            if self.page.cancel.is_set():return
            self.connected=ids[:len(pair)]
            self.notice(f'直连接口通过：向量 {size} 维'+('，重排正常' if len(pair)==2 else '')+'。未改动配置。')
        self.page.run('验证原有直连服务',work,done)
    def validate(self,pair,path):
        models={name:(gw.alias(t['spec']),t['spec'].port) for name,t in zip(('embedding','rerank'),pair)}
        keys=[t['key'] for t in pair]
        def work(cancel,report):
            dims=self.g.check_pair(models,cancel,report)
            return dims,ab.plan(path,self.g.port,models,dims) if path else None
        def done(value):
            if self.page.cancel.is_set():return self.notice('已取消接入，未写入。')
            size,change=value
            self.checked[tuple(keys)]=(size,time.strftime('%H:%M:%S'),self.g.port)
            self.measured=f'向量 {size} 维'+('   ·   重排已验证' if len(pair)==2 else '')
            if not change:
                self.notice('网关和所选模型均验证通过。')
                if self.tab=='health':self.diagnose(keep=True)
                return
            if ab.checksum(change.original)!=self.details[path]['hash']:
                return self.notice('验证期间配置已变化，请重新扫描。',True)
            if not change.changed and str(path) in self.g.profiles and self.g.resume and self.g.keys==keys and self.g.last==str(path):
                self.connected=tuple(row[1] for row in change.actions)
                return self.notice('网关接口实测通过，地址已匹配，无需重复写入。')
            self.plan_details=False
            self.preview=(change,keys)
            self.page.paint()
        self.page.run('验证本机网关',work,done)
    def toggle_plan(self):
        self.plan_details=not self.plan_details
        self.page.paint()
    def cancel_preview(self):
        self.preview=None
        self.notice('未写入 AstrBot。已启动的服务可在控制台停止。')
    def confirm(self):
        if not self.preview or self.page.busy or self.app.manager.busy:return
        change,keys=self.preview
        path=change.path
        if path!=self.selected:return self.cancel_preview()
        self.page.error=''
        self.preview=None
        def write(cancel,report):
            svc.protect_ports({kind:(row[3],self.app.specs[k].port)
                               for kind,row,k in zip(ab.TYPES,change.actions,keys)},tuple(self.choices),path)
            return self.g.connect(change,keys,cancel)
        def completed(changed):
            if not changed and self.page.cancel.is_set():return self.notice('未写入 AstrBot。')
            self.connected=tuple(row[1] for row in change.actions)
            self.refresh_instance(path)
            self.notice('已备份并写入，所选接口实测通过。' if changed else '地址已匹配，已记住网关设置。')
        self.page.run('保存所选实例的接入设置',write,completed)
    def undo(self):
        if self.working or self.page.busy or self.scanning:return
        self.measured='';self.page.error=''
        path=self.selected
        if not path:return self.menu()
        if not messagebox.askokcancel('撤销接入','恢复到最近一次林枢写入之前？\n'+str(path)+'\n若文件已被其他程序修改，将跳过恢复。',parent=self.app):return
        def done(ok):
            if ok:
                self.connected=None
                self.g.profiles.pop(str(path),None)
                self.retrieval.pop(path,None)
                if self.g.last==str(path):self.g.persist(self.g.resume,[],'')
                else:self.g.persist(self.g.resume,self.g.keys)
                self.refresh_instance(path)
            self.notice('已还原 AstrBot 配置。网关可单独关闭。' if ok else '未还原。')
        self.page.run('还原所选实例',lambda token,progress:ab.restore(path) if not token.is_set() else False,done)
    def diagnose(self,keep=False):
        if not keep:self.result='';self.bad=False
        self.w.refresh()
        rows=self.w.rows[:self.selected_count()]
        g=self.g
        path=self.selected
        host=self.page.host
        app=self.app
        def work():
            checks=[]
            def add(label,level,note):checks.append((label,level,note))
            bind=host.port_bindable(g.port)[0] and not any(s.port==g.port for s in app.specs.values())
            ok=g.healthy()
            add('统一网关','正常' if ok else '待启用' if bind else '异常',g.base+('  ·  监听正常' if ok else '  ·  端口空闲' if bind else '  ·  端口冲突，请在接入页更换端口'))
            for t in rows:
                s=t['spec']
                if not s:add(t['title'],'未配置','前往「模型准备」补齐所需模型。');continue
                why=s.missing_reason() or links.validate(s,app.specs)
                rt=app.runtimes.get(t['key'])
                if not why and not t['valid']:why='模型待重新测试或文件缺失。'
                if why:add(t['title'],'异常',why);continue
                slot=getattr(rt,'gate',None)
                if slot:
                    result=managed.probe(s.port,timeout=2)
                    healthy=isinstance(result,dict) and result.get('scheduled') and not slot.error
                    add(t['title'],'正常' if healthy else '异常',f':{s.port}  ·  '+(slot.status if healthy else '请检查运行日志后重试'))
                elif rt and app.manager.active(rt):
                    add(t['title'],'外部' if rt.adopted else '直连',f':{s.port}  ·  不自动停止或替换')
                else:
                    free=host.port_bindable(s.port)[0]
                    add(t['title'],'待启用' if free else '异常',f':{s.port}  ·  '+('未启动，端口可用' if free else '端口已占用，请先处理冲突'))
            if path:
                try:
                    ab.read(path)
                    busy=ab.running(path)
                    add('AstrBot','运行中' if busy else '正常','请先停止实例再写入。' if busy else '配置格式兼容，可使用自动接入。')
                except Exception:add('AstrBot','异常','配置不可读或不兼容。')
            else:add('AstrBot','未选择','在接入页选择一个本机实例。')
            pool=app.manager.pool
            add('资源调度','异常' if pool.policy.problem else '正常',pool.policy.problem or ('调度已关闭' if pool.policy.data['profile']=='off' else f'已加载 {sum(s.ready for s in pool.slots.copy().values())}  ·  排队 {len(pool.waiters)}  ·  已释放 {pool.releases} 次'))
            root=app.library.file.parent
            free=shutil.disk_usage(next(x for x in (root,*root.parents) if x.exists())).free/1024**3
            add('数据盘','正常' if free>=3 else '空间不足',f'可用 {free:.1f} GB  ·  只读检查，不清理文件')
            return checks
        def done(rows):self.health=rows
        self.async_read(work,done)
    def fix(self):
        if self.working or self.scanning or self.page.busy:return
        self.page.error='';self.result='';self.bad=False
        try:pair=self.pair()
        except ValueError:return self.select('models')
        if messagebox.askokcancel('修复并验证','启动未运行的网关和所选检索服务，发送测试请求。\n不会停止其他程序或修改 AstrBot。',parent=self.app):self.launch_checked(pair)
    def report(self):
        lines=['林枢 · 诊断摘要（不包含配置内容、模型名称或路径）']
        lines.extend(a+'：'+b for a,b,_ in self.health)
        self.page.copy('\n'.join(lines))
    def draw(self,c,x,y,w):
        if self.tab=='scene':return self.scenes.draw(c,x,y,w)
        if self.tab=='models':return self.w.draw(c,x,y,w)
        if self.tab=='monitor':return self.draw_monitor(c,x,y,w)
        if self.tab=='health':return self.draw_health(c,x,y,w)
        self.draw_connect(c,x,y,w)
    def toggle_details(self):
        self.advanced=not self.advanced
        self.page.paint()
    def rewind(self):
        c=self.page.canvas
        c._wheel.reset();c.offset=c.limit=0
    def switch_instance(self):
        if self.working or self.page.busy or self.scanning:return
        self.rewind()
        self.choose(None)
        self.scan()
    def open_bridge(self):
        if self.working or self.page.busy:return
        page=self.app.open_components()
        if page:page.select('消息桥接')
    def draw_guided(self,c,x,y,w):
        p=self.page;end=x+w
        info=self.details.get(self.selected)
        count=len(self.choices)
        if self.connected:
            c.rect(x,y,w,368,16,P.PANEL,P.LINE)
            c.rect(x+24,y+23,46,46,16,P.GREEN_BG)
            c.icon(x+47,y+46,'check',P.GREEN,26)
            c.label(x+86,y+34,'检索服务已就绪',20,P.MAIN,True)
            c.label(x+86,y+61,self.result,13,P.GREEN,limit=w-114)
            c.label(x+25,y+106,'保持林枢运行，启动 AstrBot → 知识库 → 新建，选择下方提供商。',15,P.MAIN,True,limit=w-50)
            for i,ident in enumerate(self.connected):
                top=y+133+58*i
                c.rect(x+24,top,w-48,50,10,P.FIELD)
                c.label(x+40,top+25,('向量模型','重排模型')[i],14,P.SUB)
                c.label(x+135,top+25,ident,14,P.MAIN,True,limit=w-272)
                p.btn(c,end-115,top+7,82,'copy-id-'+str(i),partial(p.copy,ident),'copy','复制','tint',ident)
            c.label(x+25,y+269,'导入一段资料，再问一个相关问题。已有知识库不会自动切换模型。',13,P.SUB,limit=w-50)
            p.btn(c,x+24,y+303,120,'agent-done',self.app.open_quick_start,'check','完成','blue')
            if info.get('backup'):p.btn(c,end-149,y+303,125,'agent-undo',self.undo,'restart','撤销接入')
            if count>1:p.btn(c,x+156,y+303,128,'agent-switch',self.switch_instance,'back','换机器人')
            return
        c.rect(x,y,w,62,12,P.TINT)
        c.label(x+18,y+20,'只想让机器人收发 QQ 消息？',14,P.MAIN,True,limit=w-194)
        c.label(x+18,y+43,'消息桥接不需要本地模型。下面的检索和排序只用于知识库。',12,P.SUB,limit=w-194)
        if not self.working:
            p.btn(c,end-150,y+13,132,'agent-bridge',self.open_bridge,'link','连接 QQ 消息','tint')
        y+=76
        if not info:
            h=105+max(1,count)*76
            c.rect(x,y,w,h,16,P.PANEL,P.LINE)
            title='选择你的机器人' if count else '正在查找 AstrBot…' if self.scanning else '还没找到 AstrBot'
            c.label(x+24,y+34,title,19,P.MAIN,True)
            p.btn(c,end-251,y+17,102,'agent-scan',self.scan,'restart','刷新')
            p.btn(c,end-139,y+17,119,'agent-browse',self.browse,'folder','选文件夹','tint' if count else 'blue')
            locked=any(d.get('locked') for d in self.details.values())
            if not count:tip='自动查找本机 Windows 版 AstrBot。'
            elif locked:tip='启动器占用了名称文件。可退出启动器等名称出现，或按版本和模型选择。'
            else:tip='只会配置你选中的这一份，其他机器人保持不变。'
            c.label(x+24,y+69,tip,13,P.SUB,limit=w-48)
            if not count and not self.scanning:
                c.label(x+24,y+107,'已安装？选择启动器文件夹、实例目录或 data 文件夹。',15,P.MAIN,True,limit=w-48)
                c.label(x+24,y+139,'还没有机器人？先在 AstrBot 启动器里新建一个，再回来刷新。',13,P.SUB,limit=w-48)
            for i,(path,label) in enumerate(self.choices.items()):
                d=self.details[path];top=y+89+i*76;k='instance-'+str(i)
                hot=c.active==k
                c.rect(x+16,top,w-32,66,12,P.TINT if hot else P.FIELD,P.ACCENT if hot else P.LINE)
                c.label(x+34,top+21,label,15,P.MAIN,True,limit=w-125)
                sub='   /   '.join(d['hints'].values()) or str(path.parent.parent.parent if d['pending'] else path.parent.parent)
                c.label(x+34,top+46,sub,13,P.SUB,limit=w-122)
                c.icon(end-47,top+33,'next',P.ACCENT,21)
                c.hit(x+16,top,w-32,66,k,partial(self.choose,path),str(path))
            if self.result:c.label(x+8,y+h+28,self.result,13,P.RED if self.bad else P.SUB,limit=w-16)
            return
        c.rect(x,y,w,108,16,P.PANEL,P.LINE)
        c.rect(x+22,y+28,50,50,14,P.TINT)
        c.icon(x+47,y+53,'link',P.ACCENT,24)
        c.label(x+90,y+38,self.choices[self.selected],16,P.MAIN,True,limit=w-266)
        c.label(x+90,y+70,str(self.selected.parents[2] if info['pending'] else self.selected.parents[1]),13,P.SUB,limit=w-266)
        c.hit(x+81,y+17,w-240,73,'agent-path',None,str(self.selected))
        if not self.working:
            if count>1:p.btn(c,end-150,y+36,128,'agent-switch',self.switch_instance,'back','换机器人')
            else:p.btn(c,end-150,y+36,128,'agent-browse',self.browse,'folder','选其他目录')
        y+=124
        enhanced=self.selected_count()==2
        c.rect(x,y,w,52,12,P.FIELD)
        title='加强排序 · 多用一个模型给资料排序' if enhanced else '轻量检索 · 只用一个模型查资料'
        if not enhanced and self.details[self.selected].get('direct'):
            title='只验证原向量接口，不动原重排配置'
        c.label(x+18,y+26,title,14,P.MAIN,True,limit=w-185)
        if not self.active_pair:
            p.btn(c,end-153,y+8,137,'agent-rank',self.toggle_rank,'settings','用轻量检索' if enhanced else '加上排序','tint')
        y+=64
        c.rect(x,y,w,258,16,P.PANEL,P.LINE)
        pair=self.w.rows[:self.selected_count()]
        ready=all(t['valid'] for t in pair)
        size=sum(t['recipe']['size'] for t in pair if t['new'])
        direct=self.direct()
        blocked=self.conflicts() if ready else []
        note=self.result or '只配置所选检索服务，不改聊天模型。'
        explain='   /   '.join(t['name'] for t in pair)
        error=False
        if self.working:
            title='正在启动检索服务';msg='启动后会自动验证所选接口，请稍候。';action,fn='启动中',None
        elif info['problem']:
            title='先启动一次机器人' if info['pending'] else '需要检查配置'
            msg=info['problem'];explain='';action,fn='重新检测',self.scan
        elif info['running'] and not direct:
            title='先停止这个机器人';msg='在启动器中点「停止」，无需退出启动器。林枢会自动检测。'
            explain='';action,fn='重新检测',self.scan
        elif blocked:
            title='先停止占用端口的模型';msg='另一组模型正在使用相同端口，林枢不会替你关掉它们。'
            explain='、'.join(links.LABEL.get(s.key,s.name) for s in blocked)
            action,fn='查看运行中的模型',self.show_running
        elif not ready:
            title='准备知识库检索'
            msg='先检查本地文件，再列出需要下载的项目。确认后才会下载。' if size else '先验证已有文件，不重复下载。'
            explain='   /   '.join(('沿用 ' if t['valid'] else '待检查 ' if t['new'] else '检测 ')+t['name'] for t in pair)
            if size:note='已在别处下载？先导入已有模型，确认用途后再回来。'
            action,fn='检查已有模型' if size else '准备并检测',self.prepare
        elif direct:
            title='已有检索配置';msg='启动并测试原来的检索服务，不改地址，也不写入配置。'
            action,fn='开始使用',self.test_direct
        else:
            title='检索模型已齐全';msg='林枢会测试模型并自动填好地址。确认后才会保存。'
            action,fn='检测并继续',self.connect
        if self.result and not self.working:note=self.result;error=self.bad
        if self.scanning:action,fn='正在检测',None
        c.label(x+25,y+35,title,20,P.MAIN,True,limit=w-50)
        for j,(text,col) in enumerate(((msg,P.MAIN),(explain,P.SUB),(note,P.RED if error else P.SUB))):
            top=y+76+j*32
            c.label(x+25,top,text,14 if not j else 13,col,limit=w-50)
            c.hit(x+24,top-14,w-48,28,'guided-'+str(j),None,text)
        p.btn(c,x+24,y+183,180,'agent-apply',fn,'play' if fn else None,action,'blue' if fn else 'tint')
        if self.bad or p.error:p.btn(c,x+217,y+183,108,'agent-scan',self.scan,'restart','重新检测')
        elif size and not self.working and not self.scanning:
            p.btn(c,x+217,y+183,140,'agent-import',p.files,'folder','导入已有模型')
        if info['backup'] and not self.working:p.btn(c,end-149,y+183,125,'agent-undo',self.undo,'restart','撤销接入')
    def draw_connect(self,c,x,y,w):
        p=self.page;g=self.g;end=x+w
        if self.preview:
            change=self.preview[0]
            c.rect(x,y,w,425,16,P.PANEL,P.ACCENT_EDGE)
            c.label(x+22,y+32,'确认接入  ·  '+self.choices[self.selected],18,P.MAIN,True,limit=w-44)
            c.label(x+22,y+67,str(change.path),12,P.SUB,limit=w-44)
            c.hit(x+19,y+51,w-38,32,'agent-path',None,str(change.path))
            c.label(x+22,y+101,self.measured+'  ·  仅配置知识库检索，不更换主聊天模型。',14,P.GREEN,True,limit=w-44)
            compact=self.guided and not self.plan_details
            for i,(action,ident,url,model) in enumerate(change.actions):
                yy=y+126+i*72
                c.rect(x+20,yy,w-40,64,10,P.FIELD)
                name=self.w.rows[i]['name'] if compact else ident
                c.label(x+35,yy+19,('向量检索' if not i else '结果重排')+'  ·  '+action+'  '+name,14,P.MAIN,True,limit=w-70)
                full=model+'    →    '+url+('/v1/rerank' if i else '')
                purpose='从资料里找出和问题相关的段落' if not i else '把最相关的段落排在前面'
                c.label(x+35,yy+44,purpose if compact else full,13,P.SUB,limit=w-70)
                c.hit(x+20,yy,w-40,64,'plan-'+str(i),None,ident+'  '+full)
            if len(change.actions)==1:
                c.label(x+24,y+223,'仅启用向量检索。保留原重排配置，重排服务不随本次接入启动。',13,P.SUB,limit=w-48)
            c.label(x+22,y+293,'已自动填写地址和参数。确认后先备份再写入，可撤销。' if change.changed else '现有地址已匹配，只保存林枢启动偏好。',14,P.MAIN,limit=w-44)
            c.label(x+22,y+320,'网关随林枢启动。原知识库不自动改绑，新增的提供商需在知识库中选择。',13,P.SUB,limit=w-44)
            p.btn(c,x+22,y+360,186,'agent-confirm',self.confirm,'check','备份并确认接入' if change.changed else '保存启动偏好','blue')
            p.btn(c,x+221,y+360,110,'agent-cancel',self.cancel_preview,'back','取消')
            if self.guided:
                p.btn(c,end-152,y+360,130,'agent-plan',self.toggle_plan,'down' if compact else 'up','查看参数' if compact else '收起参数','tint')
            return
        if self.guided:return self.draw_guided(c,x,y,w)
        count=len(self.choices)
        info=self.details.get(self.selected,{})
        ready=all(t['valid'] for t in self.w.rows[:self.selected_count()])
        direct=self.direct()
        blocked=self.conflicts() if info and ready else []
        h=100+74*max(1,count)
        c.rect(x,y,w,h,15,P.PANEL,P.LINE)
        c.label(x+21,y+30,'1   选择要使用的 AstrBot',18,P.MAIN,True)
        p.btn(c,end-250,y+13,103,'agent-scan',self.scan,'restart','重新扫描')
        p.btn(c,end-138,y+13,119,'agent-browse',self.browse,'folder','选文件夹')
        tip='正在查找本机的 AstrBot…' if self.scanning else '请对照启动器中的名称选择，只有选中的这一份会参与配置。' if count>1 else '只支持本机 Windows 版。使用 Docker 或远程服务时，请看下方高级设置。'
        c.label(x+22,y+64,tip,13,P.SUB,limit=w-42)
        if not count and not self.scanning:
            c.label(x+22,y+108,'没有找到？先启动过一次 AstrBot，再选择它的安装目录或 data 文件夹。',14,P.MAIN,limit=w-44)
        for i,(path,label) in enumerate(self.choices.items()):
            d=self.details[path];on=path==self.selected
            top=y+86+i*74;k='instance-'+str(i)
            c.rect(x+16,top,w-32,65,11,P.TINT if on else P.HOVER if c.active==k else P.FIELD,P.ACCENT if on else P.LINE)
            c.rect(x+31,top+22,21,21,10,P.ACCENT if on else P.PANEL,None if on else P.EDGE)
            if on:c.icon(x+41,top+32,'check',P.INK,15)
            c.label(x+65,top+20,label,15,P.MAIN,True,limit=w-244)
            sub='   /   '.join(d['hints'].values()) or str(path.parent.parent)
            c.label(x+65,top+45,sub,12,P.SUB,limit=w-105)
            status='待初始化' if d['pending'] else '配置异常' if d['problem'] else '已有直连' if d['direct'] else '上次接入' if str(path)==g.last else '选择此项' if not on else '已选中'
            c.label(end-33,top+20,status,13,P.RED if d['problem'] else P.ACCENT,True,'e')
            c.hit(x+16,top,w-32,65,k,partial(self.choose,path),str(path))
        y+=h+14
        c.rect(x,y,w,167,15,P.PANEL,P.LINE)
        c.label(x+21,y+28,'2   '+('使用原来的检索服务' if direct else '准备知识库检索'),17,P.MAIN,True)
        if not info:msg='先在上方选择一个 AstrBot。' if count else '先添加本机 AstrBot，或在「模型准备」中单独安装服务。'
        elif info['problem']:msg=info['problem']
        elif not direct and info['running']:msg='请在启动器里停止这个实例，保留启动器，再点重新扫描。'
        elif not ready:msg='还缺检索模型。准备时会先显示下载内容、大小和存放位置。'
        elif direct:msg='保留原地址，启动并实测所选接口。不写入 AstrBot，也不更换聊天模型。'
        else:msg='林枢会启动所选检索模型，实测通过后显示变更。确认前不会写入 AstrBot。'
        if blocked and not info['problem'] and not self.working:
            msg='另一组模型正在使用相同端口。请先停止：'+'、'.join(links.LABEL.get(s.key,s.name) for s in blocked)
        c.label(x+22,y+61,msg,13,P.ORANGE if blocked else P.SUB,limit=w-44)
        c.hit(x+18,y+46,w-36,30,'agent-note',None,msg)
        if self.scanning:title,fn='正在扫描',None
        elif self.working:title,fn='正在启动',None
        elif not count:title,fn='选择文件夹',self.browse
        elif not info:title,fn='请先选择',None
        elif info['problem']:title,fn='重新扫描',self.scan
        elif blocked:title,fn='查看运行中的模型',self.show_running
        elif info['running'] and not direct:title,fn='重新扫描',self.scan
        elif not ready:title,fn='准备检索模型',self.prepare
        elif direct:title,fn='启动并测试直连',self.test_direct
        else:title,fn='验证并预览接入',self.connect
        p.btn(c,x+20,y+85,166,'agent-apply',fn,'play' if fn else None,title,'blue' if fn else '')
        if direct and not blocked and not info['running'] and not self.working and not self.scanning:
            p.btn(c,x+198,y+85,138,'agent-migrate',self.connect,'link','改用网关…','tint')
        if info.get('backup'):p.btn(c,end-145,y+85,125,'agent-undo',self.undo,'restart','撤销接入')
        note=self.result or g.error or ('当前选择：'+self.choices[self.selected] if info else '只接入所选检索服务，主聊天 API 保持不变。')
        c.label(x+22,y+143,note,13,P.RED if self.bad or g.error else P.GREEN if self.connected else P.SUB,limit=w-44)
        c.hit(x+18,y+126,w-36,33,'agent-result',None,note)
        y+=181
        c.rect(x,y,w,111,15,P.PANEL,P.LINE)
        c.label(x+21,y+25,'3   在 AstrBot 里试一次检索',16,P.MAIN,True)
        p.btn(c,end-158,y+10,138,'agent-details',self.toggle_details,'up' if self.advanced else 'down','高级设置','tint')
        names='向量：'+self.connected[0]+('    重排：'+self.connected[1] if len(self.connected)>1 else '') if self.connected else '启动 AstrBot → 知识库 → 新建测试库 → 选择对应的检索服务。'
        c.label(x+22,y+58,names,13,P.MAIN,limit=w-46)
        c.hit(x+20,y+44,w-40,28,'agent-ids',None,names)
        c.label(x+22,y+85,'新建测试库并选择上述提供商，导入短文后提问。旧库不会自动切换。' if self.connected else '导入短文后提问。接口通过不代表知识库已绑定，可在「服务监控」中实测。',13,P.SUB,limit=w-46)
        if self.advanced:
            y+=125
            c.rect(x,y,w,163,15,P.PANEL,P.LINE)
            c.label(x+20,y+30,'本机网关  ·  '+('已开启' if g.enabled else '未开启')+'    '+g.base,14,P.MAIN,True,limit=w-291)
            p.btn(c,end-256,y+13,113,'gw-toggle',self.toggle,'stopall' if g.enabled else 'play','关闭网关' if g.enabled else '开启网关','tint')
            p.btn(c,end-133,y+13,111,'gw-port',self.port,'edit','改端口')
            for j,t in enumerate(self.w.rows[:self.selected_count()]):
                name=gw.alias(t['spec']) if t['valid'] else '待准备'
                c.label(x+20,y+69+j*25,t['title']+'    '+name,13,P.SUB,limit=w-44)
            p.btn(c,x+20,y+113,150,'gw-copy',partial(p.copy,g.base+'/v1'),'copy','复制网关地址')
            if ready:p.btn(c,x+182,y+113,143,'agent-copy',self.w.copy_all,'copy','复制直连参数')
    def prepare(self):
        if self.scanning or self.working or self.page.busy or not self.selected:return
        info=self.details.get(self.selected,{})
        if info.get('problem') or info.get('running'):return self.scan()
        self.result='';self.bad=False;self.page.error=''
        self.w.begin(pair_only=True)
    def watch(self,ident):
        if not self.alive() or self.tab!='monitor' or self.monitor_id!=ident:return
        self.page.after(4200,lambda:self.watch(ident))
        if self.scanning or self.page.busy or self.working:return
        self.w.refresh()
        path=self.selected;g=self.g
        pair=self.w.rows[:self.selected_count()]
        keys=tuple(t['key'] for t in pair)
        names=[gw.alias(t['spec']) if t['valid'] else '' for t in pair]
        stamp=self.checked.get(keys)
        def inspect():
            rows=[]
            if path:
                try:
                    label='运行中' if ab.running(path) else '未启动'
                    if label=='运行中':
                        try:label+='  ·  面板 :'+str(svc.dashboard(path))
                        except ValueError:label+='  ·  面板未确认'
                    rows.append(('AstrBot',label))
                    rows.append(('提供商',svc.binding(path,g.port,names,g.profiles.get(str(path)),stamp[0] if stamp and stamp[2]==g.port else None)))
                except Exception:rows.extend([('AstrBot','实例不可用'),('提供商','无法读取')])
            else:rows.extend([('AstrBot','请选择实例'),('提供商','未检查')])
            rows.append(('统一网关',('监听正常' if g.healthy() else '未就绪')+'  ·  '+g.base))
            for row,name in zip(pair,names):
                rt=self.app.runtimes.get(row['key'])
                slot=getattr(rt,'gate',None)
                state=slot.recovery.text() or slot.status if slot else '直连' if rt and rt.state=='running' else '未启动'
                rows.append((row['title'],(state+'  ·  '+name) if name else '模型未就绪'))
            rows.append(('上次实测',f'{stamp[0]} 维  ·  '+('重排通过  ·  ' if len(pair)==2 else '')+stamp[1] if stamp and stamp[2]==g.port else '本次尚未验证'))
            rows.append(('知识库',self.retrieval.get(path,'未验证 · 不等同于接口可用')))
            return rows
        def display(rows):
            if path==self.selected:self.monitor=rows
        self.async_read(inspect,display)
    def test_models(self):
        if self.page.busy or self.working:return
        try:pair=self.pair()
        except ValueError:return self.select('models')
        self.page.error=''
        self.launch_checked(pair)
    def launch_checked(self,pair):
        models={kind:(gw.alias(t['spec']),t['spec'].port) for kind,t in zip(ab.TYPES,pair)}
        instances=tuple(self.choices)
        def check(cancel,report):
            svc.protect_ports(models,instances or ab.discover(self.g.last))
        self.page.run('检查实例端口冲突',check,lambda _:None if self.page.cancel.is_set() else self.launch(pair))
    def test_book(self):
        path=self.selected
        if self.page.busy or self.working:return
        if not path:return self.menu()
        self.page.error='';self.result=''
        name=simpledialog.askstring('知识库实测','已启动的所选实例中，输入要测试的知识库完整名称：',parent=self.app)
        if not name:return
        query=simpledialog.askstring('知识库实测','输入与该知识库内容相关的问题，将按库内现有提供商设置检索：',parent=self.app)
        if not query:return
        key=simpledialog.askstring('知识库实测','该 AstrBot 实例的 API 密钥（需 kb 权限）\n只发给已核实的本机实例，本次使用，不保存。',show='*',parent=self.app)
        if not key:return
        self.retrieval.pop(path,None);self.monitor=[]
        def work(cancel,report):
            report('正在向所选 AstrBot 实例请求知识库检索')
            return svc.retrieve(path,key.strip(),name.strip(),query.strip(),cancel)
        def done(n):
            if self.page.cancel.is_set():return
            msg='实际返回 '+str(n)+' 个片段' if n else '接口正常，但没有命中片段'
            self.retrieval[path]=msg+'  ·  '+time.strftime('%H:%M:%S')
            self.notice(msg,not n)
        self.page.run('验证真实知识库',work,done)
    def draw_monitor(self,c,x,y,w):
        p=self.page;end=x+w
        c.rect(x,y,w,136,15,P.PANEL,P.LINE)
        c.label(x+20,y+28,'网关请求',17,P.MAIN,True)
        c.label(end-20,y+28,'今日 · 本次运行，含自检，不含直连',12,P.DIM,anchor='e')
        ok,bad,ms,last=self.g.meter.snapshot()
        for j,(title,value) in enumerate((('成功',str(ok)),('失败',str(bad)),('平均耗时',str(ms)+' ms' if ms is not None else '—'),('最近请求',last))):
            xx=x+20+j*(w-20)//4
            c.label(xx,y+68,title,13,P.SUB)
            c.label(xx,y+101,value,18,P.RED if j==1 and bad else P.ACCENT if j==0 else P.MAIN,True)
        y+=151
        c.rect(x,y,w,448,15,P.PANEL,P.LINE)
        c.label(x+20,y+32,'实例联通状态',17,P.MAIN,True)
        text=self.choices.get(self.selected,'选择实例')
        p.btn(c,end-min(w-188,345),y+14,min(w-188,345)-20,'monitor-pick',self.menu,'down',text[:29],'tint',str(self.selected or text))
        for j,(name,info) in enumerate(self.monitor or [('正在检查','读取实例和网关状态…')]):
            yy=y+87+j*38
            c.label(x+21,yy,name,14,P.SUB)
            c.label(x+149,yy,info,14,P.MAIN,True,limit=w-178)
            c.hit(x+136,yy-15,w-153,30,'monitor-'+str(j),None,info)
        c.rect(x+18,y+338,w-36,1,0,P.LINE)
        p.btn(c,x+20,y+354,122,'monitor-test',self.test_models,'play','接口实测','blue')
        p.btn(c,x+151,y+354,135,'monitor-kb',self.test_book,'stack','知识库实测','tint')
        p.btn(c,end-144,y+354,124,'monitor-connect',partial(self.select,'connect'),'link','接入配置')
        tip=self.result or '自动刷新不加载模型。实测会唤醒服务；知识库测试不保存问题、片段或密钥。'
        c.label(x+20,y+414,tip,13,P.RED if self.bad else P.SUB,limit=w-40)
    def draw_health(self,c,x,y,w):
        end=x+w;p=self.page
        c.rect(x,y,w,145,14,P.PANEL,P.LINE)
        c.label(x+21,y+30,'本机健康检查',18,P.MAIN,True)
        c.label(end-22,y+30,'检测中…' if self.scanning else '检查完成',13,P.ACCENT,anchor='e')
        c.label(x+21,y+59,self.result or '检测不加载模型。修复只启动和验证检索服务，不改 AstrBot。',13,P.RED if self.bad else P.SUB,limit=w-44)
        p.btn(c,x+20,y+88,118,'health-refresh',self.diagnose,'restart','重新检测')
        p.btn(c,x+148,y+88,128,'health-fix',self.fix,'play','修复并验证','blue')
        p.btn(c,end-151,y+88,131,'health-copy',self.report,'copy','脱敏摘要','tint')
        y+=162
        for label,status,note in self.health:
            c.rect(x,y,w,65,12,P.PANEL,P.LINE)
            col=P.GREEN if status=='正常' else P.RED if status in ('异常','空间不足') else P.SUN
            c.label(x+20,y+32,label,15,P.MAIN,True)
            c.label(x+121,y+32,status,13,col,True)
            c.label(x+198,y+32,note,13,P.SUB,limit=w-220)
            c.hit(x+190,y,w-195,62,'diag-'+label,None,note)
            y+=75
