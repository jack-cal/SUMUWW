"""Windows complex-script shaping for vertical Mongolian Tk captions.

GDI shapes whole Mongolian words before rotation; Latin runs remain upright. Columns are composed individually
from left to right; rotating a multiline paragraph would reverse that order.
No key handling, commands, wallet data or user input passes through this module.
"""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from functools import lru_cache
from pathlib import Path
import sys
import re
from collections import OrderedDict
import tkinter as tk
from tkinter import font as tkfont, ttk


_word_rasters = OrderedDict()
_mongolian_chars = re.compile('[\u1800-\u18af]')


def contains_mongolian(text):
    return _mongolian_chars.search(str(text)) is not None


class _BitmapHeader(c.Structure):
    _fields_ = [('size', w.DWORD), ('width', w.LONG), ('height', w.LONG),
                ('planes', w.WORD), ('bits', w.WORD), ('compression', w.DWORD),
                ('image_size', w.DWORD), ('x_ppm', w.LONG), ('y_ppm', w.LONG),
                ('used', w.DWORD), ('important', w.DWORD)]


@lru_cache(maxsize=1)
def _apis():
    gdi, user = c.WinDLL('gdi32', use_last_error=True), c.WinDLL('user32', use_last_error=True)
    declarations = [
        (gdi.AddFontResourceExW, [w.LPCWSTR, w.DWORD, c.c_void_p], c.c_int),
        (gdi.CreateCompatibleDC, [w.HDC], w.HDC),
        (gdi.CreateFontW, [c.c_int] * 5 + [w.DWORD] * 8 + [w.LPCWSTR], w.HANDLE),
        (gdi.SelectObject, [w.HDC, w.HANDLE], w.HANDLE),
        (gdi.DeleteObject, [w.HANDLE], w.BOOL),
        (gdi.DeleteDC, [w.HDC], w.BOOL),
        (gdi.SetTextColor, [w.HDC, w.DWORD], w.DWORD),
        (gdi.SetBkColor, [w.HDC, w.DWORD], w.DWORD),
        (gdi.SetBkMode, [w.HDC, c.c_int], c.c_int),
        (gdi.CreateDIBSection, [w.HDC, c.POINTER(_BitmapHeader), w.UINT,
                               c.POINTER(c.c_void_p), w.HANDLE, w.DWORD], w.HANDLE),
        (user.DrawTextW, [w.HDC, w.LPCWSTR, c.c_int, c.POINTER(w.RECT), w.UINT], c.c_int),
    ]
    for function, args, result in declarations:
        function.argtypes, function.restype = args, result
    path = Path(__file__).resolve().parent.parent / 'assets/fonts/NotoSansMongolian-Regular.ttf'
    if not gdi.AddFontResourceExW(str(path), 0x10, None):
        # Some Windows execution contexts cannot register a font by path.
        # GDI copies this font into the process, keeping the same typeface.
        data = path.read_bytes()
        faces = w.DWORD()
        add_font = gdi.AddFontMemResourceEx
        add_font.argtypes = [c.c_void_p, w.DWORD, c.c_void_p, c.POINTER(w.DWORD)]
        add_font.restype = w.HANDLE
        if not add_font(c.create_string_buffer(data), len(data), None, c.byref(faces)):
            raise OSError(c.get_last_error(), 'Could not load bundled Mongolian font')
    return gdi, user


@lru_cache(maxsize=128)
def render_vertical_ppm(text, pixel_size=20, foreground=(30, 47, 67), background=(255, 255, 255), inline=220, bold=False, cross_limit=32768):
    """Return a PPM raster and its dimensions, with a bounded raster cache."""
    if sys.platform != 'win32':
        raise OSError('The native Mongolian renderer requires Windows')
    gdi, user = _apis()
    dc = gdi.CreateCompatibleDC(None)
    weight = 700 if bold else 400
    font = gdi.CreateFontW(-pixel_size, 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 4, 0, 'Noto Sans Mongolian')
    if not dc or not font:
        if dc:
            gdi.DeleteDC(dc)
        raise OSError(c.get_last_error(), 'Could not create Mongolian drawing context')
    latin_font = gdi.CreateFontW(-pixel_size, 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 4, 0, 'Segoe UI')
    previous_font = gdi.SelectObject(dc, font)
    bitmap = previous_bitmap = None
    try:
        def measure(value):
            rect = w.RECT(0, 0, 0, 0)
            user.DrawTextW(dc, value, -1, c.byref(rect), 0x400 | 0x20 | 0x800)
            return rect.right, rect.bottom

        rgb_color = lambda rgb: rgb[0] | (rgb[1] << 8) | (rgb[2] << 16)
        gdi.SetTextColor(dc, rgb_color(foreground)); gdi.SetBkColor(dc, rgb_color(background)); gdi.SetBkMode(dc, 1)
        def raster(value):
            key=(value,pixel_size,foreground,background,bold)
            cached=_word_rasters.get(key)
            if cached is not None:
                _word_rasters.move_to_end(key)
                return cached
            gdi.SelectObject(dc, font if contains_mongolian(value) else latin_font)
            tw, th = measure(value); tw += 8; th += 8
            header = _BitmapHeader(c.sizeof(_BitmapHeader), tw, -th, 1, 32)
            pixels = c.c_void_p()
            bitmap = gdi.CreateDIBSection(dc, c.byref(header), 0, c.byref(pixels), None, 0)
            if not bitmap: raise OSError('Could not allocate caption bitmap')
            old = gdi.SelectObject(dc, bitmap)
            blank = bytes((background[2],background[1],background[0],0))*(tw*th)
            c.memmove(pixels,blank,len(blank))
            rect=w.RECT(4,4,tw,th); user.DrawTextW(dc,value,-1,c.byref(rect),0x20|0x800)
            gdi.GdiFlush(); source=c.string_at(pixels,len(blank))
            gdi.SelectObject(dc,old);gdi.DeleteObject(bitmap)
            # Find the ink in bulk across the three colour planes. GDI's
            # unused fourth byte is excluded from the bounds calculation.
            ink=0
            for channel,bg in enumerate(reversed(background)):
                mask=bytes([1])*bg+b'\0'+bytes([1])*(255-bg)
                ink |= int.from_bytes(source[channel::4].translate(mask),'little')
            if not ink:return 1,1,bytes(background)
            mask=ink.to_bytes(tw*th,'little')
            top=mask.find(b'\1')//tw
            bottom=mask.rfind(b'\1')//tw+1
            left,right=tw,0
            for y in range(top,bottom):
                row=mask[y*tw:(y+1)*tw]
                first=row.find(b'\1')
                if first>=0:
                    left=min(left,first);right=max(right,row.rfind(b'\1')+1)
            left=max(0,left-2);right=min(tw,right+2)
            top=max(0,top-2);bottom=min(th,bottom+2)
            cropped=bytearray()
            for y in range(top,bottom):
                cropped.extend(source[(y*tw+left)*4:(y*tw+right)*4])
            rgb=bytearray((right-left)*(bottom-top)*3)
            rgb[0::3]=cropped[2::4];rgb[1::3]=cropped[1::4];rgb[2::3]=cropped[0::4]
            result=right-left,bottom-top,bytes(rgb)
            _word_rasters[key]=result
            if len(_word_rasters)>2048:_word_rasters.popitem(last=False)
            return result
        pattern = r"[\u1800-\u18af\u200c\u200d\u202f]+|[A-Za-z0-9][A-Za-z0-9:.,/_%+@=()\-]*|[^ \t\n]|[ \t]+|\n"
        tokens=[]
        for match in re.finditer(pattern,text):
            value=match.group()
            if value.isspace():tokens.append((value,False,0,0,b''));continue
            vertical=contains_mongolian(value)
            tw,th,rgb=raster(value)
            if not vertical and tw>cross_limit:
                remaining=value
                while remaining:
                    count=len(remaining)
                    while count>1 and raster(remaining[:count])[0]>cross_limit:count-=1
                    part=remaining[:count];pw,ph,prgb=raster(part)
                    tokens.append((part,False,pw,ph,prgb));remaining=remaining[count:]
            else:tokens.append((value,vertical,tw,th,rgb))
        target=max(inline,max((tw if vertical else th for _,vertical,tw,th,_ in tokens),default=1))
        columns=[];current=[];advance=0
        for value,vertical,tw,th,rgb in tokens:
            if value=='\n':
                if current:columns.append(current)
                current=[];advance=0;continue
            if value.isspace():
                if current:advance+=max(3,pixel_size//4)
                continue
            length=tw if vertical else th
            if current and advance+length>target:columns.append(current);current=[];advance=0
            current.append((vertical,tw,th,rgb,advance));advance+=length+2
        if current:columns.append(current)
        columns=columns or [[]]
        widths=[max((th if vertical else tw for vertical,tw,th,_,_ in column),default=1) for column in columns]
        width=sum(widths)+8*(len(columns)-1)
        height=max((offset+(tw if vertical else th) for column in columns for vertical,tw,th,_,offset in column),default=1)
        output=bytearray(bytes(background)*(width*height));column_x=0
        for column,cross_width in zip(columns,widths):
            for vertical,tw,th,rgb,offset in column:
                left=column_x+(cross_width-(th if vertical else tw))//2
                for sy in range(th):
                    row=rgb[sy*tw*3:(sy+1)*tw*3]
                    if vertical:
                        start=(offset*width+left+th-1-sy)*3
                        stride=width*3
                        for channel in range(3):
                            output[start+channel:start+channel+tw*stride:stride]=row[channel::3]
                    else:
                        start=((offset+sy)*width+left)*3
                        output[start:start+tw*3]=row
            column_x+=cross_width+8
        return f'P6\n{width} {height}\n255\n'.encode('ascii') + output, width, height
    finally:
        if previous_bitmap:
            gdi.SelectObject(dc, previous_bitmap)
        if bitmap:
            gdi.DeleteObject(bitmap)
        gdi.SelectObject(dc, previous_font)
        gdi.DeleteObject(font)
        gdi.DeleteObject(latin_font)
        gdi.DeleteDC(dc)


class _VerticalCaption:
    """Retain native controls, focus, state and textvariable notifications."""
    def __init__(self, *args, **kwargs):
        self._vertical_ready = False
        self._vertical_inline = kwargs.pop('vertical_inline', 100)
        if isinstance(self, (ttk.Button, ttk.Checkbutton, ttk.Menubutton)):
            self._vertical_inline = 95
        self._vertical_image = None
        self._vertical_key = None
        self._caption_base_image=kwargs.get('image','')
        self._caption_base_compound=kwargs.get('compound','none')
        super().__init__(*args, **kwargs)
        self._vertical_ready = True
        variable = self.cget('textvariable')
        self._vertical_trace = None
        if variable:
            # StringVar destruction also deletes its trace commands. Do not add
            # this command to the widget's independent destruction registry.
            callback = self._register(lambda *_: self.refresh_vertical(), needcleanup=0)
            self.tk.call('trace', 'add', 'variable', variable, 'write', callback)
            self._vertical_trace = variable, callback
        self.bind('<Destroy>', self._clear_vertical_trace, add='+')
        self.bind('<<ThemeChanged>>', lambda _: self.refresh_vertical(), add='+')
        self.bind('<Map>',lambda _:self.refresh_vertical(),add='+')
        self.refresh_vertical()

    def _clear_vertical_trace(self, event):
        if event.widget is self and self._vertical_trace:
            variable, callback = self._vertical_trace
            try:
                self.tk.call('trace', 'remove', 'variable', variable, 'write', callback)
                self.deletecommand(callback)
            except tk.TclError:
                pass
            self._vertical_trace = None

    def configure(self, cnf=None, **kwargs):
        options=dict(cnf or {}) if isinstance(cnf,dict) else {}
        options.update(kwargs)
        if 'image' in options:self._caption_base_image=options['image']
        if 'compound' in options:self._caption_base_compound=options['compound']
        result = super().configure(cnf, **kwargs)
        if self._vertical_ready and (kwargs or isinstance(cnf, dict)):
            self.refresh_vertical()
        return result

    config = configure

    def refresh_vertical(self):
        if getattr(self._root(),'_sumuww_caption_batch',False):return
        variable = self.cget('textvariable')
        try:
            text = str(self.getvar(variable) if variable else self.cget('text'))
        except tk.TclError:
            return  # A textvariable can be disposed before its owning window.
        if not contains_mongolian(text):
            if self._vertical_image is not None:
                super().configure(image=self._caption_base_image,compound=self._caption_base_compound)
                self._vertical_image = self._vertical_key = None
            return
        if getattr(self._root(),'_sumuww_caption_lazy',False) and not self.winfo_ismapped():return
        style = ttk.Style(self)
        style_name = self.cget('style') or self.winfo_class()
        state = self.state()
        fg = self.cget('foreground') if isinstance(self, ttk.Label) else ''
        bg = self.cget('background') if isinstance(self, ttk.Label) else ''
        fg = fg or style.lookup(style_name, 'foreground', state) or '#1e2f43'
        bg = bg or style.lookup(style_name, 'background', state) or '#ffffff'
        color = lambda value: tuple(channel // 257 for channel in self.winfo_rgb(value))
        font_name = style.lookup(style_name, 'font') or 'TkDefaultFont'
        size = int(self.tk.call('font', 'actual', font_name, '-size'))
        pixels = max(18, abs(size) if size < 0 else round(size * float(self.tk.call('tk', 'scaling'))))
        pixels = getattr(self,'_vertical_pixel_size',
                         max(min(pixels, 18), round(getattr(self._root(), '_sumuww_body_pixels', pixels)*.8)))
        bold = str(self.tk.call('font', 'actual', font_name, '-weight')) == 'bold'
        inline = self._vertical_inline if len(text) < 120 or getattr(self,'_vertical_compact',False) else max(130,self._vertical_inline)
        available = getattr(self, '_vertical_max_width', 32768)
        color_fg, color_bg = color(fg), color(bg)
        request = text, pixels, color_fg, color_bg, inline, bold, available
        if self._vertical_image is not None and request == getattr(self, '_vertical_request', None):
            if str(self._vertical_image) not in str(self.cget('image')) or str(self.cget('compound')) != 'none':
                super().configure(image=self._vertical_image,compound='none')
            return
        ppm, width, _ = render_vertical_ppm(*request)
        while width > available and inline < 8000:
            inline = int(inline * 1.4)
            ppm, width, _ = render_vertical_ppm(text,pixels,color_fg,color_bg,inline,bold,available)
        key = text, pixels, color_fg, color_bg, inline, bold, available
        self._vertical_request = request
        if key == self._vertical_key:
            if str(self._vertical_image) not in str(self.cget('image')) or str(self.cget('compound'))!='none':
                super().configure(image=self._vertical_image,compound='none')
            return
        image = tk.PhotoImage(master=self, data=ppm, format='PPM')
        super().configure(image=image, compound='none')
        self._vertical_image, self._vertical_key = image, key


class VerticalLabel(_VerticalCaption, ttk.Label):
    pass


class VerticalButton(_VerticalCaption, ttk.Button):
    pass


class VerticalCheckbutton(_VerticalCaption, ttk.Checkbutton):
    pass


class VerticalMenubutton(_VerticalCaption, ttk.Menubutton):
    pass


class VerticalTreeview(ttk.Treeview):
    """Keep native rows/selection/scrollbars; paint Mongolian cells vertically."""
    def __init__(self, *args, **kwargs):
        self._fit_content_columns = kwargs.pop('fit_content_columns', False)
        self._column_content_changed = True
        self._heading_images = {}
        self._cell_labels = []
        self._cell_signature = None
        self._paint_job = None
        super().__init__(*args, **kwargs)
        self._vertical_style = f'Mongolian{id(self)}.Treeview'
        self._original_style = self.cget('style')
        for event in ('<Configure>', '<Expose>', '<<TreeviewSelect>>', '<ButtonRelease-1>', '<MouseWheel>'):
            self.bind(event, lambda _: self._schedule_cells(), add='+')
        self.bind('<Destroy>', self._stop_paint, add='+')

    def _stop_paint(self, event):
        if event.widget is self and self._paint_job:
            self._root().after_cancel(self._paint_job)
            self._paint_job = None

    def heading(self, column, option=None, **kwargs):
        if 'text' in kwargs:
            self._column_content_changed = True
            value = str(kwargs['text'])
            if contains_mongolian(value):
                background = ttk.Style(self).lookup('Treeview.Heading','background') or '#dcdad5'
                rgb=tuple(channel//257 for channel in self.winfo_rgb(background))
                foreground = ttk.Style(self).lookup('Treeview.Heading','foreground') or '#1e2f43'
                ink=tuple(channel//257 for channel in self.winfo_rgb(foreground))
                ppm, _, _ = render_vertical_ppm(value, pixel_size=18, foreground=ink, background=rgb, inline=80)
                self._heading_images[column] = tk.PhotoImage(master=self, data=ppm, format='PPM')
                kwargs['image'] = self._heading_images[column]
                kwargs['text'] = ''
            else:
                self._heading_images.pop(column, None)
                kwargs['image'] = ''
            style = ttk.Style(self)
            style.configure(self._vertical_style, rowheight=100)
            style.configure(self._vertical_style + '.Heading', padding=(4, 4), font=('Segoe UI', -80))
            style.layout(self._vertical_style + '.Heading', [('Treeheading.cell', {'sticky':'nswe'}), ('Treeheading.border', {'sticky':'nswe', 'children':[('Treeheading.padding', {'sticky':'nswe', 'children':[('Treeheading.image', {'sticky':'nswe'}), ('Treeheading.text', {'sticky':'we'})]})]})])
            self.configure(style=self._vertical_style if self._heading_images else self._original_style)
            self._schedule_cells()
        return super().heading(column, option, **kwargs)

    def insert(self, *args, **kwargs):
        result = super().insert(*args, **kwargs)
        self._column_content_changed = True
        self._schedule_cells()
        return result

    def delete(self, *args):
        result = super().delete(*args)
        self._column_content_changed = True
        self._schedule_cells()
        return result

    def yview(self, *args):
        result = super().yview(*args)
        if args:
            self._schedule_cells()
        return result

    def xview(self, *args):
        result = super().xview(*args)
        if args:
            self._schedule_cells()
        return result

    def _schedule_cells(self):
        if self._paint_job is None:
            self._paint_job = self._root().after_idle(self._paint_cells)

    def _paint_cells(self):
        self._paint_job = None
        if self._fit_content_columns and self._column_content_changed:
            self._column_content_changed = False
            style = ttk.Style(self)
            body = style.lookup('Treeview', 'font') or 'TkDefaultFont'
            heading = style.lookup('Treeview.Heading', 'font') or 'TkHeadingFont'
            for column in self.cget('columns'):
                image = self._heading_images.get(column)
                caption = self.heading(column, 'text')
                width = image.width() if image else int(self.tk.call('font', 'measure', heading, caption))
                values = {self.set(item, column) for item in self.get_children()}
                for value in values:
                    if contains_mongolian(value):
                        _, pixels, _ = render_vertical_ppm(value, pixel_size=18, inline=80)
                    else:
                        pixels = int(self.tk.call('font', 'measure', body, value))
                    width = max(width, pixels)
                minimum = max(70, width + 14)
                if self.column(column, 'minwidth') != minimum:
                    self.column(column, minwidth=minimum, width=minimum)
        if not self._heading_images and not self._cell_labels:
            return
        signature = (tuple(self.selection()), self.yview(), self.xview(), bool(self._heading_images),
            ttk.Style(self).lookup('Treeview', 'background'), ttk.Style(self).lookup('Treeview', 'foreground'),
            tuple((item, self.item(item, 'values'), tuple(self.bbox(item, column) for column in self.cget('columns')))
                  for item in self.get_children('')))
        if signature == self._cell_signature:
            return
        self._cell_signature = signature
        for label in self._cell_labels:
            label.destroy()
        self._cell_labels.clear()
        if not self._heading_images:
            return
        for item in self.get_children(''):
            values = self.item(item, 'values')
            for column, value in zip(self.cget('columns'), values):
                if not contains_mongolian(value):
                    continue
                box = self.bbox(item, column)
                if not box:
                    continue
                x, y, width, height = box
                selected = item in self.selection()
                style = ttk.Style(self)
                state = ('selected',) if selected else ()
                bg = style.lookup('Treeview', 'background', state) or 'white'
                fg = style.lookup('Treeview', 'foreground', state) or 'black'
                label = VerticalLabel(self, text=value, background=bg, foreground=fg, anchor='center', vertical_inline=80)
                label.place(x=x, y=y, width=width, height=height)
                def select(event, row=item):
                    self.focus(row)
                    self.selection_set(row)
                    self.focus_set()
                label.bind('<Button-1>', select)
                label.bind('<MouseWheel>', lambda event: self.yview_scroll(-int(event.delta / 120), 'units'))
                self._cell_labels.append(label)
