from pathlib import Path
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import patch
from tkinter import font as tkfont
from tests.test_desktop_pages import DesktopPageTests
from sumuww.app import _ConnectionDialog,tk,ttk
from sumuww.i18n import LANGUAGE_CODES

class DesktopDesignTests(DesktopPageTests):
 def test_device_row_does_not_oscillate_at_scrollbar_threshold(self):
  a=self.app;self.root.geometry('1320x820');a.set_language('tr');a.set_appearance('light')
  a._apply_status({'node':{'height':13500,'peers':10,'mining_ready':True},
   'wallet':{'address':'fixture','unlocked':True,'total_smw':'12345678.12345678'}})
  for _ in range(6):self.root.update();a._reflow_wrapping()
  values=[]
  for _ in range(5):
   self.root.update();a._reflow_wrapping();self.root.update()
   values.append((a._outer.winfo_height(),a._outer.winfo_reqheight(),a.appearance._hardware_inline))
   self.assertGreaterEqual(a._outer.winfo_height(),a._outer.winfo_reqheight())
  self.assertEqual(len(set(values)),1,values)

 def test_narrow_mining_buttons_settle_without_repeated_relayout(self):
  a=self.app;self.root.geometry('1100x820');a.set_language('fil')
  a._apply_status({'node':{'height':13500,'peers':10,'mining_ready':True},
   'wallet':{'address':'fixture','unlocked':True,'total_smw':'12345678.12345678'}})
  for mode in ('light','dark'):
   a.set_appearance(mode)
   for _ in range(5):self.root.update();a._reflow_wrapping()
   heights=[]
   for _ in range(6):
    self.root.update();a._reflow_wrapping();heights.append(a._outer.winfo_reqheight())
   self.assertEqual(len(set(heights)),1,(mode,heights))
   self.assertLessEqual(a.appearance.panels['send'].winfo_y()+a.appearance.panels['send'].winfo_height(),a._outer.winfo_height())

 def test_transfer_accepts_keyboard_input_while_mining_in_both_modes(self):
  a=self.app;a._wallet={'address':'fixture-wallet','unlocked':True}
  a._mining=a._mine_inflight=True
  for mode in ('light','dark'):
   a.set_appearance(mode);a.appearance.show_page('overview');a._sync_controls();self.root.update()
   a.manual_fee.set(True);a._sync_controls()
   for widget,value in ((a.send_to_entry,'recipient'),(a.amount_entry,'1.25'),(a.fee_entry,'2')):
    self.assertNotIn('disabled',widget.state())
    widget.focus_force();widget.delete(0,'end');self.root.update()
    for char in value:widget.event_generate('<KeyPress>',keysym='period' if char=='.' else char)
    self.root.update();self.assertEqual(widget.get(),value,(mode,str(widget)))
   self.assertNotIn('disabled',a.send_button.state())
   self.assertTrue(a._mining and a._mine_inflight)
  self.assertFalse(self.errors)

 def test_fonts_scale_with_window_and_keep_secondary_text_readable(self):
  a=self.app;sizes=[]
  for width,height in ((1100,700),(1320,900),(1600,1000),(1320,900)):
   self.root.geometry(f'{width}x{height}')
   for _ in range(3):self.root.update();a._reflow_wrapping()
   styles=ttk.Style(self.root)
   sizes.append(a._body_font_size)
   for style in ('TLabel','TEntry','Muted.TLabel','CardMuted.TLabel'):
    font=tkfont.Font(root=self.root,font=styles.lookup(style,'font'))
    self.assertGreaterEqual(font.cget('size'),11 if height<830 else 14,(style,width,height))
    if style!='TEntry':self.assertEqual(font.cget('weight'),'bold')
   self.assertLessEqual(a._outer.winfo_reqheight(),a._canvas.winfo_height()+2)
  self.assertGreater(sizes[2],sizes[0]);self.assertEqual(sizes[1],sizes[3])

 def test_device_indicator_keeps_saved_mode_across_partial_status_and_languages(self):
  a=self.app
  for mode in ('cpu','gpu'):
   a._apply_status({'node':{'height':13500},'mining':{'hardware':{'mode':mode}}})
   a._apply_status({'node':{'height':13501}})
   for language in ('en','ko','mn-Mong','en'):
    a.set_language(language)
    for theme in ('light','dark'):
     a.set_appearance(theme);self.root.update()
     self.assertEqual(a.hardware_text.get(),mode.upper())
     self.assertTrue(a.hardware_label.winfo_ismapped())
  self.assertFalse(self.errors)

 def test_device_indicator_changes_only_after_settings_are_saved(self):
  a=self.app;a._apply_status({'node':{'height':13500},'mining':{'hardware':{'mode':'cpu'}}})
  def select(mode,apply):
   def respond():
    dialog=next(w for w in self.root.winfo_children() if isinstance(w,tk.Toplevel))
    radios=[w for w in dialog.winfo_children() if isinstance(w,ttk.Radiobutton)]
    self.assertEqual([w.cget('text') for w in radios],['CPU','GPU'])
    next(w for w in radios if w.cget('text')==mode).invoke()
    next(w for w in a._walk_widgets(dialog) if isinstance(w,ttk.Button) and str(w.cget('text'))==('Apply' if apply else 'Cancel')).invoke()
   self.root.after(20,respond);a.hardware_button.invoke()
  select('GPU',False);self.assertEqual(a.hardware_text.get(),'CPU')
  future=Future()
  with patch.object(self.service,'configure_mining_hardware',return_value=future) as configure:
   select('GPU',True);configure.assert_called_once_with('gpu')
   self.assertEqual(a.hardware_text.get(),'CPU')
   future.set_result({'mode':'gpu'});a._pump()
   self.assertEqual(a.hardware_text.get(),'GPU')
  failed=Future()
  with patch.object(self.service,'configure_mining_hardware',return_value=failed),patch('sumuww.app.messagebox.showerror'):
   select('CPU',True);failed.set_exception(ValueError('settings not saved'));a._pump()
   self.assertEqual(a.hardware_text.get(),'GPU')
  self.assertFalse(self.errors)

 def test_top_menu_rows_are_centered_and_brand_is_larger(self):
  a=self.app;a.set_appearance('dark')
  self.root.geometry('1320x900')
  for language in ('en','ko'):
   a.set_language(language)
   for _ in range(5):self.root.update();a._reflow_wrapping()
   rows={}
   for button in a.appearance.buttons:rows.setdefault(button.winfo_y(),[]).append(button)
   for buttons in rows.values():
    left=min(b.winfo_x() for b in buttons);right=max(b.winfo_x()+b.winfo_width() for b in buttons)
    self.assertAlmostEqual((left+right)/2,a.appearance.links.winfo_width()/2,delta=3)
   style=ttk.Style(self.root)
   brand=tkfont.Font(root=self.root,font=style.lookup('NavTitle.TLabel','font'))
   body=tkfont.Font(root=self.root,font=style.lookup('TLabel','font'))
   self.assertGreater(brand.cget('size'),body.cget('size'))

 def test_mining_has_one_home_and_rules_stay_with_its_controls(self):
  a=self.app
  self.assertNotIn('mining',[page for _,page,_ in a.appearance.ROUTES])
  a._apply_status({'node':{'height':13884,'peers':3,'retarget_interval':10,'target_timespan':6000}})
  for mode in ('light','dark'):
   a.set_appearance(mode);a.appearance.show_page('overview');self.root.update()
   self.assertTrue(a.mining_rules_label.winfo_ismapped())
   self.assertIs(a.mining_rules_label.master,a.appearance.panels['mining'])
   self.assertTrue(a.hardware_button.winfo_ismapped())
   self.assertTrue(a.mine_start_button.winfo_ismapped())
   note=a.appearance.panels['mining'].winfo_children()[6]
   self.assertFalse(note.winfo_ismapped())
   a.mining_info_button.invoke();self.root.update();self.assertTrue(note.winfo_ismapped())
   a.mining_info_button.invoke();self.root.update();self.assertFalse(note.winfo_ismapped())
   a.appearance.show_page('nodes');self.root.update()
   self.assertFalse(a.mining_rules_label.winfo_ismapped())
   self.assertFalse(any(str(w.cget('textvariable'))==str(a.rules_text) for w in a._walk_widgets(a.appearance.panels['node']) if isinstance(w,ttk.Label)))
   a.appearance.scroll_to('mining');self.root.update()
   self.assertEqual(a.appearance.page,'overview')

 def test_progress_fill_tracks_zero_half_and_complete_in_both_modes(self):
  bar=ttk.Progressbar(self.root,mode='determinate',maximum=100)
  bar.place(x=300,y=400,width=400,height=20)
  for mode in ('light','dark'):
   self.app.set_appearance(mode)
   for value,filled in ((0,(False,False)),(50,(True,False)),(100,(True,True))):
    bar.configure(value=value);self.root.update()
    self.assertEqual(tuple(bar.identify(x,10).endswith('.pbar') for x in (100,300)),filled,(mode,value))
  bar.destroy()

 def test_connection_shortcuts_open_during_mining_without_changing_it(self):
  a=self.app;a._mining=a._mine_inflight=True;a._sync_controls()
  self.service.calls.clear()
  with patch('sumuww.app._ConnectionDialog',return_value=SimpleNamespace(result=None)) as dialog:
   for mode in ('light','dark'):
    a.set_appearance(mode)
    for button in (a.settings_button,a.appearance.utility_buttons[0]):
     self.assertNotIn('disabled',button.state());button.invoke()
     self.assertTrue(dialog.call_args.args[1]['_mining_active'])
     self.assertTrue(a._mining and a._mine_inflight)
    a.appearance.settings_menu.invoke(0)
    self.assertTrue(dialog.call_args.args[1]['_mining_active'])
  self.assertFalse(self.service.calls)

 def test_connection_dialog_requires_stopping_mining_before_apply(self):
  checked=[]
  def inspect():
   for child in self.root.winfo_children():
    if isinstance(child,_ConnectionDialog):
     checked.append(str(child.apply_button['state']))
     self.assertFalse(child.validate());child.cancel()
  self.root.after(100,inspect)
  dialog=_ConnectionDialog(self.root,{'listen':'127.0.0.1:0','peers':[],'_mining_active':True})
  self.assertIsNone(dialog.result);self.assertEqual(checked,['disabled'])

 def test_connection_dialog_background_matches_each_mode(self):
  for mode in ('light','dark'):
   self.app.set_appearance(mode);checked=[]
   def inspect():
    for child in self.root.winfo_children():
     if isinstance(child,_ConnectionDialog):
      checked.extend(str(widget.cget('background')) for widget in [child,*self.app._walk_widgets(child)]
                     if isinstance(widget,(tk.Toplevel,tk.Frame,tk.Canvas)))
      child.cancel()
   self.root.after(100,inspect)
   _ConnectionDialog(self.root,{'listen':'127.0.0.1:0','peers':[]})
   self.assertTrue(checked)
   self.assertEqual(set(checked),{self.app.appearance.colors['bg']},mode)

 def test_headings_stay_on_one_line_after_short_titles_all_languages(self):
  a=self.app
  for code in LANGUAGE_CODES:
   if code=='mn-Mong':continue
   a.set_language(code)
   for page in ('overview','history','nodes','wallet','history'):
    a.appearance.show_page(page)
    for _ in range(3):self.root.update();a._reflow_wrapping()
    title=a.page_title_label
    font=tkfont.Font(root=self.root,font=title.cget('font'))
    self.assertEqual(int(title.cget('wraplength')),0,code)
    self.assertLessEqual(title.winfo_height(),font.metrics('linespace')+8,(code,page))
    self.assertLessEqual(font.measure(a.page_title.get()),title.winfo_width()+2,(code,page))

 def test_overview_contains_transfer_and_wallet_actions_in_both_designs(self):
  a=self.app
  for mode in ('light','dark'):
   a.set_appearance(mode);a.appearance.show_page('overview');self.root.update()
   for control in (a.send_to_entry,a.amount_entry,a.send_button,a.appearance.hero_wallet,a.appearance.hero_backup,a.appearance.hero_restore):
    self.assertTrue(control.winfo_ismapped(),(mode,str(control)))
   if mode=='dark':
    p=a.appearance.panels
    self.assertEqual(p['node'].winfo_y(),p['hero'].winfo_y())
    self.assertLess(p['node'].winfo_y(),p['download'].winfo_y())
    self.assertLess(p['download'].winfo_y(),p['send'].winfo_y())
    self.assertEqual(p['send'].winfo_y(),p['mining'].winfo_y())
    self.assertTrue(a.appearance.dark_settings.winfo_ismapped())
