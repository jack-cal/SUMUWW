from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from sumuww.app_service import AppService
from sumuww.chain import Chain
from sumuww.keystore import create_wallet
from sumuww.profiles import PQ_LAB
from sumuww.wallet import RegtestKey, sign_p2wpkh
from sumuww.transaction import Transaction, TxInput, TxOutput
from sumuww.fees import virtual_size
from sumuww_pq.crypto import Identity


class AppIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.password='temporary-test-password';self.identity=Identity()
        self.alice=create_wallet(self.root/'alice.wallet',self.password,network='pq-lab')
        self.bob=create_wallet(self.root/'bob.wallet',self.password,network='pq-lab')
        legacy=RegtestKey.from_int(876124)
        with Chain(self.root/'node.sqlite',network='pq-lab',pq_link_activation=101) as chain:
            reward=chain.mine(legacy.script_pubkey,100)[0].transactions[0]
            transaction=Transaction(2,(TxInput(reward.txid(),0),),(TxOutput(reward.outputs[0].value-10_000,self.alice.script_pubkey),))
            transaction=sign_p2wpkh(transaction,0,reward.outputs[0],legacy,low_r=True)
            chain.submit_transaction(transaction);chain.boundary.set_identity(self.identity)
            chain.mine(self.alice.script_pubkey,1)
        self.service=self.new_service()
        self.addCleanup(lambda:self.service.stop().result(timeout=30))
        self.service.start().result(timeout=30)
        self.service.open_wallet('alice.wallet',self.password).result(timeout=10)

    def new_service(self):
        return AppService(self.root,network='pq-lab',pq_link_activation=101,pq_identity=self.identity,
            pq_auto=False,listen='127.0.0.1:0',peers=[],allow_lan=False,allow_internet=False,auto_address=False)

    def test_quote_submit_mine_history_and_restart(self):
        quote=self.service.prepare_payment(self.bob.address,'1').result(timeout=10)
        result=self.service.submit_payment(quote['quote_id']).result(timeout=10)
        self.assertEqual(result['fee_smw'],quote['fee_smw'])
        mined=self.service.mine_one().result(timeout=30)
        history=self.service.block_history().result(timeout=10)
        self.assertEqual(history['height'],102)
        self.assertEqual(history['blocks'][0]['producer_id'],self.identity.node_id)
        self.assertEqual(history['blocks'][0]['origin'],'local')
        self.assertEqual(history['lottery_jobs']['total'],0)
        self.service.stop().result(timeout=30)
        with Chain(self.root/'node.sqlite',network='pq-lab',pq_link_activation=101,full_verification=True) as chain:
            self.assertEqual(chain.balance(self.bob.script_pubkey),100_000_000)
        self.service=self.new_service();self.service.start().result(timeout=30)
        opened=self.service.open_wallet('alice.wallet',self.password).result(timeout=10)
        self.assertEqual(opened['address'],self.alice.address)
        self.assertEqual(self.service.block_history().result(timeout=10)['height'],102)

    def test_backup_restore_seed_recovery_and_reserved_state(self):
        self.service.backup_wallet('backup.wallet',self.password).result(timeout=10)
        restored=self.service.restore_wallet('backup.wallet','restored.wallet',self.password).result(timeout=10)
        self.assertEqual(restored['address'],self.alice.address)
        seed=self.service.create_seed_wallet('seed.wallet',self.password).result(timeout=10)
        words=self.service.recovery_phrase(self.password).result(timeout=10)
        self.assertIsInstance(words,str)
        recovered=self.service.recover_seed_wallet('recovered.wallet',self.password,words).result(timeout=10)
        self.assertEqual(recovered['address'],seed['address'])
        for name in ('pq-identity/node-identity.pq','pq-identity/new-wallet','node.sqlite.pq.agreement.sqlite'):
            with self.assertRaises(Exception):self.service.create_wallet(name,self.password).result(timeout=10)
