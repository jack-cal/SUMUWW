"""Instrumented application checks, using the platform crypto and real sockets."""
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

class DeviceKeyTests(unittest.TestCase):
    def test_mobile_migration_retains_original_and_selected_wallet_after_restart(self):
        import pc_runtime as bridge
        from sumuww.chain import Chain
        from sumuww.keystore import create_wallet
        from sumuww.profiles import REGTEST
        from sumuww_pq.upgrade import Upgrade
        password='isolated-migration-password'
        with TemporaryDirectory() as folder:
            root=Path(folder)
            old=create_wallet(root/'wallet.json',password,network='regtest')
            original=(root/'wallet.json').read_bytes()
            with Chain(root/'node.sqlite') as chain:chain.mine(old.script_pubkey,100)
            schedule=Upgrade('regtest',REGTEST.genesis.block_hash().hex(),101,102)
            options=dict(network='regtest',bootstrap=False,allow_lan=False,allow_internet=False,pq_upgrade=schedule)
            try:
                bridge.start(str(root),**options);bridge.open_wallet(password)
                quote=json.loads(bridge.prepare_migration(password))
                self.assertEqual(json.loads(bridge.status())['wallet']['address'],old.address)
                bridge.submit_payment(quote['quote_id']);bridge.stop()
                bridge.start(str(root),**options)
                self.assertEqual(json.loads(bridge.open_wallet(password))['address'],quote['address'])
                self.assertEqual(json.loads(bridge.open_original_wallet(password))['address'],old.address)
                self.assertEqual(json.loads(bridge.open_pq_wallet(password))['address'],quote['address'])
                self.assertEqual((root/'wallet.json').read_bytes(),original)
            finally:bridge.stop()

    def test_mobile_bridge_mines_sends_and_reopens_same_wallet(self):
        import pc_runtime as bridge
        import time
        from sumuww.chain import Chain
        from sumuww.keystore import create_wallet
        from sumuww.wallet import RegtestKey,sign_p2wpkh
        from sumuww.transaction import Transaction,TxInput,TxOutput
        from sumuww.profiles import PQ_LAB
        from sumuww_pq.system_identity import load_or_create
        password='isolated-emulator-test-password'
        with TemporaryDirectory() as root:
            root=Path(root)
            identity=load_or_create(root/'pq-identity',PQ_LAB.genesis.block_hash().hex())
            alice=create_wallet(root/'wallet.json',password,network='pq-lab')
            bob=create_wallet(root/'recipient.json',password,network='pq-lab')
            legacy=RegtestKey.from_int(937546)
            with Chain(root/'node.sqlite',network='pq-lab',pq_link_activation=101) as chain:
                reward=chain.mine(legacy.script_pubkey,100)[0].transactions[0]
                tx=Transaction(2,(TxInput(reward.txid(),0),),(TxOutput(reward.outputs[0].value-10000,alice.script_pubkey),))
                chain.submit_transaction(sign_p2wpkh(tx,0,reward.outputs[0],legacy,low_r=True))
                chain.boundary.set_identity(identity);chain.mine(alice.script_pubkey,1)
            options=dict(network='pq-lab',bootstrap=False,allow_lan=False,allow_internet=False,pq_link_activation=101)
            try:
                bridge.start(str(root),**options)
                self.assertEqual(json.loads(bridge.open_wallet(password))['address'],alice.address)
                quote=json.loads(bridge.prepare_payment(bob.address,'1'))
                bridge.submit_payment(quote['quote_id'])
                bridge.set_foreground('false');bridge.mine_blocks('2')
                deadline=time.monotonic()+60
                while json.loads(bridge.mining_activity())['running'] and time.monotonic()<deadline:time.sleep(.05)
                status=json.loads(bridge.status())
                self.assertEqual(status['mobile_batch']['completed'],2,status['mobile_batch'])
                self.assertIsNone(status['mobile_batch']['last_error'])
                bridge.stop()
                bridge.start(str(root),**options)
                self.assertEqual(json.loads(bridge.open_wallet(password))['address'],alice.address)
                bridge.stop()
                with Chain(root/'node.sqlite',network='pq-lab',pq_link_activation=101,full_verification=True) as chain:
                    self.assertEqual(chain.balance(bob.script_pubkey),100_000_000)
            finally:bridge.stop()

    def test_android_keystore_restart_and_network_binding(self):
        from sumuww.profiles import PQ_LAB
        from sumuww_pq.system_identity import load_or_create,_android
        from sumuww_pq.crypto import verify
        network=PQ_LAB.genesis.block_hash().hex()
        with TemporaryDirectory() as root:
            first=load_or_create(root,network)
            second=load_or_create(root,network)
            self.assertEqual(first.node_id,second.node_id)
            frame=second.signed(network,'device-test',{'ok':True})
            self.assertEqual(verify(frame,network,'device-test'),{'ok':True})
            wrapped=(Path(root)/'node-key.protected').read_bytes()
            with self.assertRaises(Exception):_android(wrapped,'fe'*32,False)
            (Path(root)/'node-key.protected').unlink()
            with self.assertRaises(ValueError):load_or_create(root,network)

def run_json(selection='all'):
    import pc_runtime
    pc_runtime.install_platform()
    from sumuww_pq import backend
    names=['test_session','test_app_wallet','test_app_integration','test_exchange_pq',
           'test_peer_runtime','test_anchored_links','test_upgrade','test_upgrade_peers','test_migration']
    if selection=='upgrade':
        suite=unittest.defaultTestLoader.loadTestsFromName('test_upgrade')
    elif selection=='mobile':
        suite=unittest.defaultTestLoader.loadTestsFromTestCase(DeviceKeyTests)
        suite.addTests(unittest.defaultTestLoader.loadTestsFromNames([
            'test_peer_runtime.PeerRuntimeTests.test_native_block_sync_with_pq_producer_commitment',
            'test_peer_runtime.PeerRuntimeTests.test_real_peer_threshold_slot_and_source_completion',
        ]))
    else:
        suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(DeviceKeyTests)])
        suite.addTests(unittest.defaultTestLoader.loadTestsFromNames(names))
    output=io.StringIO()
    result=unittest.TextTestRunner(stream=output,verbosity=2).run(suite)
    return json.dumps({'passed':result.wasSuccessful(),'tests':result.testsRun,'backend':backend.NAME,
                       'failures':len(result.failures),'errors':len(result.errors),'output':output.getvalue()})
