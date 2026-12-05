from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from sumuww.desktop_service import DesktopService
from sumuww.chain import Chain
from sumuww.wallet import RegtestKey
from sumuww.profiles import REGTEST
from sumuww_pq.upgrade import Upgrade
from sumuww_pq.crypto import canonical

class DesktopProcessTests(unittest.TestCase):
    def test_private_process_loads_schedule_generates_pq_wallet_and_mines(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            with Chain(root/'node.sqlite') as chain:chain.mine(RegtestKey.from_int(23147).script_pubkey,100)
            schedule=Upgrade('regtest',REGTEST.genesis.block_hash().hex(),101,102)
            (root/'pq-upgrade.json').write_bytes(canonical(schedule.record()))
            service=DesktopService(root,network='regtest',listen='127.0.0.1:0',peers=[],bootstrap=False,
                allow_internet=False,allow_lan=False,pq_auto=False)
            try:
                service.start().result(40)
                wallet=service.create_seed_wallet('pq.json','disposable-process-password').result(20)
                from sumuww.address import decode_address
                self.assertEqual(decode_address(wallet['address'],network='regtest')[:2],b'\x52\x20')
                result=service.mine_one().result(40)
                self.assertFalse(result.get('cancelled'));self.assertEqual(service.status().result(20)['node']['height'],101)
            finally:service.stop().result(40)

if __name__=='__main__':unittest.main()
