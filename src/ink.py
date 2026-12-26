"""林枢 · 松间 | Canvas icon kit and interaction primitives."""
import tkinter as tk
from ui_lifetime import Photo
import tkinter.font as tf
from functools import lru_cache
from PIL import Image,ImageDraw,ImageTk,ImageChops

from themes import palette as P, mix
from motion import Wheel
CJK='Microsoft YaHei UI'
UI='Segoe UI'
SB='Segoe UI Semibold'
MONO='Consolas'

def badge_image(n=256,col='#71e5bc'):
    a=Image.new('RGBA',(n,n))
    d=ImageDraw.Draw(a)
    def poly(points,c):
        d.polygon([(round(x*n/40),round(y*n/40)) for x,y in points],fill=c)
    poly([(20,1),(32,21),(25,18),(20,10),(11,26),(5,26)],mix(col,'#ffffff',.22))
    poly([(20,15),(33,36),(27,36),(20,25),(14,36),(8,36)],col)
    poly([(29,11),(39,30),(33,30),(26,16)],mix(col,'#000000',.27))
    poly([(11,9),(14,14),(5,30),(0,30)],mix(col,'#000000',.11))
    return a

@lru_cache(240)
def mark(name,col,pixels):
    s=5
    n=pixels*s
    a=Image.new('RGBA',(n,n))
    d=ImageDraw.Draw(a)
    k=n/24
    pen=round(k*1.8)
    def pts(xs):return [round(x*k) for x in xs]
    def line(*xs):
        d.line(pts(xs),fill=col,width=pen,joint='curve')
        for x,y in [xs[:2],xs[-2:]]:
            d.ellipse(pts([x-.83,y-.83,x+.83,y+.83]),col)
    def box(x,y,b,c,r=1.7,solid=False):
        d.rounded_rectangle(pts((x,y,b,c)),round(r*k),outline=col,width=pen,fill=col if solid else None)
    def ring(x,y,r):d.ellipse(pts([x-r,y-r,x+r,y+r]),outline=col,width=pen)
    def poly(*xs):d.polygon(pts(xs),fill=col)
    if name=='logo':a=badge_image(n,col)
    elif name=='sun':
        ring(12,12,5)
        for dx,dy in ((1,0),(.707,.707),(0,1),(-.707,.707),(-1,0),(-.707,-.707),(0,-1),(.707,-.707)):
            line(12+dx*8,12+dy*8,12+dx*10.5,12+dy*10.5)
    elif name=='moon':
        d.ellipse(pts((2,2,22,22)),fill=col)
        d.ellipse(pts((8,-2,26,16)),fill=(0,0,0,0))
    elif name=='palette':
        line(15,21,11,21,7,20,4,17,2,13,2,10,4,6,7,3,12,2,17,3,20,6,22,10,21,13,19,14,15,14,14,16,16,19,15,21)
        for x,y in ((7,13),(8,8),(13,6),(17,9)):
            d.ellipse(pts([x-1.4,y-1.4,x+1.4,y+1.4]),fill=col)
    elif name=='help':
        ring(12,12,10)
        line(9,9,10,7.5,12,7,14,7.5,15,9,15,10,14,11.5,12,12.8,12,14)
        d.ellipse(pts((10.9,16,13.1,18.2)),fill=col)
    elif name=='book':
        line(12,6,8,4,2,4,2,18,8,18,12,20,16,18,22,18,22,4,16,4,12,6,12,20)
    elif name=='next':
        line(4,12,20,12);line(14,6,20,12,14,18)
    elif name=='grid':
        for x in (3,14):
            for y in (3,14):box(x,y,x+7,y+7,1.4)
    elif name=='list':
        for y in (5,12,19):line(3,y,5,y);line(9,y,21,y)
    elif name=='pulse':line(2,12,7,12,10,4,14,20,17,12,22,12)
    elif name=='adapter':
        line(3,7,21,7,16,2);line(21,17,3,17,8,22)
    elif name=='tools':
        box(3,3,21,10,2);box(3,14,21,21,2);line(6,6.5,8,6.5);line(6,17.5,8,17.5)
    elif name=='tree':
        line(4,4,4,16,19,16);line(14,11,19,16,14,21)
    elif name=='folder':line(2,7,2,5,3,4,9,4,12,7,21,7,22,8,22,19,21,20,3,20,2,19,2,7);line(2,10,21,10)
    elif name=='settings':
        ring(12,12,4)
        line(10,2,14,2,15,5,17,6,20,6,22,10,20,12,20,13,22,15,20,19,17,18,15,19,14,22,10,22,9,19,7,18,4,19,2,15,4,13,4,11,2,9,4,5,7,6,9,5,10,2)
    elif name=='edit':
        for y,x in [(5,8),(12,16),(19,9)]:
            line(3,y,x-2,y);ring(x,y,2.4);line(x+2,y,21,y)
    elif name=='chip':
        box(5,5,19,19,2);box(9,9,15,15,1)
        for x in [9,15]:line(x,2,x,4);line(x,20,x,22);line(2,x,4,x);line(20,x,22,x)
    elif name=='ram':
        box(2,5,22,17,2)
        for x in (6,10,14,18):line(x,9,x,13);line(x,17,x,19)
    elif name=='gpu':
        box(2,5,22,18,2);ring(9,11.5,3.3);line(16,10,18,10);line(16,13,18,13);line(6,20,14,20)
    elif name=='log':box(2,4,22,20);line(6,9,9,12,6,15);line(13,15,17,15)
    elif name=='search':ring(10.5,10.5,7.5);line(16,16,21,21)
    elif name=='stack':
        line(2,7,12,2,22,7,12,12,2,7);line(2,12,12,17,22,12);line(2,17,12,22,22,17)
    elif name=='rank':line(4,4,4,20,20,20);line(8,6,20,6);line(8,11,16,11);line(8,16,12,16)
    elif name=='wave':
        for x,h in [(2.5,2),(7,6),(12,10),(17,5),(21.5,2)]:line(x,12-h,x,12+h)
    elif name=='mic':box(8,2,16,14,4);d.arc(pts((4,2,20,18)),0,180,col,pen);line(12,18,12,22)
    elif name=='chat':line(3,6,6,3,18,3,21,6,21,15,18,18,10,18,4,22,4,17,3,15,3,6);line(8,9,16,9);line(8,13,13,13)
    elif name=='photo':box(2,3,22,21);ring(16,8,2);line(3,17,9,11,18,20)
    elif name=='shield':line(12,2,20,5,20,12,18,17,12,22,6,17,4,12,4,5,12,2);line(8.5,11.5,11,14,16,9)
    elif name=='link':
        d.arc(pts((1,9,15,23)),55,255,col,pen);d.arc(pts((9,1,23,15)),235,435,col,pen);line(8,16,16,8)
    elif name=='cube':
        line(12,2,21,7,21,17,12,22,3,17,3,7,12,2);line(3,7,12,12,21,7);line(12,12,12,22)
    elif name=='play':poly(6,3,21,12,6,21)
    elif name=='start':line(5,3,20,12,5,21,5,3)
    elif name=='stop':box(5,5,19,19,2,True)
    elif name=='stopall':box(4,4,20,20,2)
    elif name=='restart':d.arc(pts((3,3,21,21)),-78,220,col,pen);line(3,4,3,10,9,10)
    elif name=='plus':line(12,4,12,20);line(4,12,20,12)
    elif name=='close':line(6,6,18,18);line(6,18,18,6)
    elif name=='back':line(10,5,3,12,10,19);line(3,12,21,12)
    elif name=='display':box(2,3,22,17,2);line(12,17,12,21);line(7,21,17,21)
    elif name=='file':
        line(14,2,5,2,5,22,19,22,19,7,14,2,14,7,19,7)
        line(9,12,15,12);line(9,16,14,16)
    elif name=='up':line(6,15,12,9,18,15)
    elif name=='download':line(12,3,12,14,7,9);line(12,14,17,9);line(3,15,3,20,21,20,21,15)
    elif name=='down':line(6,9,12,15,18,9)
    elif name=='copy':box(8,8,21,21,2);line(5,16,4,16,3,15,3,4,4,3,15,3,16,4,16,5)
    elif name=='fold':box(2,4,22,20,2);line(9,4,9,20)
    elif name=='check':line(4,12,10,18,20,6)
    return a.resize((pixels,pixels),Image.Resampling.LANCZOS)

@lru_cache(240)
def glyph(name,color,n):return Photo(mark(name,color,n))
@lru_cache(128)
def corners(r,bg,edge):
    """Only the rounded corners need antialiasing, not an entire 4K panel."""
    n=r+2
    tile=Image.new('RGBA',(6*n,6*n))
    ImageDraw.Draw(tile).rounded_rectangle((0,0,6*n-1,6*n-1),3*r,fill=bg,outline=edge,width=3 if edge else 0)
    tile=tile.resize((2*n,2*n),Image.Resampling.LANCZOS)
    return tuple(tile.crop((x,y,x+n,y+n)) for y in (0,n) for x in (0,n))

@lru_cache(160)
def patch(w,h,r,bg,edge):
    s=3
    a=Image.new('RGBA',(w*s,h*s))
    ImageDraw.Draw(a).rounded_rectangle((0,0,w*s-1,h*s-1),r*s,fill=bg,outline=edge,width=s if edge else 0)
    return a.resize((w,h),Image.Resampling.LANCZOS)
@lru_cache(140)
def panel(w,h,r,bg,edge):
    return Photo(patch(w,h,r,bg,edge))
@lru_cache(90)
def font(face,size,bold):
    return tf.Font(family=face,size=-size,weight='bold' if bold else 'normal')
def measure(f,t):
    if not hasattr(f,'sizes'):f.sizes={}
    if len(f.sizes)>1200:f.sizes.clear()
    if t not in f.sizes:f.sizes[t]=f.measure(t)
    return f.sizes[t]

class Surface(tk.Canvas):
    _labels=None
    def __init__(self,app,bg,paint):
        super().__init__(app,bg=bg,borderwidth=0,highlightthickness=0,takefocus=False)
        self.app=app
        self.paint=paint
        self.targets=[]
        self.active=None
        self.pending=None
        self.refs=[]
        self.bind('<Configure>',self.schedule)
        self.bind('<Map>',self.schedule)
        self.bind('<Motion>',self.motion)
        self.bind('<Leave>',self.leave)
        self.bind('<Button-1>',self.down)
        self.bind('<ButtonRelease-1>',self.up)
        self.bind('<B1-Motion>',self.drag)
        self.bind('<MouseWheel>',self.wheel)
        self.pressed=None
        self.offset=0
        self.limit=0
        self.unit=80
        self._wheel=Wheel(self,self._pan)
        self._track=None
        self._range=(0,0)
        self.bind('<Configure>',self._wheel.reset,add='+')
    def wheel(self,e):
        if not self.limit or self.pressed is not None:return
        self.leave()
        self._wheel.push(-e.delta*self.unit/120.,-self.offset,self.limit-self.offset)
        return 'break'

    def extent(self,total,buffer=None):
        """Keep a bounded runway of ready-to-move rows, or the whole settings sheet."""
        self.limit=max(0,total-self.h)
        self.offset=min(self.offset,self.limit)
        pad=total if buffer is None else buffer
        self._range=(max(0,self.offset-pad),min(self.limit,self.offset+pad))
        return -pad,self.h+pad

    def scrollbar(self,width,hit_width,min_height,inset=0):
        if not self.limit:return
        size=max(min_height,self.h*self.h//(self.h+self.limit))
        y=(self.h-size)*self.offset//self.limit
        self.thumb=(y,size)
        color=P.SCROLL_HOVER if self.active=='scroll' else P.SCROLL
        self._track=Surface.pic(self,self.w-width-inset,y,panel(width,size,2,color,None),'nw')
        self.hit(self.w-hit_width,0,hit_width,self.h,'scroll',lambda:None)

    def _pan(self,delta):
        """Translate the retained scene, thumb and hit rectangles in one UI tick."""
        old=self.offset
        self.offset=max(0,min(self.limit,self.offset+delta))
        dy=old-self.offset
        if not dy:return False
        if self._track is None or not self._range[0]<=self.offset<=self._range[1]:
            self.draw()
        else:
            self.move('all',0,dy)
            self.move(self._backdrop,0,-dy)
            ty,size=self.thumb
            y=(self.h-size)*self.offset//self.limit
            self.move(self._track,0,y-ty-dy)
            self.thumb=(y,size)
            self.targets=[(x,t+dy,r,b+dy,k,fn,tip) if k!='scroll' else (x,t,r,b,k,fn,tip)
                          for x,t,r,b,k,fn,tip in self.targets]
        return 0<self.offset<self.limit

    def scroll(self,n):
        self._wheel.reset()
        n=max(0,min(self.limit,n))
        if self.offset!=n:
            self.leave()
            self._pan(n-self.offset)
    def schedule(self,*_):
        if self.pending is None and self.winfo_exists():self.pending=self.after(12,self._flush)
    def _flush(self):
        self.pending=None
        self.draw()
    def destroy(self):
        self._wheel.reset()
        if self.pending is not None:
            self.after_cancel(self.pending)
            self.pending=None
        super().destroy()
    def draw(self):
        if self.pending is not None:self.after_cancel(self.pending)
        self.pending=None
        if self.winfo_width()<5 or not self.winfo_ismapped():return
        self.delete('all')
        self.refs=[]
        self.targets=[]
        self.w,self.h=self.winfo_width(),self.winfo_height()
        # Paint the full viewport after a page switch, even below the last canvas item.
        self._track=None
        self._backdrop=self.create_rectangle(0,0,self.w,self.h,width=0,fill=self.cget('bg'))
        self.paint(self)
    def hit(self,x,y,w,h,key,fn,tip=''):
        self.targets.append((x,y,x+w,y+h,key,fn,tip))
    def under(self,e):
        return next((t for t in reversed(self.targets) if t[0]<=e.x<t[2] and t[1]<=e.y<t[3]),None)
    def down(self,e):
        self._wheel.reset()
        self.focus_set()
        self.app.hide_hint()
        t=self.under(e)
        self.pressed=t[4] if t else None
        if self.pressed=='scroll':
            start,length=self.thumb
            self.grip=(e.y-start) if start<=e.y<start+length else length//2
            self.drag(e)
    def drag(self,e):
        if self.pressed=='scroll':
            self.scroll(round((e.y-self.grip)*self.limit/max(1,self.h-self.thumb[1])))
    def up(self,e):
        t=self.under(e)
        key=self.pressed
        self.pressed=None
        if t and key==t[4] and t[5]:
            self.app.hide_hint()
            t[5]()
    def leave(self,*_):
        self.app.hide_hint()
        if self.active is not None:
            self.active=None
            self.configure(cursor='')
            self.schedule()
    def motion(self,e):
        if self._wheel.timer is not None:return
        t=self.under(e)
        key=t[4] if t else None
        if key==self.active:return
        self.active=key
        self.configure(cursor='hand2' if t and t[5] else '')
        self.app.hide_hint()
        if t and t[6]:self.app.hint(t[6],e.x_root,e.y_root)
        self.schedule()
    def pic(self,x,y,img,anchor='center'):
        self.refs.append(img)
        return self.create_image(int(x),int(y),image=img,anchor=anchor)
    def icon(self,x,y,name,col=None,n=18):self.pic(x,y,glyph(name,col or P.SUB,n))
    def rect(self,x,y,w,h,r,bg,edge=None):
        if w<=0 or h<=0:return
        if r==0:self.create_rectangle(x,y,x+w,y+h,width=0,fill=bg)
        else:self.pic(x,y,panel(int(w),int(h),int(r),bg,edge),'nw')
    def label(self,x,y,t,size=13,col=None,bold=False,anchor='w',face=CJK,limit=None):
        if col is None:col=P.MAIN
        f=font(face,size,bold)
        t=str(t)
        if limit is not None and measure(f,t)>limit:
            while t and measure(f,t+'…')>limit:t=t[:-1]
            t+='…'
        item=self.create_text(int(x),int(y),text=t,font=f,fill=col,anchor=anchor)
        if self._labels is not None:self._labels.append((item,t,col))
        return measure(f,t)
    def button(self,x,y,w,h,key,fn,icon,title='',tip='',bg=None,hover=None,col=None,edge=None,n=17,sz=13,bold=False):
        if hover is None:hover=P.HOVER
        if col is None:col=P.SUB
        hot=key==self.active
        if hot or bg:self.rect(x,y,w,h,8,hover if hot else bg,edge)
        self.hit(x,y,w,h,key,fn,tip)
        if hot and col in (P.SUB,P.DIM):col=P.MAIN
        tx=measure(font(CJK,sz,bold),title)
        mid=x+w/2
        if icon:self.icon(mid-(tx+7)/2 if title else mid,y+h/2,icon,col,n)
        if title:self.label(mid+((n+7)/2 if icon else 0),y+h/2,title,sz,col,bold,'center')


class Sheet(Surface):
    """One opaque image for decoration, native text above. Windows no longer
    alpha-composites every corner, icon and badge separately on every frame.
    No screenshots: the source is always our own paint commands.
    """
    _photo=None
    _fade=None
    _image=None
    _origin=0
    _dirty=False

    def schedule(self,*events):
        if self._fade and not events:
            # A hover or monitor update must not cut short an active transition.
            self._dirty=True
        else:
            super().schedule(*events)

    def extent(self,total,buffer=None):
        bounds=super().extent(total,buffer)
        start,stop=self._range
        self._origin=start
        self._image=Image.new('RGB',(self.w,stop-start+self.h),self.cget('bg'))
        self._brush=ImageDraw.Draw(self._image)
        return bounds

    def _local(self,x,y):
        if self._image is None:self.extent(self.h)
        return int(x),int(y)+self.offset-self._origin

    def pic(self,x,y,img,anchor='center'):
        x,y=self._local(x,y)
        if anchor=='center':
            x-=img.width//2
            y-=img.height//2
        self._image.paste(img,(x,y),img)

    def icon(self,x,y,name,col=None,n=18):
        self.pic(x,y,mark(name,col or P.SUB,n))

    def rect(self,x,y,w,h,r,bg,edge=None):
        w,h,r=int(w),int(h),int(r)
        if w<=0 or h<=0:return
        x,y=self._local(x,y)
        n=r+2
        if r==0:
            self._brush.rectangle((x,y,x+w-1,y+h-1),fill=bg)
        elif min(w,h)<=2*n:
            tile=patch(w,h,r,bg,edge)
            self._image.paste(tile,(x,y),tile)
        else:
            l,t=x+n,y+n
            a,b=x+w-1,y+h-1
            u,v=x+w-n,y+h-n
            self._brush.rectangle((x,t,a,v-1),fill=bg)
            self._brush.rectangle((l,y,u-1,b),fill=bg)
            if edge:
                for line in ((l,y,u-1,y),(l,b,u-1,b),(x,t,x,v-1),(a,t,a,v-1)):
                    self._brush.line(line,fill=edge)
            for pos,part in zip(((x,y),(u,y),(x,v),(u,v)),corners(r,bg,edge)):
                self._image.paste(part,pos,part)

    def draw(self,fade=False):
        if not self.winfo_ismapped() or self.winfo_width()<5:
            self.pending=None
            return
        old=self._image
        old_labels=self._labels
        old_origin=self._origin
        interrupted=self._fade is not None
        old_y=old_origin-self.offset
        if fade and self._fade:
            # Retarget from the displayed colors, not the last click's destination.
            old=self._visible
            old_origin=self.offset
            old_y=self.coords(self._layer)[1]
        self._dirty=False
        self._image=None
        self._labels=[]
        self._fade=None
        self._visible=None
        super().draw()
        if self._image is None:
            self._origin=self.offset
            self._image=Image.new('RGB',(self.w,self.h),self.cget('bg'))
        self._brush=None
        if fade and old is not None and old.width==self.w and old.height>=self.h:
            y=self.offset-old_origin
            src=old.crop((0,y,self.w,y+self.h))
            y=self.offset-self._origin
            dest=self._image.crop((0,y,self.w,y+self.h))
            labels=[(i,prev[2],new[2]) for i,(prev,new) in enumerate(zip(old_labels,self._labels))
                    if prev[1]==new[1] and prev[2]!=new[2]]
            self._fade=(src,dest,labels)
            self._visible=src
            self._layer=self.create_image(0,old_y,image=self._photo,anchor='nw')
            self._ink(0.)
        else:
            # For a hover, update only the changed button, not the whole sheet.
            if not interrupted and old is not None and old.size==self._image.size:
                box=ImageChops.difference(self._image,old).getbbox()
                if box:
                    tile=Photo(self._image.crop(box))
                    self.tk.call(str(self._photo),'copy',str(tile),'-to',box[0],box[1])
            else:
                self._photo=Photo(self._image)
            self._layer=self.create_image(0,self._origin-self.offset,image=self._photo,anchor='nw')
        self.tag_raise(self._layer,self._backdrop)

    def _ink(self,t):
        for index,first,last in self._fade[2]:
            item,label,_=self._labels[index]
            col=last if t>=1 else mix(first,last,t)
            self.itemconfigure(item,fill=col)
            self._labels[index]=(item,label,col)

    def blend(self,t):
        if not self._fade:return
        src,dest,_=self._fade
        self._ink(t)
        if t>=1:
            self._fade=None
            self._visible=None
            img=self._image
            y=self._origin-self.offset
            if self._dirty:self.schedule()
        else:
            img=self._visible=Image.blend(src,dest,t)
            y=0
        self.coords(self._layer,0,y)
        if img.size==(self._photo.width(),self._photo.height()):
            self._photo.paste(img)
        else:
            photo=Photo(img)
            self.itemconfigure(self._layer,image=photo)
            self._photo=photo

    def _pan(self,delta):
        if self._fade:self.blend(1)
        return super()._pan(delta)

