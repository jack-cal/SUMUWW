"""Navigation keeps live operations and form state while hiding other pages."""
from concurrent.futures import Future
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from sumuww.app import SumuwwApp, tk
from tests.test_appearance_actions import RecordedService

class DesktopPageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=tk.Tk();self.errors=[]
        self.root.report_callback_exception=lambda *a:self.errors.append(str(a[1]))
        self.service=RecordedService(Path(self.temp.name))
        self.app=SumuwwApp(self.root,self.service,language='en',language_path=Path(self.temp.name)/'lang.json')
        self.app._started=True
        self.root.geometry('1320x820')
        self.root.update()

    def tearDown(self):
        self.app._finish_close();self.temp.cleanup()

    def test_full_overview_fits_desktop_and_mongolian_restores_layout(self):
        a=self.app
        self.root.geometry('1320x900')
        a._apply_status({'node':{'height':13850,'peers':8,'mining_ready':True,
            'startup_download':{'phase':'blocks','blocks_received':12000,'bytes_received':38168166,'blocks_verified':11998}}})
        for language in ('en','ko','mn-Mong','en'):
            a.set_language(language)
            for mode in ('light','dark'):
                a.set_appearance(mode)
                for _ in range(4):self.root.update();a._reflow_wrapping()
                self.root.update()
                self.assertLessEqual(a._outer.winfo_reqheight(),a._canvas.winfo_height(),(language,mode))
                self.assertFalse(a._vertical_scroll.winfo_ismapped())
                if language=='mn-Mong':
                    for button in a.appearance.buttons:
                        self.assertIsNotNone(button._vertical_image)
                        self.assertEqual(str(button.cget('compound')),'none')
                else:
                    for frame in a._metric_frames:
                        self.assertEqual(str(frame.winfo_children()[2].grid_info()['column']),'0')
        self.assertFalse(self.errors)

    def test_only_selected_page_is_mapped_and_live_state_survives_navigation(self):
        a=self.app
        a._wallet={'address':'fixture-wallet','unlocked':True}
        a.send_address.set('fixture-recipient');a.send_amount.set('1.125')
        a._mining=a._mine_inflight=True;a._mine_target=25;a._mine_completed=4
        future=Future();a._watch(future,lambda result:None)
        for mode in ('light','dark'):
            a.set_appearance(mode)
            for button,(_,page,_) in zip(a.appearance.buttons,a.appearance.ROUTES):
                button.invoke();self.root.update()
                mapped={name for name,panel in a.appearance.panels.items()
                        if name not in ('header','footer') and panel.winfo_ismapped()}
                self.assertEqual(mapped,set(a.appearance.visible_panels),page)
                self.assertEqual(a.appearance.page,page)
                self.assertEqual(bool(a.appearance.panels['header'].winfo_ismapped()),mode!='dark')
                self.assertEqual(a.send_address.get(),'fixture-recipient')
                self.assertEqual(a.send_amount.get(),'1.125')
                self.assertTrue(a._mining and a._mine_inflight)
                self.assertEqual((a._mine_target,a._mine_completed),(25,4))
                self.assertTrue(any(f is future for f,*_ in a._pending))
        self.assertIsNone(a._blocks_dialog)
        self.assertIsNone(a._history_dialog)
        self.assertFalse(self.errors)

    def test_identical_status_does_not_rewrite_table_or_label(self):
        a=self.app
        status={'node':{'height':123,'peers':2,'startup_download':{'phase':'complete'}},
                'transactions':[{'txid':'a'*64,'net_amount':100,'confirmations':2}]}
        a._apply_status(status);self.root.update()
        writes=[];a.height_text.trace_add('write',lambda *args:writes.append(True))
        a.appearance.show_page('nodes');self.root.update()
        with patch.object(a.transaction_table,'delete',side_effect=AssertionError('unchanged rows were cleared')):
            for _ in range(10):a._apply_status(status)
        self.assertEqual(a.appearance.page,'nodes')
        self.assertFalse(writes)
        status['node']['height']=124;a._apply_status(status)
        self.assertEqual(a.height_text.get(),'124');self.assertEqual(len(writes),1)

    def test_wheel_is_pixel_based_and_navigation_resets_scroll(self):
        a=self.app
        a.appearance.show_page('wallet');self.root.update()
        a._canvas.configure(scrollregion=(0,0,1200,3000));a._canvas.yview_moveto(0)
        for _ in range(4):a._scroll_content(SimpleNamespace(delta=-30))
        self.root.after_cancel(a._scroll_job);a._flush_scroll()
        self.assertAlmostEqual(a._canvas.canvasy(0),42,delta=1)
        a.appearance.show_page('nodes');self.root.update()
        self.assertAlmostEqual(a._canvas.canvasy(0),0,delta=1)
        self.assertFalse(self.errors)

    def test_history_view_is_replaced_after_wallet_change(self):
        a=self.app
        a._wallet={'address':'first-wallet','unlocked':True}
        a.appearance.show_page('history');self.root.update()
        old=a.appearance.history_view
        a._wallet={'address':'second-wallet','unlocked':True}
        a.appearance.update_status();self.root.update()
        self.assertTrue(old._closed)
        self.assertIsNot(a.appearance.history_view,old)
        self.assertEqual(a.appearance.history_view._wallet_address,'second-wallet')
        a._wallet=None;a.appearance.update_status();self.root.update()
        self.assertIsNone(a.appearance.history_view)
        self.assertTrue(a.appearance.empty_history.winfo_ismapped())
        self.assertFalse(self.errors)

if __name__=='__main__':unittest.main()
