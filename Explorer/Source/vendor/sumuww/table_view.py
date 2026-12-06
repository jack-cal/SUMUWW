"""Window-sized tables with complete, wrapped captions and cell values."""
import tkinter as tk
import re
from tkinter import ttk, font as tkfont

from .vertical_text import VerticalTreeview, VerticalLabel, contains_mongolian, render_vertical_ppm


def wrap_text(text, font, width):
    """Wrap without dropping characters, including long hashes and addresses."""
    lines = []
    for paragraph in str(text).split('\n'):
        remaining = paragraph
        while remaining and font.measure(remaining) > width:
            low, high = 1, len(remaining)
            while low < high:
                middle = (low + high + 1) // 2
                if font.measure(remaining[:middle]) <= width:
                    low = middle
                else:
                    high = middle - 1
            end = low
            space = remaining.rfind(' ', 0, end)
            if space > 0:
                end = space + 1
            lines.append(remaining[:end])
            remaining = remaining[end:]
        lines.append(remaining)
    return '\n'.join(lines)


class ResponsiveTreeview(VerticalTreeview):
    """Keep native data, selection and paging; wrap the visible presentation."""
    def __init__(self, *args, **kwargs):
        self._fit_weights = None
        self._full_headings = {}
        self._fit_generation = 0
        self._fit_signature = None
        self._wrapped_cells = {}
        self._labels_by_cell = {}
        self._wrap_cache = {}
        self._header_labels = {}
        self._abbreviated_cells = set()
        self._value_dialog = None
        super().__init__(*args, **kwargs)
        self._fit_style = f'Responsive{id(self)}.Treeview'
        self.bind('<<TreeviewOpen>>', lambda _: self._schedule_cells(), add='+')
        self.bind('<<TreeviewClose>>', lambda _: self._schedule_cells(), add='+')
        self.bind('<KeyRelease>', lambda _: self._schedule_cells(), add='+')
        self.bind('<Control-c>', self._copy_selected_value, add='+')
        self.bind('<Button-1>', self._remember_native_column, add='+')
        self.bind('<Destroy>', self._close_value_dialog, add='+')

    def yview_scroll(self, *args):
        result=super().yview_scroll(*args)
        self._schedule_cells()
        return result

    def yview_moveto(self, *args):
        result=super().yview_moveto(*args)
        self._schedule_cells()
        return result

    def enable_fit(self, weights, horizontal=None):
        self._fit_weights = weights
        self.configure(height=0)
        if horizontal is not None:
            horizontal.grid_remove()
        self._schedule_cells()

    def heading(self, column, option=None, **kwargs):
        if 'text' in kwargs:
            self._full_headings[str(column)] = str(kwargs['text'])
            self._fit_generation += 1
        result = ttk.Treeview.heading(self, column, option, **kwargs)
        if kwargs:self._schedule_cells()
        return result

    def insert(self, *args, **kwargs):
        self._fit_generation += 1
        return super().insert(*args, **kwargs)

    def delete(self, *args):
        self._fit_generation += 1
        return super().delete(*args)

    def _items(self, parent=''):
        for item in self.get_children(parent):
            yield item
            if self.item(item, 'open'):
                yield from self._items(item)

    def _columns(self):
        columns = tuple(self.cget('displaycolumns'))
        if columns == ('#all',):
            columns = tuple(self.cget('columns'))
        if 'tree' in str(self.cget('show')):
            columns = ('#0',) + columns
        return columns

    def _cell_value(self, item, column):
        return str(self.item(item, 'text') if column == '#0' else self.set(item, column))

    def _wrap(self,text,font,width):
        key=(str(text),str(font),width)
        if key not in self._wrap_cache:
            if len(self._wrap_cache)>6000:self._wrap_cache.clear()
            self._wrap_cache[key]=wrap_text(text,font,width)
        return self._wrap_cache[key]

    def _compact_value(self,text,column,font,width):
        if column=='producer':
            return re.sub(r'[0-9a-fA-F]{40,}',lambda m:m[0][:8]+'…'+m[0][-8:],text)
        if column not in ('txid','hash','id') or font.measure(text)<=width:
            return text
        upper=min(12,(len(text)-1)//2)
        count=min(2,upper)
        while count<upper:
            middle=(count+upper+1)//2
            if font.measure(text[:middle]+'…'+text[-middle:])<=width:
                count=middle
            else:
                upper=middle-1
        return text[:count]+'…'+text[-count:]

    def _paint_cells(self):
        self._paint_job = None
        if not self._fit_weights:
            return super()._paint_cells()
        if not self.winfo_ismapped() or self.winfo_width() < 10:
            return
        style = ttk.Style(self)
        columns = self._columns()
        available = max(1, self.winfo_width() - 4)
        specification = style.lookup('Treeview', 'font')
        if specification != getattr(self, '_body_specification', None):
            self._body_specification = specification
            body = tkfont.Font(root=self, font=specification)
            size = max(10, min(13, abs(int(body.cget('size')))))
            self._cell_font = (body.cget('family'), size)
            self._measure_font = tkfont.Font(root=self, font=self._cell_font)
            self._measure_heading = tkfont.Font(root=self, font=(*self._cell_font, 'bold'))
        family, size = self._cell_font
        font, heading_font = self._measure_font, self._measure_heading
        items = tuple(self._items()) if '#0' in columns else self.get_children()
        bg = style.lookup('Treeview', 'background')
        fg = style.lookup('Treeview', 'foreground')
        selected_bg = style.lookup('Treeview', 'background', ('selected',))
        selected_fg = style.lookup('Treeview', 'foreground', ('selected',))
        signature = (available, self._fit_generation, items, self._cell_font, bg, fg,
                     tuple(self._full_headings.items()))
        if signature != self._fit_signature:
            self._fit_signature = signature
            total = sum(self._fit_weights.get(c, 1) for c in columns)
            widths = [int(available * self._fit_weights.get(c, 1) / total) for c in columns]
            widths[-1] += available - sum(widths)
            # Allow a whole heading word to use unused space from another column.
            minimums = []
            for column in columns:
                caption = self._full_headings.get(column, '')
                words = caption.split() if not contains_mongolian(caption) else []
                minimums.append(12 + max((heading_font.measure(word) for word in words), default=0))
            if sum(minimums) <= available:
                for index, minimum in enumerate(minimums):
                    while widths[index] < minimum:
                        donor = max(range(len(widths)), key=lambda j: widths[j] - minimums[j])
                        transfer = min(minimum - widths[index], widths[donor] - minimums[donor])
                        widths[donor] -= transfer
                        widths[index] += transfer
            self._wrapped_cells = {}
            self._abbreviated_cells = set()
            self._overlay_cells = set()
            line_height = font.metrics('linespace')
            row_height = line_height + 6
            heading_height = 0
            for column, width in zip(columns, widths):
                self.column(column, minwidth=1, width=width, stretch=False)
                caption = self._full_headings.get(column, '')
                if contains_mongolian(caption):
                    rendered_caption=caption
                else:
                    rendered_caption=self._wrap(caption, heading_font, max(15, width-12))
                ttk.Treeview.heading(self,column,text='',image='')
                header=self._header_labels.get(column)
                if header is None:
                    header=VerticalLabel(self,padding=(4,3),anchor='center',justify='center')
                    self._header_labels[column]=header
                header._vertical_compact=True;header._vertical_inline=60;header._vertical_pixel_size=16
                header._vertical_max_width=max(20,width-12)
                header.configure(text=rendered_caption,font=(family,size,'bold'),
                                 background=style.lookup('Treeview.Heading','background'),foreground=fg)
                heading_height=max(heading_height,header.winfo_reqheight())
                for item in items:
                    text = self._cell_value(item, column)
                    inset = 26 if column == '#0' else 0
                    if column == '#0' and self.parent(item):
                        inset += 20
                    bound = max(12, width - 12 - inset)
                    display=self._compact_value(text,column,font,bound)
                    if display!=text:self._abbreviated_cells.add((item,column))
                    text=display
                    vertical = contains_mongolian(text)
                    if vertical:
                        # Column width bounds the number of vertical word columns.
                        inline = 90
                        _, raster_width, raster_height = render_vertical_ppm(text, pixel_size=18, inline=inline,cross_limit=bound)
                        while raster_width > bound and inline < 600:
                            inline += 30
                            _, raster_width, raster_height = render_vertical_ppm(text, pixel_size=18, inline=inline,cross_limit=bound)
                        rendered = text
                        needed = raster_height + 8
                    else:
                        inline = 0
                        rendered = self._wrap(text, font, bound)
                        needed = (rendered.count('\n')+1) * line_height + 6
                    if vertical or '\n' in rendered or (item,column) in self._abbreviated_cells:
                        self._overlay_cells.add((item, column))
                    self._wrapped_cells[item, column] = (rendered, inset, vertical, inline)
                    row_height = max(row_height, needed)
            style.configure(self._fit_style, font=self._cell_font, rowheight=row_height,
                            background=bg, fieldbackground=bg, foreground=fg)
            style.map(self._fit_style, background=[('selected', selected_bg)], foreground=[('selected', selected_fg)])
            style.configure(self._fit_style+'.Heading', font=(family, size, 'bold'),
                            padding=(4, max(5,(heading_height-heading_font.metrics('linespace')+1)//2)))
            self.configure(style=self._fit_style)
            self._fit_row_height = row_height
            # A height/style change becomes measurable on the next idle turn.
            self._schedule_cells()
        paint_key=(self._fit_signature,self.yview(),tuple(self.selection()),self.winfo_height())
        if paint_key==getattr(self,'_last_paint',None):return
        self._last_paint=paint_key
        header_height=max(label.winfo_reqheight() for label in self._header_labels.values())
        x=2
        for column in columns:
            width=self.column(column,'width')
            self._header_labels[column].place(x=x+1,y=2,width=width-2,height=header_height)
            x+=width
        for label in self._cell_labels:
            label.destroy()
        self._cell_labels.clear()
        visible = set()
        selected = set(self.selection())
        for item in items:
            for column in columns:
                key = (item, column)
                if key not in self._overlay_cells:
                    continue
                box = self.bbox(item, column)
                if not box:
                    continue
                x, y, width, height = box
                if y + height > self.winfo_height() - 1:
                    continue
                visible.add(key)
                rendered, inset, vertical, inline = self._wrapped_cells[key]
                color, ink = (selected_bg, selected_fg) if item in selected else (bg, fg)
                label = self._labels_by_cell.get(key)
                if label is None:
                    label = VerticalLabel(self, borderwidth=0, padding=(5, 3))
                    label.bind('<Button-1>', lambda event, row=item, col=column: self._select_cell(row,col))
                    label.bind('<Double-Button-1>', lambda event, row=item, col=column: self._activate_cell(row,col))
                    label.bind('<MouseWheel>', lambda event: self.yview_scroll(-int(event.delta/120), 'units'))
                    self._labels_by_cell[key] = label
                anchor = str(self.column(column, 'anchor'))
                label._vertical_inline = inline or 80
                label._vertical_pixel_size = 18
                label._vertical_compact = True
                label._vertical_max_width = max(20,width-inset-12)
                label.configure(text=rendered, font=self._cell_font, background=color, foreground=ink,
                                anchor=anchor, justify='right' if anchor=='e' else 'left')
                label.place(x=x+inset, y=y, width=max(1,width-inset), height=height)
        for key in set(self._labels_by_cell)-visible:
            self._labels_by_cell.pop(key).destroy()

    def _select_row(self, item):
        self.focus(item)
        self.selection_set(item)
        self.focus_set()

    def _remember_native_column(self, event):
        if self.identify_region(event.x, event.y) not in ('cell', 'tree'):
            return
        display = self.identify_column(event.x)
        if display:
            self._selected_column = str(self.column(display, 'id')) if display != '#0' else '#0'

    def _select_cell(self,item,column):
        self._selected_column=column
        self._select_row(item)

    def _activate_cell(self,item,column):
        self._select_cell(item,column)
        if (item,column) in self._abbreviated_cells:
            self._show_full_value(item,column)
        else:self._toggle_row(item)
        return 'break'

    def _copy_selected_value(self,event=None):
        selected=self.selection()
        column=getattr(self,'_selected_column',None)
        if selected and column:
            self.clipboard_clear();self.clipboard_append(self._cell_value(selected[0],column))
        return 'break'

    def _close_value_dialog(self,event=None):
        if event is not None and event.widget is not self:return
        if self._value_dialog is not None:
            try:self._value_dialog.destroy()
            except tk.TclError:pass
            self._value_dialog=None

    def _show_full_value(self,item,column):
        from .i18n import tr
        self._close_value_dialog()
        dialog=tk.Toplevel(self);self._value_dialog=dialog
        dialog.title(self._full_headings.get(column,''));dialog.transient(self.winfo_toplevel())
        dialog.columnconfigure(0,weight=1);dialog.rowconfigure(0,weight=1)
        style=ttk.Style(self)
        text=tk.Text(dialog,height=3,width=72,wrap='char',font=self._cell_font,
                     background=style.lookup('Treeview','background'),foreground=style.lookup('Treeview','foreground'),
                     padx=12,pady=10,borderwidth=0)
        text.grid(row=0,column=0,sticky='nsew',padx=12,pady=12)
        text.insert('1.0',self._cell_value(item,column));text.configure(state='disabled')
        text.tag_add('sel','1.0','end-1c');text.focus_set()
        ttk.Button(dialog,text=str(tr('Close')),command=self._close_value_dialog).grid(row=1,column=0,pady=(0,12))
        dialog.bind('<Escape>',lambda _:self._close_value_dialog())
        dialog.protocol('WM_DELETE_WINDOW',self._close_value_dialog)

    def _toggle_row(self, item):
        self._select_row(item)
        if self.get_children(item):
            opened = bool(self.item(item, 'open'))
            self.item(item, open=not opened)
            self.event_generate('<<TreeviewClose>>' if opened else '<<TreeviewOpen>>')
            self._schedule_cells()
