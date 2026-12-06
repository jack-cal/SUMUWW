"""Cached antialiased native Tk artwork, without extra runtime packages."""
import math
import struct
import zlib
import tkinter as tk
from functools import lru_cache

def _rgb(value):return tuple(int(value[i:i+2],16) for i in (1,3,5))

def _png(size,pixel):
    raw=bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):raw.extend(pixel(x+.5,y+.5))
    return _encode(size,raw)

def _encode(size,raw,channels=4):
    def chunk(kind,data):return struct.pack('!I',len(data))+kind+data+struct.pack('!I',zlib.crc32(kind+data)&0xffffffff)
    png=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',size,size,8,6 if channels==4 else 2,0,0,0))+chunk(b'IDAT',zlib.compress(bytes(raw)))+chunk(b'IEND',b'')
    return png

def _image(master,size,pixel):
    return tk.PhotoImage(master=master,data=_png(size,pixel),format='png')

@lru_cache(maxsize=64)
def _rounded_png(fill,outline,radius,background):
    inside,edge,bg=_rgb(fill),_rgb(outline),_rgb(background)
    size=512;half=size/2
    def pixel(x,y):
        distance=math.hypot(max(abs(x-half)-(half-.5-radius),0),max(abs(y-half)-(half-.5-radius),0))-radius
        coverage=min(1,max(0,.5-distance));blend=min(1,max(0,-distance-.5))
        return tuple(round((edge[i]*(1-blend)+inside[i]*blend)*coverage+bg[i]*(1-coverage)) for i in range(3))
    border=radius+2
    def scanline(row):
        y=row+.5
        left=[bytes(pixel(x+.5,y)) for x in range(border)]
        return b'\0'+b''.join(left)+bytes(pixel(half,y))*(size-2*border)+b''.join(reversed(left))
    corners=[scanline(row) for row in range(border)]
    raw=b''.join(corners)+scanline(border)*(size-2*border)+b''.join(reversed(corners))
    return _encode(size,raw,3)

def rounded(master,fill,outline,background,radius=10):
    # Tk tiles the image centre. A broad opaque centre avoids thousands of
    # tiny alpha-blended tiles whenever a large card is exposed or scrolled.
    cache=master.__dict__.setdefault('_sumuww_rounded_images',{})
    key=(fill,outline,radius,background)
    if key not in cache:
        cache[key]=tk.PhotoImage(master=master,data=_rounded_png(*key),format='png')
    return cache[key]

def install_theme(master,style,mode,colors):
    cache=master.__dict__.setdefault('_sumuww_theme_art',{})
    if mode not in cache:
        images=[]
        for name,fill,edge,hover,disabled in (
            ('Button',colors['card'],colors['line'],colors['hover'],colors['disabled']),
            ('Accent',colors['accent'],colors['accent'],colors['accent'],colors['disabled']),
            ('Nav',colors['nav'],colors['nav'],'#244570',colors['nav']),
            ('ActiveNav',colors['accent'],colors['accent'],colors['accent'],colors['accent']),
            ('Card',colors['card'],colors['line'] if mode=='light' else colors['card'],colors['card'],colors['card'])):
            background=colors['bg'] if name=='Card' else colors['nav'] if name in ('Nav','ActiveNav') else colors['card']
            normal=rounded(master,fill,edge,background);over=rounded(master,hover,colors['accent'] if name=='Button' else edge,background);inactive=rounded(master,disabled,disabled,background)
            images.extend((normal,over,inactive))
            style.element_create(f'Sumuww.{mode}.{name}','image',normal,('disabled',inactive),('active',over),border=12,padding=0,sticky='nsew',width=24,height=24)
        cache[mode]=images
        for name,color in (('trough',colors['disabled']),('pbar',colors['accent'])):
            graphic=rounded(master,color,color,colors['card'],radius=6)
            images.append(graphic)
            style.element_create(f'Sumuww.{mode}.{name}','image',graphic,border=6,sticky='nsew',width=12,height=12)
        if mode=='dark':
            raw=b''.join(b'\0'+bytes(_rgb(colors['nav']))*512 for _ in range(512))
            normal=tk.PhotoImage(master=master,data=_encode(512,raw,3),format='png')
            active=b''.join(b'\0'+bytes(_rgb(colors['nav'] if y<508 else colors['accent']))*512 for y in range(512))
            selected=tk.PhotoImage(master=master,data=_encode(512,active,3),format='png')
            images.extend((normal,selected))
            for name,graphic in (('Tab',normal),('ActiveTab',selected)):
                style.element_create(f'Sumuww.dark.{name}','image',graphic,border=(0,0,0,4),sticky='nsew',width=10,height=10)
    for target,name in (('TButton','Button'),('Accent.TButton','Accent'),('Nav.TButton','Nav'),('Active.Nav.TButton','ActiveNav')):
        if mode=='dark' and name in ('Nav','ActiveNav'):name='Tab' if name=='Nav' else 'ActiveTab'
        style.layout(target,[(f'Sumuww.{mode}.{name}',{'sticky':'nsew','children':[
            ('Button.padding',{'sticky':'nsew','children':[('Button.label',{'sticky':'nsew'})]})]})])
    for target in ('Panel.TFrame','MetricCard.TFrame'):style.layout(target,[(f'Sumuww.{mode}.Card',{'sticky':'nsew'})])
    # Ttk sizes the element named "pbar" from the widget's live value.
    style.layout('Horizontal.TProgressbar',[(f'Sumuww.{mode}.trough',{'sticky':'nswe','children':[
        (f'Sumuww.{mode}.pbar',{'side':'left','sticky':'ns'})]})])

def icon(master,name,color,size=24):
    cache=master.__dict__.setdefault('_sumuww_line_icons',{});key=name,color,size
    if key in cache:return cache[key]
    lines=[]
    def line(points):lines.extend(zip(points,points[1:]))
    def circle(x,y,r,start=0,end=360):line([(x+r*math.cos(math.radians(a)),y+r*math.sin(math.radians(a))) for a in range(start,end+1,10)])
    def rect(box):x,y,r,b=box;line([(x,y),(r,y),(r,b),(x,b),(x,y)])
    if name=='home':line([(2,11),(12,2),(22,11)]);line([(5,9),(5,22),(10,22),(10,15),(15,15),(15,22),(20,22),(20,9)])
    elif name=='wallet':rect((2,5,22,21));line([(3,6),(3,2),(18,2),(18,5)]);line([(22,11),(16,11),(16,16),(22,16)])
    elif name=='history':
        for y in (5,12,19):line([(2,y),(4,y)]);line([(8,y),(22,y)])
    elif name=='mining':line([(4,3),(13,5),(20,12)]);line([(12,5),(3,22)]);line([(13,5),(19,3),(23,7)])
    elif name=='nodes':line([(12,6),(5,18),(19,18),(12,6)]);circle(12,4,3);circle(4,19,3);circle(20,19,3)
    elif name=='blocks':line([(2,7),(12,2),(22,7),(12,12),(2,7)]);line([(2,12),(12,17),(22,12)]);line([(2,17),(12,22),(22,17)])
    elif name=='cube':line([(3,6),(12,1),(21,6),(21,18),(12,23),(3,18),(3,6),(12,11),(21,6)]);line([(12,11),(12,23)])
    elif name=='lock':rect((4,10,20,22));circle(12,8,5,180,360)
    elif name=='download':line([(12,2),(12,16),(7,11)]);line([(12,16),(17,11)]);line([(3,16),(3,22),(21,22),(21,16)])
    elif name=='folder':line([(2,21),(2,4),(9,4),(12,7),(22,7),(22,21),(2,21)])
    elif name=='restore':circle(12,12,10,30,320);line([(2,2),(2,10),(10,10)])
    elif name=='document':line([(5,2),(15,2),(21,8),(21,22),(5,22),(5,2)]);line([(15,2),(15,8),(21,8)]);line([(9,13),(17,13)]);line([(9,17),(17,17)])
    elif name=='settings':
        points=[]
        for i in range(48):
            radius=10 if i%6 in (1,2,3,4) else 7.5
            angle=2*math.pi*i/48
            points.append((12+radius*math.cos(angle),12+radius*math.sin(angle)))
        line(points+[points[0]]);circle(12,12,3.5)
    else:circle(12,12,10)
    rgb=_rgb(color);factor=size/24
    bounds=[[] for _ in range(size)]
    for (ax,ay),(bx,by) in lines:
        ax*=factor;ay*=factor;bx*=factor;by*=factor;dx=bx-ax;dy=by-ay
        # Pixels farther than the antialias radius have zero opacity.
        segment=(ax,ay,dx,dy,dx*dx+dy*dy,min(ax,bx)-1.35,max(ax,bx)+1.35)
        for row in range(max(0,math.ceil(min(ay,by)-1.85)),min(size,math.floor(max(ay,by)+.85)+1)):
            bounds[row].append(segment)
    def pixel(x,y):
        distance=100
        for ax,ay,dx,dy,length,left,right in bounds[int(y)]:
            if not left<=x<=right:continue
            fraction=min(1,max(0,((x-ax)*dx+(y-ay)*dy)/length)) if length else 0
            distance=min(distance,math.hypot(x-ax-fraction*dx,y-ay-fraction*dy))
        return (*rgb,round(255*min(1,max(0,1.35-distance))))
    cache[key]=_image(master,size,pixel)
    return cache[key]

def logo(master,path,width=42):
    image=tk.PhotoImage(master=master,file=str(path))
    ratio=max(1,round(max(image.width(),image.height())/width))
    return image.subsample(ratio,ratio) if ratio>1 else image
