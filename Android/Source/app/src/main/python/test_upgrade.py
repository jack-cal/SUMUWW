from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from sumuww.chain import Chain
from sumuww.profiles import REGTEST,SUMUWW
from sumuww.wallet import RegtestKey,sign_p2wpkh
from sumuww.transaction import Transaction,TxInput,TxOutput
from sumuww.keystore import create_hd_wallet,export_mnemonic,recover_hd_wallet
from sumuww.errors import InvalidTransaction,StorageError
from sumuww_pq.upgrade import Upgrade
from sumuww_pq.app_wallet import PQWalletKey
from sumuww_pq.wallet import sign_input


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.path=self.root/'chain.sqlite';self.old=RegtestKey.from_int(937617)
        self.schedule=Upgrade('regtest',REGTEST.genesis.block_hash().hex(),101,102)
        self.key=PQWalletKey(b'k'*32,REGTEST,False)

    def test_existing_chain_and_coins_migrate_without_reset(self):
        with Chain(self.path,boundary_activation=3) as c:
            blocks=c.mine(self.old.script_pubkey,100);old_tip=c.tip_hash;old_state=c.state_commitment()
        with Chain(self.path,boundary_activation=3,pq_upgrade=self.schedule,full_verification=True) as c:
            self.assertEqual(c.tip_hash,old_tip);self.assertEqual(c.state_commitment(),old_state)
            original=blocks[0].transactions[0]
            tx=Transaction(2,(TxInput(original.txid(),0),),(TxOutput(original.outputs[0].value-10000,self.key.script),))
            tx=sign_p2wpkh(tx,0,original.outputs[0],self.old,low_r=True)
            c.submit_transaction(tx);c.mine(self.key.script,1)
            self.assertEqual(c.balance(self.key.script),tx.outputs[0].value+5_000_000_000+10000)
            old_coin=blocks[1].transactions[0]
            migrated=Transaction(2,(TxInput(old_coin.txid(),0),),(TxOutput(old_coin.outputs[0].value-10000,self.key.script),))
            migrated=sign_p2wpkh(migrated,0,old_coin.outputs[0],self.old,low_r=True)
            c.submit_transaction(migrated)
            invalid=Transaction(2,(TxInput(tx.txid(),0),),(TxOutput(tx.outputs[0].value-10000,self.old.script_pubkey),))
            invalid=sign_input(invalid,0,tx.outputs,self.key,REGTEST.genesis.block_hash().hex())
            with self.assertRaises(InvalidTransaction):c.submit_transaction(invalid)
            recipient=PQWalletKey(b'r'*32,REGTEST,False)
            spend=replace(invalid,outputs=(TxOutput(tx.outputs[0].value-10000,recipient.script),))
            spend=sign_input(spend,0,tx.outputs,self.key,REGTEST.genesis.block_hash().hex())
            c.submit_transaction(spend);c.mine(self.key.script,1)
            saved=(c.tip_hash,c.state_commitment())
            self.assertEqual(c.get_block(old_tip).serialize(),blocks[-1].serialize())
        with Chain(self.path,boundary_activation=3,pq_upgrade=self.schedule,full_verification=True) as c:
            self.assertEqual((c.tip_hash,c.state_commitment()),saved)
        with self.assertRaises(StorageError):Chain(self.path,boundary_activation=3)
        with self.assertRaises(ValueError):Chain(self.path,boundary_activation=3,pq_upgrade=replace(self.schedule,outputs_only=103))

    def test_retroactive_activation_rejects_without_poisoning_database(self):
        with Chain(self.path) as c:c.mine(self.old.script_pubkey,3);saved=c.tip_hash
        with self.assertRaises(ValueError):Chain(self.path,pq_upgrade=replace(self.schedule,activation=2,outputs_only=3))
        with Chain(self.path) as c:self.assertEqual(c.tip_hash,saved)

    def test_conflicting_legacy_boundary_does_not_persist_upgrade(self):
        with Chain(self.path,boundary_activation=3) as c:
            c.mine(self.old.script_pubkey,2);saved=c.tip_hash
        with self.assertRaises(StorageError):
            Chain(self.path,boundary_activation=101,pq_upgrade=self.schedule)
        with Chain(self.path,boundary_activation=3) as c:
            self.assertEqual(c.tip_hash,saved)
            self.assertIsNone(c.connection.execute("SELECT 1 FROM sqlite_master WHERE name='pq_transaction_config'").fetchone())

    def test_schedule_accepts_formatted_json_but_rejects_duplicate_fields(self):
        import json
        file=self.root/'pq-upgrade.json'
        file.write_text(json.dumps(self.schedule.record(),indent=2)+'\n',encoding='utf-8')
        self.assertEqual(Upgrade.load(file,REGTEST),self.schedule)
        file.write_text(json.dumps(self.schedule.record())[:-1]+',"activation":101}',encoding='utf-8')
        with self.assertRaises(ValueError):Upgrade.load(file,REGTEST)

    def test_rejected_policy_options_roll_back_entire_upgrade(self):
        cases=[({'spending_activation':10},{'spending_activation':11}),
               ({'spending_activation':10},{'spending_activation':None}),
               ({},{'spending_activation':-1}),
               ({'htlc_activation':10},{'htlc_activation':11}),
               ({'boundary_activation':3},{'boundary_activation':4})]
        for number,(original,changed) in enumerate(cases):
            with self.subTest(original=original,changed=changed):
                path=self.root/f'atomic-{number}.sqlite'
                with Chain(path,**original) as c:
                    c.mine(self.old.script_pubkey,2);state=c.state_commitment()
                with self.assertRaises((StorageError,ValueError)):
                    Chain(path,pq_upgrade=self.schedule,**changed)
                with Chain(path,**original,full_verification=True) as c:
                    self.assertEqual(c.state_commitment(),state)
                    self.assertEqual(c.connection.execute("SELECT name FROM sqlite_master WHERE name LIKE 'pq_%'").fetchall(),[])

    def test_history_verification_failure_rolls_back_new_rules(self):
        from unittest.mock import patch
        with Chain(self.path) as c:
            c.mine(self.old.script_pubkey,2);state=c.state_commitment()
        with patch.object(Chain,'verify_persisted_state',side_effect=StorageError('Injected replay failure')):
            with self.assertRaisesRegex(StorageError,'Injected'):
                Chain(self.path,pq_upgrade=self.schedule,full_verification=True)
        with Chain(self.path,full_verification=True) as c:
            self.assertEqual(c.state_commitment(),state)
            self.assertEqual(c.connection.execute("SELECT name FROM sqlite_master WHERE name LIKE 'pq_%'").fetchall(),[])

    def test_wallet_upgrade_uses_original_coinbase_rules(self):
        from sumuww.block import build_coinbase
        from sumuww.fees import plan_payment
        with Chain(self.path) as c:c.mine(self.old.script_pubkey,100)
        with Chain(self.path,pq_upgrade=self.schedule) as c:
            path=c._path(c.tip_hash)
            coinbase=build_coinbase(len(path),self.key.script,0,0,bytes(32),bytes(32))
            self.assertEqual(c.boundary.template_coinbase(coinbase,path),coinbase)
            plan=plan_payment(c,self.old.script_pubkey,self.key.script,100_000_000)
            self.assertGreater(plan.quote['fee_units'],0)
            self.assertIsNone(c.connection.execute(
                "SELECT name FROM sqlite_master WHERE name='pq_link_config'").fetchone())


    def test_seed_format_keeps_legacy_and_pq_wallets_distinct(self):
        password='test-only-recovery-password'
        legacy=create_hd_wallet(self.root/'legacy',password,network='regtest')
        pq=create_hd_wallet(self.root/'pq',password,network='regtest',post_quantum=True)
        old_words=export_mnemonic(self.root/'legacy',password,network='regtest')
        new_words=export_mnemonic(self.root/'pq',password,network='regtest')
        self.assertEqual(len(old_words.split()),24);self.assertTrue(new_words.startswith('[SUMUWW-PQ-1]'))
        self.assertEqual(recover_hd_wallet(self.root/'restore-old',password,old_words,network='regtest').address,legacy.address)
        self.assertEqual(recover_hd_wallet(self.root/'restore-new',password,new_words,network='regtest').address,pq.address)

    def test_network_binding_and_immediate_public_wallet_rules(self):
        with self.assertRaises(ValueError):self.schedule.validate(SUMUWW)
        with self.assertRaises(ValueError):Upgrade('dora',SUMUWW.genesis.block_hash().hex(),9000,9100).validate(SUMUWW)
        with Chain(self.path,network='sumuww') as c:
            self.assertIsNone(c.pq_policy.activation)
            self.assertIsNone(c.pq_policy.outputs_only)
            self.assertTrue(c.pq_policy.active_at(1))
