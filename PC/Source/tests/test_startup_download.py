"""Startup download reporting follows actual received and validated blocks."""
import asyncio
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from sumuww.peer import PeerNode, _Session
from sumuww.wallet import RegtestKey
from sumuww.wire import encode_headers
from sumuww.i18n import Translator, LANGUAGES
from sumuww.startup_download import StartupDownloadPanel


class StartupDownloadTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.node = PeerNode(Path(self.temp.name) / 'node.sqlite', network='regtest', port=0,
                             discover_peers=False)
        self.node._running = True
        self.node._send = AsyncMock()
        self.writer = MagicMock()
        self.writer.is_closing.return_value = False
        self.session = _Session(asyncio.StreamReader(), self.writer, ready=True, header_requested=True)
        self.key = RegtestKey.from_int(7621)

    def tearDown(self):
        self.node.chain.close()
        self.temp.cleanup()

    async def test_received_blocks_and_bytes_do_not_complete_before_terminal_headers(self):
        self.assertEqual('waiting', self.node.startup_download_info()['phase'])
        self.node._sessions[id(self.writer)] = self.session
        self.assertEqual('headers', self.node.startup_download_info()['phase'])
        block = self.node.chain.make_block(self.key.script_pubkey)
        await self.node._received_headers(self.session, encode_headers((block.header,)))
        state = self.node.startup_download_info()
        self.assertEqual('blocks', state['phase'])
        self.assertEqual(0, state['blocks_received'])
        await self.node._received_block(self.session, block.serialize())
        state = self.node.startup_download_info()
        self.assertEqual('headers', state['phase'])
        self.assertEqual(1, state['blocks_received'])
        self.assertEqual(1, state['blocks_verified'])
        self.assertEqual(len(block.serialize()), state['bytes_received'])
        await self.node._received_headers(self.session, encode_headers(()))
        completed = self.node.info(include_state=False)['startup_download']
        self.assertEqual('complete', completed['phase'])
        # Later live updates do not restart or inflate the startup summary.
        self.node._stats['blocks_received'] += 2
        self.session.synchronized = False
        self.writer.is_closing.return_value = True
        self.assertEqual(completed, self.node.startup_download_info())

    async def test_disconnect_during_download_does_not_claim_completion(self):
        self.node._sessions[id(self.writer)] = self.session
        block = self.node.chain.make_block(self.key.script_pubkey)
        await self.node._received_headers(self.session, encode_headers((block.header,)))
        self.writer.is_closing.return_value = True
        state = self.node.startup_download_info()
        self.assertEqual('waiting', state['phase'])
        self.assertEqual(0, state['blocks_received'])
        self.writer.is_closing.return_value = False
        self.assertEqual('blocks', self.node.startup_download_info()['phase'])

    async def test_unrequested_block_is_never_counted(self):
        block = self.node.chain.make_block(self.key.script_pubkey)
        with self.assertRaises(Exception):
            await self.node._received_block(self.session, block.serialize())
        self.assertEqual(0, self.node.startup_download_info()['bytes_received'])

    async def test_already_current_chain_completes_without_fake_download(self):
        self.node._sessions[id(self.writer)] = self.session
        await self.node._received_headers(self.session, encode_headers(()))
        self.assertEqual({'phase': 'complete', 'blocks_received': 0,
                          'bytes_received': 0, 'blocks_verified': 0},
                         self.node.startup_download_info())


class DownloadPanelTests(unittest.TestCase):
    def test_all_languages_and_wait_download_complete_failure_transitions(self):
        root = tk.Tk()
        root.withdraw()
        try:
            for code, _ in LANGUAGES:
                translator = Translator(code)
                panel = StartupDownloadPanel(root, lambda key: str(translator.text(key)))
                for phase, animated, progress in [('waiting', False, 0), ('headers', True, None),
                                                  ('blocks', True, None), ('complete', False, 100)]:
                    panel.display({'phase': phase, 'blocks_received': 7,
                                   'bytes_received': 1048576, 'blocks_verified': 6})
                    self.assertEqual(animated, panel.animated)
                    self.assertIn('1.00', str(panel.detail['text']))
                    self.assertNotIn('{0}', str(panel.detail['text']))
                    if progress is not None:
                        self.assertEqual(progress, panel.progress['value'])
                panel.display(failed=True)
                self.assertFalse(panel.animated)
                self.assertEqual(0, panel.progress['value'])
                panel.destroy()
        finally:
            root.destroy()
