"""Full and Light swap settlement across the SMW test-chain transition."""
import base64
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_light
import test_market
from market_support import SmwNode
from smw_trade.market.utxo import UtxoAdapter
from smw_trade.market.application import MarketApplication
from smw_trade.market.vault import TradeVault
from smw_trade.orders import canonical
from smw_trade.vault import _key
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from coincurve import PrivateKey
from sumuww.chain import Chain
from sumuww.profiles import get_network
from sumuww.transaction import Transaction
from sumuww_pq.contracts import is_contract
from sumuww_pq.upgrade import Upgrade
from sumuww_pq.wallet import Wallet, is_pq


class TransitionNode(SmwNode):
    def __init__(self,directory):
        self.miner=Wallet()
        super().__init__(directory)

    def chain(self):
        profile=get_network('regtest')
        schedule=Upgrade(profile.name,profile.genesis.block_hash().hex(),102,104)
        return Chain(self.database,network='regtest',htlc_activation=1,pq_upgrade=schedule)

    def mine(self,key,count=1):
        with self.lock,self.chain() as chain:
            if chain.info()['height']==0:
                # Accumulate mature pre-upgrade rewards plus a new-format reward.
                chain.mine(key.script_pubkey,101)
                count-=101
            return chain.mine(self.miner.script,count)


class MarketTransitionTests(unittest.TestCase):
    def trade(self,edition,case,wallet_only=False):
        seen=[]
        original=UtxoAdapter.prepare_lock

        def check(adapter,*args,**kwargs):
            operation=original(adapter,*args,**kwargs)
            if adapter.coin=='SMW':
                funding=Transaction.deserialize(bytes.fromhex(operation['raw']))
                refund=Transaction.deserialize(bytes.fromhex(operation['refund_raw']))
                if wallet_only:
                    self.assertEqual(funding.outputs[0].script_pubkey[:2], b'\x00\x20')
                else:
                    self.assertTrue(is_contract(funding.outputs[0].script_pubkey))
                self.assertTrue(all(is_pq(out.script_pubkey) for out in funding.outputs[1:]))
                self.assertTrue(is_pq(refund.outputs[0].script_pubkey))
                self.assertEqual(refund.inputs[0].prev_txid,funding.txid())
                seen.append(funding.txid())
            return operation

        class WalletOnlyNode(SmwNode):
            def chain(self):
                from sumuww_pq.consensus import Policy
                profile=get_network('regtest')
                schedule=Upgrade(profile.name,profile.genesis.block_hash().hex(),1,2**31-1)
                def wallet_policy(network,*args):
                    policy=Policy(network,activation=None,outputs_only=None)
                    policy.wallet_only=True
                    return policy
                # Reopen the journal under the same rules used when it was written.
                with patch('sumuww_pq.consensus.Policy',wallet_policy):
                    return Chain(self.database,network='regtest',htlc_activation=1,pq_upgrade=schedule)
        node=WalletOnlyNode if wallet_only else TransitionNode
        with patch.object(test_market,'SmwNode',node),patch.object(test_light,'SmwNode',node),patch.object(UtxoAdapter,'prepare_lock',check):
            result=unittest.TestResult()
            trial=edition(case)
            def start():
                try:edition.setUp(trial)
                except BaseException:
                    if hasattr(trial,'b'):trial.tearDown()
                    raise
            trial.setUp=start
            trial.run(result)
            self.assertTrue(result.wasSuccessful(),str(result.errors+result.failures))
        self.assertTrue(seen)

    def test_public_wallet_rules_with_existing_escrow(self):
        self.trade(test_light.MixedEditionTradeTests,'test_trade_both_directions_and_secret_recovery',wallet_only=True)

    def test_public_wallet_rules_with_existing_refund(self):
        self.trade(test_light.ReverseMixedEditionTradeTests,'test_cancellation_restart_and_real_refunds',wallet_only=True)

    def test_mixed_full_light_both_order_directions(self):
        self.trade(test_light.MixedEditionTradeTests,'test_trade_both_directions_and_secret_recovery')

    def test_mixed_light_full_restart_and_refunds(self):
        self.trade(test_light.ReverseMixedEditionTradeTests,'test_cancellation_restart_and_real_refunds')

    def test_full_child_fee(self):
        self.trade(test_market.BitcoinTradeTests,'test_reviewed_fee_children_keep_funding_references_and_settle')

    def test_full_refund_extra_input(self):
        self.trade(test_market.BitcoinTradeTests,'test_high_fee_refund_uses_own_extra_input_without_reducing_agreed_amount')

    def test_saved_refund_can_be_broadcast_unchanged(self):
        class Refund(test_market.BitcoinTradeTests):
            def runTest(trial):
                sid=trial.prepare()
                trial.send(trial.a,sid,'lock','SMW')
                terms,state=trial.a.engine._load(sid)
                op=trial.a.vault.unseal(sid+':lock',state['ops']['lock']['sealed'])
                raw=op['refund_raw']
                tx=Transaction.deserialize(bytes.fromhex(raw))
                node=trial.a.engine.nodes['SMW']
                refund={'raw':raw,'txid':tx.txid()[::-1].hex()}
                with trial.assertRaises(ValueError):node.preflight(refund)
                trial.node.mine(trial.a.vault.key('SMW'),121)
                node.broadcast(refund)
                trial.node.mine(trial.a.vault.key('SMW'))
                confirmed,count=node.transaction(refund['txid'])
                trial.assertGreater(count,0)
                trial.assertEqual(confirmed.serialize().hex(),raw)
                trial.assertEqual(tx.outputs[0].value,terms['smw_units'])

        self.trade(Refund,'runTest')


class MarketBackupTests(unittest.TestCase):
    def test_new_public_wallet_has_pq_address_before_connecting(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault=TradeVault(Path(tmp)/'market.vault','mainnet')
            vault.create(test_market.PASSWORD)
            addresses=vault.state()['addresses']
            self.assertTrue(vault.public('SMW')['address'].startswith('sumuww1z'))
            self.assertEqual(set(addresses),{'BTC','SMW'})
            self.assertTrue(vault.public('BTC')['address'].startswith('bc1q'))

    def test_v2_backup_restores_legacy_and_new_addresses(self):
        password=test_market.PASSWORD
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            app=MarketApplication(test_market.ROOT,root/'a','test')
            restored=MarketApplication(test_market.ROOT,root/'b','test')
            try:
                salt,nonce=secrets.token_bytes(16),secrets.token_bytes(12)
                header={'format':'sumuww-trade-vault-v2','network':'test','salt':base64.b64encode(salt).decode(),'nonce':base64.b64encode(nonce).decode()}
                keys={coin:PrivateKey().secret.hex() for coin in ('SMW','BTC')}
                ciphertext=AESGCM(_key(password,salt)).encrypt(nonce,canonical(keys),canonical(header))
                original=canonical(dict(header,ciphertext=base64.b64encode(ciphertext).decode()))
                app.vault.path.write_bytes(original)
                app.vault.unlock(password)
                old=app.vault.public('SMW',False)
                app.vault.use_pq=lambda:True
                with self.assertRaisesRegex(ValueError,'backup'):app.vault.key('SMW')
                self.assertNotIn('SMW',app.vault.state()['addresses'])
                collision=root/'already-exists'
                collision.write_bytes(b'occupied')
                with self.assertRaises((ValueError,OSError)):app.backup(collision)
                self.assertEqual(app.vault.path.read_bytes(),original)
                backup=root/'market.backup'
                app.backup(backup)
                address=app.vault.public('SMW',True)
                restored.restore_backup(backup,password)
                self.assertEqual(restored.vault.public('SMW',True),address)
                self.assertEqual(restored.vault.public('SMW',False),old)
                self.assertEqual(restored.vault.public('BTC'),app.vault.public('BTC'))
            finally:
                app.close()
                restored.close()
