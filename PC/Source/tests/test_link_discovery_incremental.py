"""Housekeeping must discover new branches without rereading old block bodies."""
import asyncio
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock,patch
from sumuww.chain import Chain
from sumuww.link_runtime import LinkRuntime
from sumuww.wallet import RegtestKey


class IncrementalLinkDiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_quiet_tick_does_not_parse_history_and_new_fork_is_discovered(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'node.sqlite'
            chain=Chain(path,boundary_activation=3)
            runtime=LinkRuntime(SimpleNamespace(chain=chain,database=path,timeout=10,_sessions={}))
            try:
                miner=RegtestKey.from_int(17)
                chain.mine(miner.script_pubkey,5)
                runtime.recovery.schedule=lambda *args:None
                # Ownership detection is the only mocked input; blocks, SQL,
                # row ordering and fork insertion use the real chain.
                with patch('sumuww.link_runtime.producer',return_value='another-node'):
                    await runtime.background()
                    with patch.object(chain,'get_block',side_effect=AssertionError('old body parsed')),patch.object(chain,'_path',side_effect=AssertionError('history rebuilt')):
                        await runtime.background()
                    cursor=runtime._source_cursor
                    fork=chain.make_block(miner.script_pubkey,parent_hash=chain.network.genesis.block_hash(),extra_nonce=9)
                    chain.accept_block(fork)
                    await runtime.background()
                    self.assertGreater(runtime._source_cursor,cursor)
                parent=chain.tip_hash
                block=chain.make_block(miner.script_pubkey,extra_nonce=10)
                chain.accept_block(block)
                with patch('sumuww.link_runtime.producer',return_value=runtime.keys.node_id):
                    await runtime.background()
                self.assertIn(block.block_hash(),runtime._local_sources)
                runtime.keys.put('job:'+block.block_hash().hex(),{'done':True})
                await runtime.background()
                self.assertNotIn(block.block_hash(),runtime._local_sources)
            finally:
                await runtime.close();chain.close()
