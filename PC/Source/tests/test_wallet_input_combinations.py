"""Coin selection, using disposable keys and no public network connections."""

from contextlib import nullcontext
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from sumuww.chain import Chain
from sumuww.coinselection import payment_weight
from sumuww.fees import plan_payment, virtual_size
from sumuww.mempool_policy import MempoolPolicy
from sumuww.primitives import COIN
from sumuww.profiles import REGTEST
from sumuww.transaction import Transaction, TxInput, TxOutput
from sumuww.wallet import RegtestKey, sign_p2wpkh, verify_p2wpkh


class WalletInputCombinations(unittest.TestCase):
    sender, recipient = (RegtestKey.from_int(i) for i in (1, 2))

    def snapshot(self, values):
        rows = [((i.to_bytes(32,'big'), 0), SimpleNamespace(
            output=TxOutput(value,self.sender.script_pubkey), height=1, coinbase=False))
            for i,value in enumerate(values,1)]
        return SimpleNamespace(read_snapshot=nullcontext, mempool_transactions=lambda: (),
                               info=lambda: {'height':100}, list_utxos=lambda script: rows,
                               network=REGTEST, mempool_policy=MempoolPolicy())

    def pay(self, values, amount, **fees):
        return plan_payment(self.snapshot(values),self.sender.script_pubkey,
                            self.recipient.script_pubkey,amount,**(fees or {'rate':'1'}))

    def test_large_receipt_after_1049_small_receipts(self):
        small = [50*COIN]*1048 + [4_800_662_912]
        plan = self.pay(small + [363100*COIN], 100000*COIN)
        self.assertEqual([363100*COIN],[out.value for out in plan.prevouts])
        self.assertEqual(141,plan.quote['fee_units'])
        tx = plan.sign(self.sender)
        self.assertEqual([100000*COIN,263100*COIN-141],[out.value for out in tx.outputs])
        self.assertTrue(verify_p2wpkh(tx,0,plan.prevouts[0]))
        self.assertLessEqual(virtual_size(tx),plan.quote['estimated_vsize'])

    def test_exact_pair_and_exact_triple_beat_large_single_input(self):
        for small,fee in (([6000,4178],178),([4000,3300,2946],246)):
            with self.subTest(small=small):
                plan=self.pay([40000,27000]+small,10000)
                self.assertCountEqual(small,[out.value for out in plan.prevouts])
                self.assertEqual((1,fee),(len(plan.transaction.outputs),plan.quote['fee_units']))

    def test_cost_matches_exhaustive_small_wallet_oracle(self):
        # Independently price every subset using real serialized transactions.
        rng=Random(97)
        for rate in (Fraction(1),Fraction(5,2),Fraction(12)):
            for _ in range(4):
                values=rng.sample(range(500,15500),7)
                amount=18000
                plan=self.pay(values,amount,rate=str(float(rate)))
                scores=[]
                from math import ceil
                for n in range(1,len(values)+1):
                    items=tuple(TxInput(bytes(32),j,witness=(bytes(71),bytes(33))) for j in range(n))
                    size=virtual_size(Transaction(2,items,(TxOutput(amount,self.recipient.script_pubkey),)))
                    target=ceil(rate*size)
                    target_for_selection=n*ceil(rate*68)+ceil(rate*42)
                    for subset in combinations(values,n):
                        remainder=sum(subset)-amount
                        if remainder<max(target,target_for_selection):
                            continue
                        fee=ceil(rate*(size+31))
                        change=remainder-fee
                        if min(change,remainder-target_for_selection-ceil(rate*31))>=980:
                            scores.append((fee+680,n,change))
                        else:
                            scores.append((remainder,n,0))
                change=plan.transaction.outputs[1].value if len(plan.transaction.outputs)==2 else 0
                self.assertEqual(min(scores),(plan.quote['fee_units']+(680 if change else 0),len(plan.prevouts),change))

    def test_compact_size_boundaries_for_both_witness_sizes(self):
        recipient=TxOutput(1,self.recipient.script_pubkey)
        for witness in ((bytes(71),bytes(33)),(bytes(3310),bytes(1952))):
            sample=TxInput(bytes(32),0,witness=witness)
            for count in (1,2,252,253):
                self.assertEqual(Transaction(2,(sample,)*count,(recipient,)).weight(),
                                 payment_weight(count,recipient,witness))

    def test_review_sign_submit_and_confirm_selected_input(self):
        miner=RegtestKey.from_int(3)
        with TemporaryDirectory() as tmp, Chain(Path(tmp)/'local.sqlite') as chain:
            chain.mine(miner.script_pubkey,100)
            point,coin=min(chain.list_utxos(miner.script_pubkey),key=lambda row: row[1].height)
            small=(TxOutput(500000,self.sender.script_pubkey),)*1049
            large=TxOutput(3631000000,self.sender.script_pubkey)
            split=Transaction(2,(TxInput(*point),),small+(large,TxOutput(
                coin.output.value-sum(out.value for out in small)-large.value-100000,miner.script_pubkey)))
            chain.submit_transaction(sign_p2wpkh(split,0,coin.output,miner))
            chain.mine(miner.script_pubkey)
            plan=plan_payment(chain,self.sender.script_pubkey,self.recipient.script_pubkey,10*COIN)
            signed=plan.sign(self.sender)
            self.assertEqual((large,),plan.prevouts)
            self.assertEqual(plan.transaction.serialize(False),signed.serialize(False))
            chain.submit_transaction(signed)
            pending=plan_payment(chain,self.sender.script_pubkey,self.recipient.script_pubkey,COIN,rate='1')
            self.assertNotIn((split.txid(),len(small)),[(i.prev_txid,i.prev_index) for i in pending.transaction.inputs])
            chain.mine(miner.script_pubkey)
            self.assertEqual(10*COIN,chain.balance(self.recipient.script_pubkey))
