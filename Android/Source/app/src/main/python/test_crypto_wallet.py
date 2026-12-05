from copy import deepcopy
from dataclasses import replace
import unittest

from cryptography.exceptions import InvalidSignature,InvalidTag
from sumuww.transaction import Transaction,TxInput,TxOutput
from sumuww.profiles import PQ_LAB
from sumuww_pq.crypto import Identity,verify,seal,unseal,parse,canonical,raw
from sumuww_pq.wallet import Wallet,quote,quoted_vsize,sign_input,verify_input,encode_address,decode_address

NETWORK = PQ_LAB.genesis.block_hash().hex()

class CryptoTests(unittest.TestCase):
    def test_cached_signature_does_not_authorize_mutation_or_another_domain(self):
        from sumuww_pq import crypto
        frame=Identity().signed(NETWORK,'cached',{'amount':1})
        self.assertEqual(verify(frame,NETWORK,'cached'),{'amount':1})
        for field in ('payload','signature','public'):
            altered=deepcopy(frame)
            if field=='payload':altered[field]['body']['amount']=2
            else:altered[field]=('00' if altered[field][:2]!='00' else '01')+altered[field][2:]
            with self.assertRaises((ValueError,InvalidSignature)):verify(altered,NETWORK,'cached')
        with self.assertRaises(ValueError):verify(frame,NETWORK,'other')
        with self.assertRaises(ValueError):verify(frame,'fe'*32,'cached')
        self.assertLessEqual(len(crypto._verified),8192)
    @classmethod
    def setUpClass(cls):
        cls.alice,cls.bob,cls.eve = Identity(),Identity(),Identity()

    def test_signature_context_and_identity(self):
        frame = self.alice.signed(NETWORK,'hello',{'text':'SUMUWW'})
        self.assertEqual(verify(frame,NETWORK,'hello',self.alice.node_id),{'text':'SUMUWW'})
        for network,kind,node in [('ff'*32,'hello',self.alice.node_id),(NETWORK,'other',self.alice.node_id),(NETWORK,'hello',self.bob.node_id)]:
            with self.subTest(kind=kind,node=node):
                with self.assertRaises(ValueError): verify(frame,network,kind,node)

    def test_tampered_signed_payload(self):
        frame = self.alice.signed(NETWORK,'hello',{'amount':1})
        frame['payload']['body']['amount']=2
        with self.assertRaises(InvalidSignature): verify(frame,NETWORK,'hello')

    def test_no_signature_algorithm_downgrade(self):
        frame = self.alice.signed(NETWORK,'hello',{})
        frame['payload']['suite']='Ed25519'
        with self.assertRaises(ValueError): verify(frame,NETWORK,'hello')

    def test_key_substitution_and_truncated_signature(self):
        original = self.alice.signed(NETWORK,'hello',{})
        for field,value in [('public',self.bob.public.hex()),('signature',original['signature'][:-2])]:
            frame=deepcopy(original);frame[field]=value
            with self.assertRaises(ValueError): verify(frame,NETWORK,'hello')

    def test_encrypted_authenticated_message(self):
        frame=seal(self.alice,self.bob.contact(NETWORK),NETWORK,{'private':'test-only'})
        self.assertEqual(unseal(self.bob,frame,NETWORK,self.alice.node_id),{'private':'test-only'})
        self.assertNotIn(b'test-only',canonical(frame))

    def test_wrong_recipient_rejected(self):
        frame=seal(self.alice,self.bob.contact(NETWORK),NETWORK,{})
        with self.assertRaises(ValueError): unseal(self.eve,frame,NETWORK,self.alice.node_id)

    def test_wrong_sender_rejected(self):
        frame=seal(self.alice,self.bob.contact(NETWORK),NETWORK,{})
        with self.assertRaises(ValueError): unseal(self.bob,frame,NETWORK,self.eve.node_id)

    def test_signed_kem_tampering_rejected_by_aead(self):
        frame=seal(self.alice,self.bob.contact(NETWORK),NETWORK,{})
        body=deepcopy(frame['payload']['body'])
        kem=bytearray.fromhex(body['header']['kem']);kem[-1]^=1
        body['header']['kem']=kem.hex()
        frame=self.alice.signed(NETWORK,'sealed',body)
        with self.assertRaises(InvalidTag): unseal(self.bob,frame,NETWORK,self.alice.node_id)

    def test_ciphertext_tampering_rejected(self):
        frame=seal(self.alice,self.bob.contact(NETWORK),NETWORK,{})
        frame['payload']['body']['ciphertext']='00'*32
        with self.assertRaises(InvalidSignature): unseal(self.bob,frame,NETWORK,self.alice.node_id)

    def test_strict_serialization(self):
        for encoded in [b'{"a":1,"a":2}',b'{"a": 1}',b'{"a":NaN}']:
            with self.assertRaises(ValueError): parse(encoded)
        for value in [1.5,2**53,{1:2}]:
            with self.assertRaises(ValueError): canonical(value)
        with self.assertRaises(ValueError): raw('AA',1)

class WalletTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.alice,cls.bob=Wallet(),Wallet()
        cls.spent=(TxOutput(1_000_000,cls.alice.script),)
        cls.tx=Transaction(3,(TxInput(bytes.fromhex('ab'*32),1),),(TxOutput(900_000,cls.bob.script),))
        cls.signed=sign_input(cls.tx,0,cls.spent,cls.alice,NETWORK)

    def test_actual_mldsa_signature_size(self):
        self.assertEqual(len(self.signed.inputs[0].witness[0]),3310)
        self.assertEqual(len(self.signed.inputs[0].witness[1]),1952)
        self.assertTrue(verify_input(self.signed,0,self.spent,NETWORK))

    def test_address_roundtrip(self):
        self.assertEqual(decode_address(self.alice.address),self.alice.script)
        self.assertNotEqual(self.alice.address,self.bob.address)

    def test_address_checksum_and_network(self):
        self.assertEqual(decode_address(self.alice.address.upper()),self.alice.script)
        for address in [self.alice.address[:-1]+'!',self.alice.address.replace('smwpq','sumuww'),'S'+self.alice.address[1:]]:
            with self.assertRaises(ValueError): decode_address(address)

    def test_backup_restore(self):
        data=self.alice.backup('test password only')
        restored=Wallet.restore(data,'test password only')
        self.assertEqual(restored.address,self.alice.address)
        tx=sign_input(self.tx,0,self.spent,restored,NETWORK)
        self.assertTrue(verify_input(tx,0,self.spent,NETWORK))
        self.assertNotIn(self.alice.key.private_bytes_raw().hex().encode(),data)

    def test_backup_wrong_password(self):
        with self.assertRaises(InvalidTag): Wallet.restore(self.alice.backup('test password only'),'incorrect password')

    def test_backup_tampering_and_unbounded_kdf(self):
        envelope=parse(self.alice.backup('test password only'))
        envelope['header']['kdf']='scrypt-999999999-8-1'
        with self.assertRaises(ValueError): Wallet.restore(canonical(envelope),'test password only')

    def test_output_mutation_invalidates_signature(self):
        changed=replace(self.signed,outputs=(TxOutput(899_999,self.bob.script),))
        with self.assertRaises(InvalidSignature): verify_input(changed,0,self.spent,NETWORK)

    def test_input_amount_mutation_invalidates_signature(self):
        with self.assertRaises(InvalidSignature): verify_input(self.signed,0,(TxOutput(1_000_001,self.alice.script),),NETWORK)

    def test_other_input_amount_is_bound(self):
        spent=self.spent+(TxOutput(200_000,self.alice.script),)
        tx=replace(self.tx,inputs=self.tx.inputs+(TxInput(bytes.fromhex('bc'*32),2),))
        tx=sign_input(tx,0,spent,self.alice,NETWORK)
        changed=(spent[0],TxOutput(200_001,self.alice.script))
        with self.assertRaises(InvalidSignature): verify_input(tx,0,changed,NETWORK)

    def test_cross_network_transaction_rejected(self):
        with self.assertRaises(InvalidSignature): verify_input(self.signed,0,self.spent,'00'*32)

    def test_hash_type_cannot_change(self):
        sig,pub=self.signed.inputs[0].witness
        changed=replace(self.signed,inputs=(replace(self.signed.inputs[0],witness=(sig[:-1]+b'\x02',pub)),))
        with self.assertRaises(ValueError): verify_input(changed,0,self.spent,NETWORK)

    def test_wrong_wallet_cannot_sign(self):
        with self.assertRaises(ValueError): sign_input(self.tx,0,self.spent,self.bob,NETWORK)

    def test_change_quote_exactly_matches_signature(self):
        q=quote([(self.tx.inputs[0].prev_txid,1,self.spent[0])],self.tx.outputs,self.alice.script,2,NETWORK)
        signed=q.sign([self.alice])
        self.assertEqual(len(q.transaction.outputs),2)
        self.assertEqual(q.vsize,(signed.weight()+3)//4)
        self.assertEqual(q.fee,q.vsize*2)
        self.assertEqual(signed.serialize(False),q.transaction.serialize(False))

    def test_no_change_is_not_charged_for_an_extra_output(self):
        vsize=quoted_vsize(self.tx)
        spent=TxOutput(900_000+vsize*2,self.alice.script)
        q=quote([(self.tx.inputs[0].prev_txid,1,spent)],self.tx.outputs,self.alice.script,2,NETWORK)
        self.assertEqual(len(q.transaction.outputs),1)
        self.assertEqual(q.fee,vsize*2)
        self.assertEqual((q.sign([self.alice]).weight()+3)//4,vsize)

    def test_insufficient_balance(self):
        with self.assertRaises(ValueError): quote([(bytes(32),0,TxOutput(900_000,self.alice.script))],self.tx.outputs,self.alice.script,1,NETWORK)

    def test_duplicate_inputs(self):
        point=(bytes(32),0,self.spent[0])
        with self.assertRaises(ValueError): quote([point,point],self.tx.outputs,self.alice.script,1,NETWORK)
