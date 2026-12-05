from concurrent.futures import ThreadPoolExecutor
import ctypes as C
import unittest

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey as OpenDSA
from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM768PrivateKey as OpenKEM
from sumuww_pq import native_backend as native
from sumuww_pq.wallet import Wallet
from test_known_answers import vector


class NativeBackendTests(unittest.TestCase):
    def test_published_mldsa_key_and_signature(self):
        v=vector('MLDSA')
        key=native.MLDSA65PrivateKey.from_seed_bytes(v['xi'])
        self.assertEqual(key.public_key().public_bytes_raw(),v['pk'])
        key.public_key().verify(v['sm'][:3309],v['msg'],v['ctx'])
        with self.assertRaises(InvalidSignature):
            key.public_key().verify(v['sm'][:3309],v['msg'],b'changed')

    def test_published_mlkem_key_decapsulation_and_rejection(self):
        v=vector('MLKEM')
        key=native.MLKEM768PrivateKey.from_seed_bytes(v['d']+v['z'])
        self.assertEqual(key.public_key().public_bytes_raw(),v['pk'])
        self.assertEqual(key.decapsulate(v['ct']),v['ss'])
        self.assertEqual(key.decapsulate(v['ct_n']),v['ss_n'])

    def test_native_signatures_verified_by_openssl(self):
        key=native.MLDSA65PrivateKey.generate()
        reference=OpenDSA.from_seed_bytes(key.private_bytes_raw())
        self.assertEqual(key.public_key().public_bytes_raw(),reference.public_key().public_bytes_raw())
        for message,context in ((b'',b''),(b'SUMUWW',b'network'),(bytes(range(256)),bytes(range(255)))):
            reference.public_key().verify(key.sign(message,context),message,context)
            key.public_key().verify(reference.sign(message,context),message,context)

    def test_encapsulation_both_directions(self):
        key=native.MLKEM768PrivateKey.generate()
        reference=OpenKEM.from_seed_bytes(key.private_bytes_raw())
        self.assertEqual(key.public_key().public_bytes_raw(),reference.public_key().public_bytes_raw())
        secret,ct=key.public_key().encapsulate()
        self.assertEqual(reference.decapsulate(ct),secret)
        secret,ct=reference.public_key().encapsulate()
        self.assertEqual(key.decapsulate(ct),secret)

    def test_wallet_backup_keeps_same_address_across_backends(self):
        wallet=Wallet(native.MLDSA65PrivateKey.generate())
        restored=Wallet.restore(wallet.backup('local-test-password'),'local-test-password')
        self.assertEqual(wallet.address,restored.address)
        self.assertEqual(wallet.public,restored.public)

    def test_context_and_key_lengths_rejected(self):
        with self.assertRaises(ValueError): native.MLDSA65PrivateKey.from_seed_bytes(bytes(31))
        with self.assertRaises(ValueError): native.MLKEM768PrivateKey.from_seed_bytes(bytes(63))
        key=native.MLDSA65PrivateKey.generate()
        with self.assertRaises(ValueError): key.sign(b'message',bytes(256))

    def test_invalid_kem_public_key_fails_modulus_check(self):
        with self.assertRaises(ValueError):
            native.MLKEM768PublicKey.from_public_bytes(b'\xff'*1184).encapsulate()

    def test_native_abi_rejects_null_and_incorrect_lengths(self):
        lib=native.library()
        pk=C.create_string_buffer(1952)
        self.assertEqual(lib.smw_dsa_public(None,32,pk,1952),-100)
        seed=C.create_string_buffer(32)
        self.assertEqual(lib.smw_dsa_public(seed,31,pk,1952),-100)
        self.assertEqual(lib.smw_dsa_public(seed,32,pk,1951),-100)

    def test_parallel_calls_do_not_share_rng_state(self):
        def operation(index):
            key=native.MLDSA65PrivateKey.generate()
            message=index.to_bytes(4,'big')
            sig=key.sign(message,b'parallel')
            key.public_key().verify(sig,message,b'parallel')
            kem=native.MLKEM768PrivateKey.generate()
            secret,ct=kem.public_key().encapsulate()
            self.assertEqual(secret,kem.decapsulate(ct))
            return key.public_key().public_bytes_raw()
        with ThreadPoolExecutor(max_workers=8) as pool:
            public=list(pool.map(operation,range(32)))
        self.assertEqual(len(set(public)),32)


if __name__=='__main__': unittest.main()
