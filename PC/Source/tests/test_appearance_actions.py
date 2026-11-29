"""Invoke desktop controls in every language and mode with isolated service boundaries."""
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from sumuww.app import SumuwwApp, tk, ttk
from sumuww.i18n import LANGUAGE_CODES
from sumuww.profiles import REGTEST
from sumuww.keystore import WalletKey
from coincurve import PrivateKey


class RecordedService:
    network=REGTEST
    def __init__(self,directory):self.directory=directory;self.calls=[]
    def __getattr__(self,name):
        def call(*args,**kwargs):
            self.calls.append((name,args,kwargs))
            return Future()
        return call


class DesktopActionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='sumuww-buttons-')
        self.directory=Path(self.temp.name)
        self.root=tk.Tk();self.root.withdraw();self.errors=[]
        self.root.report_callback_exception=lambda *a:self.errors.append(str(a[1]))
        self.service=RecordedService(self.directory)
        self.app=SumuwwApp(self.root,self.service,language='en',language_path=self.directory/'lang.json')
        self.app._started=True
        # Drive futures explicitly; startup/polling timers are outside button routing.
        for timer in self.root.tk.splitlist(self.root.tk.call('after','info')):
            self.root.tk.call('after','cancel',timer)
        self.wallet={'address':WalletKey(PrivateKey((9).to_bytes(32,'big')),REGTEST).address,'path':'fixture.json','unlocked':True,'kind':'hd'}
        self.node={'height':13500,'peers':2,'mining_ready':True}

    def tearDown(self):
        self.app._finish_close();self.temp.cleanup()

    def reset(self,unlocked=True):
        a=self.app
        a._pending.clear();a._busy=a._dialog_open=a._mining=a._mine_inflight=False
        a._wallet=dict(self.wallet,unlocked=unlocked)
        a._node_snapshot=dict(self.node)
        a._status_inflight=False
        a._sync_controls();self.service.calls.clear()

    def invoked(self,button,expected,unlocked=True):
        self.reset(unlocked)
        self.assertNotIn('disabled',button.state())
        button.invoke()
        self.assertIn(expected,[c[0] for c in self.service.calls])
        self.assertFalse(self.errors)

    def test_every_main_button_in_all_68_language_mode_combinations(self):
        a=self.app
        connection=dict(listen='127.0.0.1:0',peers=[],allow_internet=False,allow_lan=False,advertise='',auto_address=True)
        with patch.object(a,'_choose_file',return_value=self.directory/'fixture.json'), \
             patch.object(a,'_password',return_value='test-only-password'), \
             patch('sumuww.app._RecoveryPhraseDialog',side_effect=lambda *a,**k:SimpleNamespace(result='test phrase')), \
             patch('sumuww.app._ConnectionDialog',return_value=SimpleNamespace(result=connection)), \
             patch('sumuww.app._PrivacyDialog',return_value=SimpleNamespace(result={'mode':'direct'})), \
             patch('sumuww.app._PrivacyHelpDialog',return_value=SimpleNamespace(result=True)), \
             patch('sumuww.privacy_ui.load_hidden',return_value={}), \
             patch('sumuww.app._RpcDialog',return_value=SimpleNamespace(result={'enabled':False,'port':18443})), \
             patch('sumuww.app.webbrowser.open',return_value=True) as browser, \
             patch('sumuww.app.os.startfile',create=True) as document, \
             patch.object(self.root,'clipboard_clear') as clear, \
             patch.object(self.root,'clipboard_append') as clipboard:
            privacy=next(w for w in a._walk_widgets(a._outer) if getattr(getattr(w,'_localized_text',None),'key',None)=='IP protection')
            for lang in LANGUAGE_CODES:
                self.reset();a.set_language(lang)
                for mode in ('light','dark'):
                    with self.subTest(language=lang,mode=mode):
                        self.reset();a.set_appearance(mode)
                        for button,method,unlocked in (
                            (a.create_button,'create_wallet',False),(a.open_button,'open_wallet',False),
                            (a.restore_button,'restore_wallet',False),(a.seed_create_button,'create_seed_wallet',False),
                            (a.seed_recover_button,'recover_seed_wallet',False),(a.lock_button,'lock_wallet',True),
                            (a.backup_button,'backup_wallet',True),(a.seed_show_button,'recovery_phrase',True),
                            (a.settings_button,'configure_network',True),(privacy,'configure_privacy',True),
                            (a.rpc_button,'configure_rpc',True)):
                            self.invoked(button,method,unlocked)
                        a.peer_endpoint.set('127.0.0.1:18444');self.invoked(a.peer_button,'add_peer')
                        self.reset();a.address_text.set(self.wallet['address']);a.copy_button.invoke()
                        clipboard.assert_called_with(self.wallet['address']);self.assertTrue(clear.called)
                        a.send_address.set(WalletKey(PrivateKey((10).to_bytes(32,'big')),REGTEST).address);a.send_amount.set('1')
                        self.invoked(a.send_button,'prepare_payment')
                        quote_future=a._pending[-1][0]
                        quote_future.set_result({'quote_id':'fixture-quote','amount_smw':'1','fee_smw':'0.00000141','total_smw':'1.00000141'})
                        with patch('sumuww.app.messagebox.askyesno',return_value=True):a._pump()
                        self.assertIn('submit_payment',[c[0] for c in self.service.calls])
                        self.invoked(a.mine_start_button,'mine_one')
                        a.mine_stop_button.invoke();self.assertIn('cancel_mining',[c[0] for c in self.service.calls])
                        self.reset();a.manual_fee.set(False);a.manual_fee_button.invoke()
                        self.assertTrue(a.manual_fee.get());self.assertEqual(str(a.fee_entry['state']),'normal')
                        a.manual_fee_button.invoke();self.assertFalse(a.manual_fee.get())
                        for index in range(3):
                            a.fee_preset.current(index);a.fee_preset.event_generate('<<ComboboxSelected>>')
                            self.assertEqual(a.fee_preset.current(),index)
                        for button in (a.blocks_button,a.all_history_button):
                            self.invoked(button,'block_history');a._blocks_dialog.close()
                        self.invoked(a.history_button,'transaction_history');a._history_dialog.close()
                        self.reset()
                        for index in range(5):
                            document.reset_mock();a._docs_menu.invoke(index);self.assertEqual(document.call_count,1)
                        a.appearance.utility_buttons[2].invoke();self.assertTrue(browser.called)
                        for button,(_,page,_) in zip(a.appearance.buttons,a.appearance.ROUTES):
                            button.invoke()
                            self.assertEqual(a.appearance.page,page)
                            self.assertEqual(str(button['style']),'Active.Nav.TButton')
                        self.assertIsNone(a._blocks_dialog)
                        self.assertIsNotNone(a.appearance.block_view)
                        self.assertIsNotNone(a.appearance.history_view)
                        self.assertFalse(self.errors)

    def test_hardware_apply_cancel_and_update_dialog_controls(self):
        a=self.app
        for lang in LANGUAGE_CODES:
            self.reset();a.set_language(lang)
            for mode in ('light','dark'):
                self.reset();a.set_appearance(mode)
                def close_hardware():
                    for dialog in self.root.winfo_children():
                        if isinstance(dialog,tk.Toplevel):
                            button=next(w for w in a._walk_widgets(dialog) if getattr(getattr(w,'_localized_text',None),'key',None)=='Apply')
                            button.invoke();return
                self.root.after(0,close_hardware)
                a.hardware_button.invoke()
                self.assertIn('configure_mining_hardware',[c[0] for c in self.service.calls])
                self.reset()
                with patch('threading.Thread.start'),patch('sumuww.app.webbrowser.open',return_value=True) as browser:
                    a.update_button.invoke();dialog=a._update_dialog
                    self.assertIsNotNone(dialog)
                    buttons={getattr(getattr(w,'_localized_text',None),'key',None):w for w in a._walk_widgets(dialog) if isinstance(w,ttk.Button)}
                    buttons['Open download page'].invoke();self.assertTrue(browser.called)
                    buttons['Close'].invoke();self.assertIsNone(a._update_dialog)
        self.assertFalse(self.errors)

    def test_close_while_ttk_download_animation_is_running(self):
        self.app.startup_download.display({'phase':'blocks'})
        self.root.update_idletasks()
        self.app._finish_close()
        self.assertTrue(self.app._destroyed)


if __name__=='__main__':unittest.main()
