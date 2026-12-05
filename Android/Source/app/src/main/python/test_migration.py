from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from sumuww.chain import Chain
from sumuww.app_service import AppService
from sumuww.keystore import create_wallet,load_wallet
from sumuww.profiles import REGTEST
from sumuww_pq.upgrade import Upgrade

class MigrationTests(unittest.TestCase):
    def test_explicit_quote_preserves_original_file_and_moves_only_available_coins(self):
        with TemporaryDirectory() as directory:
            root=Path(directory);password='migration-test-password'
            old=create_wallet(root/'old.wallet',password,network='regtest')
            new=create_wallet(root/'pq.wallet',password,network='regtest',post_quantum=True)
            saved=(root/'old.wallet').read_bytes()
            with Chain(root/'node.sqlite') as c:c.mine(old.script_pubkey,100)
            upgrade=Upgrade('regtest',REGTEST.genesis.block_hash().hex(),101,102)
            service=AppService(root,network='regtest',pq_upgrade=upgrade,
                pq_auto=False,listen='127.0.0.1:0',peers=[],allow_internet=False,allow_lan=False)
            try:
                service.start().result(30);service.open_wallet('old.wallet',password).result(10)
                with self.assertRaises(Exception):service.prepare_migration('pq.wallet','incorrect-password').result(10)
                quote=service.prepare_migration('pq.wallet',password).result(10)
                self.assertEqual(quote['address'],new.address)
                self.assertEqual(service.status().result(10)['wallet']['address'],old.address)
                with Chain(root/'node.sqlite',pq_upgrade=upgrade) as c:self.assertEqual(c.balance(new.script_pubkey),0)
                result=service.submit_payment(quote['quote_id']).result(10)
                self.assertEqual(result['wallet']['address'],new.address)
                with self.assertRaises(Exception):service.submit_payment(quote['quote_id']).result(10)
                service.mine_one().result(30)
                self.assertEqual((root/'old.wallet').read_bytes(),saved)
                self.assertEqual(load_wallet(root/'old.wallet',password,network='regtest').address,old.address)
                with Chain(root/'node.sqlite',pq_upgrade=upgrade,full_verification=True) as c:
                    self.assertGreater(c.balance(new.script_pubkey),0)
                    self.assertGreater(c.balance(old.script_pubkey),0) # Immature original rewards remain owned.
            finally:service.stop().result(30)

if __name__=='__main__':unittest.main()
