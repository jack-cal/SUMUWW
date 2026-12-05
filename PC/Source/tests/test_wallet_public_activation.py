import tempfile
import unittest
from pathlib import Path

from sumuww.block import Block, build_coinbase, mine_header
from sumuww.chain import Chain
from sumuww.errors import InvalidTransaction
from sumuww.keystore import create_hd_wallet, create_wallet, export_mnemonic, load_wallet, recover_hd_wallet, _write_hd_wallet
from sumuww.primitives import Header, block_work, subsidy
from sumuww.profiles import REGTEST, SUMUWW
from sumuww.transaction import Transaction, TxInput, TxOutput
from sumuww.wallet import RegtestKey
from sumuww_pq.app_wallet import PQWalletKey
from sumuww_pq.migration import plan as plan_migration
from sumuww_pq.wallet import sign_input


class PublicWalletTests(unittest.TestCase):
    def test_default_creation_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            password = 'temporary-wallet-test-password'
            for create in (create_wallet, create_hd_wallet):
                path = root/create.__name__
                new = create(path, password, network=SUMUWW)
                self.assertIsInstance(new, PQWalletKey)
                self.assertEqual(load_wallet(path, password, network=SUMUWW).address, new.address)
                if new.is_hd:
                    words = export_mnemonic(path, password, network=SUMUWW)
                    self.assertEqual(recover_hd_wallet(root/'restored', password, words, network=SUMUWW).address, new.address)
            old = _write_hd_wallet(root/'legacy', password.encode(), bytes(range(32)), SUMUWW)
            words = export_mnemonic(root/'legacy', password, network=SUMUWW)
            self.assertEqual(recover_hd_wallet(root/'legacy-restored', password, words, network=SUMUWW).address, old.address)

    def test_migration_spend_reward_and_fee_at_14800(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with Chain(root/'public', network=SUMUWW) as public:
                height = 14_801
                self.assertIsNone(public.pq_policy.activation)
                for block_height in (1, 14_800, 15_999, 16_000):
                    self.assertTrue(public.pq_policy.active_at(block_height))
                self.assertIsNone(public.pq_policy.outputs_only)
                self.assertTrue(public.pq_policy.wallet_only)
                public_policy = public.pq_policy
            old = RegtestKey.from_int(56891)
            old_miner = RegtestKey.from_int(43521)
            miner = PQWalletKey(bytes(range(32)), REGTEST, False)
            payee = PQWalletKey(bytes(reversed(range(32))), REGTEST, False)
            db = root/'testchain'
            # Build an isolated prefix in a single SQLite transaction. Chain
            # replays every header, block and UTXO before any boundary assertion.
            with Chain(db) as c:
                genesis = REGTEST.genesis
                parent = genesis.block_hash()
                bits = genesis.header.bits
                work = int(c._row(parent)[3])
                increment = block_work(bits, REGTEST.pow_limit)
                with c.connection:
                    c.connection.execute('BEGIN')
                    for h in range(1,height-1):
                        reward = build_coinbase(h, old.script_pubkey if h == 1 else old_miner.script_pubkey)
                        if h == 1: saved_reward = reward
                        header = mine_header(Header(4,parent,reward.txid(),genesis.header.timestamp+h,bits,0))
                        block = Block(header,(reward,))
                        digest = block.block_hash()
                        work += increment
                        c.connection.execute('INSERT INTO blocks VALUES (?,?,?,?,?)',(digest,parent,h,str(work),block.serialize()))
                        c.connection.execute('INSERT INTO utxos VALUES (?,?,?,?,?,?)',(reward.txid(),0,subsidy(h),reward.outputs[0].script_pubkey,h,1))
                        parent = digest
                    c.connection.execute("UPDATE metadata SET value=? WHERE name='tip'",(parent,))
            with Chain(db, full_verification=True) as c:
                self.assertEqual(c._row(c.tip_hash)[2],height-2)
                # Exercise the shipped public verification rules using local,
                # low-difficulty blocks and the public signature domain.
                c.pq_policy = public_policy
                prev = saved_reward.outputs[0]
                planned = plan_migration(c,old.script_pubkey,miner.script)
                movement = planned.sign(old)
                fee = planned.quote['fee_units']
                self.assertGreater(fee,0)
                c.submit_transaction(movement)
                spend = Transaction(2,(TxInput(movement.txid(),0),),(TxOutput(prev.value-2*fee,payee.script),))
                spend = sign_input(spend,0,movement.outputs,miner,public_policy.network)
                block, = c.mine(miner.script,1)
                self.assertEqual(c._row(c.tip_hash)[2],height-1)
                self.assertIn(movement,block.transactions)
                self.assertEqual(block.transactions[0].outputs[0],TxOutput(subsidy(height-1)+fee,miner.script))
                self.assertEqual(c.balance(miner.script),prev.value-fee+subsidy(height-1)+fee)
                from dataclasses import replace
                forged = replace(spend,outputs=(TxOutput(prev.value-2*fee-1,old.script_pubkey),))
                with self.assertRaises(InvalidTransaction):c.submit_transaction(forged)
                c.submit_transaction(spend)
                block, = c.mine(miner.script,1)
                self.assertEqual(c._row(c.tip_hash)[2],height)
                self.assertIn(spend,block.transactions)
                self.assertEqual(block.transactions[0].outputs[0],TxOutput(subsidy(height)+fee,miner.script))
                self.assertEqual(c.balance(payee.script),prev.value-2*fee)
                self.assertEqual(c.balance(miner.script),subsidy(height-1)+subsidy(height)+2*fee)
