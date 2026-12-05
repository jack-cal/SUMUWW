from pathlib import Path
from unittest.mock import patch
import unittest
import test_pc_ui_audit as base
from sumuww.app_service import AppService
from sumuww.chain import Chain
from sumuww.keystore import create_wallet,load_wallet
from sumuww.profiles import REGTEST
from sumuww.i18n import LANGUAGES,tr
from sumuww_pq.upgrade import Upgrade

class PqControls(base.PcControlFixture, unittest.TestCase):
 def setUp(self):
  def factory(folder,**kwargs):
   old=create_wallet(folder/'old.json',base.PASSWORD,network='regtest')
   with Chain(folder/'node.sqlite') as chain:chain.mine(old.script_pubkey,100)
   self.saved=(folder/'old.json').read_bytes();self.old=old
   return AppService(folder,**kwargs,pq_upgrade=Upgrade('regtest',REGTEST.genesis.block_hash().hex(),101,102))
  with patch.object(base,'AppService',side_effect=factory):super().setUp()
  self.service.open_wallet('old.json',base.PASSWORD).result(15)
  self.app._request_status();self.pump(lambda:self.app._wallet and self.app._wallet['unlocked'])

 def test_cancel_hardware_dialog_preserves_open_wallet_controls(self):
  self.assertEqual('disabled', str(self.app.create_button.cget('state')))
  self.assertEqual('normal', str(self.app.migrate_button.cget('state')))
  def cancel(dialog):
   button = next(widget for widget in self.widgets(dialog)
                 if isinstance(widget, base.ttk.Button) and str(widget.cget('text')) == str(tr('Cancel')))
   button.invoke()
  self.dialog_action(cancel)
  self.assertEqual('disabled', str(self.app.create_button.cget('state')))
  self.assertEqual('normal', str(self.app.migrate_button.cget('state')))
  self.assertEqual(self.service.status().result(10)['wallet']['address'], self.old.address)

 def test_migration_button_languages_cancel_and_confirm(self):
  for code,_ in LANGUAGES:
   self.assertTrue(self.app.set_language(code));self.root.update()
   self.assertEqual(str(self.app.migrate_button.cget('text')),str(tr('Send'))+' → PQ')
  self.app.set_language('en');self.root.update()
  target=self.folder/'node/wallet-pq.json'
  with patch.object(self.app,'_choose_file',return_value=target),patch.object(self.app,'_password',return_value=base.PASSWORD),patch('sumuww.app.messagebox.showerror') as errors:
   with patch('sumuww.app.messagebox.askyesno',return_value=False) as review:
    self.app.migrate_button.invoke();self.pump(lambda:review.called and not self.app._busy)
    self.assertIn(load_wallet(target,base.PASSWORD,network='regtest').address,str(review.call_args))
    self.assertEqual(self.service.status().result(10)['wallet']['address'],self.old.address)
   with patch('sumuww.app.messagebox.askyesno',return_value=True) as review:
    self.app.migrate_button.invoke();self.pump(lambda:review.called and not self.app._busy)
   errors.assert_not_called()
  self.assertEqual((self.folder/'node/old.json').read_bytes(),self.saved)
  self.assertEqual(self.service.status().result(10)['wallet']['address'],load_wallet(target,base.PASSWORD,network='regtest').address)

if __name__=='__main__':unittest.main()
