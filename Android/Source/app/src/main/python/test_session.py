import unittest
from cryptography.exceptions import InvalidSignature,InvalidTag
from sumuww_pq.crypto import Identity
from sumuww_pq.session import Offer,accept

NETWORK='ab'*32

class SessionTests(unittest.TestCase):
    def setUp(self):
        self.a,self.b=Identity(),Identity()

    def pair(self):
        offer=Offer(self.b,NETWORK)
        reply,client=accept(self.a,NETWORK,offer.frame,self.b.node_id)
        server=offer.finish(reply,self.a.node_id)
        return offer,reply,client,server

    def test_both_directions_multiple_records(self):
        _,_,client,server=self.pair()
        for i in range(10):
            self.assertEqual(server.decrypt(client.encrypt({'request':i})),{'request':i})
            self.assertEqual(client.decrypt(server.encrypt({'result':i})),{'result':i})

    def test_replay_permanently_closes_session(self):
        _,_,client,server=self.pair()
        frame=client.encrypt({'a':1});server.decrypt(frame)
        with self.assertRaises(ValueError):server.decrypt(frame)
        with self.assertRaises(ValueError):server.decrypt(client.encrypt({'a':2}))

    def test_direction_reflection_rejected(self):
        _,_,client,_=self.pair()
        with self.assertRaises(ValueError):client.decrypt(client.encrypt({'a':1}))

    def test_tampering_closes_session(self):
        _,_,client,server=self.pair()
        frame=client.encrypt({'a':1});ct=bytearray.fromhex(frame['ciphertext']);ct[0]^=1;frame['ciphertext']=ct.hex()
        with self.assertRaises(InvalidTag):server.decrypt(frame)
        self.assertTrue(server.closed)

    def test_new_ephemeral_keys_after_restart(self):
        first=Offer(self.b,NETWORK);second=Offer(self.b,NETWORK)
        self.assertNotEqual(first.frame['payload']['body']['kem'],second.frame['payload']['body']['kem'])
        reply,client=accept(self.a,NETWORK,first.frame,self.b.node_id)
        with self.assertRaises(ValueError):second.finish(reply,self.a.node_id)

    def test_ephemeral_secret_released_and_handshake_cannot_repeat(self):
        offer,reply,_,_=self.pair()
        self.assertIsNone(offer._key)
        with self.assertRaises(ValueError):offer.finish(reply,self.a.node_id)

    def test_wrong_network_and_identity_rejected(self):
        offer=Offer(self.b,NETWORK)
        with self.assertRaises(ValueError):accept(self.a,'cd'*32,offer.frame,self.b.node_id)
        with self.assertRaises(ValueError):accept(self.a,NETWORK,offer.frame,self.a.node_id)

    def test_static_kem_key_is_not_used_by_handshake(self):
        class Forbidden:
            def public_key(self):raise AssertionError('static KEM accessed')
            def decapsulate(self,*args):raise AssertionError('static KEM accessed')
        self.a.encryption=self.b.encryption=Forbidden()
        _,_,client,server=self.pair()
        self.assertEqual(server.decrypt(client.encrypt({'ok':True})),{'ok':True})

    def test_handshake_signature_tampering(self):
        offer=Offer(self.b,NETWORK)
        signature=bytearray.fromhex(offer.frame['signature']);signature[0]^=1
        offer.frame['signature']=signature.hex()
        with self.assertRaises(InvalidSignature):accept(self.a,NETWORK,offer.frame,self.b.node_id)
