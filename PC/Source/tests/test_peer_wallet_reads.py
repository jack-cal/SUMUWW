"""Regression coverage for peer synchronization and the mobile wallet read path."""
import asyncio
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sumuww.address import encode_address
from sumuww.chain import Chain
from sumuww.light_mining import MobileRequests
from sumuww.link_crypto import POLICY
from sumuww.link_runtime import LinkRuntime
from sumuww.primitives import COIN
from sumuww.wallet import RegtestKey


class MobileReadTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.chain = Chain(Path(directory.name) / 'node.sqlite')
        self.addCleanup(self.chain.close)
        self.key = RegtestKey.from_int(1)
        self.address = encode_address(self.key.script_pubkey)
        self.node = SimpleNamespace(chain=self.chain, genesis=self.chain.network.genesis.block_hash(),
                                    synchronization_info=lambda: {'mining_ready': True})
        self.mobile = MobileRequests(self.node)
        self.addAsyncCleanup(self.mobile.close)

    def request(self, op, **fields):
        return json.dumps(dict(op=op, genesis=self.node.genesis.hex(), **fields)).encode()

    async def test_mobile_read_results_and_new_tip(self):
        self.chain.mine(self.key.script_pubkey, 3)
        for operation, fields in [('check', {'points': [0, 1, 2]}),
                                  ('coinbaseproof', {'hash': self.chain.tip_hash[::-1].hex()}),
                                  ('alerts', {'address': self.address, 'offset': 0}),
                                  ('coins', {'address': self.address, 'offset': 1})]:
            request = self.request(operation, **fields)
            self.assertEqual(self.mobile.handle(request), await self.mobile.handle_async(request))
        status = self.request('status', address=self.address)
        self.assertEqual((await self.mobile.handle_async(status))['balance']['confirmed_units'], 150 * COIN)
        self.chain.mine(self.key.script_pubkey, 1)
        result = await self.mobile.handle_async(status)
        self.assertEqual((result['height'], result['balance']['confirmed_units']), (4, 200 * COIN))

    async def test_quote_and_balance_match_after_submission(self):
        self.chain.mine(self.key.script_pubkey, 101)
        other = encode_address(RegtestKey.from_int(2).script_pubkey)
        quote = self.request('quote', address=self.address, to=other, amount=COIN, mode='normal')
        self.assertEqual(self.mobile.handle(quote), await self.mobile.handle_async(quote))
        from sumuww.fees import plan_payment
        plan = plan_payment(self.chain, self.key.script_pubkey, RegtestKey.from_int(2).script_pubkey, COIN)
        tx = plan.sign(self.key)
        coins = self.request('coins', address=self.address, offset=0)
        self.assertEqual(self.mobile.handle(coins), await self.mobile.handle_async(coins))
        await self.mobile.handle_async(self.request('send', hex=tx.serialize().hex()))
        status = self.request('status', address=self.address)
        balance = (await self.mobile.handle_async(status))['balance']
        self.assertEqual(self.mobile.handle(status)['balance'], balance)
        self.assertGreater(balance['pending_spent_units'], 0)

    async def test_read_does_not_occupy_node_event_loop(self):
        entered, release = threading.Event(), threading.Event()
        original = self.mobile._read
        def paused(chain, req, ready):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('Node loop did not release read worker')
            return original(chain, req, ready)
        with patch.object(self.mobile, '_read', side_effect=paused):
            request = asyncio.create_task(self.mobile.handle_async(self.request('coins', address=self.address, offset=0)))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                self.assertFalse(request.done())
            finally:
                release.set()
            self.assertEqual(0, (await request)['total'])


class PeerGreetingTests(unittest.IsolatedAsyncioTestCase):
    async def test_mobile_balance_over_native_loopback_connection(self):
        from sumuww.peer import PeerNode
        from sumuww.wire import read_frame, write_frame
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        node = PeerNode(Path(directory.name) / 'node.sqlite', discover_peers=False, dht_enabled=False)
        self.addAsyncCleanup(node.stop)
        await node.start()
        key = RegtestKey.from_int(3)
        node.chain.mine(key.script_pubkey, 2)
        reader, writer = await asyncio.open_connection(*node.address)
        try:
            self.assertEqual('version', (await read_frame(reader, 5)).command)
            request = {'op': 'status', 'genesis': node.genesis.hex(), 'address': encode_address(key.script_pubkey)}
            await write_frame(writer, 'smwlight', json.dumps(request).encode(), 5)
            reply = await read_frame(reader, 5)
            self.assertEqual('smwreply', reply.command)
            self.assertEqual(100 * COIN, json.loads(reply.payload)['balance']['confirmed_units'])
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_initial_sync_once_per_authenticated_session(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        chain = Chain(Path(directory.name) / 'node.sqlite', boundary_activation=3)
        self.addCleanup(chain.close)
        node = SimpleNamespace(chain=chain, database=chain.database, timeout=10, nonce=7, _sessions={})
        runtime = LinkRuntime(node)
        self.addAsyncCleanup(runtime.close)
        session = SimpleNamespace(nonce=13, boundary_id=None, boundary_policy=None, outgoing=object())
        from sumuww.link_crypto import canonical
        hello = canonical(runtime.keys.signed({'blockPolicy': POLICY, 'domain': 'sumuww-link-hello-v1',
                          'network': runtime.network, 'ownNonce': '13', 'peerNonce': '7',
                          'contact': runtime.contact, 'nodeId': runtime.keys.node_id}))
        runtime.hello = AsyncMock()
        runtime.sync = AsyncMock()
        runtime.publish = AsyncMock()
        await runtime.handle(session, 'bhello', hello)
        await runtime.handle(session, 'bhello', hello)
        await asyncio.sleep(0)
        runtime.sync.assert_awaited_once_with(session)
        runtime.publish.assert_awaited_once()
