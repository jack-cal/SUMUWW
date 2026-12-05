import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from sumuww.peer import PeerNode
from sumuww.wallet import RegtestKey
from sumuww.profiles import REGTEST
from sumuww.link_crypto import POLICY as LEGACY_POLICY,producer as old_producer
from sumuww_pq.upgrade import Upgrade
from sumuww_pq.app_wallet import PQWalletKey
from sumuww.link_runtime import LinkRuntime

async def until(predicate,seconds=15):
    async with asyncio.timeout(seconds):
        while not predicate():await asyncio.sleep(.05)

class UpgradePeerTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_and_new_peers_sync_before_boundary_and_new_peers_continue(self):
        nodes=[]
        with TemporaryDirectory() as root:
            schedule=Upgrade('regtest',REGTEST.genesis.block_hash().hex(),20,21)
            try:
                for i in range(3):
                    options={} if i==0 else {'pq_upgrade':schedule}
                    node=PeerNode(Path(root)/f'{i}.sqlite',network='regtest',boundary_activation=3,
                        peers=(nodes[-1].address,) if nodes else (),discover_peers=False,
                        poll_interval=.05,timeout=3,**options)
                    await node.start();nodes.append(node)
                old,first,second=nodes
                await until(lambda:len(first._sessions)>=2)
                await until(lambda:any(s.boundary_policy==LEGACY_POLICY for s in first._sessions.values()))
                script=RegtestKey.from_int(173617).script_pubkey
                old.chain.mine(script,10)
                await until(lambda:all(n.chain.tip_hash==old.chain.tip_hash for n in nodes))
                block=first.chain.mine(script,9)[-1]
                self.assertEqual(old_producer(block),first.boundary_runtime.keys.node_id)
                await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash for n in nodes))
                historical=old.chain.tip_hash
                key=PQWalletKey(b'm'*32,REGTEST,False)
                block=first.chain.mine(key.script,1)[0]
                await until(lambda:second.chain.tip_hash==block.block_hash())
                self.assertIsInstance(first.boundary_runtime,LinkRuntime)
                self.assertIsNone(first.pq_identity)
                self.assertEqual(old_producer(block),first.boundary_runtime.keys.node_id)
                self.assertEqual(second.chain.state_commitment(),first.chain.state_commitment())
                self.assertTrue(all(n.chain.get_block(historical).serialize()==old.chain.get_block(historical).serialize() for n in nodes))
            finally:
                # Stop each dialing peer before closing the listener it targets.
                for node in reversed(nodes):
                    await node.stop()

if __name__=='__main__':unittest.main()
