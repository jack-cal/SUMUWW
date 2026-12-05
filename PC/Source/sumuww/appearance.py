"""Desktop appearance preferences and layouts, independent of node operations."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont

from .i18n import tr
from .wallet_paths import reject_wallet_overwrite
from .desktop_paint import batched_paint

MODES = ('light', 'dark')
PALETTES = {
    'light': dict(bg='#f6f8fd', card='#ffffff', fg='#15233e', muted='#58677e',
                  line='#d9e1ef', input='#ffffff', hover='#e5edfa', accent='#1765cf',
                  accent_fg='#ffffff', nav='#0d1c3c', nav_fg='#e6edf9',
                  disabled='#e2e7ef', disabled_fg='#697689', error='#b32838'),
    'dark': dict(bg='#10171d', card='#10171d', fg='#f1f5fa', muted='#d4dde8',
                 line='#3c4a5b', input='#1e2935', hover='#293b4d', accent='#75c6f1',
                 accent_fg='#0c1a25', nav='#10171d', nav_fg='#e6edf9',
                 disabled='#303d4b', disabled_fg='#a1adbc', error='#ff949e'),
}


def load_appearance(path):
    try:
        path = Path(path)
        if path.stat().st_size > 4096:
            return 'light'
        value = json.loads(path.read_text(encoding='utf-8'))
        if (isinstance(value, dict) and set(value) == {'schema_version', 'mode'}
                and type(value['schema_version']) is int and value['schema_version'] == 1
                and value['mode'] in MODES):
            return value['mode']
    except (OSError, ValueError, TypeError):
        pass
    return 'light'


def save_appearance(mode, path):
    if mode not in MODES:
        raise ValueError('Unknown appearance')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    def guard():
        try:
            reject_wallet_overwrite(path)
        except ValueError as error:
            raise OSError(str(error)) from None
    guard()
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                         prefix=path.name+'.', suffix='.tmp', delete=False) as output:
            temporary = Path(output.name)
            json.dump({'schema_version': 1, 'mode': mode}, output)
            output.write('\n')
            output.flush()
            os.fsync(output.fileno())
        guard()
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


class DesktopAppearance:
    ROUTES = (('Overview','overview','home'),('Wallet','wallet','wallet'),
              ('My history','history','history'),
              ('Node connections','nodes','nodes'),('Blocks','blocks','blocks'))

    def __init__(self, app, panels, button, label):
        self.app,self.panels,self.button,self.label=app,panels,button,label
        self.path=app.directory/'ui-appearance.json'
        self.mode=load_appearance(self.path)
        self.page='overview'
        self.compact=False
        self.mining_help_visible=False
        self.block_view=None;self.history_view=None
        self._layout_key=None;self._nav_key=None;self._art_key=None
        self.nav=ttk.Frame(app.root,style='Nav.TFrame',padding=(12,12))
        self.brand=ttk.Frame(self.nav,style='Nav.TFrame')
        self.logo=label(self.brand,style='Nav.TLabel');self.logo.pack(side='left',padx=(0,10))
        label(self.brand,text='SUMUWW',style='NavTitle.TLabel').pack(side='left')
        self.links=ttk.Frame(self.nav,style='Nav.TFrame')
        self.buttons=[]
        for title,page,_ in self.ROUTES:
            item=button(self.links,text=tr(title),command=lambda page=page:self.show_page(page),style='Nav.TButton')
            self.buttons.append(item)
        self.utilities=ttk.Frame(self.nav,style='Nav.TFrame')
        self.utility_buttons=[
            button(self.utilities,text=tr('Connection settings'),command=app._configure_network,style='Nav.TButton'),
            button(self.utilities,text=tr('Documents'),command=self.documents,style='Nav.TButton'),
            button(self.utilities,text='GitHub',command=app._open_github,style='Nav.TButton')]
        from .i18n import LANGUAGES
        self.dark_controls=ttk.Frame(self.nav,style='Nav.TFrame')
        self.dark_language=ttk.Combobox(self.dark_controls,textvariable=app.language_choice,
            values=[name for _,name in LANGUAGES],state='readonly',width=13)
        self.dark_language.pack(side='left',padx=(0,8))
        self.dark_language.bind('<<ComboboxSelected>>',app._language_selected)
        self.dark_theme=ttk.Combobox(self.dark_controls,state='readonly',width=12)
        self.dark_theme.bind('<<ComboboxSelected>>',lambda _:app.set_appearance(MODES[self.dark_theme.current()]))
        self.settings_menu=tk.Menu(self.nav,tearoff=False)
        self._settings_commands=(('Connection settings',app._configure_network),
            ('White mode',lambda:app.set_appearance('light')),('Dark mode',lambda:app.set_appearance('dark')),
            ('Check for updates',app._check_updates))
        for caption,command in self._settings_commands:self.settings_menu.add_command(label=tr(caption),command=command)
        self.dark_settings=button(self.dark_controls,command=self.settings,style='Nav.TButton',width=0)
        self.dark_settings.pack(side='left')
        self.footer_bar=ttk.Frame(app._shell)
        self.footer_bar.grid(row=3,column=0,columnspan=2,sticky='ew')
        self.footer_bar.columnconfigure(0,weight=1)
        app.footer.destroy()
        app.footer=label(self.footer_bar,textvariable=app.footer_text,wraplength=1080,
                         style='Muted.TLabel',padding=(24,8))
        app.footer.grid(row=0,column=0,sticky='ew')
        self.panels['footer']=app.footer
        self.footer_links=ttk.Frame(self.footer_bar)
        button(self.footer_links,text=tr('Documents'),command=self.documents,style='Link.TButton').pack(side='left',padx=8)
        button(self.footer_links,text='GitHub',command=app._open_github,style='Link.TButton').pack(side='left',padx=8)
        self.lock_badge=label(app._mongolian_panels['language_row'],textvariable=app.wallet_state,style='Badge.TLabel')
        self.lock_badge.pack(side='left',padx=(12,0))
        # Compact dashboard: detailed controls live on the Wallet page.
        hero=ttk.Frame(app._outer,style='Panel.TFrame',padding=14)
        self.panels['hero']=hero
        self.hero_title=label(hero,text=tr('My wallet'),style='CardTitle.TLabel');self.hero_title.pack(anchor='w')
        from .app import LocalizedStringVar
        self.hero_balance=LocalizedStringVar(value='— SMW')
        self.hero_amount=label(hero,textvariable=self.hero_balance,style='Hero.TLabel')
        self.hero_amount.pack(anchor='w',pady=(6,2))
        self.hero_caption=LocalizedStringVar(value=tr('Create a wallet or open an existing one.'))
        self.hero_description=label(hero,textvariable=self.hero_caption,style='CardMuted.TLabel',wraplength=640)
        self.hero_description.pack(fill='x',pady=(0,8))
        hero_actions=ttk.Frame(hero,style='Card.TFrame');hero_actions.pack(fill='x')
        self.hero_actions=hero_actions
        hero_actions.columnconfigure(0,weight=1);hero_actions.columnconfigure(1,weight=1)
        self.hero_open=button(hero_actions,text=tr('Open wallet'),command=app._open_wallet,style='Accent.TButton')
        self.hero_open.grid(row=0,column=0,sticky='ew',padx=(0,12))
        self.hero_receive=button(hero_actions,text=tr('Receive address'),command=self.receive)
        self.hero_receive.grid(row=0,column=1,sticky='ew')
        self.hero_more=ttk.Frame(hero,style='Card.TFrame')
        self.hero_backup=button(self.hero_more,text=tr('Back up'),command=app._backup_wallet)
        self.hero_restore=button(self.hero_more,text=tr('Restore'),command=app._restore_wallet)
        self.hero_wallet=button(self.hero_more,text=tr('Open wallet'),command=app._open_wallet)
        self.hero_more.pack(fill='x',pady=(18,0))
        for i,item in enumerate((self.hero_wallet,self.hero_backup,self.hero_restore)):
            self.hero_more.columnconfigure(i,weight=1)
            item.grid(row=0,column=i,sticky='ew',padx=(0,10) if i<2 else 0)
        self.empty_history=ttk.Frame(app._outer,style='Panel.TFrame',padding=28)
        label(self.empty_history,text=tr('Create a wallet or open an existing one.'),style='CardTitle.TLabel').pack(anchor='w',pady=(0,20))
        button(self.empty_history,text=tr('Open wallet'),command=app._open_wallet,style='Accent.TButton').pack(anchor='w')
        self.panels['empty_history']=self.empty_history
        self._node_details=[w for w in panels['node'].winfo_children() if w is not app._metrics]
        self._node_detail_pack={w:w.pack_info() for w in self._node_details}
        self._send_labels=[w for w in panels['send'].winfo_children() if isinstance(w,ttk.Label)]
        wallet_help=ttk.Frame(app._outer,style='Panel.TFrame')
        self.panels['wallet_help']=wallet_help
        for source in self._send_labels[4:6]:
            value={'textvariable':source.cget('textvariable')} if source.cget('textvariable') else {'text':getattr(source,'_localized_text',source.cget('text'))}
            label(wallet_help,**value,style='CardMuted.TLabel',wraplength=2000).pack(fill='x',pady=2)
        for caption in self._send_labels[1:4]:caption._fit_payment_caption=True
        for name in ('mining','node','peers'):
            for caption in panels[name].winfo_children():
                if isinstance(caption,ttk.Label) and getattr(caption,'_base_wraplength',0):
                    caption._base_wraplength=2000
        self.node_heading=label(panels['node'],text=tr('Node status'),style='CardTitle.TLabel')
        self._dark_dividers=[ttk.Separator(app._outer,orient='horizontal') for _ in range(2)]
        self._dark_verticals=[ttk.Separator(app._outer,orient='vertical') for _ in range(2)]
        self._metric_icons=[]
        for frame in app._metric_frames:
            icon_label=label(frame,style='Card.TLabel');icon_label.pack(side='left',before=frame.winfo_children()[0],padx=(0,14))
            self._metric_icons.append(icon_label)
        self.refresh()

    @property
    def colors(self):return PALETTES[self.mode]

    @batched_paint
    def select(self,mode):
        if mode not in MODES or self.app._closing:return False
        try:save_appearance(mode,self.path)
        except OSError:
            self.app.theme_combo.current(MODES.index(self.mode))
            self.app._message(tr('Could not save the appearance setting.'),error=True);return False
        self.app._restore_mongolian_layout();self.mode=mode
        self.refresh();self.app._apply_mongolian_layout();self.app._queue_reflow()
        return True

    def documents(self):
        item=self.utility_buttons[1] if self.utility_buttons[1].winfo_ismapped() else self.footer_links.winfo_children()[0]
        self.app._docs_menu.tk_popup(item.winfo_rootx()+item.winfo_width(),item.winfo_rooty())

    def settings(self):
        item=self.dark_settings
        self.settings_menu.update_idletasks()
        x=max(self.app.root.winfo_rootx(),item.winfo_rootx()+item.winfo_width()-self.settings_menu.winfo_reqwidth())
        self.settings_menu.tk_popup(x,item.winfo_rooty()+item.winfo_height())

    def receive(self):
        self.show_page('wallet');self.app.address_entry.focus_set();self.app.address_entry.selection_range(0,'end')

    @batched_paint
    def toggle_mining_help(self):
        self.app._restore_mongolian_layout()
        self.mining_help_visible=not self.mining_help_visible
        self._mining_layout_key=None
        self._mining_layout()
        self.app._apply_mongolian_layout()
        self.app._queue_reflow()

    def scroll_to(self,name):
        # Compatibility for callers; navigation now selects an independent page.
        return self.show_page({'header':'overview','mining':'overview','wallet_group':'wallet','peers':'nodes','send':'wallet'}.get(name,name))

    def show_page(self,page):
        a=self.app
        if page not in {entry[1] for entry in self.ROUTES} or a._closing:return False
        if page==self.page:return True
        return self._show_page(page)

    @batched_paint
    def _show_page(self,page):
        a=self.app
        a._restore_mongolian_layout()
        self.page=page
        if page=='blocks' and self.block_view is None and a._started:
            from .block_browser_ui import BlockBrowserPage
            self.block_view=BlockBrowserPage(a,a._outer)
            self.block_view.table.configure(height=0);self.block_view.transactions.configure(height=0)
            self.panels['blocks']=self.block_view
        if page=='history':self._ensure_history()
        self._layout_panels();self._select_nav()
        a._apply_mongolian_layout()
        if a._canvas.yview()[0] != 0:a._canvas.yview_moveto(0)
        a._wheel_pending=0
        a._queue_reflow()
        return True

    def _ensure_history(self):
        a=self.app
        if self.history_view is not None and not self.history_view._same_wallet():
            self.history_view.dispose();self.history_view=None;self.panels.pop('history_page',None)
        if a._wallet and self.history_view is None:
            from .app import WalletHistoryPage
            self.history_view=WalletHistoryPage(a,a._outer)
            self.panels['history_page']=self.history_view

    def _select_nav(self):
        for button,(_,page,_) in zip(self.buttons,self.ROUTES):
            style='Active.Nav.TButton' if page==self.page else 'Nav.TButton'
            if str(button.cget('style'))!=style:button.configure(style=style)
        title=next(title for title,page,_ in self.ROUTES if page==self.page)
        self.app.page_title.set(tr(title))

    def refresh(self):
        a=self.app
        self._colors()
        modes=[str(tr('White mode')),str(tr('Dark mode'))]
        a.theme_combo.configure(values=modes);a.theme_combo.current(MODES.index(self.mode))
        self.dark_theme.configure(values=modes);self.dark_theme.current(MODES.index(self.mode))
        for index,(caption,_) in enumerate(self._settings_commands):self.settings_menu.entryconfigure(index,label=tr(caption))
        for widget in [*a._walk_widgets(self.nav),*a._walk_widgets(self.footer_links)]:
            message=getattr(widget,'_localized_text',None)
            if message is not None:widget.configure(text=message.render())
        self._art();self._layout_nav();self._layout_panels();self._select_nav()
        self.update_indicator()
        if self.block_view is not None:self.block_view.refresh_language()
        language=a.translator.language
        if language!=getattr(self,'_views_language',None):
            self._views_language=language
            if self.history_view is not None:self.history_view.refresh_language()
        self.update_status();a._queue_reflow()

    def update_indicator(self):
        available = self.app._update_available
        caption = str(tr('Check for updates')) + (' !' if available else '')
        self.app.update_button.configure(text=caption)
        self.settings_menu.entryconfigure('end', label=caption)
        self.dark_settings.configure(text='!' if available else '', compound='left')

    def _art(self):
        a,c=self.app,self.colors
        from .brand import artwork
        path=artwork(a.translator.language)
        if path!=getattr(self,'_logo_path',None):
            from .desktop_art import logo
            self._small_logo=logo(a.root,path,42)
            self.logo.configure(image=self._small_logo)
            self._logo_path=path
        key=(self.mode,a.translator.language=='mn-Mong')
        if key==self._art_key:return
        self._art_key=key
        from .desktop_art import icon
        self._icons=[]
        for button,(_,_,name) in zip(self.buttons,self.ROUTES):
            graphic=icon(a.root,name,c['nav_fg'],22);self._icons.append(graphic)
            button.configure(image=graphic if self.mode=='light' or a.translator.language=='mn-Mong' else '',compound='left')
        for button,name in zip(self.utility_buttons,('settings','document','nodes')):
            graphic=icon(a.root,name,c['nav_fg'],20);self._icons.append(graphic);button.configure(image=graphic,compound='left')
        self.dark_settings.configure(image=icon(a.root,'settings',c['nav_fg'],24))
        for item,name in zip(self._metric_icons,('cube','nodes','wallet')):
            graphic=self._small_logo if item is self._metric_icons[2] else icon(a.root,name,c['accent'],28)
            self._icons.append(graphic);item.configure(image=graphic)
        for item,name in ((self.hero_open,'lock'),(self.hero_receive,'download'),(self.hero_wallet,'wallet'),(self.hero_backup,'folder'),(self.hero_restore,'restore')):
            graphic=icon(a.root,name,c['accent_fg'] if item is self.hero_open else c['fg'],19)
            self._icons.append(graphic);item.configure(image=graphic,compound='left')

    def _layout_nav(self):
        a=self.app;vertical=a.translator.language=='mn-Mong';light=self.mode=='light' or vertical
        a._titles.grid_configure(padx=(0,4 if vertical else 16))
        key=(light,vertical)
        if key==getattr(self,'_nav_layout_key',None):
            self._nav_key=None
            self.reflow()
            return
        self._nav_layout_key=key
        for i in (0,1):a.root.rowconfigure(i,weight=0);a.root.columnconfigure(i,weight=0)
        self.nav.grid_forget();a._shell.grid_forget()
        self.brand.pack_forget();self.links.pack_forget();self.utilities.pack_forget();self.dark_controls.pack_forget()
        for item in self.buttons+self.utility_buttons:item.pack_forget();item.grid_forget();item.place_forget()
        for frame in (self.links,self.utilities):
            for i in range(6):
                frame.columnconfigure(i,weight=0,uniform='',minsize=0)
                frame.rowconfigure(i,weight=0,uniform='',minsize=0)
        self.links.configure(width=0,height=0)
        if light:
            a.root.rowconfigure(0,weight=1);a.root.columnconfigure(1,weight=1)
            self.nav.grid(row=0,column=0,sticky='ns');a._shell.grid(row=0,column=1,sticky='nsew')
            self.brand.pack(anchor='w',pady=(4,18));self.links.pack(fill='x')
            self.utilities.pack(side='bottom',fill='x',pady=(8,0))
            for i,item in enumerate(self.buttons):item.grid(row=i//2 if vertical else i,column=i%2 if vertical else 0,sticky='nsew',pady=2,padx=2)
            for i,item in enumerate(self.utility_buttons):item.grid(row=i,column=0,sticky='nsew',pady=2,padx=2)
            self.links.columnconfigure(0,weight=1)
            if vertical:
                self.links.columnconfigure(0,weight=1,uniform='nav');self.links.columnconfigure(1,weight=1,uniform='nav')
                for i in range(3):self.links.rowconfigure(i,weight=1,uniform='nav')
        else:
            a.root.rowconfigure(1,weight=1);a.root.columnconfigure(0,weight=1)
            self.nav.grid(row=0,column=0,sticky='ew');a._shell.grid(row=1,column=0,sticky='nsew')
            self.brand.pack(side='left',padx=(4,24))
            self.dark_controls.pack(side='right',padx=(8,4))
            self.links.pack(side='left',fill='x',expand=True)
        a._minimum_content_width=round(790*a._layout_scale)
        for item in self.buttons+self.utility_buttons:
            item._vertical_inline=48;item._vertical_pixel_size=16
            item.refresh_vertical()
        self._nav_key=None;self.reflow()

    def reflow(self):
        a=self.app
        if not a._canvas.winfo_ismapped() or a._canvas.winfo_width()<=1:return
        compact=a.root.winfo_height()<830
        density=(compact,a.translator.language,self.mode,a.translator.language=='mn-Mong' and a.root.winfo_width()<1250*a._layout_scale)
        if density!=getattr(self,'_density',None):
            restore_vertical=bool(getattr(a,'_mongolian_geometry',{}))
            if restore_vertical:a._restore_mongolian_layout()
            self._density=density;self.compact=compact
            for name in ('TButton','TMenubutton'):a._style.configure(name,padding=(10,4 if compact else 6))
            a._style.configure('Nav.TButton',padding=(10,5 if compact else 7))
            for name in ('TEntry','TCombobox','TSpinbox'):a._style.configure(name,padding=4 if compact else 5)
            a._outer.configure(padding=(16,4,16,4) if compact else (16,8,16,6))
            if self.hero_more.winfo_manager()=='pack':self.hero_more.pack_configure(pady=(4 if compact else 8,0))
            if self.hero_amount.winfo_manager()=='pack':self.hero_amount.pack_configure(pady=(2,0) if compact else (6,2))
            if self.hero_description.winfo_manager()=='pack':self.hero_description.pack_configure(pady=(0,4 if compact else 8))
            self.panels['header'].configure(padding=(12,4) if compact else (12,10,12,8))
            a._wallet_controls.grid_configure(pady=(3,3) if compact else (7,7))
            self._send_layout_key=None
            self._layout_panels()
            if restore_vertical:a._apply_mongolian_layout()
        vertical=a.translator.language=='mn-Mong'
        narrow_vertical=vertical and a.root.winfo_width()<1250*a._layout_scale
        right=a._mongolian_panels['header_right']
        narrow_header=(right.winfo_reqwidth()+a._titles.winfo_reqwidth()+self.footer_bar.winfo_reqwidth()+24>self.panels['header'].winfo_width()) if vertical else right.winfo_reqwidth()+220>self.panels['header'].winfo_width()
        header_layout=(vertical,narrow_header,self.mode)
        if header_layout!=getattr(self,'_narrow_vertical_header',None):
            self._narrow_vertical_header=header_layout
            right=a._mongolian_panels['header_right']
            if vertical or self.mode=='light':
                right.grid_configure(row=1 if narrow_header else 0,column=0 if narrow_header else 1,columnspan=3 if narrow_header else 1,sticky='e')
        a.startup_download.reflow()
        if self.block_view is not None:self.block_view.reflow_controls()
        for view in (self.block_view,self.history_view):
            if view is not None and view.winfo_ismapped():
                if vertical:
                    for widget in a._walk_widgets(view):
                        if isinstance(widget,ttk.Treeview):continue
                        if hasattr(widget,'refresh_vertical'):
                            widget._vertical_compact=True;widget._vertical_inline=42;widget._vertical_pixel_size=14
                            widget.refresh_vertical()
                view.table._schedule_cells()
                if hasattr(view,'transactions') and isinstance(view.transactions,ttk.Treeview):view.transactions._schedule_cells()
        if self.page=='wallet' and not vertical:
            balance=a._mongolian_panels['balance']
            for frame in balance.winfo_children():
                if not isinstance(frame,ttk.Frame):continue
                caption,number=frame.winfo_children()
                if str(number.grid_info().get('column'))!='1':
                    frame.columnconfigure(0,weight=1)
                    caption.grid(row=0,column=0,sticky='w',padx=(0,10))
                    number.grid(row=0,column=1,sticky='e')
                bound=max(70,frame.winfo_width()-number.winfo_reqwidth()-14)
                if int(caption.cget('wraplength'))!=bound:caption.configure(wraplength=bound)
            note=balance.winfo_children()[-1]
            note._base_wraplength=2000
        if not vertical:
            if self.mode=='light':
                for item in self.buttons+self.utility_buttons:
                    self._fit_button(item,max(150,min(210,int(a.root.winfo_width()*.14))))
            self._fit_button(a.send_button,max(90,self.panels['send'].winfo_width()//3-20))
            for button in (a.mine_start_button,a.mine_stop_button):
                self._fit_button(button,max(90,self.panels['mining'].winfo_width()-34))
            send=self.panels['send']
            if send.winfo_ismapped():
                self._fit_button(a.manual_fee_button,max(80,send.winfo_width()-40))
                fee_control=a.fee_entry if self.page=='wallet' else a.fee_preset
                for caption,entry in zip(self._send_labels[1:4],(a.send_to_entry,a.amount_entry,fee_control)):
                    if caption.winfo_ismapped() and entry.winfo_width()>1:
                        bound=max(40,entry.winfo_width()-4)
                        if int(float(caption.cget('wraplength') or 0))!=bound:caption.configure(wraplength=bound)
        if not vertical and self._metrics_wide:
            for frame in a._metric_frames:
                caption,number=frame.winfo_children()[:2]
                bound=max(32,frame.winfo_width()-self._metric_icons[a._metric_frames.index(frame)].winfo_reqwidth()-number.winfo_reqwidth()-48) if self.compact else max(80,frame.winfo_width()-64)
                if int(float(caption.cget('wraplength') or 0))!=bound:caption.configure(wraplength=bound)
        elif not vertical:
            for frame in a._metric_frames:
                caption=frame.winfo_children()[0]
                if int(float(caption.cget('wraplength') or 0)):caption.configure(wraplength=0)
        actions=a._mongolian_panels['mining_actions']
        if not vertical:
            controls=a._mongolian_panels['mining'].winfo_children()[1]
            hardware=a.hardware_row
            available=self.panels['mining'].winfo_width()-24
            required=controls.winfo_reqwidth()+hardware.winfo_reqwidth()+12
            inline=required+(8 if getattr(self,'_hardware_inline',None) is False else 0)<=available
            if inline!=getattr(self,'_hardware_inline',None):
                self._hardware_inline=inline;hardware.pack_forget();hardware.grid_forget()
                if inline:
                    controls.pack_forget();controls.grid(row=2,column=0,columnspan=1,sticky='ew',pady=(0,4))
                    hardware.grid(row=2,column=1,columnspan=1,sticky='e',padx=(12,0),pady=(0,4))
                else:
                    controls.grid(row=2,column=0,columnspan=2,sticky='ew',pady=(0,4))
                    hardware.grid(row=4,column=0,columnspan=2,sticky='w',pady=(0,4))
        if actions.winfo_ismapped():
            buttons=(a.mine_start_button,a.mine_stop_button)
            required=sum(b.winfo_reqwidth() for b in buttons)+6
            margin=8 if getattr(self,'_mining_columns',2)==1 else 0
            columns=2 if required+margin<=actions.winfo_width() else 1
            if columns!=getattr(self,'_mining_columns',None):
                self._mining_columns=columns
                for i in range(2):actions.columnconfigure(i,weight=1 if i<columns else 0)
                for b in buttons:b.pack_forget()
                for i,b in enumerate(buttons):
                    b.grid(row=i//columns,column=i%columns,sticky='ew',padx=(0,6) if columns==2 and i==0 else 0,pady=(0,6) if columns==1 and i==0 else 0)
        if self.panels['hero'].winfo_ismapped():
            if vertical:
                self.panels['hero'].columnconfigure(2,minsize=sum(b.winfo_reqwidth() for b in (self.hero_wallet,self.hero_backup,self.hero_restore))+28)
            buttons=(self.hero_open,self.hero_receive)
            available=self.hero_actions.winfo_width()
            columns=2 if sum(b.winfo_reqwidth() for b in buttons)+12<=available else 1
            if columns!=getattr(self,'_hero_action_columns',None):
                self._hero_action_columns=columns
                for i in range(2):self.hero_actions.columnconfigure(i,weight=1 if i<columns else 0)
                for i,b in enumerate(buttons):b.grid_configure(row=i//columns,column=i%columns,padx=(0,12) if columns==2 and i==0 else 0,pady=(0,6) if columns==1 and i==0 else 0)
            spec=a._style.lookup('Hero.TLabel','font')
            hero = self.panels['hero']
            amount_space = max(100, hero.winfo_width() - 52)
            if vertical and self.hero_amount.winfo_manager() == 'grid':
                cell_width = hero.grid_bbox(1, 0)[2]
                if cell_width > 24:
                    amount_space = max(16, cell_width - 8)
            key=(str(spec),self.hero_balance.get(),amount_space,vertical)
            if key!=getattr(self,'_hero_font_key',None):
                self._hero_font_key=key
                font=tkfont.Font(root=a.root,font=spec)
                size=int(font.cget('size'))
                width=max(1,font.measure(self.hero_balance.get()))
                fitted=max(11 if vertical else 14,min(size,int(size*amount_space/width)))
                self.hero_amount.configure(font=(font.cget('family'),fitted,'bold'),wraplength=amount_space if vertical else 0)
            buttons=(self.hero_wallet,self.hero_backup,self.hero_restore)
            available=self.hero_more.winfo_width()
            columns=3 if sum(b.winfo_reqwidth() for b in buttons)+20<=available else 2 if max(buttons[0].winfo_reqwidth()+buttons[1].winfo_reqwidth()+10,buttons[2].winfo_reqwidth())<=available else 1
            if columns!=getattr(self,'_hero_columns',None):
                self._hero_columns=columns
                for i in range(3):self.hero_more.columnconfigure(i,weight=1 if i<columns else 0)
                for i,b in enumerate(buttons):b.grid_configure(row=i//columns,column=i%columns,columnspan=2 if columns==2 and i==2 else 1,padx=(0,10) if i%columns<columns-1 and not(columns==2 and i==2) else 0,pady=(0,6) if i//columns==0 and columns<3 else 0)
        if self.mode=='dark' and a.translator.language!='mn-Mong':
            available=self.links.winfo_width()
            if available<=1:available=max(300,a.root.winfo_width()-self.brand.winfo_reqwidth()-self.dark_controls.winfo_reqwidth()-64)
            nav_font=tkfont.Font(root=a.root,font=a._style.lookup('Nav.TButton','font'))
            natural=sum(nav_font.measure(str(item._localized_text.render()))+26 for item in self.buttons)
            for item in self.buttons:
                self._fit_button(item,max(40,(available-24)//5) if natural>available else available)
            rows=[];row=[];x=0;y=2;row_height=0
            for item in self.buttons:
                width=item.winfo_reqwidth();height=item.winfo_reqheight()
                if row and x+width>available:
                    rows.append((row,x-6,row_height));row=[];x=0;row_height=0
                row.append((width,height));x+=width+6;row_height=max(row_height,height)
            if row:rows.append((row,x-6,row_height))
            positions=[]
            for row,row_width,row_height in rows:
                x=max(0,(available-row_width)//2)
                for width,height in row:
                    positions.append((x,y+(row_height-height)//2,width,height));x+=width+6
                y+=row_height+4
            key=tuple(positions)
            if key!=self._nav_key:
                self.links.configure(width=available,height=y)
                for item,(x,y,width,height) in zip(self.buttons,positions):item.place(x=x,y=y,width=width,height=height)
                self._nav_key=key

    def _fit_button(self,button,width):
        message=getattr(button,'_localized_text',None)
        if message is None:return
        text=str(message.render())
        specification=self.app._style.lookup(button.cget('style') or 'TButton','font')
        key=(text,width,str(specification))
        if key==getattr(button,'_fit_key',None) and str(button.cget('text'))==button._fit_text:return
        font=tkfont.Font(root=self.app.root,font=specification)
        available=max(40,width-24)
        from .table_view import wrap_text
        result=wrap_text(text,font,available)
        button._fit_key=key;button._fit_text=result
        if str(button.cget('text'))!=result:button.configure(text=result)

    def _layout_panels(self):
        a,p=self.app,self.panels
        light=self.mode=='light';vertical=a.translator.language=='mn-Mong'
        for col,weight in enumerate((9,11) if vertical else (2,3) if self.compact else (3,2)):
            a._outer.columnconfigure(col,weight=weight,uniform='main')
        if not getattr(self,'_panel_grid_ready',False):
            p['node'].configure(style='TFrame',padding=0)
            a._metrics.configure(style='TFrame')
            p['mining'].configure(padding=(14,8));p['send'].configure(padding=(14,8))
            self._panel_grid_ready=True
        if self.page=='overview':
            rows=({'node':(0,0,1),'download':(0,1,1),'hero':(1,0,1),'mining':(1,1,1),'send':(2,0,2)} if vertical else
                  {'node':(0,0,2),'download':(1,0,2),'hero':(2,0,1),'mining':(2,1,1),'send':(3,0,2)} if light else
                  {'hero':(0,0,1),'node':(0,1,1),'download':(2,0,2),'send':(4,0,1),'mining':(4,1,1)})
        elif self.page=='wallet':
            rows={'wallet_group':(0,0,2),'send':(1,1,1)}
            if not vertical:rows['wallet_help']=(1,0,2)
        elif self.page=='nodes':rows={'node':(0,0,2),'peers':(1,0,2)}
        elif self.page=='history':rows={'history_page' if self.history_view else 'empty_history':(0,0,2)}
        else:rows={'blocks':(0,0,2)} if self.block_view is not None else {}
        for key,panel in p.items():
            if key not in ('header','footer') and key not in rows and panel.winfo_manager()=='grid':panel.grid_remove()
        for key,(row,col,span) in rows.items():
            inside_wallet=key=='send' and self.page=='wallet' and not vertical
            position=(row,col,span,self.compact,inside_wallet)
            if p[key].winfo_manager()!='grid' or getattr(p[key],'_page_position',None)!=position:
                p[key].grid(in_=p['wallet_group'] if inside_wallet else a._outer,row=row if inside_wallet or key!='send' or self.page!='wallet' else 1,
                            column=col if inside_wallet or key!='send' or self.page!='wallet' else 0,columnspan=span if inside_wallet or key!='send' or self.page!='wallet' else 2,
                            sticky='nsew',padx=(0,12 if self.compact else 18) if span==1 and col==0 else 0,pady=(0,2 if self.compact else 8))
                p[key]._page_position=position
                if key not in ('node','blocks','history_page'):p[key].configure(padding=(10,1) if self.compact else (12,8))
            if key not in ('node','blocks','history_page') and str(p[key]['style'])!='Panel.TFrame':p[key].configure(style='Panel.TFrame')
        self.visible_panels=frozenset(rows)
        group=p['wallet_group']
        side_by_side=self.page=='wallet' and not vertical
        if side_by_side!=getattr(self,'_wallet_side_by_side',None):
            self._wallet_side_by_side=side_by_side
            group.columnconfigure(0,weight=1,uniform='wallet' if side_by_side else '')
            group.columnconfigure(1,weight=1 if side_by_side else 0,uniform='wallet' if side_by_side else '')
            a._mongolian_panels['wallet'].grid_configure(columnspan=2 if side_by_side else 1)
            a._mongolian_panels['balance'].grid_configure(padx=(0,12) if side_by_side else 0)
            balance=a._mongolian_panels['balance']
            balance.columnconfigure(0,weight=1,uniform='')
            balance.columnconfigure(1,weight=0 if side_by_side else 1,uniform='' if side_by_side else 'balance')
            frames=[w for w in balance.winfo_children() if isinstance(w,ttk.Frame)]
            for i,frame in enumerate(frames):
                frame.grid_configure(row=i if side_by_side else i//2,column=0 if side_by_side else i%2,padx=0 if side_by_side else (0 if i%2==0 else 12,0))
            balance.winfo_children()[-1].grid_configure(row=4 if side_by_side else 2,columnspan=1 if side_by_side else 2)
        weight=1 if self.page in ('blocks','history') else 0
        if weight!=getattr(self,'_panel_row_weight',None):
            a._outer.rowconfigure(0,weight=weight)
            self._panel_row_weight=weight
        dark_dashboard=not light and not vertical and self.page=='overview'
        header=p['header']
        footer_layout=(vertical,self.page)
        if footer_layout!=getattr(self,'_footer_layout',None):
            self._footer_layout=footer_layout
            self.footer_bar.grid_forget()
            if vertical:
                self.footer_bar.grid(in_=header,row=0,column=2,sticky='ne')
                a.footer.configure(padding=(6,4))
            else:
                self.footer_bar.grid(in_=a._shell,row=3,column=0,columnspan=2,sticky='ew')
                a.footer.configure(padding=(24,4) if self.compact else (24,8))
        if not light and not vertical:header.grid_remove()
        elif not header.winfo_manager():header.grid(row=0,column=0,columnspan=2,sticky='ew')
        right=a._mongolian_panels['header_right']
        if not light and not vertical:right.grid_remove()
        elif not right.winfo_manager():right.grid(row=0,column=1,sticky='ne')
        if not light and not vertical:self.footer_links.grid(row=0,column=1,sticky='e')
        else:self.footer_links.grid_remove()
        for separator in self._dark_dividers+self._dark_verticals:separator.grid_remove()
        if dark_dashboard:
            for sep,row in zip(self._dark_dividers,(1,3)):sep.grid(row=row,column=0,columnspan=2,sticky='ew',pady=(2,3) if self.compact else (4,8))
            for sep,row in zip(self._dark_verticals,(0,4)):sep.grid(row=row,column=0,sticky='nse',padx=(0,4),pady=(0,14))
        a.startup_download.set_dashboard_mode(self.mode,compact=self.compact)
        self._mining_layout()
        wide=not dark_dashboard
        metric_key=(wide,self.compact,vertical)
        if metric_key!=getattr(self,'_metrics_layout_key',None):
            self._metrics_layout_key=metric_key
            self._metrics_wide=wide
            for i,frame in enumerate(a._metric_frames):
                frame.grid_forget();a._metrics.columnconfigure(i,weight=1 if wide else 0,uniform='metrics' if wide else '')
                frame.configure(style='MetricCard.TFrame' if wide else 'Card.TFrame',padding=(8,2) if self.compact else (12,6) if wide else (8,6))
                frame.grid(row=0 if wide else (1,2,0)[i],column=i if wide else 0,sticky='nsew',padx=(0,12) if wide and i<2 else 0,pady=(0,5) if not wide else 0)
                caption,number=frame.winfo_children()[:2]
                icon=self._metric_icons[i]
                for child in (caption,number,icon):child.pack_forget();child.grid_forget()
                frame.columnconfigure(1,weight=1)
                if vertical:
                    frame.configure(padding=(2,2))
                    icon.grid(row=0,column=0,sticky='w',padx=(0,2))
                    number.grid(row=1,column=0,sticky='w')
                    caption.grid(row=0,column=1,rowspan=2,sticky='w')
                    number.configure(style='CardTitle.TLabel')
                elif wide and self.compact:
                    icon.grid(row=0,column=0,sticky='w',padx=(0,8))
                    caption.grid(row=0,column=1,sticky='w',padx=(0,8))
                    number.grid(row=0,column=2,sticky='e')
                    number.configure(style='CardTitle.TLabel')
                elif wide:
                    icon.grid(row=0,column=0,rowspan=2,sticky='w',padx=(0,14))
                    caption.grid(row=0,column=1,sticky='w')
                    number.grid(row=1,column=1,sticky='w',pady=(2,0))
                    number.configure(style='Metric.TLabel')
                else:
                    icon.grid(row=0,column=0,sticky='w',padx=(0,12))
                    caption.grid(row=0,column=1,sticky='w')
                    number.grid(row=0,column=2,sticky='e')
                    number.configure(style='CardTitle.TLabel')
            a._metrics.columnconfigure(0,weight=1)
            self.node_heading.pack_forget()
            if not wide:self.node_heading.pack(fill='x',before=a._metrics,pady=(0,8))
        details=self.page=='nodes'
        if details!=getattr(self,'_details_shown',None):
            self._details_shown=details
            for item in self._node_details:
                item.pack_forget()
                if details:item.pack(**self._node_detail_pack[item])
        if self.page in ('wallet','overview'):self._send_layout(vertical or (light and self.page=='overview'))

    def _send_layout(self,wide):
        key=(wide,self.page=='wallet',self.mode,self.compact)
        if key==getattr(self,'_send_layout_key',None):return
        self._send_layout_key=key
        a,panel=self.app,self.panels['send'];labels=self._send_labels
        for widget in panel.winfo_children():widget.grid_forget()
        for col in range(5):panel.columnconfigure(col,weight=(3 if col==0 else 1) if col<3 and self.page=='overview' else 1 if col==0 else 0,minsize=0)
        labels[0].grid(row=0,column=0,columnspan=4,sticky='w',pady=(0,4 if self.compact else 12))
        for col,(caption,entry) in enumerate(zip(labels[1:4],(a.send_to_entry,a.amount_entry,a.fee_entry))):
            row=1 if wide or col==0 else 3;column=col if wide else max(0,col-1);span=3 if not wide and col==0 else 1
            caption.grid(row=row,column=column,columnspan=span,sticky='w',padx=(0,10),pady=(0,5))
            entry.grid(row=row+1,column=column,columnspan=span,sticky='ew',padx=(0,10))
        a.send_button.grid(row=2 if wide else 4,column=3 if wide else 2,sticky='ew')
        a.fee_preset.grid(row=3 if wide else 5,column=1 if wide else 0,sticky='w',pady=(12,0))
        if self.page=='wallet':
            for col in range(4):panel.columnconfigure(col,weight=1 if col<2 else 0)
            labels[1].grid(row=1,column=0,columnspan=2,sticky='w')
            a.send_to_entry.grid(row=2,column=0,columnspan=2,sticky='ew',padx=0)
            labels[2].grid(row=3,column=0,sticky='w',pady=(6,3))
            labels[3].grid(row=3,column=1,sticky='w',pady=(6,3))
            a.amount_entry.grid(row=4,column=0,columnspan=1,sticky='ew',padx=(0,8))
            a.fee_entry.grid(row=4,column=1,columnspan=1,sticky='ew',padx=0)
            a.manual_fee_button.grid(row=5,column=0,columnspan=2,sticky='w',pady=(5,0))
            a.fee_preset.grid(row=6,column=0,sticky='ew',padx=(0,8),pady=(5,0))
            a.send_button.grid(row=6,column=1,sticky='ew',pady=(5,0))
            labels[4]._base_wraplength=2000
            labels[4].grid(row=7,column=0,columnspan=2,sticky='ew',pady=(5,0))
            labels[5].grid(row=8,column=0,columnspan=2,sticky='ew',pady=(5,0))
        else:
            labels[3].grid_remove();a.fee_entry.grid_remove()
            # A live automatic-fee selector replaces the manual rate field on Overview.
            a.fee_preset.grid(row=2 if wide else 4,column=2 if wide else 1,sticky='ew',padx=(0,10))
            a.fee_preset.configure(width=12)
            a.send_button.grid_configure(padx=(0,0))
            if not wide:
                labels[1].grid(row=1,column=0,columnspan=3,sticky='w',pady=(0,4))
                a.send_to_entry.grid(row=2,column=0,columnspan=3,sticky='ew',padx=0)
                labels[2].grid(row=3,column=0,sticky='w',pady=(8,4))
                labels[3].grid(row=3,column=1,sticky='w',pady=(8,4))
                a.amount_entry.grid(row=4,column=0,sticky='ew',padx=(0,10))
                a.send_button.grid(row=4,column=2,sticky='ew')
            else:labels[3].grid(row=1,column=2,sticky='w',pady=(0,5))
        if wide and self.compact and self.page=='overview' and a.translator.language!='mn-Mong':
            labels[0].grid(row=0,column=0,rowspan=2,columnspan=1,sticky='nw',padx=(0,10),pady=0)
            for column,(caption,entry) in enumerate(zip(labels[1:4],(a.send_to_entry,a.amount_entry,a.fee_preset)),1):
                caption.grid(row=0,column=column,columnspan=1,sticky='w',padx=(0,8),pady=(0,4))
                entry.grid(row=1,column=column,columnspan=1,sticky='ew',padx=(0,8))
            a.send_button.grid(row=1,column=4,sticky='ew')
            panel.columnconfigure(0,weight=0);panel.columnconfigure(1,weight=3)
            panel.columnconfigure(2,weight=1);panel.columnconfigure(3,weight=1);panel.columnconfigure(4,weight=0)
        elif not wide and self.compact and self.page=='overview':
            panel.columnconfigure(2,weight=0)
            labels[0].grid(row=0,column=0,columnspan=1,sticky='nw',pady=(0,4))
            labels[1].grid(row=0,column=1,columnspan=2,sticky='w',pady=(0,4))
            a.send_to_entry.grid(row=1,column=0,columnspan=3)
            for col,caption in enumerate(labels[2:4]):caption.grid(row=2,column=col,pady=(6,3))
            a.amount_entry.grid(row=3,column=0)
            a.fee_preset.grid(row=3,column=1)
            a.send_button.grid(row=3,column=2)
        self._overview_fee()
        if self.page=='wallet' and a.translator.language!='mn-Mong':
            for caption in labels[4:6]:caption.grid_remove()

    def _overview_fee(self):
        a=self.app
        if self.page!='overview':
            key=tr('Fee rate (yugeon/vB)')
            self._send_labels[3]._localized_text=key
            self._send_labels[3].configure(text=key)
            return
        wide=self.mode=='light' or a.translator.language=='mn-Mong'
        manual=a.manual_fee.get()
        key=tr('Fee rate (yugeon/vB)' if manual else 'Automatic fee')
        caption=self._send_labels[3]
        caption._localized_text=key
        if str(caption.cget('text'))!=str(key):caption.configure(text=key)
        shown,hidden=(a.fee_entry,a.fee_preset) if manual else (a.fee_preset,a.fee_entry)
        if hidden.winfo_manager():hidden.grid_remove()
        if not shown.winfo_manager():
            vertical=a.translator.language=='mn-Mong'
            compact=wide and self.compact and not vertical
            shown.grid(row=1 if vertical or compact else 2 if wide else 3 if self.compact else 4,column=3 if vertical or compact else 2 if wide else 1,sticky='ew',padx=6 if vertical else (0,10))

    def _mining_layout(self):
        a=self.app;panel=self.panels['mining'];vertical=a.translator.language=='mn-Mong'
        key=(self.mode,self.page,vertical,self.compact,self.mining_help_visible)
        if key==getattr(self,'_mining_layout_key',None):return
        self._mining_layout_key=key
        children=panel.winfo_children()
        if vertical:return
        for child in children:child.pack_forget();child.grid_forget()
        title,controls,actions,hardware,progress,status,note,rules=children
        gap=2 if self.compact else 4
        panel.columnconfigure(0,weight=1);panel.columnconfigure(1,weight=0)
        title.grid(row=0,column=0,columnspan=2,sticky='ew',pady=(0,gap))
        status.grid(row=1,column=0,columnspan=2,sticky='ew',pady=(0,gap))
        controls.grid(row=2,column=0,columnspan=2,sticky='ew',pady=(0,gap))
        count_label=controls.winfo_children()[0]
        count_label.pack_forget();a.mine_count_entry.pack_forget()
        count_label.pack(side='left',anchor='w',padx=(0,8))
        a.mine_count_entry.pack(side='left',fill='x',expand=True)
        actions.grid(row=3,column=0,columnspan=2,sticky='ew',pady=(0,gap))
        hardware.grid(row=4,column=0,columnspan=2,sticky='w',pady=(0,gap))
        progress.grid(row=5,column=0,columnspan=2,sticky='ew',pady=(0,gap))
        rules.grid(row=6,column=0,columnspan=2,sticky='ew',pady=(gap,0))
        if self.mining_help_visible:note.grid(row=7,column=0,columnspan=2,sticky='ew',pady=(4,0))
        self._hardware_inline=None

    def sync_controls(self):
        a=self.app
        self._overview_fee()
        unlocked=bool(a._wallet and a._wallet.get('unlocked'))
        primary=a.lock_button if unlocked else a.open_button
        a._set_control_state(self.hero_open,str(primary.cget('state')))
        a._set_control_state(self.hero_receive,str(a.copy_button.cget('state')))
        a._set_control_state(self.utility_buttons[0],str(a.settings_button.cget('state')))
        a._set_control_state(self.dark_settings,str(a.settings_button.cget('state')))
        a._set_control_state(self.dark_language,str(a.language_combo.cget('state')))
        a._set_control_state(self.hero_wallet,str(a.open_button.cget('state')))
        a._set_control_state(self.hero_backup,str(a.backup_button.cget('state')))
        a._set_control_state(self.hero_restore,str(a.restore_button.cget('state')))
        message=tr('Lock' if unlocked else 'Open wallet')
        if str(self.hero_open.cget('text'))!=str(message):
            self.hero_open._localized_text=message
            self.hero_open.configure(text=message,command=a._lock_wallet if unlocked else a._open_wallet)

    def update_status(self):
        a=self.app;wallet=a._wallet
        self.hero_balance.set(str(wallet.get('total_smw') or '0')+' SMW' if wallet else '— SMW')
        self.hero_caption.set(tr('Confirmed balance') if wallet and wallet.get('unlocked') else tr('Locked') if wallet else tr('Create a wallet or open an existing one.'))
        a.wallet_state.set(tr('Unlocked') if wallet and wallet.get('unlocked') else tr('Locked'))
        if self.page=='history':
            previous=self.history_view;self._ensure_history()
            if previous is not self.history_view:self._layout_panels();a._queue_reflow()
        self.sync_controls()
        self.reflow()

    def close(self):
        if self.block_view is not None:self.block_view.close();self.block_view=None
        if self.history_view is not None:self.history_view.dispose();self.history_view=None

    def _colors(self):
        if self.mode==getattr(self,'_colors_mode',None):return
        self._colors_mode=self.mode
        a, c = self.app, self.colors
        s = a._style
        a.root.configure(background=c['bg'])
        a._canvas.configure(background=c['bg'])
        s.configure('.', background=c['bg'], foreground=c['fg'], bordercolor=c['line'],
                    lightcolor=c['line'], darkcolor=c['line'], focuscolor=c['accent'])
        for name in ('TFrame', 'TLabel', 'TCheckbutton', 'TRadiobutton'):
            s.configure(name, background=c['bg'], foreground=c['fg'])
        for name in ('Card.TFrame', 'Card.TLabel', 'CardTitle.TLabel', 'CardMuted.TLabel', 'Balance.TLabel', 'Metric.TLabel', 'DownloadMetric.TLabel', 'Hero.TLabel'):
            s.configure(name, background=c['card'], foreground=c['fg'])
        s.configure('Card.TFrame', borderwidth=0, relief='flat')
        s.configure('Panel.TFrame', background=c['card'], borderwidth=1, relief='solid')
        s.configure('Surface.TFrame', background=c['card'])
        s.configure('Muted.TLabel', foreground=c['muted'])
        s.configure('CardMuted.TLabel', foreground=c['muted'])
        s.configure('Balance.TLabel', foreground=c['accent'] if self.mode == 'dark' else '#183e70')
        for name in ('TButton', 'TMenubutton'):
            s.configure(name, background=c['card'], foreground=c['fg'], arrowcolor=c['fg'], padding=(10, 6), borderwidth=0)
            s.map(name, background=[('disabled', c['disabled']), ('active', c['hover'])],
                  foreground=[('disabled', c['disabled_fg'])])
        s.configure('Accent.TButton', background=c['accent'], foreground=c['accent_fg'])
        s.map('Accent.TButton', background=[('disabled', c['disabled']), ('active', c['accent'])],
              foreground=[('disabled', c['disabled_fg']), ('active', c['accent_fg'])])
        for name in ('TEntry', 'TCombobox', 'TSpinbox'):
            s.configure(name, fieldbackground=c['input'], background=c['input'], foreground=c['fg'],
                        insertcolor=c['fg'], arrowcolor=c['fg'], padding=5)
            s.map(name, fieldbackground=[('disabled', c['disabled']), ('readonly', c['input'])],
                  foreground=[('disabled', c['disabled_fg']), ('readonly', c['fg'])],
                  selectbackground=[('!disabled', c['accent'])], selectforeground=[('!disabled', c['accent_fg'])])
        s.map('TCheckbutton', background=[('active', c['hover'])], foreground=[('disabled', c['disabled_fg'])])
        s.configure('Treeview', background=c['card'], fieldbackground=c['card'], foreground=c['fg'])
        s.map('Treeview', background=[('selected', c['accent'])], foreground=[('selected', c['accent_fg'])])
        s.configure('Treeview.Heading', background=c['input'], foreground=c['fg'])
        s.map('Treeview.Heading', background=[('active', c['hover'])])
        s.configure('Horizontal.TProgressbar', background=c['accent'], troughcolor=c['disabled'],
                    borderwidth=0, thickness=7)
        for name in ('Vertical.TScrollbar', 'Horizontal.TScrollbar'):
            s.configure(name, background=c['line'], troughcolor=c['bg'], arrowcolor=c['fg'])
        s.configure('Nav.TFrame', background=c['nav'])
        for name in ('Nav.TLabel', 'NavTitle.TLabel'):
            s.configure(name, background=c['nav'], foreground=c['nav_fg'])
        s.configure('Nav.TButton', background=c['nav'], foreground=c['nav_fg'],
                    borderwidth=0, padding=(10, 7), anchor='center' if self.mode=='dark' else 'w')
        s.map('Nav.TButton', background=[('active', '#25456b')], foreground=[('active', '#ffffff')])
        s.configure('Active.Nav.TButton', background=c['accent'], foreground=c['accent_fg'] if self.mode=='light' else c['fg'])
        for pattern, value in (('*Toplevel.background', c['bg']),
                               ('*Frame.background', c['bg']),
                               ('*Canvas.background', c['bg']),
                               ('*TCombobox*Listbox.background', c['input']),
                               ('*TCombobox*Listbox.foreground', c['fg']),
                               ('*TCombobox*Listbox.selectBackground', c['accent']),
                               ('*TCombobox*Listbox.selectForeground', c['accent_fg']),
                               ('*Text.background', c['input']), ('*Text.foreground', c['fg']),
                               ('*Text.insertBackground', c['fg'])):
            a.root.option_add(pattern, value)
        for widget in a._walk_widgets(a.root):
            if isinstance(widget, ttk.Combobox):
                popup = str(widget)+'.popdown.f.l'
                if a.root.tk.call('winfo', 'exists', popup):
                    a.root.tk.call(popup, 'configure', '-background', c['input'], '-foreground', c['fg'],
                                   '-selectbackground', c['accent'], '-selectforeground', c['accent_fg'])
        from .desktop_art import install_theme
        install_theme(a.root, s, self.mode, c)
        s.configure('MetricCard.TFrame', background=c['card'])
        s.configure('Hero.TLabel', background=c['card'], foreground=c['fg'])
        s.configure('Badge.TLabel', background=c['disabled'], foreground=c['fg'], padding=(12, 7))
        s.configure('Link.TButton',background=c['bg'],foreground=c['accent'])
        s.configure('TSeparator', background=c['line'])
        a._docs_menu.configure(background=c['card'], foreground=c['fg'],
                               activebackground=c['accent'], activeforeground=c['accent_fg'])
        self.settings_menu.configure(background=c['card'],foreground=c['fg'],
                                     activebackground=c['accent'],activeforeground=c['accent_fg'])
        a.footer.configure(foreground=c['error'] if getattr(a, '_footer_error', False) else c['muted'])

