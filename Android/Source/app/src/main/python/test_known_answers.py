from pathlib import Path
import json
import unittest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey,MLDSA65PublicKey
from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM768PrivateKey

ROOT=Path(__file__).parent/'vectors'
def vector(name):
    record=json.loads((ROOT/(name+'.json')).read_text())['record']
    return {k:bytes.fromhex(v) for k,v in record.items() if k not in ('count','mlen','smlen')}

class PublishedKnownAnswerTests(unittest.TestCase):
    def test_mldsa65_public_key_matches_published_seed(self):
        v=vector('MLDSA')
        key=MLDSA65PrivateKey.from_seed_bytes(v['xi'])
        self.assertEqual(key.public_key().public_bytes_raw(),v['pk'])

    def test_mldsa65_verifies_published_signature_and_context(self):
        v=vector('MLDSA')
        self.assertEqual(v['sm'][3309:],v['msg'])
        public=MLDSA65PublicKey.from_public_bytes(v['pk'])
        public.verify(v['sm'][:3309],v['msg'],v['ctx'])
        with self.assertRaises(InvalidSignature): public.verify(v['sm'][:3309],v['msg'],b'wrong context')

    def test_mlkem768_published_encapsulation(self):
        v=vector('MLKEM')
        key=MLKEM768PrivateKey.from_seed_bytes(v['d']+v['z'])
        self.assertEqual(key.public_key().public_bytes_raw(),v['pk'])
        self.assertEqual(key.decapsulate(v['ct']),v['ss'])

    def test_mlkem768_published_implicit_rejection(self):
        v=vector('MLKEM')
        key=MLKEM768PrivateKey.from_seed_bytes(v['d']+v['z'])
        self.assertEqual(key.decapsulate(v['ct_n']),v['ss_n'])
        self.assertNotEqual(v['ss_n'],v['ss'])
