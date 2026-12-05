from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from cryptography.exceptions import InvalidSignature
from sumuww.chain import Chain
from sumuww.errors import InvalidTransaction
from sumuww.profiles import PQ_LAB
from sumuww.transaction import Transaction,TxInput,TxOutput
from sumuww.wallet import RegtestKey,sign_p2wpkh
from sumuww_pq.wallet import Wallet,sign_input
from sumuww_pq import contracts as c
from sumuww_pq.crypto import parse,canonical

NETWORK=PQ_LAB.genesis.block_hash().hex()

class ContractTests(unittest.TestCase):
    def setUp(self):
        self.keys=[Wallet() for _ in range(3)]
        self.template=c.multisig(2,[w.public for w in self.keys])
        self.spent=(TxOutput(1_000_000,c.script(self.template)),)
        self.tx=Transaction(3,(TxInput(b'\x45'*32,0,sequence=0xfffffffe),),(TxOutput(900_000,self.keys[2].script),))

    def signed(self):return c.sign(self.tx,0,self.spent,NETWORK,self.template,[self.keys[0],self.keys[2]])

    def test_two_of_three_and_bound_output_amount(self):
        tx=self.signed();self.assertTrue(c.verify_input(tx,0,self.spent,NETWORK))
        with self.assertRaises(InvalidSignature):c.verify_input(replace(tx,outputs=(TxOutput(899_999,self.keys[2].script),)),0,self.spent,NETWORK)
        with self.assertRaises(InvalidSignature):c.verify_input(tx,0,(replace(self.spent[0],value=999_999),),NETWORK)

    def test_missing_duplicate_and_reordered_signers(self):
        for signers in ([self.keys[0]],[self.keys[0],self.keys[0]],[self.keys[2],self.keys[0]]):
            with self.assertRaises(ValueError):c.sign(self.tx,0,self.spent,NETWORK,self.template,signers)

    def test_witness_cannot_lower_required_signatures(self):
        tx=self.signed();template=dict(self.template);template['required']=1
        tx=replace(tx,inputs=(replace(tx.inputs[0],witness=(canonical(template),tx.inputs[0].witness[1])),))
        with self.assertRaises(ValueError):c.verify_input(tx,0,self.spent,NETWORK)

    def test_htlc_claim_and_refund(self):
        secret=b'\x91'*32;template=c.htlc(sha256(secret).digest(),self.keys[0].public,self.keys[1].public,120)
        spent=(TxOutput(1_000_000,c.script(template)),)
        claim=c.sign(self.tx,0,spent,NETWORK,template,[self.keys[0]],branch='claim',secret=secret)
        self.assertTrue(c.verify_input(claim,0,spent,NETWORK))
        with self.assertRaises(ValueError):c.sign(self.tx,0,spent,NETWORK,template,[self.keys[0]],branch='claim',secret=b'\x90'*32)
        with self.assertRaises(ValueError):c.sign(self.tx,0,spent,NETWORK,template,[self.keys[1]],branch='refund')
        refund=c.sign(replace(self.tx,lock_time=120),0,spent,NETWORK,template,[self.keys[1]],branch='refund')
        self.assertTrue(c.verify_input(refund,0,spent,NETWORK))

    def test_all_lock_types_and_bypasses(self):
        cases=[('height',120,120,0xfffffffe),('time',500_000_123,500_000_123,0xfffffffe),
               ('relative_height',12,0,12),('relative_time',1024,0,(1<<22)|2)]
        for kind,value,lock_time,sequence in cases:
            with self.subTest(kind=kind):
                template=c.multisig(1,[self.keys[0].public],kind,value)
                spent=(TxOutput(1_000_000,c.script(template)),)
                tx=replace(self.tx,lock_time=lock_time,inputs=(replace(self.tx.inputs[0],sequence=sequence),))
                signed=c.sign(tx,0,spent,NETWORK,template,[self.keys[0]])
                self.assertTrue(c.verify_input(signed,0,spent,NETWORK))
                bypass=replace(tx,inputs=(replace(tx.inputs[0],sequence=0xffffffff),))
                with self.assertRaises(ValueError):c.sign(bypass,0,spent,NETWORK,template,[self.keys[0]])

    def test_claim_cannot_be_relabelled_as_refund(self):
        secret=b'\x91'*32;template=c.htlc(sha256(secret).digest(),self.keys[0].public,self.keys[1].public,120)
        spent=(TxOutput(1_000_000,c.script(template)),)
        tx=c.sign(replace(self.tx,lock_time=120),0,spent,NETWORK,template,[self.keys[0]],branch='claim',secret=secret)
        auth=parse(tx.inputs[0].witness[1]);auth['branch']='refund';auth['secret']=''
        tx=replace(tx,inputs=(replace(tx.inputs[0],witness=(tx.inputs[0].witness[0],canonical(auth))),))
        with self.assertRaises(InvalidSignature):c.verify_input(tx,0,spent,NETWORK)

    def test_real_chain_relative_lock_and_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'chain.sqlite';legacy=RegtestKey.from_int(654321)
            template=c.multisig(2,[w.public for w in self.keys],'relative_height',2)
            with Chain(path,network='pq-lab',full_verification=True) as chain:
                first=chain.mine(legacy.script_pubkey,100)[0].transactions[0]
                deposit=Transaction(2,(TxInput(first.txid(),0),),(TxOutput(first.outputs[0].value-10_000,c.script(template)),))
                deposit=sign_p2wpkh(deposit,0,first.outputs[0],legacy,low_r=True)
                chain.submit_transaction(deposit);chain.mine(self.keys[0].script,1)
                spend=Transaction(3,(TxInput(deposit.txid(),0,sequence=2),),(TxOutput(deposit.outputs[0].value-150_000,self.keys[2].script),))
                spend=c.sign(spend,0,deposit.outputs,NETWORK,template,[self.keys[0],self.keys[2]])
                with self.assertRaisesRegex(InvalidTransaction,'Relative height'):chain.submit_transaction(spend)
                chain.mine(self.keys[0].script,1)
                chain.submit_transaction(spend);chain.mine(self.keys[0].script,1)
                state=chain.state_commitment()
            with Chain(path,network='pq-lab',full_verification=True) as chain:
                self.assertEqual(chain.state_commitment(),state)
                self.assertEqual(chain.balance(self.keys[2].script),spend.outputs[0].value)
