"""Switch desktop layouts without disturbing wallet, payment or mining state."""
from concurrent.futures import Future
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sumuww.appearance import load_appearance, save_appearance, PALETTES


class PreferenceTests(unittest.TestCase):
    def test_invalid_or_absent_preferences_use_light_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'ui-appearance.json'
            self.assertEqual(load_appearance(path), 'light')
            for value in ('{broken', '[]', 'null', 'x'*5000,
                          json.dumps({'schema_version':True,'mode':'dark'}),
                          json.dumps({'schema_version':1,'mode':['dark']}),
                          json.dumps({'schema_version':1,'mode':'other'})):
                path.write_text(value,encoding='utf-8')
                self.assertEqual(load_appearance(path), 'light')

    def test_persistence_and_failed_atomic_write(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'ui-appearance.json'
            save_appearance('dark',path)
            self.assertEqual(load_appearance(path),'dark')
            before=path.read_bytes()
            with patch('sumuww.appearance.os.replace',side_effect=PermissionError):
                with self.assertRaises(OSError):save_appearance('light',path)
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(list(path.parent.iterdir()),[path])

    def test_wallet_destination_guard_is_applied(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'ui-appearance.json'
            with patch('sumuww.appearance.reject_wallet_overwrite',side_effect=ValueError('wallet')):
                with self.assertRaises(OSError):save_appearance('dark',path)
            self.assertFalse(path.exists())


class AppearanceTests(unittest.TestCase):
    def setUp(self):
        from sumuww.app import SumuwwApp, tk
        from tests.test_i18n import FakeService
        self.temp=tempfile.TemporaryDirectory()
        self.directory=Path(self.temp.name)
        self.root=tk.Tk();self.root.withdraw()
        self.errors=[]
        self.root.report_callback_exception=lambda *args:self.errors.append(args)
        self.service=FakeService(self.directory)
        self.app=SumuwwApp(self.root,self.service,language='en',language_path=self.directory/'language.json')
        self.app._started=True

    def tearDown(self):
        self.app._finish_close()
        self.temp.cleanup()

    def test_switch_preserves_live_payment_mining_and_widget_commands(self):
        app=self.app
        variables=(app.send_address,app.send_amount,app.send_fee,app.mine_count,app.peer_endpoint)
        values=('dora1qtyped','1.23456789','2','41','node.example:18444')
        for var,value in zip(variables,values):var.set(value)
        app.manual_fee.set(True);app.fee_preset.current(2)
        app._wallet={'address':'fixture-address','unlocked':True}
        app._mining=app._mine_inflight=True
        app._mine_target=41;app._mine_completed=3
        app._watch(Future(),lambda result:None)
        pending=list(app._pending)
        commands={button:button.cget('command') for button in
                  (*app._wallet_buttons,app.send_button,app.mine_start_button,app.mine_stop_button)}
        for mode in ('dark','light','dark'):
            self.assertTrue(app.set_appearance(mode))
            self.root.update_idletasks()
            self.assertEqual(tuple(v.get() for v in variables),values)
            self.assertEqual(app._pending,pending)
            self.assertTrue(app._mining and app._mine_inflight)
            self.assertEqual((app._mine_completed,app._mine_target),(3,41))
            self.assertEqual(app._wallet,{'address':'fixture-address','unlocked':True})
            self.assertTrue(app.manual_fee.get());self.assertEqual(app.fee_preset.current(),2)
            self.assertEqual({b:b.cget('command') for b in commands},commands)
            self.assertEqual(self.service.start_calls,0)
            self.assertEqual(load_appearance(app.appearance.path),mode)
        self.assertFalse(self.errors)

    def test_saved_dark_mode_is_loaded_by_new_window(self):
        self.app.set_appearance('dark');self.app._finish_close()
        from sumuww.app import SumuwwApp, tk
        self.root=tk.Tk();self.root.withdraw()
        self.app=SumuwwApp(self.root,self.service,language='en')
        self.app._started=True
        self.assertEqual(self.app.appearance.mode,'dark')
        self.assertEqual(self.app.theme_combo.current(),1)
        self.assertEqual(self.app._style.lookup('TLabel','foreground'),PALETTES['dark']['fg'])

    def test_all_languages_switch_both_layouts_without_callback_errors(self):
        from sumuww.i18n import LANGUAGE_CODES
        for language in LANGUAGE_CODES:
            with self.subTest(language=language):
                self.assertTrue(self.app.set_language(language))
                for mode in ('dark','light'):
                    self.assertTrue(self.app.set_appearance(mode))
                    self.root.update_idletasks()
                    self.assertEqual(self.app._style.lookup('CardMuted.TLabel','foreground'),PALETTES[mode]['muted'])
                    buttons = self.app._wallet_buttons
                    self.assertEqual(set(buttons), {
                        self.app.create_button, self.app.open_button, self.app.lock_button,
                        self.app.backup_button, self.app.restore_button, self.app.seed_create_button,
                        self.app.seed_show_button, self.app.seed_recover_button, self.app.migrate_button,
                    })
                    self.assertTrue(all(button.winfo_manager() == 'grid' for button in buttons))
                    self.assertEqual(self.app.fee_preset.winfo_manager(),'grid')
        self.assertFalse(self.errors)

    def test_failed_save_keeps_selected_layout(self):
        with patch('sumuww.appearance.save_appearance',side_effect=PermissionError):
            self.assertFalse(self.app.set_appearance('dark'))
        self.assertEqual(self.app.appearance.mode,'light')
        self.assertEqual(self.app.theme_combo.current(),0)
        self.assertTrue(self.app._footer_error)

    def test_status_and_download_progress_still_update_after_switch(self):
        app=self.app
        for mode in ('dark','light'):
            app.set_appearance(mode)
            app._apply_status({'node':{'height':120,'peers':[{},{}],'startup_download':{
                'phase':'blocks','blocks_received':100,'bytes_received':1048576,'blocks_verified':98}}})
            self.assertEqual(app.height_text.get(),'120')
            self.assertEqual(app.peer_count_text.get(),'2')
            self.assertTrue(app.startup_download.animated)
            app._apply_status({'node':{'height':121,'peers':3,'startup_download':{'phase':'complete'}}})
            self.assertFalse(app.startup_download.animated)
            self.assertEqual(float(app.startup_download.progress['value']),100)


if __name__=='__main__':unittest.main()
