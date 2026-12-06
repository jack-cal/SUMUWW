"""A separate startup-download display for desktop applications."""
from tkinter import ttk

from .vertical_text import VerticalLabel, contains_mongolian


class StartupDownloadPanel(ttk.Frame):
    def __init__(self, parent, translate, *, frame_style='TFrame', label_style='TLabel', dashboard=False):
        super().__init__(parent, style=frame_style)
        self.translate = translate
        self.snapshot = None
        self.failed = False
        self.animated = False
        self.dashboard = dashboard
        self.dashboard_mode = 'light'
        self.compact = False
        self._display_key = None
        self.heading = VerticalLabel(self, style=label_style, wraplength=790)
        self.heading.pack(fill='x')
        if dashboard:
            self.heading.configure(style='CardTitle.TLabel')
            self.phase_label = VerticalLabel(self, style='CardMuted.TLabel', wraplength=790)
            self.phase_label.pack(fill='x', pady=(5, 10))
        self.progress = ttk.Progressbar(self, mode='indeterminate', maximum=100)
        self.progress.pack(fill='x', pady=(3, 3))
        self.detail = VerticalLabel(self, style=label_style, wraplength=790)
        if dashboard:
            self.statistics = ttk.Frame(self, style='Card.TFrame')
            self.statistics.pack(fill='x', pady=(12, 0))
            self.stat_labels=[]
            for column in range(3):
                self.statistics.columnconfigure(column,weight=1,uniform='download')
                frame=ttk.Frame(self.statistics,style='Card.TFrame')
                frame.grid(row=0,column=column,sticky='nsew',padx=(0,8) if column<2 else 0)
                number=VerticalLabel(frame,style='Metric.TLabel')
                number.pack(anchor='center')
                caption=VerticalLabel(frame,style='CardMuted.TLabel',vertical_inline=65)
                caption.pack(anchor='center')
                self.stat_labels.append((number,caption))
        else:
            self.detail.pack(fill='x')
        self.bind('<Unmap>',lambda event:self.progress.stop() if event.widget is self and self.animated else None)
        self.bind('<Map>',lambda event:self.progress.start(60) if event.widget is self and self.animated else None)
        self.display()

    def display(self, snapshot=None, *, failed=False):
        if snapshot is not None:
            self.snapshot = dict(snapshot)
        self.failed = failed
        value = self.snapshot or {}
        phase = value.get('phase', 'opening')
        captions = {
            'opening': 'Opening local block data…',
            'waiting': 'Waiting for peers',
            'headers': 'Downloading block headers…',
            'blocks': 'Downloading and verifying block data…',
            'complete': 'Block download complete',
        }
        caption = 'Node startup failed' if failed else captions.get(phase, captions['waiting'])
        heading=self.translate('Block download')
        translated_caption=self.translate(caption)
        detail=self.translate(
            'Downloaded {0} blocks · {1} MiB · {2} new blocks verified').format(
                value.get('blocks_received', 0),
                f"{value.get('bytes_received', 0) / (1024 * 1024):.2f}",
                value.get('blocks_verified', 0))
        key=(heading,translated_caption,detail,failed,phase)
        if self._display_key==key:return
        self._display_key=key
        self.heading.configure(text=heading if self.dashboard else heading+' · '+translated_caption)
        self.detail.configure(text=detail)
        if self.dashboard:
            self.phase_label.configure(text=translated_caption)
            values=(f"{value.get('blocks_received',0):,}",f"{value.get('bytes_received',0)/(1024*1024):.2f} MiB",f"{value.get('blocks_verified',0):,}")
            for (number,label),number_text,label_text in zip(self.stat_labels,values,('Blocks received','Downloaded','Blocks verified')):
                number.configure(text=number_text)
                label.configure(text=self.translate(label_text))
            self._arrange_dashboard(contains_mongolian(heading))
        active = not failed and phase in ('headers', 'blocks')
        if self.animated and not active:
            self.progress.stop()
        elif active and not self.animated:
            self.progress.configure(mode='indeterminate', value=0)
            if self.winfo_ismapped():self.progress.start(60)
        self.animated = active
        if not active:
            self.progress.configure(mode='determinate', value=100 if phase == 'complete' and not failed else 0)

    def set_dashboard_mode(self, mode, *, compact=False):
        if self.dashboard_mode == mode and self.compact == compact:return
        self.dashboard_mode = mode
        self.compact = compact
        self._arrange_dashboard(contains_mongolian(self.heading.cget('text')))

    def _arrange_dashboard(self, vertical):
        key = (vertical, self.dashboard_mode, self.compact)
        if key==getattr(self,'_vertical_dashboard',None):return
        self._vertical_dashboard=key
        for widget in (self.heading,self.phase_label,self.progress,self.statistics):
            widget.pack_forget();widget.grid_forget()
        for col in range(3):self.columnconfigure(col,weight=1 if col==2 else 0)
        dark = self.dashboard_mode == 'dark'
        gap = 3 if vertical else 14
        self.heading.grid(row=0,column=0,sticky='w',padx=(0,gap))
        self.phase_label.grid(row=0,column=1,sticky='w',padx=(0,gap),pady=(0,4))
        self.progress.grid(row=1,column=0,columnspan=3,sticky='ew',pady=(4,4))
        self.statistics.grid(row=0 if vertical else 2,column=2 if vertical else 0,columnspan=1 if vertical else 3,sticky='ew',pady=(4,0))
        for column,(number,caption) in enumerate(self.stat_labels):
            self.statistics.columnconfigure(column,uniform='' if vertical else 'download')
            number.master.grid_configure(padx=(0, (2 if vertical else 8) if column < 2 else 0))
            number.configure(font='',style='DownloadMetric.TLabel')
            number.pack_forget();caption.pack_forget();number.grid_forget();caption.grid_forget()
            if vertical:
                number.grid(row=0,column=1,sticky='w',padx=(2,0));caption.grid(row=0,column=0,sticky='w')
            else:
                frame=number.master
                frame.columnconfigure(0,weight=1);frame.columnconfigure(1,weight=1)
                number.grid(row=0,column=0,sticky='e',padx=(0,10))
                caption.grid(row=0,column=1,sticky='w')
        if vertical:
            for label in (self.heading,self.phase_label,*[label for _,label in self.stat_labels]):
                label._vertical_inline=48;label._vertical_pixel_size=14;label.refresh_vertical()

    def destroy(self):
        self.progress.stop()
        super().destroy()

    def reflow(self):
        if not self.dashboard or contains_mongolian(self.heading.cget('text')):return
        width=self.winfo_width()
        if width<=1:return
        key=(width,self.heading.winfo_reqwidth(),tuple((number.cget('text'),caption.cget('text'),number.winfo_reqwidth()) for number,caption in self.stat_labels))
        if key==getattr(self,'_reflow_key',None):return
        self._reflow_key=key
        self.columnconfigure(0,weight=0);self.columnconfigure(1,weight=1);self.columnconfigure(2,weight=0)
        bound=max(100,width-self.heading.winfo_reqwidth()-60)
        if int(float(self.phase_label.cget('wraplength') or 0))!=bound:self.phase_label.configure(wraplength=bound)
        for number,caption in self.stat_labels:
            frame=number.master;space=max(80,(width-40)//3)
            bound=max(60,space-number.winfo_reqwidth()-14)
            caption.configure(wraplength=bound)
            number.grid(row=0,column=0,sticky='e',padx=(0,10))
            caption.grid(row=0,column=1,sticky='w')
            frame.columnconfigure(0,weight=0);frame.columnconfigure(1,weight=1)

    def refresh_vertical(self):
        for label in (self.heading, self.detail):
            label._vertical_max_width = getattr(self, '_vertical_max_width', 790)
            label.refresh_vertical()
