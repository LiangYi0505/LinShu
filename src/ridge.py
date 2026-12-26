"""Layered terrain backdrop, authored in logical panel coordinates. Build-time only."""
import numpy as np, math, random
from PIL import Image,ImageDraw,ImageFilter
random.seed(25)
rng=np.random.default_rng(104)
r=random.uniform
W,H,S=1120,158,3
w,h=W*S,H*S
y,x=np.mgrid[:h,:w].astype('f')/S
def rgb(col):return np.array(list(bytes.fromhex(col)),np.float32)
def blend(a,b,v):
    v=np.clip(v,0,1)[...,None]
    return a*(1-v)+b*v
def haze(ux,uy,dx,dy):
    return np.exp(-((x-ux)/dx)**2-((y-uy)/dy)**2)
def noise(dx,dy):
    return np.asarray(Image.fromarray(rng.standard_normal((max(2,int(H/dy)),max(2,int(W/dx)))).astype('f')).resize((w,h),Image.Resampling.BICUBIC))
def texture():
    return noise(55,6)*.5+noise(23,2)*.29+noise(8,1)*.12+noise(2,.45)*.05
def img(a):return Image.fromarray(a.clip(0,255).astype('uint8'))
def arr(i):return np.asarray(i,dtype='f')
a=blend(rgb("102934"),rgb("40918a"),y/115)
a=blend(a,rgb('95efcc'),haze(873,80,185,67)*.88)
a=blend(a,rgb('ffffcf'),haze(874,45,54,49)*.32)
i=img(a)
d=ImageDraw.Draw(i,'RGBA')
for n in range(120):
    cx,cy=r(435,1120)*S,r(0,86)*S
    s=r(.15,.77)*S
    d.ellipse((cx-s,cy-s,cx+s,cy+s),(199,255,234,random.randint(50,180)))
d.ellipse(tuple(j*S for j in (854,22,894,62)),fill='#f3ffe4')
a=arr(i)
a=blend(a,rgb("b8f7d8"),np.maximum(texture()+.3,0)*haze(900,57,270,19)*.35)
def pine(draw,x,y,ht,col):
    if ht<1:return
    wt=r(.09,.18)*ht
    draw.line((x,y,x,y-ht),col,max(1,int(ht*.017)))
    for side in [-1,1]:
        path=[(x,y-ht)]
        levels=int(min(36,ht*.6+4))
        for j in range(1,levels):
            q=j/levels
            yy=y-ht+ht*q*.89
            dx=side*wt*(.05+q**.84)*r(.53,1.19)
            path.extend([(x+dx*.42,yy-ht*.06),(x+dx*.85,yy-ht*.017),(x+dx,yy),(x+dx*.51,yy-ht*.008),(x+dx*.69,yy+ht*.021),(x+dx*.15,yy-ht*.005)])
        path.append((x,y-ht*.1))
        draw.polygon(path,fill=col)
def layer(points,c,rough,base,trees=0,fog=0):
    global a
    i=img(a);d=ImageDraw.Draw(i)
    xx=np.arange(w)/S
    yy=np.interp(xx,*zip(*points))
    for size in [33,14,6,2.8,1.2,.45]:
        steps=np.arange(0,W+size,size)
        yy+=np.interp(xx,steps,rng.normal(0,rough*(size/17)**.66,size=len(steps)))
    poly=[(k,v*S) for k,v in enumerate(yy)]
    d.polygon(poly+[(w,h),(0,h)],fill='#'+c)
    if trees:
        k=0
        while k<w:
            ht=r(.2,1.16)*trees*S
            pine(d,k,(yy[k]+1)*S+ht*.12,ht,'#'+c)
            k+=max(1,int(ht*r(.05,.14)))
    a=arr(i)
    if fog:
        t=texture()
        a=blend(a,rgb('93e9cf'),fog*np.exp(-((y-base-t*6)/13)**2)*(.68+.22*t))
layer([(0,30),(600,60),(688,38),(737,63),(812,45),(874,78),(923,56),(995,31),(1120,56)],'4a988f',2.5,79,0,.62)
layer([(0,55),(549,83),(625,62),(665,72),(731,43),(770,59),(803,72),(866,91),(960,57),(1020,75),(1120,29)],'347d78',2.8,92,0,.66)
layer([(0,65),(642,46),(707,78),(758,68),(802,87),(886,108),(950,78),(1020,58),(1120,7)],'205c5c',1.65,104,3,.65)
layer([(0,42),(622,82),(676,61),(738,89),(788,100),(838,108),(919,118),(1040,68),(1120,44)],'14484a',1.4,113,7,.46)
layer([(0,68),(602,79),(705,96),(792,117),(881,127),(979,98),(1120,67)],'103437',1.2,122,12,.42)
lake=122*S
v=a[lake:lake-(h-lake):-1].copy()
v=blend(v,rgb("42928a"),.52+.13*texture()[lake:])
v=blend(v,rgb('c6fbd7'),np.exp(-((x[lake:]-874)/14)**2)*(.46+noise(9,.5)[lake:]*.5))
a[lake:]=v
i=img(a);d=ImageDraw.Draw(i)
for j in range(280):
    cx,cy=r(725,1050),r(123,157)
    d.line((cx*S,cy*S,(cx+r(1,16))*S,cy*S),fill=random.choice(['#367c76','#34726d','#65aea0']),width=random.choice([1,2]))
for cx,cy,size in [(806,35,4),(820,31,3),(817,41,2.4),(833,37,1.8),(794,42,2)]:
    d.line([((cx+dx*size)*S,(cy+dy*size)*S) for dx,dy in [(-1,-.44),(-.33,-.25),(0,.14),(.26,-.35),(.85,-.83)]],fill='#163c43',width=3)
a=arr(i)
layer([(0,68),(545,89),(631,109),(702,111),(781,129),(817,134),(875,169),(914,141),(946,134),(1011,114),(1120,84)],'0d3033',.58,0,19)
layer([(0,89),(560,126),(645,116),(706,118),(782,145),(834,161),(940,166),(998,143),(1080,108),(1120,102)],'081f24',1.05,0,34)
i=img(a);d=ImageDraw.Draw(i)
for k in range(49):
    xx=r(990,1140)
    pine(d,xx*S,(158-(xx-990)*.2)*S,(xx-990)*S*r(.25,.78)+20*S,'#071b1f')
for xx,yy,ht in [(1076,133,112),(1030,151,81),(1055,138,69),(639,145,98),(700,157,59),(665,143,66),(682,149,82),(731,154,42)]:
    pine(d,xx*S,yy*S,ht*S,'#071b1f')
a=arr(i)
bg=blend(rgb('182b2e'),rgb('122126'),y/H)
bg=blend(bg,rgb('154440'),haze(320,0,355,145)*.38)
a=blend(bg,a,1/(1+np.exp(-(x-636)/44)))
a+=rng.normal(0,1.8,(h,w,1))
img(a).save('ridge.png')
img(a).resize((1120,158),Image.Resampling.LANCZOS).save('ridge_test.png')
