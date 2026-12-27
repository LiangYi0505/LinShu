"""Decisions for the task-first UI. Never start a service or modify settings."""
import recognize as r
import machine_fit as fit

ART = {
    'photo': ('真人摄影','absolute181','摄影','3:4','portrait of an adult traveler in a sunlit cafe, natural light, soft background'),
    'anime': ('二次元','anything3','自然','16:9','anime landscape, seaside railway, white clouds, vibrant summer sky'),
    'wall': ('风景壁纸','sd15','插画','16:9','a quiet lake between pine forests, mountain reflections, sunrise, panoramic composition'),
    'product': ('产品设计','sd15','摄影','1:1','a matte ceramic teapot on a light stone pedestal, product photography, soft studio light'),
    'edit': ('图片修改','sd15','自然','1:1','watercolor painting, gentle light, detailed brushwork'),
    'scale': ('图片放大',None,None,None,None),
}

def local_chat(app):
    keys=[key for key,s in app.specs.items() if key in app.runtimes and s.port and
          s.final_category()==r.CHAT and key not in app._path_issues and
          (s.command or app.library.entries.get(key,{}).get('engine')=='external')]
    return sorted(keys,key=lambda k:(app.runtimes[k].state!='running',app.runtimes[k].adopted))

def chat_plans(recipes,data,entries):
    """Show distinct models; avoid ranking partial GPU offload over a good full fit."""
    installed={v.get('repo') for v in entries.values()}
    options=[]
    for v in recipes:
        if v['kind']!=r.CHAT or v['family']!='日常对话' or v['repo'] in installed:continue
        t=fit.evaluate(v,data)
        if t.level<2:options.append((v,t))
    out=[]
    for name,scale in (('均衡推荐',4),('省资源',.8),('效果优先',14)):
        if not options:break
        def score(pair):
            v,t=pair
            if scale==14:
                return (t.level,not t.full,-min(v['scale'],32),v['size'])
            return (t.level,scale>1 and not t.full,abs(v['scale']-scale),
                    'Q4_K_M' not in v['name'],v['size'])
        v,t=min(options,key=score)
        options=[(m,b) for m,b in options if m['scale']!=v['scale']]
        out.append((name,v,t))
    out.sort(key=lambda row:row[1]['scale'])
    names={3:['省资源','均衡推荐','效果优先'],2:['省资源','均衡推荐'],1:['均衡推荐'],0:[]}
    return [(names[len(out)][i],v,t) for i,(_,v,t) in enumerate(out)]

def hardware(lib,root,personal,profile):
    import accel,engines
    state=fit.resources(lib,accel.read_mode(root),profile,accel.snapshot(root,personal))
    return state,chat_plans(list(engines.RECIPES),state,lib.entries.copy())

def art_report(lib):
    from drawing import assets,catalog
    from toolbox import engine,plugins
    store=assets.Storage.from_library(lib)
    saved=plugins.Profiles(plugins.Catalog(store.home/'modules.json')).records()
    try:roots=engine.candidates(None,store)
    except (ValueError,OSError,RuntimeError):roots={}
    for entry in saved.values():
        if not entry.get('root'):continue
        try:roots.setdefault(engine.locate(entry['root']),None)
        except (OSError,ValueError,RuntimeError):pass
    roots.pop(store.entry.parent,None)
    available={k:store.missing(v) for k,v in catalog.IMAGES.items() if v['graph']=='sd15'}
    return roots,store.ready(),available

def art_choice(scene,available):
    key=ART[scene][1]
    if key is None:return None
    if available.get(key)==0:return key
    # Identical graph and input type, never silently use an incompatible checkpoint.
    from drawing.catalog import IMAGES
    return next((s for s,n in available.items() if n==0 and s in IMAGES and
                 IMAGES[s]['graph']==IMAGES[key]['graph']),key)

def apply_art(page,scene,key,source=None):
    title,_,style,ratio,example=ART[scene]
    if page.busy:return
    page.choose(key)
    page.reference=source
    page.style,page.ratio=style,ratio
    page.seed.set('')
    page.negative.set('blurry, watermark, text')
    page.prompt.delete('1.0','end')
    page.prompt.insert('1.0',example)
    page.notice(title+' · 已配好画幅和参数，改写描述后点生成。')

def status(app):
    result=[]
    for key,rt in list(app.runtimes.items()):
        gate=getattr(rt,'gate',None)
        if rt.adopted and rt.state=='running':label='外部运行'
        elif gate:
            label='正在使用' if gate.active else ('已加载' if gate.ready else '待唤醒')
            if gate.error or gate.recovery.blocked:label='需检查'
        elif rt.state=='running':label='运行中'
        elif rt.state=='error':label='需检查'
        elif key in app.manager.phase:label=app.manager.phase[key]
        else:continue
        result.append((key,rt.spec.ui_name(),label))
    return result

def summary(rows):
    standby=sum(s=='待唤醒' for _,_,s in rows)
    external=sum(s=='外部运行' for _,_,s in rows)
    errors=sum(s=='需检查' for _,_,s in rows)
    if not rows:return '暂无模型或桥接服务运行'
    return '   ·   '.join(v for v in (
        f'运行中 {len(rows)-standby-external-errors}',f'待唤醒 {standby}',f'外部 {external}',
        f'需检查 {errors}' if errors else '') if v)

