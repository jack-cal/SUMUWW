from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from sumuww.chain import Chain
from sumuww.block import Block
from sumuww.errors import InvalidTransaction,StorageError,UnsupportedFeature,ValidationError
from sumuww.profiles import PQ_LAB,SUMUWW,REGTEST
from sumuww.transaction import Transaction,TxInput,TxOutput
from sumuww.wallet import RegtestKey,sign_p2wpkh
from sumuww_pq.wallet import Wallet,quote
from sumuww_pq.consensus import Policy

NETWORK=PQ_LAB.genesis.block_hash().hex()

class ConsensusTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory(prefix='pq-consensus-')
        self.addCleanup(self.directory.cleanup)
        self.path=Path(self.directory.name)/'node.sqlite'
        self.chain=Chain(self.path,network='pq-lab',full_verification=True)
        self.addCleanup(self.chain.close)
        self.legacy=RegtestKey.from_int(987654)
        self.alice,self.bob=Wallet(),Wallet()

    def migrate(self):
        first=self.chain.mine(self.legacy.script_pubkey,100)[0].transactions[0]
        migration=Transaction(2,(TxInput(first.txid(),0),),(TxOutput(first.outputs[0].value-10_000,self.alice.script),))
        migration=sign_p2wpkh(migration,0,first.outputs[0],self.legacy,low_r=True)
        self.chain.submit_transaction(migration)
        self.chain.mine(self.alice.script,1)
        return migration

    def transfer(self,migration):
        return quote([(migration.txid(),0,migration.outputs[0])],[TxOutput(100_000_000,self.bob.script)],self.alice.script,1,NETWORK).sign([self.alice])

    def test_independent_network_identity(self):
        for network in (SUMUWW,REGTEST):
            self.assertNotEqual(PQ_LAB.genesis.block_hash(),network.genesis.block_hash())
            self.assertNotEqual(PQ_LAB.message_magic,network.message_magic)
            self.assertNotEqual(PQ_LAB.address_hrp,network.address_hrp)

    def test_no_mainnet_database_access(self):
        path=Path(self.directory.name)/'mainnet.sqlite'
        with Chain(path,network='sumuww') as existing: before=existing.state_commitment()
        original=path.read_bytes()
        with self.assertRaises(StorageError): Chain(path,network='pq-lab')
        self.assertEqual(original,path.read_bytes())
        with Chain(path,network='sumuww') as existing: self.assertEqual(before,existing.state_commitment())

    def test_preactivation_pq_outputs_rejected(self):
        before=self.chain.info()
        with self.assertRaises(ValidationError): self.chain.mine(self.alice.script,1)
        self.assertEqual(before,self.chain.info())

    def test_migration_then_pq_transfer_and_restart(self):
        migration=self.migrate()
        self.chain.submit_transaction(self.transfer(migration))
        self.chain.mine(self.alice.script,1)
        state=self.chain.state_commitment()
        self.chain.close()
        with Chain(self.path,network='pq-lab',full_verification=True) as reopened:
            self.assertEqual(state,reopened.state_commitment())
            self.assertEqual(reopened.balance(self.bob.script),100_000_000)

    def test_invalid_signature_rejected_before_spending_input(self):
        migration=self.migrate()
        signed=self.transfer(migration)
        altered=replace(signed,outputs=(TxOutput(99_999_999,self.bob.script),)+signed.outputs[1:])
        state=self.chain.state_commitment()
        with self.assertRaisesRegex(InvalidTransaction,'PQ spending'): self.chain.submit_transaction(altered)
        self.assertEqual(self.chain.state_commitment(),state)
        self.chain.submit_transaction(signed)

    def test_pq_input_cannot_be_unsigned(self):
        migration=self.migrate()
        signed=self.transfer(migration)
        unsigned=replace(signed,inputs=(replace(signed.inputs[0],witness=()),))
        with self.assertRaisesRegex(InvalidTransaction,'PQ spending'): self.chain.submit_transaction(unsigned)

    def test_inflation_is_rejected(self):
        migration=self.migrate()
        signed=self.transfer(migration)
        altered=replace(signed,outputs=(TxOutput(migration.outputs[0].value+1,self.bob.script),))
        before=self.chain.state_commitment()
        with self.assertRaises(ValidationError): self.chain.submit_transaction(altered)
        state,path=self.chain._state_for(self.chain.tip_hash)
        with self.assertRaisesRegex(InvalidTransaction,'creates value'): self.chain._apply_transaction(altered,state,len(path),path)
        self.assertEqual(before,self.chain.state_commitment())

    def test_new_legacy_outputs_stop_at_111(self):
        self.migrate()
        self.chain.mine(self.alice.script,9)
        self.assertEqual(self.chain.info()['height'],110)
        with self.assertRaisesRegex(ValidationError,'PQ keys'): self.chain.mine(self.legacy.script_pubkey,1)
        self.chain.mine(self.alice.script,1)

    def test_old_coins_are_not_confiscated_after_switch(self):
        self.migrate()
        self.chain.mine(self.alice.script,10)
        point,coin=next((p,c) for p,c in self.chain.list_utxos(self.legacy.script_pubkey) if c.height == 2)
        tx=Transaction(2,(TxInput(*point),),(TxOutput(coin.output.value-10_000,self.bob.script),))
        signed=sign_p2wpkh(tx,0,coin.output,self.legacy,low_r=True)
        self.chain.submit_transaction(signed)
        self.chain.mine(self.alice.script,1)
        self.assertEqual(self.chain.balance(self.bob.script),coin.output.value-10_000)

    def test_activation_boundaries(self):
        policy=Policy()
        with self.assertRaises(InvalidTransaction): policy.check_outputs([TxOutput(1,self.alice.script)],100)
        policy.check_outputs([TxOutput(1,self.alice.script)],101)
        policy.check_outputs([TxOutput(1,self.legacy.script_pubkey)],110)
        with self.assertRaises(InvalidTransaction): policy.check_outputs([TxOutput(1,self.legacy.script_pubkey)],111)

    def test_reorg_revalidates_pq_transactions(self):
        migration=self.migrate()
        fork=self.chain.tip_hash
        signed=self.transfer(migration)
        self.chain.submit_transaction(signed)
        original=self.chain.mine(self.alice.script,1)[0]
        side=self.chain.make_block(self.alice.script,[],parent_hash=fork,extra_nonce=123)
        self.chain.accept_block(side)
        extension=self.chain.make_block(self.alice.script,[],parent_hash=side.block_hash(),extra_nonce=124)
        self.chain.accept_block(extension)
        self.assertEqual(self.chain.tip_hash,extension.block_hash())
        self.assertEqual(self.chain.balance(self.bob.script),0)
        self.assertIn(signed.txid(),[tx.txid() for tx in self.chain.mempool_transactions()])
        self.chain.mine(self.alice.script,1)
        self.assertEqual(self.chain.balance(self.bob.script),100_000_000)
