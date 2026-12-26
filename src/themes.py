"""Linshu appearance data. Preferences are separate from model and AstrBot settings."""
from dataclasses import dataclass
from types import SimpleNamespace
import json
import os
from pathlib import Path
import tempfile
from functools import lru_cache

from PIL import Image,ImageOps,ImageColor

DEFAULT='pine'

@dataclass(frozen=True)
class Theme:
    label:str
    light:bool
    base:str
    side:str
    panel:str
    line:str
    main:str
    sub:str
    dim:str
    accent:str
    sky:tuple

# Landscape stops represent foreground trees, middle slopes, haze, sky and sunlight.
THEMES={
    'mist':Theme('晨雾青',True,'#f1f7f5','#fbfefd','#ffffff','#d5e5df','#142f2b','#445e59','#526e68','#066951',
                 ('#15564d','#398879','#79c2ae','#bce9d6','#e0f7e3','#fffee2')),
    'sky':Theme('晴空蓝',True,'#f1f6fc','#fbfdff','#ffffff','#d6e2f0','#142941','#465e77','#546b84','#185db3',
                ('#184b83','#377dc3','#77bced','#addffb','#deefff','#ffffe5')),
    'sakura':Theme('樱花粉',True,'#fcf3f6','#fffafb','#ffffff','#eedbe3','#422334','#735065','#80596d','#a52d64',
                   ('#683c68','#b36489','#e9a2af','#ffcdd0','#ffe4cf','#fffef1')),
    'sand':Theme('暖砂杏',True,'#f9f5ec','#fffdf6','#fffefa','#e6ddca','#3e3021','#685441','#77634c','#924715',
                 ('#684022','#ab6738','#e1a254','#ffd79a','#ffe7bb','#ffffe4')),
    'pine':Theme('松间绿',False,'#101418','#14191e','#1a2026','#2a3239','#edf3f4','#adc0c7','#94a8b1','#71e5bc',
                 ('#051718','#143334','#225756','#49988a','#9ae1ca','#f3ffe8')),
    'ocean':Theme('深海蓝',False,'#0c1524','#101b2d','#152339','#283e58','#eaf4ff','#afc5dc','#96afca','#73caff',
                  ('#050e20','#0e2443','#164a7d','#338abe','#87dcec','#e8fffd')),
    'nebula':Theme('星云紫',False,'#161325','#1d1930','#241e3b','#3a3354','#f6f2ff','#c6bfde','#aea1ca','#c8abff',
                   ('#0e0b26','#231944','#433179','#8468bf','#e7a9ed','#fff2ec')),
    'ember':Theme('落日橙',False,'#1f1416','#261a1b','#302022','#4a3233','#fff4ea','#dcc1b6','#c5a69c','#ffb17b',
                  ('#1d101b','#391f2b','#753742','#cc6753','#ffb365','#fff3b9')),
}
# Each accent has its own daylight and night values to preserve label contrast.
ACCENTS={
    'jade':('翡翠绿','#066951','#70e5b5'),
    'cyan':('湖水青','#006379','#68dfec'),
    'blue':('蔚蓝','#185ab0','#83baff'),
    'violet':('鸢尾紫','#6041b2','#bdabff'),
    'rose':('玫瑰粉','#a12967','#ff9dcb'),
    'coral':('珊瑚红','#ac3437','#ffa69f'),
    'orange':('橘子橙','#9d420b','#ffad6f'),
    'gold':('琥珀金','#795206','#f2cf68'),
}

def mix(a,b,t):
    a,b=ImageColor.getrgb(a),ImageColor.getrgb(b)
    return '#%02x%02x%02x'%tuple(round(x+(y-x)*t) for x,y in zip(a,b))

def accent_color(key,light):
    return ACCENTS[key][1 if light else 2]

def scheme(key,accent='auto'):
    s=THEMES[key]
    light=s.light
    fg=s.accent if accent=='auto' else accent_color(accent,light)
    p=SimpleNamespace(key=key,accent_key=accent,label=s.label,light=light,mode='light' if light else 'dark',
        BASE=s.base,SIDE=s.side,PANEL=s.panel,LINE=s.line,MAIN=s.main,SUB=s.sub,DIM=s.dim,
        ACCENT=fg,INK='#ffffff' if light else '#111523',
        BLUE='#215cad' if light else '#8cc5ff',LILAC='#6945ad' if light else '#c2afff',
        SUN='#895000' if light else '#f6c27d',CYAN='#006777' if light else '#78dce8',
        RED='#ac2a40' if light else '#ff9ba8',GREEN='#04694d' if light else '#70e5b5',
        PINK='#a42b60' if light else '#ffa1bb',ORANGE='#99440d' if light else '#f8b47e')
    p.FIELD=mix(s.base,s.panel,.46 if light else .18)
    p.HOVER=mix(s.panel,s.main,.065)
    p.EDGE=mix(s.panel,s.main,.18)
    p.TINT=mix(s.panel,fg,.105 if light else .145)
    p.TINT_HOVER=mix(s.panel,fg,.18 if light else .23)
    p.ACCENT_EDGE=mix(s.panel,fg,.39)
    p.ACTIVE=mix(fg,'#000000' if light else '#ffffff',.15)
    p.TOGGLE=mix(s.panel,s.main,.4)
    p.SCROLL=mix(s.base,s.main,.27)
    p.SCROLL_HOVER=mix(s.base,s.main,.47)
    p.SELECT=fg if light else mix(s.panel,fg,.35)
    p.HERO=mix(s.panel,s.accent,.08 if light else .06)
    p.HERO_LINE=mix(p.HERO,p.SUB,.29)
    p.LOG=mix(s.base,s.panel,.51)
    p.TIP=mix(s.panel,s.main,.1)
    p.NEUTRAL=mix(s.panel,s.main,.06)
    for name in ['BLUE','LILAC','SUN','CYAN','RED','GREEN','PINK','ORANGE']:
        color=getattr(p,name)
        setattr(p,name+'_BG',mix(s.panel,color,.09 if light else .13))
        setattr(p,name+'_HOVER',mix(s.panel,color,.16 if light else .22))
        setattr(p,name+'_EDGE',mix(s.panel,color,.38))
    if key=='pine' and accent=='auto':
        p.TINT='#193b35'
        p.TINT_HOVER='#295449'
        p.INK='#0b2822'
        p.HOVER='#232c33'
        p.HERO_LINE='#36514f'
    return p

# One UI thread, one Tk root. Readers share this object, not copied colors.
palette=scheme(DEFAULT)
def activate(key,accent):
    palette.__dict__.update(vars(scheme(key,accent)))
    return palette

def read(path):
    try:
        data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
        k=data.get('theme')
        a=data.get('accent')
        if k not in THEMES:k=DEFAULT
        if a not in ACCENTS:a='auto'
        return k,a
    except (OSError,ValueError,TypeError,AttributeError):
        return DEFAULT,'auto'

def save(path,key,accent):
    if key not in THEMES or (accent!='auto' and accent not in ACCENTS):
        raise ValueError('未知的外观设置')
    path=Path(path)
    raw=path.read_bytes() if path.exists() else None
    obj=json.loads(raw.decode('utf-8-sig')) if raw is not None else {}
    if not isinstance(obj,dict):raise ValueError('外观文件不是 JSON 对象')
    obj.update(theme=key,accent=accent)
    obj.setdefault('version',1)
    new=json.dumps(obj,ensure_ascii=False,indent=2).encode('utf8')
    if raw==new:return
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.linshu-ui-',delete=False) as fp:
            tmp=Path(fp.name)
            fp.write(new)
            fp.flush()
            os.fsync(fp.fileno())
        if (path.read_bytes() if path.exists() else None)!=raw:raise OSError('外观偏好已由其他程序修改')
        os.replace(tmp,path)
    finally:
        if tmp:tmp.unlink(missing_ok=True)

@lru_cache(8)
def gradient(key):
    stops=(0,40,76,121,191,241)
    ramp=[]
    for i in range(256):
        j=next((index for index,stop in enumerate(stops) if stop>=i),len(stops)-1)
        j=max(1,j)
        t=min(1,(i-stops[j-1])/(stops[j]-stops[j-1]))
        ramp.append(ImageColor.getrgb(mix(THEMES[key].sky[j-1],THEMES[key].sky[j],t)))
    return [value[channel] for channel in range(3) for value in ramp]

def landscape(img,key,preview=False):
    if key==DEFAULT:return img
    theme=THEMES[key]
    gray=img.convert('L')
    table=gradient(key)
    result=Image.merge('RGB',tuple(gray.point(table[n:n+256]) for n in (0,256,512)))
    if theme.light:
        if preview:
            # Lift the sky while retaining the foreground silhouettes.
            haze=Image.linear_gradient('L').resize(img.size).point(lambda x:max(0,125-x))
            result=Image.composite(Image.new('RGB',img.size,theme.base),result,haze)
        else:
            w,h=img.size
            fade=Image.new('L',(w,1))
            fade.putdata([int(255*min(1,max(0,(x/w-.54)/.235))**1.45) for x in range(w)])
            result=Image.composite(result,Image.new('RGB',img.size,scheme(key).HERO),fade.resize(img.size))
    return result

def preview(source,key,width,height):
    img=ImageOps.fit(source,(width,height),method=Image.Resampling.LANCZOS,centering=(.55,.42))
    img=landscape(img,key,True)
    return img

