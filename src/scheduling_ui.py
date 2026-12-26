"""Embedded resource scheduler controls."""
import time,threading,load_control
from pathlib import Path
from tkinter import filedialog,messagebox
from functools import partial
import dispatch,managed,accel,studio
from themes import palette as P

class Schedule(studio.Page):
    navtitle='资源调度'
    def __init__(self,app):
        super().__init__(app,self.paint,True)
        self.pool=app.manager.pool
        self.policy=self.pool.policy
        self.keys=[k for k,s in app.specs.items() if dispatch.supported(s)]
        self.keys.sort(key=lambda k:(not bool(self.pool.slots.get(k)),app.specs[k].port))
        self.update_stats()
    def update_stats(self):
        if not self.alive:return
        self.pool.limits()
        self.canvas.schedule()
        self.after(2000,self.update_stats)
    def edit(self,k=None,**change):
        if self.app.manager.busy:return self.app.toast('请等待启停完成')
        try:
            if k:
                old=self.policy.rule(k)
                if 'mode' in change and change['mode']!=old['mode'] and self.app.manager.active(self.app.runtimes[k]) and '直连' in (old['mode'],change['mode']):
                    return self.app.toast('切换直连模式前，请先停止这个服务。')
                if 'mode' in change and change['mode']=='常驻':
                    if sum(self.policy.rule(x)['mode']=='常驻' for x in self.keys if x!=k)>=self.policy.cap:
                        return self.app.toast('常驻数量已达上限，请提高档位或先取消其他常驻。','error')
                self.policy.edit(k,**change)
                if change.get('mode')=='常驻' and k in self.pool.slots and not self.pool.slots[k].ready:self.pool.warm(k)
            else:
                profile=change.get('profile')
                if profile:
                    if (profile=='off' or self.policy.data['profile']=='off') and any(self.app.manager.active(self.app.runtimes[j]) and not self.app.runtimes[j].adopted for j in self.keys):
                        return self.app.toast('请先停止受管模型，再切换全局直连。')
                    if profile!='off':
                        cap=dispatch.LEVELS.get(profile,dispatch.LEVELS[self.policy.detected])[1]
                        if sum(self.policy.rule(x)['mode']=='常驻' for x in self.keys)>cap:
                            return self.app.toast('常驻数超过新上限，请先改为按需。','error')
                self.policy.save(**change)
            self.app.compute_cache=None
            self.app.toast('已保存 · 不改端口和原启动命令')
        except Exception as ex:self.app.toast(str(ex),'error')
        self.canvas.schedule()
    def popup(self,k,field):
        if field=='mode':
            if self.app.runtimes[k].adopted:
                return self.app.service_details(k)
            choices=[(('按需',False),'手动 · 点启动后才开放接口，调用时加载'),
                     (('按需',True),'随林枢待命 · 有请求才加载，空闲后释放'),
                     (('常驻',True),'随林枢常驻 · 打开就加载，持续占用资源'),
                     (('常驻',False),'手动常驻 · 启动后保持加载'),
                     (('直连',False),'手动直连 · 不走按需调度')]
            def apply(value):
                mode,auto=value
                if auto and not messagebox.askokcancel('下次打开林枢生效',
                        self.app.specs[k].ui_name()+' · '+('自动加载并常驻' if mode=='常驻' else '只开放本机接口，请求时加载')+
                        '。不改 Windows 启动项，不接管外部进程。',parent=self.app):return
                self.edit(k,mode=mode,startup=auto)
            return self.menu(choices,apply)
        choices=dispatch.PRIORITY
        self.menu([(s,s) for s in choices],lambda s:self.edit(k,**{field:s}))
    def interval(self):
        self.menu([(v,str(v)+' 分钟' if v else '跟随档位') for v in [0,1,2,5,10,20,30,60]],lambda n:self.edit(minutes=n))
    def release(self):
        def work():
            try:
                n=self.pool.sweep(True)
                self.app.ui_queue.put(('notice',f'已释放 {n} 个空闲模型，保留原端口。' if n else '暂时没有可释放的空闲模型。','ok'))
            except Exception as ex:self.app.ui_queue.put(('notice',str(ex),'error'))
        threading.Thread(target=work,daemon=True).start()
    def game_list(self):
        games=self.policy.data.get('games',[])
        self.menu([('add','添加游戏程序…'),('list','内置识别名单')]+[(path,'移除 · '+Path(path).name) for path in games],self.pick_game)
    def pick_game(self,value):
        if value=='list':
            return messagebox.showinfo('自动识别','内置游戏按进程名匹配，自定义游戏按完整路径匹配。不会启动或结束游戏。\n\n'+'、'.join(sorted(load_control.KNOWN)),parent=self.app)
        games=list(self.policy.data.get('games',[]))
        if value=='add':
            selected=filedialog.askopenfilenames(parent=self.app,title='选择游戏程序（仅用于检测，不会运行）',filetypes=[('游戏程序','*.exe')])
            if not selected:return
            for v in selected:
                p=Path(v)
                if str(p).startswith('\\\\') or not p.is_file() or p.suffix.lower()!='.exe':return self.app.toast('请选择本机游戏程序。','error')
                if p not in map(Path,games):games.append(str(p))
            if len(games)>40:return self.app.toast('最多添加 40 个游戏。','error')
            self.edit(games=games,game='auto')
        elif value in games:
            games.remove(value)
            self.edit(games=games)
    def game_card(self,c,x,y,w):
        ctl=self.pool.control;policy=self.policy
        end=x+w
        c.rect(x,y,w,160,14,P.PANEL,P.LINE)
        c.label(x+20,y+27,'游戏模式',16,P.MAIN,True)
        c.label(x+111,y+27,ctl.label,13,P.ACCENT if ctl.active else P.SUN if ctl.pressure else P.GREEN,True)
        cpu='—' if ctl.cpu is None else str(round(ctl.cpu))+'%'
        gpu=accel.gb(ctl.free_gpu) if ctl.free_gpu is not None else '—'
        c.label(end-20,y+27,'CPU '+cpu+'    ·    可用显存 '+gpu,13,P.SUB,anchor='e')
        bw=min(100,(w-220)//3)
        for i,(value,label) in enumerate(load_control.GAME_MODES.items()):
            self.btn(c,x+18+i*(bw+7),y+52,bw,'game-'+value,partial(self.edit,None,game=value),None,label,'main' if policy.data.get('game','off')==value else '')
        self.btn(c,end-165,y+52,147,'game-list',self.game_list,'down','识别名单 · '+str(len(policy.data.get('games',[]))),'tint','添加或移除自定义游戏程序')
        info='自动识别常见游戏及已添加的程序，退出约 12 秒后恢复。常驻、直连和推理中的模型不受回收影响。'
        if ctl.active:info='让行中 · 按需权重空闲最多 30 秒，GPU 权重 12 秒。智能加速下新唤醒的 GGUF 改用 CPU。'
        if policy.data['profile']=='off':info='当前为全局直连。开启调度后，游戏模式才会生效。'
        c.label(x+18,y+109,info,13,P.SUB,limit=w-36)
        tip='当前系统预留 '+accel.gb(self.pool.slack)+'   ·   自动档根据内存、显存和 CPU 压力调整驻留上限。'
        c.label(x+18,y+134,tip,12,P.DIM,limit=w-36)
        c.hit(x+16,y+97,w-32,55,'game-info',None,info+'\n'+tip)
    def paint(self,c):
        x=30 if c.w>=940 else 20
        w=c.w-x*2;end=x+w
        pool=self.pool;policy=self.policy
        off=policy.data['profile']=='off'
        slots=list(pool.slots.copy().values())
        loaded=sum(v.ready for v in slots)
        waiting=len(pool.waiters)
        cap=pool.capacity
        c.extent(668+max(len(self.keys),1)*99,300)
        y=-c.offset
        c.label(x,y+38,'资源调度',25,P.MAIN,True)
        self.app.guide.button(c,end,y+38)
        self.btn(c,end-354,y+20,116,'hardware',self.app.open_hardware,'gpu','硬件评估')
        self.btn(c,end-226,y+20,126,'release',self.release,'moon','释放空闲','main')
        c.label(x,y+74,policy.problem or '点击模型右侧的模式选择启动方式。「待命」只开接口，收到请求才加载模型。',13,P.RED if policy.problem else P.SUB,limit=w)
        y+=98
        gap=12;cw=(w-gap*3)//4
        for j,(ic,title,value,col) in enumerate([('stack','已加载 / 上限',f'{loaded} / {cap}' if not off else '直连',P.ACCENT),
            ('pulse','排队请求',str(waiting),P.LILAC),('ram','可用内存',accel.gb(pool.ram),P.GREEN),('moon','本次释放',str(pool.releases)+' 次',P.SUN)]):
            left=x+j*(cw+gap)
            c.rect(left,y,cw,92,13,P.PANEL,P.LINE)
            c.icon(left+24,y+24,ic,col,18)
            c.label(left+42,y+24,title,13,P.SUB)
            c.label(left+17,y+59,value,20,P.MAIN,True)
        y+=106
        c.rect(x,y,w,151,14,P.PANEL,P.LINE)
        c.label(x+19,y+27,'运行档位',16,P.MAIN,True)
        c.label(end-20,y+27,'硬件推荐  ·  '+dispatch.LEVELS[policy.detected][0],13,P.ACCENT,False,'e')
        bw=min(111,(w-215)//5)
        for i,(key,title) in enumerate([('auto','自动'),('eco','轻量'),('balanced','均衡'),('fast','性能'),('off','关闭调度')]):
            self.btn(c,x+17+i*(bw+6),y+52,bw,'policy'+key,partial(self.edit,None,profile=key),None,title,'main' if policy.data['profile']==key else '')
        if not off:
            self.btn(c,end-164,y+52,146,'idle',self.interval,'down','基准 '+str(policy.seconds//60)+' 分钟','tint','设置基准时间；游戏模式会临时缩短')
        tip={'eco':'轻量 · 单模型驻留，聊天上下文最多 4096，最多 4 个推理线程。','balanced':'均衡 · 最多加载 2 个模型，保留原上下文和线程设置。','fast':'性能 · 最多加载 3 个模型，适合多任务和充足内存。'}[policy.profile]
        if pool.control.limited:tip='当前最多加载 '+str(cap)+' 个模型，优先让出资源。'
        c.label(x+19,y+108,'直连 · 启动即加载，由原引擎直接监听端口，不自动释放。' if off else tip+'加载参数下次唤醒生效。',13,P.SUB,limit=w-40)
        c.label(x+19,y+131,pool.reason or '自动档按访问频率调节休眠；指定分钟数后按固定时间释放。常驻和推理中的模型受保护。',12,P.DIM,limit=w-40)
        y+=165
        self.game_card(c,x,y,w)
        y+=192
        c.label(x,y,'模型策略',18,P.MAIN,True)
        c.label(end,y,'按需：自动回收    /    常驻：启动即加载    /    直连：不参与调度',12,P.DIM,False,'e')
        y+=29
        if not self.keys:
            c.label(x,y+31,'这里会显示已配置的本地 GGUF、语音和判断模型（含 Laya）。',14,P.SUB)
            self.btn(c,end-122,y+12,122,'import',self.app.open_hub,'plus','导入模型','main')
        for k in self.keys:
            rt=self.app.runtimes[k];s=rt.spec
            rule=policy.rule(k)
            slot=pool.slots.get(k)
            direct=off or rule['mode']=='直连'
            state='直连运行' if managed.live(rt) else '外部运行' if rt.adopted else '未启用'
            tip=':'+str(s.port)
            if slot:
                state=slot.status
                if slot.ready and not slot.active and not slot.pinned:
                    left=max(0,int(dispatch.idle_seconds(slot)-(time.monotonic()-slot.last)))
                    tip+=f'   ·   {left//60:02}:{left%60:02} 后释放'
                elif not slot.ready:tip+='   ·   '+(slot.error or '保留端口，不占用模型内存')
                if slot.waiting:tip+=f'   ·   排队 {slot.waiting}'
            elif not direct:tip+='   ·   '+('启动即加载' if rule['mode']=='常驻' else '首次请求时加载')
            if rt.adopted:tip+='  ·  外部管理，不会自动接管'
            elif not off and 'startup' in rule:
                tip+='  ·  '+('随林枢启用' if rule['startup'] else '手动启用')
            c.rect(x,y,w,89,12,P.PANEL,P.LINE)
            sample=self.app.usage.get(k) or {}
            cpu=sample.get('cpu')
            metric=lambda v:accel.gb(v) if isinstance(v,(int,float)) else '—'
            if sample and (not slot or slot.ready):
                live='CPU '+(str(cpu)+'%' if cpu is not None else '采样中')+'     内存 '+metric(sample.get('ram_mb'))+'     显存 '+metric(sample.get('vram_mb'))
            else:live='未加载权重' if slot else '等待运行'
            if slot:live+=f'     ·     加载 {slot.loads} 次    /    请求 {slot.requests} 次'
            if k in self.app.manager.owned_watch:
                watch=self.app.manager.owned_watch[k][2].text()
                if watch:live=watch+'    ·    '+live
            c.label(x+49,y+70,live,12,P.SUB,limit=w-75)
            c.icon(x+27,y+34,studio.pg.TASKS.get(s.final_category(),('','cube'))[1],P.ACCENT,18)
            c.label(x+49,y+22,studio.label(self.app,k),14,P.MAIN,True,limit=w-457)
            c.label(x+49,y+46,tip,12,P.DIM,limit=w-454)
            c.hit(x,y,w-394,66,'row'+k,partial(self.app.open_lab,k),s.name+'  '+tip+'  ·  进入体验')
            c.label(end-350,y+34,state,13,P.GREEN if slot and slot.ready else P.ACCENT if slot else P.SUB,True,'center')
            if rt.adopted:
                self.btn(c,end-209,y+16,182,'origin'+k,partial(self.app.service_details,k),'shield','查看运行来源','tint')
                y+=99
                continue
            if not off:
                label='待命' if rule.get('startup') and rule['mode']=='按需' else rule['mode']
                self.btn(c,end-304,y+16,87,'mode'+k,partial(self.popup,k,'mode'),'down',label,'tint','选择手动、随林枢待命、常驻或直连')
            if not direct:self.btn(c,end-209,y+16,86,'pri'+k,partial(self.popup,k,'priority'),'down',rule['priority'],'','优先级')
            if not self.app.manager.busy:
                if slot and not slot.ready and not slot.active and not slot.waiting:
                    self.btn(c,end-113,y+16,95,'warm'+k,partial(pool.warm,k),'sun','预热')
                elif not self.app.manager.active(rt):
                    self.btn(c,end-113,y+16,95,'start'+k,partial(self.app.start_model,k),'play','启用')
                elif managed.live(rt) and not (slot and slot.active):
                    self.btn(c,end-113,y+16,95,'stop'+k,partial(self.app.stop_model,k),'stop','停止')
            y+=99
        if self.keys:c.label(x,y+16,'同端口的备选模型仍需确认切换；外部服务和桥接程序不会被自动停止。',12,P.DIM,limit=w)
        c.scrollbar(5,17,36,4)
