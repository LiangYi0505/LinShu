"""One presentation of three kinds of work. Never inspects files or starts workers."""
from functools import partial
import math
import time
from tkinter import messagebox

import downloads as dl
import download_nodes as dn
import recognize as r
from themes import palette as P


FILTERS=('全部','进行中','待处理','已完成')
ROW=134


def group(job):
    state=job['state']
    if state in dl.ACTIVE or state in ('安装中','处理中','取消中'):
        return '进行中'
    return '已完成' if state=='已完成' else '待处理'


def ordered(jobs,selected='全部'):
    # Preserve queue order within each group. Actions always address IDs, not indices.
    return [j for key in FILTERS[1:] if selected in ('全部',key)
            for j in jobs if group(j)==key]


def rows(page,jobs):
    recent=getattr(page.app,'setup_result',None)
    if recent:
        jobs=[*jobs,recent]
    if not page.busy or page.screen=='connect':
        return jobs
    note,done,total=page.progress
    active=dict(id='current',name=page.task_label,done=done,total=total,note=note,
                state='取消中' if page.cancel.is_set() else '处理中',hub=True)
    owner=getattr(page,'installing_id',None)
    # An install may also be represented in the persistent downloads queue.
    return [active]+[j for j in jobs if j['id']!=owner]


def summary(jobs):
    active=sum(group(j)=='进行中' for j in jobs)
    waiting=sum(group(j)=='待处理' for j in jobs)
    ready=sum(j['state']==dl.READY for j in jobs)
    if active:
        return f'{active} 项正在进行', (f'另有 {waiting} 项等你处理。' if waiting else '')+'可以切换页面，任务会继续。'
    if ready:
        return f'{ready} 个模型等你安装','文件已下载。点「安装」确认后，林枢会检查能否使用。'
    if waiting:
        return f'{waiting} 项需要处理','点任务看原因。暂停的任务可以继续，下载失败可以换个来源。'
    if jobs:
        return '任务都已完成','点任务查看详情。移除记录不会删除已经安装的模型。'
    return '还没有下载任务','选好模型再确认下载。下载和安装进度都会显示在这里。'


def rate(n):
    return (f'{max(1,round(n/1024))} KB' if n<r.SIZE else r.human(n))+'/s'


def duration(seconds):
    if seconds<60:return str(max(1,math.ceil(seconds)))+' 秒'
    if seconds<3600:return str(math.ceil(seconds/60))+' 分钟'
    return f'{seconds/3600:.1f} 小时'


def failure(j):
    msg=j['note'].casefold()
    if any(k in msg for k in ('out of memory','显存不足','cuda error: memory')):
        return '内存或显存不够。先停止不用的模型，再试更小的量化版本。'
    if any(k in msg for k in ('winerror 10048','address already in use','端口已占用')):
        return '端口被占用。到「运行中」查看已有服务，或在模型详情更换端口。'
    if any(k in msg for k in ('http 404','http error 404','404 not found')):
        return '下载站没有这个文件。换个来源，或在「目录更新」检查版本。'
    if any(k in msg for k in ('http 429','http error 429','too many requests')):
        return '下载站暂时限流。稍后重试，或换个下载来源。'
    if any(k in msg for k in ('空间','disk full','no space','errno 28','winerror 112')):
        return '磁盘空间不足。清理保存位置所在的磁盘后重试。'
    if any(k in msg for k in ('校验','sha256','摘要','不一致','同名')):
        return '文件未通过检查。请先查看详情，核对文件和版本。'
    if any(k in msg for k in ('拒绝访问','permission','winerror 5','权限')):
        return '无法写入，请检查文件夹权限或文件是否正在使用。'
    if any(k in msg for k in ('timeout','timed out','超时','连接','network','http')):
        return '连接未成功。检查网络后重试。' if j.get('art') else '连接未成功。可以重试，或点「换源」换个下载站。'
    return str(j['note'] or '点这里查看详情。').replace('\n',' ')[:130]


def details(j,now):
    state=j['state']
    note=str(j.get('note','')).replace('\n',' ')[:160]
    if j.get('hub') or j.get('recent'):
        return note
    if state=='失败':return failure(j)
    if state==dl.READY:
        if j.get('auto'):return '下载好了，等待自动安装。'
        return '文件已准备好，点「安装」继续。' if note=='完整性校验通过' else note
    if state=='等待中':return '前面的下载结束后会自动开始。'
    if state=='暂停中':return '正在保存进度，请稍等。'
    if state=='安装中':return '正在配置模型，请稍等。'
    if state=='已暂停' and not j.get('art'):
        return note if '换源' in note else '已暂停。点「继续」接着下载。'
    if state=='已暂停' and j.get('art'):return '点「继续」复用已有文件。退出林枢后需重新选择方案。'
    if state!='下载中':return note or '点「继续」接着下载。'
    if j.get('art'):return note
    if j['done']>=j['total']:return '文件已传完，正在检查完整性。'
    return '下载完成后自动安装并测试。' if j.get('auto') else '下载完成后，回来点「安装」。'


def progress(j,now):
    total=j['total']
    if total<=0 or j['state'] not in ('下载中','已暂停','暂停中','处理中'):
        return None,''
    done=max(0,min(j['done'],total))
    ratio=done/total
    if j.get('hub') and total<1024:
        return ratio,f'{done} / {total}'
    parts=[r.human(done)+' / '+r.human(total)]
    if j.get('art') or j.get('hub'):
        parts.insert(0,'当前步骤')
    elif j.get('node') in dn.LABEL:
        parts.append(dn.LABEL[j['node']])
    speed=j.get('speed',0)
    if (j['state']=='下载中' and 0<=now-j.get('tick',0)<3 and speed>0 and done<total):
        parts.extend((rate(speed),'约剩 '+duration((total-done)/speed)))
    return ratio,'  ·  '.join(parts)


def explain(app,j):
    location=j.get('store','')
    lines=[j['name'],j['state'],j.get('note','')]
    if location:lines.append('保存位置：'+location)
    if j.get('art'):lines.append('绘图任务可在本次运行中继续。退出后，请重新选择方案，已完成文件会复用。')
    messagebox.showinfo('任务详情','\n\n'.join(str(s)[:600] for s in lines if s),parent=app)


def height(tools):
    return 206+max(1,len(ordered(rows(tools.p,tools.jobs),tools.filter)))*ROW


def draw(tools,c,x,y,w):
    p=tools.p
    jobs=rows(p,tools.jobs)
    end=x+w
    now=time.monotonic()
    title,hint=summary(jobs)
    c.rect(x,y,w,112,16,P.TINT,P.ACCENT_EDGE)
    c.icon(x+32,y+34,'down',P.ACCENT,22)
    c.label(x+54,y+34,title,19,P.MAIN,True,limit=w-335)
    hint=tools.q.problem or hint
    c.label(x+21,y+68,hint,13,P.RED if tools.q.problem else P.SUB,limit=w-40)
    footer='模型盘可用 '+r.human(p.free) if p.free else '请检查模型保存位置'
    footer+='   ·   普通模型'+('下载后自动安装' if tools.q.auto else '下载后由你确认安装')
    c.label(x+21,y+92,footer,12,P.SUB,limit=w-40)
    if not p.busy:
        p.btn(c,end-269,y+16,128,'paste-url',tools.paste,'link','粘贴链接')
        p.btn(c,end-132,y+16,114,'dl-settings',tools.options,'settings','下载设置')
    else:
        p.btn(c,end-159,y+16,140,'task-hide',p.app.open_quick_start,'back','在后台继续','blue')
    y+=126
    width=min(106,(w-144)//4)
    for i,name in enumerate(FILTERS):
        count=len(jobs) if not i else sum(group(j)==name for j in jobs)
        on=tools.filter==name
        text=name+(' '+str(count) if count else '')
        c.button(x+i*width,y,width-5,33,'dl-filter'+str(i),partial(tools.choose,name),None,text,
                 bg=P.TINT if on else P.BASE,col=P.ACCENT if on else P.SUB,hover=P.TINT_HOVER,bold=on)
    pause=any(j['state'] in ('等待中','下载中') for j in jobs)
    resume=any(j['state']=='已暂停' for j in jobs)
    if pause or resume:
        p.btn(c,end-125,y,125,'dl-batch',partial(tools.batch,'pause' if pause else 'start'),
              'moon' if pause else 'play','暂停下载' if pause else '继续下载','tint',
              '处理所有可暂停的下载，不中断模型安装。' if pause else '只继续已暂停的下载，不重试失败项。')
    elif not p.busy and jobs:
        p.btn(c,end-125,y,125,'dl-market',partial(p.go,'market'),'cube','选模型','blue')
    y+=49
    visible=ordered(jobs,tools.filter)
    if not visible:
        c.rect(x,y,w,142,15,P.PANEL,P.LINE)
        if jobs or p.busy:
            c.label(x+w//2,y+42,'这里暂时没有任务',16,P.MAIN,True,'center')
            p.btn(c,x+w//2-67,y+76,134,'show-all',partial(tools.choose,'全部'),'back','看全部任务','tint')
        else:
            c.label(x+w//2,y+40,'想先试试什么？',17,P.MAIN,True,'center')
            p.btn(c,x+w//2-161,y+77,153,'dl-market',tools.chat,'chat','选聊天模型','blue')
            p.btn(c,x+w//2+8,y+77,153,'dl-paint',p.app.open_drawing,'photo','画第一张图','tint')
        return
    for j in visible:
        if y>c.h+ROW:break
        if y>=-2*ROW:card(tools,c,x,y,w,j,now)
        y+=ROW


def card(tools,c,x,y,w,j,now):
    p=tools.p
    end=x+w
    state=j['state']
    ident=j['id']
    art=j.get('art')
    accent=P.RED if state in ('失败','版本已变') else P.GREEN if state=='已完成' else P.ACCENT
    status={'待安装':'待安装','处理中':'进行中','等待中':'排队中','版本已变':'需重选'}.get(state,state)
    c.rect(x,y,w,122,14,P.PANEL,P.ACCENT_EDGE if j.get('hub') else P.LINE)
    c.icon(x+28,y+27,'photo' if art else 'settings' if j.get('hub') else 'cube',accent,19)
    c.label(x+48,y+27,j['name'],15,P.MAIN,True,limit=w-299)
    c.label(end-170,y+27,status,13,accent,True,'e')
    right=w-185
    fraction,amount=progress(j,now)
    if fraction is not None:
        c.rect(x+20,y+53,right-62,6,3,P.LINE)
        if fraction:c.rect(x+20,y+53,max(5,(right-62)*fraction),6,3,accent)
        c.label(end-167,y+56,f'{fraction:.0%}',13,accent,True,'e')
        c.label(x+20,y+79,amount,12,P.SUB,limit=right)
    elif j.get('hub') or state=='下载中':
        c.label(x+20,y+58,'正在准备，暂时还不能估算时间。',13,P.SUB,limit=right)
    else:
        label='导入和安装' if j.get('recent') else '绘图资源' if art else r.human(j['total'])+'  ·  '+dn.LABEL.get(j.get('node'),'普通模型')
        c.label(x+20,y+58,label,13,P.SUB,limit=right)
    note=details(j,now)
    c.label(x+20,y+102 if fraction is not None else y+89,note,13,P.RED if state=='失败' else P.SUB,limit=right)
    c.hit(x+10,y+5,w-168,109,'dl-info'+ident,partial(explain,p.app,j),'点击查看任务详情')
    def btn(dy,key,callback,label,style=''):
        p.btn(c,end-143,y+dy,124,key+ident,callback,None,label,style)
    if j.get('hub'):
        if state!='取消中':btn(42,'cancel-',tools.stop_work,'取消此任务')
        return
    if j.get('recent'):
        if j.get('key') in p.app.specs:btn(14,'chat-',partial(p.app.open_lab,j['key']),'开始聊天','blue')
        btn(69,'forget',tools.dismiss_result,'移除记录')
        return
    if state in ('等待中','下载中'):
        btn(42,'pause',partial(tools.art_action,ident,'pause') if art else partial(tools.action,j,'pause'),'暂停')
        return
    if state in ('暂停中','安装中'):return
    if state==dl.READY:
        if not p.busy:btn(14,'use',partial(tools.install,j),'安装','blue')
        else:c.label(end-80,y+34,'等待当前操作完成',12,P.SUB,anchor='center')
    elif state in ('失败','已暂停'):
        title='重试' if state=='失败' else '继续'
        if art:btn(14,'resume',partial(tools.art_action,ident,'start'),title,'tint')
        else:
            p.btn(c,end-143,y+14,60,'resume'+ident,partial(tools.action,j,'start'),None,title,'tint')
            p.btn(c,end-77,y+14,58,'route'+ident,partial(tools.switch,j),None,'换源',tip='换个下载站后继续')
    elif state=='已完成':
        if art:btn(14,'draw-',partial(tools.art_destination,j),'去绘图','tint')
        elif not p.busy:btn(14,'models-',partial(tools.open_model,j),tools.next_label(j),'tint')
    elif state=='版本已变' and not p.busy:
        btn(14,'new-',partial(p.go,'market'),'重新选择','tint')
    forget=partial(tools.art_action,ident,'forget') if art else partial(tools.action,j,'forget')
    btn(69,'forget',forget,'移除记录' if art or state=='已完成' else '移除任务')
