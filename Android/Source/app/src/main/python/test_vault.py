from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from cryptography.exceptions import InvalidTag
from sumuww_pq import vault
from sumuww_pq.crypto import canonical,parse

class VaultTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup);self.path=Path(temp.name)/'identity.pq'
        self.network='ab'*32;self.key=b'\x36'*32

    def test_restart_keeps_both_keys_without_plaintext(self):
        first=vault.create(self.path,self.network,master_key=self.key)
        second=vault.load(self.path,self.network,master_key=self.key)
        self.assertEqual(first.node_id,second.node_id)
        self.assertEqual(first.encryption.private_bytes_raw(),second.encryption.private_bytes_raw())
        data=self.path.read_bytes()
        self.assertNotIn(first.signing.private_bytes_raw(),data)
        self.assertNotIn(first.signing.private_bytes_raw().hex().encode(),data)

    def test_wrong_system_key_and_network_rejected(self):
        vault.create(self.path,self.network,master_key=self.key)
        with self.assertRaises(InvalidTag):vault.load(self.path,self.network,master_key=b'\x37'*32)
        with self.assertRaises(ValueError):vault.load(self.path,'cd'*32,master_key=self.key)

    def test_password_mode_and_wrong_password(self):
        first=vault.create(self.path,self.network,password='public-test-password')
        self.assertEqual(first.node_id,vault.load(self.path,self.network,password='public-test-password').node_id)
        with self.assertRaises(InvalidTag):vault.load(self.path,self.network,password='wrong-test-password')

    def test_existing_identity_not_replaced(self):
        vault.create(self.path,self.network,master_key=self.key);original=self.path.read_bytes()
        with self.assertRaises(ValueError):vault.create(self.path,self.network,master_key=self.key)
        self.assertEqual(self.path.read_bytes(),original)

    def test_header_and_kdf_tampering(self):
        vault.create(self.path,self.network,master_key=self.key)
        data=parse(self.path.read_bytes());data['header']['node']='ff'*32;self.path.write_bytes(canonical(data))
        with self.assertRaises(InvalidTag):vault.load(self.path,self.network,master_key=self.key)
        data['header']['kdf']='arbitrary-memory-kdf';self.path.write_bytes(canonical(data))
        with self.assertRaises(ValueError):vault.load(self.path,self.network,password='public-test-password')

    def test_no_implicit_key_or_plaintext_mode(self):
        with self.assertRaises(ValueError):vault.create(self.path,self.network)
        with self.assertRaises(ValueError):vault.create(self.path,self.network,master_key=b'1',password='public-test-password')
