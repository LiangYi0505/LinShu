"""Presentation-only simplified navigation, controls and cards."""
from functools import partial
from pathlib import Path
import json,tempfile,sys
from themes import palette as P
from ink import font,CJK,measure
import model_search

def read_mode(root):
    if '--check-ui' in sys.argv or '--check-library' in sys.argv:return False
    if not getattr(sys,'frozen',False) and '--simple' not in sys.argv:return False
    try:return json.loads((Path(root)/'linshu_view.json').read_text('utf8')).get('simple') is not False
    except (OSError,ValueError,AttributeError):return True

def switch(app):
    # Changing the presentation mode only relayouts navigation and cards. It
    # must remain available while a model download/install worker is running;
    # the worker is independent of the current page and is now kept in the
    # background by App._leave_page.
    value=not app.simple
    root=app.library.file.parent
    try:
        with tempfile.NamedTemporaryFile(dir=root,delete=False,mode='w',encoding='utf8') as f:
            p=Path(f.name)
            json.dump({'simple':value},f)
        try:p.replace(root/'linshu_view.json')
        finally:p.unlink(missing_ok=True)
    except OSError:
        app.toast('未能保存模式，下次启动将恢复原设置。','error')
    app.simple=value
    if value and not app.logs_full:app.opened=False
    page=app.content_page
    if not value and not app.specs and page is None and not app.logs_full:app.open_hub()
    if page is not None and hasattr(page,'market_more'):
        page.market_more=False
        if page.screen=='market':page.sync_market_group()
        page.paint()
    elif page is not None and hasattr(page,'top'):page.top.schedule()
    app.body.scroll(0)
    app.layout()
    app.nav.schedule()

def mode_button(app,c,x,y,w,mini=False):
    title='完整模式' if app.simple else '简洁模式'
    c.button(x,y,w,32,'mode',partial(switch,app),'adapter','' if mini else title,
             bg=P.TINT,hover=P.TINT_HOVER,col=P.ACCENT,n=16,sz=12,bold=True,tip='切换到'+title+'，保留模型和配置')

def rail(app,h):
    mini=app.compact
    reserved=154 if mini and app.winfo_width()>=1080 else 70
    gap=14 if mini else 41
    step=min(44,(h-reserved-92-22-gap)//9)
    return step,gap,92+step*9+gap

def nav(app,c,m):
    w,h=c.w,c.h
    mini=app.compact
    page=app.content_page
    step,gap,downloads=rail(app,h)
    half=min(21,(step-2)//2)
    selected='models'
    if getattr(page,'navtitle',None)=='快速开始':selected='quick'
    elif isinstance(page,m.HubPage):
        selected='downloads' if page.screen=='tools' else 'market' if page.screen=='market' else 'tools' if page.screen in ('env','connect') else 'models'
    elif getattr(page,'navtitle',None)=='组件中心':selected='components'
    elif isinstance(page,m.SettingsPage):selected='settings'
    elif getattr(page,'navtitle',None)=='模型体验':selected='lab'
    elif getattr(page,'navtitle',None)=='AI 绘图':selected='drawing'
    elif isinstance(page,m.studio.Hardware):selected='hardware'
    elif isinstance(page,m.scheduling_ui.Schedule):selected='schedule'
    elif app.logs_full:selected='logs'
    elif app.current_cat==m.LIVE:selected='live'
    elif app.current_cat==m.SERVICES:selected='tools'
    def item(k,title,ic,cy,fn,badge=None):
        on=selected==k
        col=P.ACCENT if on else P.MAIN if k==c.active else P.SUB
        if on or k==c.active:c.rect(13,cy-half,w-26,half*2,10,P.TINT if on else P.HOVER)
        c.icon(36,cy,ic,col,20)
        if not mini:
            c.label(60,cy,title,14,col,on)
            if badge is not None:c.label(w-31,cy,str(badge),13,P.ACCENT if on else P.DIM,False,'e')
        c.hit(12,cy-half,w-24,half*2,k,fn,title if mini else '')
    count=app.nav_counts()
    item('quick','快速开始','book',92,app.open_quick_start)
    for j,args in enumerate([
        ('models','我的模型','stack',partial(app.select_cat,m.ALL),count[m.ALL]),
        ('market','推荐模型','cube',app.open_market,None),
        ('components','组件中心','tools',app.open_components,None),
        ('lab','模型体验','chat',app.open_lab,None),
        ('drawing','AI 绘图','photo',app.open_art_studio,None),
        ('live','运行中','pulse',partial(app.select_cat,m.LIVE),count[m.LIVE])]):
        item(*args[:3],92+(j+1)*step,*args[3:])
    line=92+6*step+step//2+5
    c.rect(22,line,w-44,1,0,P.LINE)
    if not mini:c.label(27,line+18,'工具',12,P.DIM,True)
    item('tools','辅助服务','link',downloads-2*step,partial(app.select_cat,m.SERVICES) if app.specs else partial(app.open_hub,'connect'))
    item('logs','运行日志','log',downloads-step,app.full_log)
    item('downloads','下载中心','down',downloads,partial(app.open_hub,'tools'))
    c.rect(22,h-66,w-44,1,0,P.LINE)
    item('settings','设置','settings',h-33,app.open_settings)

def tabs(c,x,y,labels):
    for j,(key,title,ic,fn,on) in enumerate(labels):
        xx=x+125*j
        col=P.ACCENT if on else P.SUB
        c.button(xx,y,115,38,key,fn,ic,title,hover=P.HOVER,col=col,bold=on,n=17,sz=14)
        if on:c.rect(xx+5,y+39,105,3,1,P.ACCENT)

def top(app,c,m):
    w,h=c.w,c.h
    count=app.nav_counts()
    active=app.current_cat
    title='运行中' if active==m.LIVE else '辅助服务' if active in [m.SERVICES]+m.SERVICE_CATS else '模型'
    c.label(1,31,title,25,P.MAIN,True)
    sub={'模型':'管理、下载和体验本地模型','运行中':'查看当前已启动的模型与服务','辅助服务':'管理消息桥接和接口适配器'}[title]
    c.label(1,62,sub,13,P.SUB)
    app.guide.button(c,w,35)
    app.guide.hint_card(c,w-92,9)
    y=h-110
    c.rect(0,y+41,w,1,0,P.LINE)
    tabs(c,0,y,[('mine','我的模型','stack',partial(app.select_cat,m.ALL),title=='模型'),
                ('recommend','推荐模型','cube',app.open_market,False),
                ('live','运行中','pulse',partial(app.select_cat,m.LIVE),active==m.LIVE)])
    if title=='辅助服务':
        c.button(w-125,y,125,34,'existing',partial(app.open_hub,'connect'),'link','已有服务',bg=P.PANEL,edge=P.LINE,col=P.ACCENT)
    elif w>525:
        c.button(w-134,y,134,34,'astrbot',partial(app.open_hub,'starter','astrbot'),'link','接入 AstrBot',bg=P.TINT,col=P.ACCENT)
    width=w-142
    cy=h-34
    focus=app.focus_get()==app.search
    c.rect(0,cy-20,width,40,10,P.PANEL,P.ACCENT if focus else P.LINE)
    c.icon(21,cy,'search',P.DIM,18)
    c.hit(0,cy-20,width,40,'find',app.find,'Ctrl + F')
    if not focus and not app.q.get():c.label(41,cy,'搜索名称、用途或端口',13,P.DIM)
    if app.q.get():c.button(width-37,cy-16,32,32,'clear',lambda:app.q.set(''),'close')
    c.button(w-130,cy-20,130,40,'import',app.import_model,'plus','添加模型',
             bg=P.ACCENT,hover=P.ACTIVE,col=P.INK,bold=True,n=17)

def card(app,c,x,y,w,h,key,m,status,fg,fill,why,active,swap,blocker):
    spec=app.specs[key];rt=app.runtimes[key]
    cat=spec.final_category()
    icon,color,tint=m.ART[cat]
    item=app.library.entries.get(key)
    cx=x+84;right=x+w-18;cy=y+h//2
    c.rect(x,y,w,h,14,P.PANEL,P.LINE)
    c.rect(x+20,cy-23,46,46,13,tint)
    c.icon(x+43,cy,icon,color,23)
    avail=w-409
    c.label(cx,cy-16,spec.ui_name(),16,P.MAIN,True,limit=avail)
    detail=why or spec.purpose() or m.display_cat(cat)
    if not why and detail==cat:detail=m.LABELS[cat][1]
    if not why and m.display_cat(cat) not in detail:detail=m.display_cat(cat)+'  ·  '+detail
    c.label(cx,cy+15,detail,13,P.SUB,limit=avail)
    c.hit(cx,y+11,avail,h-22,key+'name',partial(app.open_config,key),spec.name+'\n'+detail)
    sw=min(110,measure(font(CJK,12,False),status)+25)
    c.rect(right-191-sw,cy-13,sw,26,9,fill)
    c.label(right-191-sw//2,cy,status,12,fg,True,'center',limit=sw-10)
    c.hit(right-191-sw,cy-13,sw,26,key+'state',app.full_log if rt.state==m.STATE_ERROR else None,why or status)
    def action(title,ic,fn,suffix,bg=None,col=None):
        bg=bg or P.TINT;col=col or P.ACCENT
        c.button(right-174,cy-18,86,36,key+suffix,fn,ic,title,tip=why,bg=bg,
                 hover=P.RED_HOVER if col==P.RED else P.TINT_HOVER,col=col,bold=True,n=15)
    if item and not spec.command:
        if item.get('engine')=='external' and cat in m.studio.pg.TASKS:action('体验','chat',partial(app.open_lab,key),'lab')
        else:action('详情','file',partial(app.open_config,key),'inspect')
    elif active and rt.adopted:action('只读','shield',None,'external',P.FIELD,P.DIM)
    elif active:action('停止','stop',partial(app.stop_model,key),'stop',P.RED_BG,P.RED)
    elif swap and app.runtimes[swap.key].adopted:action('占用','shield',None,'blocked',P.FIELD,P.DIM)
    elif key=='ollama-qwen25' and key in app._path_issues:action('检测','link',partial(app.open_hub,'connect'),'connect')
    else:action('切换' if swap and not blocker else '启动','play',partial(app.start_model,key),'start')
    c.button(right-78,cy-18,78,36,key+'cfg',partial(app.open_config,key),'edit','管理',
             bg=P.PANEL,hover=P.HOVER,edge=P.LINE,col=P.SUB,n=15)
