from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
import unittest
from sumuww import keystore
from sumuww.address import encode_address,decode_address,AddressError
from sumuww.chain import Chain
from sumuww.fees import plan_payment,virtual_size
from sumuww.wallet import RegtestKey,sign_p2wpkh
from sumuww.transaction import Transaction,TxInput,TxOutput
from sumuww.profiles import PQ_LAB
from sumuww_pq.app_wallet import PQWalletKey
from sumuww_pq.contracts import multisig,script

class AppWalletTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.password='test-only-wallet-password'

    def test_app_single_wallet_backup_restore_and_network_binding(self):
        path=self.root/'wallet';key=keystore.create_wallet(path,self.password,network='pq-lab')
        self.assertIsInstance(key,PQWalletKey);self.assertFalse(key.is_hd)
        backup=self.root/'backup';keystore.backup_wallet(path,backup,self.password,network='pq-lab',expected_script=key.script_pubkey)
        restored=keystore.restore_wallet(backup,self.root/'restored',self.password,network='pq-lab')
        self.assertEqual(restored.address,key.address);self.assertEqual(backup.read_bytes(),path.read_bytes())
        with self.assertRaises(keystore.WalletAuthenticationError):keystore.load_wallet(path,'wrong-wallet-password',network='pq-lab')
        with self.assertRaises(keystore.WalletFormatError):keystore.load_wallet(path,self.password,network='sumuww')

    def test_seed_recovery_preserves_first_receive_and_child_addresses(self):
        path=self.root/'seed';key=keystore.create_hd_wallet(path,self.password,network='pq-lab')
        words=keystore.export_mnemonic(path,self.password,network='pq-lab',expected_script=key.script_pubkey)
        restored=keystore.recover_hd_wallet(self.root/'recovered',self.password,words,network='pq-lab')
        from sumuww_pq.app_wallet import recovery_words
        self.assertEqual(len(recovery_words(words)[1].split()),24);self.assertEqual(restored.address,key.address)
        for index,change in ((0,False),(1,False),(1,True),(2**31-1,True)):
            self.assertEqual(restored.child(index,change=change).address,key.child(index,change=change).address)
        self.assertNotEqual(key.child(1).address,key.child(1,change=True).address)
        with self.assertRaises(ValueError):key.child(2**31)

    def test_address_and_contract_roundtrips_reject_other_network(self):
        key=keystore.create_wallet(self.root/'wallet',self.password,network='pq-lab')
        for output in (key.script_pubkey,script(multisig(1,[key.public]))):
            address=encode_address(output,network='pq-lab')
            self.assertEqual(decode_address(address,network='pq-lab'),output)
            with self.assertRaises(AddressError):decode_address(address,network='sumuww')

    def test_existing_legacy_file_is_unchanged_and_still_opens(self):
        path=self.root/'legacy';key=keystore.create_wallet(path,self.password,network='regtest');before=path.read_bytes()
        self.assertNotIsInstance(keystore.load_wallet(path,self.password,network='regtest'),PQWalletKey)
        self.assertEqual(before,path.read_bytes())

    def test_app_fee_plan_signs_exact_confirmed_outputs_and_witness_size(self):
        alice=keystore.create_wallet(self.root/'alice',self.password,network='pq-lab')
        bob=keystore.create_wallet(self.root/'bob',self.password,network='pq-lab')
        legacy=RegtestKey.from_int(987654)
        with Chain(self.root/'node.sqlite',network='pq-lab',full_verification=True) as chain:
            first=chain.mine(legacy.script_pubkey,100)[0].transactions[0]
            migration=Transaction(2,(TxInput(first.txid(),0),),(TxOutput(first.outputs[0].value-10_000,alice.script),))
            migration=sign_p2wpkh(migration,0,first.outputs[0],legacy,low_r=True)
            chain.submit_transaction(migration);chain.mine(alice.script,1)
            plan=plan_payment(chain,alice.script,bob.script,100_000_000,rate='1')
            tx=plan.sign(alice)
            self.assertEqual(tx.serialize(False),plan.transaction.serialize(False))
            self.assertEqual(virtual_size(tx),plan.quote['estimated_vsize'])
            self.assertEqual(len(tx.inputs[0].witness[0]),3310)
            chain.submit_transaction(tx);chain.mine(alice.script,1)
            self.assertEqual(chain.balance(bob.script),100_000_000)

    def test_no_change_output_is_counted_when_exact_input_is_spent(self):
        alice=keystore.create_wallet(self.root/'alice',self.password,network='pq-lab')
        bob=keystore.create_wallet(self.root/'bob',self.password,network='pq-lab')
        legacy=RegtestKey.from_int(654321)
        with Chain(self.root/'node.sqlite',network='pq-lab') as chain:
            first=chain.mine(legacy.script_pubkey,100)[0].transactions[0]
            migration=Transaction(2,(TxInput(first.txid(),0),),(TxOutput(100_000,alice.script),))
            migration=sign_p2wpkh(migration,0,first.outputs[0],legacy,low_r=True)
            chain.submit_transaction(migration);chain.mine(alice.script,1)
            plan=plan_payment(chain,alice.script,bob.script,98_000,fixed_fee=2000)
            self.assertEqual(len(plan.transaction.outputs),1)
            tx=plan.sign(alice);self.assertEqual(virtual_size(tx),plan.quote['estimated_vsize'])
            chain.submit_transaction(tx)
