import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from sumuww.chain import Chain
from sumuww.keystore import create_wallet,load_wallet
from sumuww.profiles import REGTEST
from sumuww_pq.upgrade import Upgrade


class ProductWalletTests(unittest.TestCase):
    def test_wallet_migration_confirmation_backup_and_restart(self):
        path=Path(__file__).parents[1]/'applications/Wallet/Desktop/wallet_runtime.py'
        if not path.exists():
            import wallet_runtime as runtime
            mobile=True
        else:
            spec=importlib.util.spec_from_file_location('pq_wallet_runtime_test',path)
            runtime=importlib.util.module_from_spec(spec);spec.loader.exec_module(runtime)
            mobile=False
        def call(method,*args):
            result=json.loads(runtime.call(method,*args))
            self.assertTrue(result['ok'],result)
            return result['data']
        with TemporaryDirectory() as folder:
            root=Path(folder);password='only-a-disposable-test-password'
            old=create_wallet(root/'wallet.json',password,network='regtest');saved=(root/'wallet.json').read_bytes()
            with Chain(root/'node.sqlite') as chain:chain.mine(old.script_pubkey,100)
            schedule=Upgrade('regtest',REGTEST.genesis.block_hash().hex(),101,102)
            options=dict(mobile=mobile,network='regtest',bootstrap=False,pq_upgrade=schedule,pq_auto=False)
            try:
                runtime.start(root,**options);call('foreground','true');call('unlock',password)
                bad=json.loads(runtime.call('migrate','wrong-password'))
                self.assertFalse(bad['ok']);self.assertFalse((root/'wallet-pq.json').exists())
                quote=call('migrate',password)
                self.assertTrue(quote['migration']);self.assertEqual(call('status')['wallet']['address'],old.address)
                self.assertGreater(float(quote['fee_smw']),0)
                result=call('submit',quote['quote_id']);self.assertEqual(result['outcome'],'accepted')
                pq=load_wallet(root/'wallet-pq.json',password,network='regtest')
                self.assertEqual(call('status')['wallet']['address'],pq.address)
                self.assertTrue(call('phrase',password)['words'].startswith('[SUMUWW-PQ-1]'))
                self.assertTrue(call('backup',password)['encrypted'])
                call('foreground','false');runtime.stop()
                runtime.start(root,**options);call('foreground','true');call('unlock',password)
                self.assertEqual(call('status')['wallet']['address'],pq.address)
                call('original',password);self.assertEqual(call('status')['wallet']['address'],old.address)
                call('pq_wallet',password);self.assertEqual(call('status')['wallet']['address'],pq.address)
                self.assertEqual((root/'wallet.json').read_bytes(),saved)
            finally:runtime.stop()

if __name__=='__main__':unittest.main()
