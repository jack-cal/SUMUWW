"""Populated pages, live mining captions, and full table-cell presentation."""
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
import tempfile
import tkinter as tk
from tkinter import font as tkfont
import unittest
from unittest.mock import patch

from sumuww.app import SumuwwApp
from sumuww.i18n import tr
from sumuww.rewards import reward_amounts
from sumuww.profiles import SUMUWW
from tests.test_appearance_actions import RecordedService


def resolved(value):
    f=Future();f.set_result(value);return f


class PopulatedService(RecordedService):
    network=SUMUWW
    def transaction_history(self,offset=0,limit=50):
        rows=[dict(txid=f'{i:064x}',height=13985-i,confirmations=i+1,coinbase=True,
                   net_amount=5_000_000_000,status='confirmed',
                   mining_reward=reward_amounts(5_000_100_000,13985-i,100_000)) for i in range(offset,offset+limit)]
        return resolved(dict(address='fixture-wallet',transactions=rows,total=150,offset=offset,height=13985))

    def block_history(self,offset=0,limit=50,height=None):
        if height is not None:offset=13985-height
        rows=[dict(hash=f'{i:064x}',height=13985-i,timestamp=1795892400-i*600,
                   producer_id='abcdef0123456789'*4,origin='other',transactions=3,proofs=1)
              for i in range(offset,offset+limit)]
        return resolved(dict(blocks=rows,total=13986,offset=offset,height=13985,stored_proofs=2800))

    def block_transactions(self,digest,offset=0,limit=50):
        return resolved(dict(block_hash=digest,height=13985,confirmations=1,total=60,offset=offset,
             transactions=[dict(txid='fedcba9876543210'*4,coinbase=True,output_total=5_000_000_000,inputs=[],
                                outputs=[dict(index=0,value=5_000_000_000,address='sumuww1qfixtureaddress',script='0014')])]))


def populate(app):
    app._started=True
    app._mining=app._mine_inflight=True
    app._mine_target=10000;app._mine_completed=0
    app._apply_status(dict(node=dict(height=13985,peers=2,mining_ready=True,retarget_interval=10,
        target_timespan=6000,dgw_activation_height=9000,dgw_interval_activation_height=9000,dgw_retarget_interval=10,startup_download={'phase':'complete'}),
        wallet=dict(address='fixture-wallet',path='fixture.json',unlocked=True,kind='hd',
                    total_smw='457200.00823572',available_smw='450000.00000000',immature_smw='7200.00823572',pending_smw='0.00000000'),
        mining=dict(state='mining',hardware={'mode':'gpu'})))
    app.mine_text.set(tr('Mining · {0}/{1} blocks completed · Network wait {2}s',0,10000,'1234.5'))


class ResponsiveContentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=tk.Tk();self.errors=[]
        self.root.report_callback_exception=lambda *args:self.errors.append(str(args[1]))
        self.app=SumuwwApp(self.root,PopulatedService(Path(self.temp.name)),language='ko',language_path=Path(self.temp.name)/'language.json')
        populate(self.app)

    def tearDown(self):
        self.app._finish_close();self.temp.cleanup()

    def settle(self):
        for _ in range(6):self.root.update();self.app._reflow_wrapping()
        self.root.update()

    def test_pages_fit_viewport_with_populated_data(self):
        a=self.app
        for width,height in ((1100,700),(1320,820),(1320,900)):
            self.root.geometry(f'{width}x{height}')
            for language in ('ko','en','de','mn-Mong'):
                a.set_language(language)
                for mode in ('light','dark'):
                    a.set_appearance(mode)
                    for _,page,_ in a.appearance.ROUTES:
                        a.appearance.show_page(page);self.settle()
                        self.assertLessEqual(a._outer.winfo_reqheight(),a._canvas.winfo_height()+2,(width,height,language,mode,page,a._body_font_size))
                        self.assertFalse(a._horizontal_scroll.winfo_ismapped(),(language,mode,page))
                        self.assertFalse(a._vertical_scroll.winfo_ismapped(),(language,mode,page))
        self.assertFalse(self.errors)

    def test_mining_caption_wraps_even_with_help_closed(self):
        a=self.app;self.root.geometry('1320x820');a.set_appearance('light')
        self.settle()
        label=a.appearance.panels['mining'].winfo_children()[5]
        self.assertFalse(a.appearance.mining_help_visible)
        self.assertGreater(int(label.cget('wraplength')),0)
        self.assertLessEqual(label.winfo_reqwidth(),label.winfo_width()+2)
        self.assertLessEqual(label.winfo_reqheight(),label.winfo_height()+2)
        self.assertIn('1234.5',a.mine_text.get())

    def test_wallet_fits_after_switching_from_vertical_language(self):
        a=self.app;self.root.geometry('1100x700')
        for language in ('mn-Mong','ta','fil','sr','mn','ko'):
            a.set_language(language)
            for mode in ('light','dark'):
                a.set_appearance(mode);a.appearance.show_page('wallet');self.settle()
                self.assertLessEqual(a._outer.winfo_reqheight(),a._canvas.winfo_height()+2,(language,mode))
                self.assertFalse(a._vertical_scroll.winfo_ismapped(),(language,mode))
                for button in a._wallet_buttons:
                    self.assertLessEqual(button.winfo_reqwidth(),button.winfo_width()+2)
                    self.assertLessEqual(button.winfo_reqheight(),button.winfo_height()+2)
        self.assertFalse(self.errors)

    def test_table_preserves_full_values_and_displays_all_columns(self):
        a=self.app;self.root.geometry('1320x820')
        for mode in ('light','dark'):
            a.set_appearance(mode)
            for page in ('history','blocks'):
                a.appearance.show_page(page);self.settle()
                view=a.appearance.history_view if page=='history' else a.appearance.block_view
                table=view.table
                self.assertGreater(len(table.get_children()),0)
                self.assertLessEqual(sum(table.column(c,'width') for c in table._columns()),table.winfo_width())
                for label in table._header_labels.values():
                    self.assertLessEqual(label.winfo_reqwidth(),label.winfo_width()+2)
                    self.assertLessEqual(label.winfo_reqheight(),label.winfo_height()+2)
                font=tkfont.Font(root=self.root,font=table._cell_font)
                for (item,column),(wrapped,inset,vertical,_) in table._wrapped_cells.items():
                    original=table._cell_value(item,column)
                    if (item,column) not in table._abbreviated_cells:
                        self.assertEqual(wrapped.replace('\n',''),original.replace('\n',''))
                    else:self.assertIn('…',wrapped)
                    if not vertical:
                        for line in wrapped.split('\n'):
                            self.assertLessEqual(font.measure(line),table.column(column,'width')-12-inset+1)
                if page=='blocks':
                    first=table.get_children()[0];table._select_row(first);self.settle()
                    self.assertEqual(view.detail['block_hash'],first)
                    view.transactions._toggle_row('tx-0');self.settle()
                    self.assertTrue(view.transactions.item('tx-0','open'))
                    self.assertFalse(view.transactions.exists('tx-0-pending'))
                else:
                    self.assertLessEqual(table._fit_row_height,font.metrics('linespace')*2+8)
                    first=table.get_children()[0];original=table.set(first,'txid')
                    self.assertEqual(len(original),64)
                    table._activate_cell(first,'txid');self.root.update()
                    box=next(w for w in table._value_dialog.winfo_children() if isinstance(w,tk.Text))
                    self.assertEqual(box.get('1.0','end-1c'),original)
                    with patch.object(table,'clipboard_clear'),patch.object(table,'clipboard_append') as copy:
                        table._copy_selected_value();copy.assert_called_once_with(original)
                    table._close_value_dialog()
                    before=set(table._labels_by_cell)
                    table.yview_scroll(3,'units');self.settle()
                    self.assertNotEqual(before,set(table._labels_by_cell))
                    table.yview_moveto(0);self.settle()
        self.assertFalse(self.errors)


if __name__=='__main__':unittest.main()
