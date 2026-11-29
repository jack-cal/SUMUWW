"""Exercise the actual desktop process boundary with disposable wallets."""
from pathlib import Path
import os
import tempfile
import time
import unittest

from sumuww.desktop_service import DesktopService
from sumuww.app_service import AppService
from sumuww.chain import Chain
from sumuww.keystore import create_wallet
from sumuww.profiles import REGTEST


class DesktopServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='sumuww-process-test-')
        self.directory = Path(self.temp.name)
        self.service = DesktopService(self.directory, network='regtest', peers=[])

    def tearDown(self):
        self.service.stop().result(timeout=30)
        process = self.service._process
        if process is not None:
            process.join(timeout=10)
            self.assertFalse(process.is_alive())
        self.temp.cleanup()

    def test_start_status_and_stop_are_separate_process(self):
        future = self.service.start()
        self.assertIs(future, self.service.start())
        future.result(timeout=30)
        self.assertNotEqual(os.getpid(), self.service._process.pid)
        self.assertEqual(0, self.service.status().result(timeout=10)['node']['height'])
        stopped = self.service.stop()
        self.assertIs(stopped, self.service.stop())
        self.assertTrue(stopped.result(timeout=30)['stopped'])
        self.assertFalse(self.service._process.is_alive())

    def test_existing_wallet_payment_backup_and_reopen(self):
        wallet_path = self.directory/'existing.json'
        key = create_wallet(wallet_path, 'test-only password', network=REGTEST)
        recipient = create_wallet(self.directory/'recipient.json', 'test recipient', network=REGTEST)
        with Chain(self.directory/'node.sqlite', network=REGTEST) as chain:
            for _ in range(101):
                chain.accept_block(chain.make_block(key.script_pubkey))
        before = wallet_path.read_bytes()
        self.service.start().result(timeout=30)
        opened = self.service.open_wallet(wallet_path, 'test-only password').result(timeout=15)
        self.assertEqual(key.address, opened['address'])
        quote = self.service.prepare_payment(recipient.address, '1').result(timeout=10)
        self.assertEqual('1.00000000', quote['amount_smw'])
        sent = self.service.submit_payment(quote['quote_id']).result(timeout=10)
        self.assertTrue(sent)
        backup = self.directory/'backup.json'
        self.service.backup_wallet(backup, 'test-only password').result(timeout=15)
        self.assertEqual(before, wallet_path.read_bytes())
        self.assertTrue(backup.is_file())
        self.service.lock_wallet().result(timeout=10)
        opened = self.service.open_wallet(backup, 'test-only password').result(timeout=15)
        self.assertEqual(key.address, opened['address'])
        self.assertEqual(101, self.service.status().result(timeout=10)['node']['height'])
        self.assertTrue(self.service.block_history().result(timeout=10))
        self.assertTrue(self.service.transaction_history().result(timeout=10))

    def test_mine_and_cancel_keep_process_usable(self):
        self.service.start().result(timeout=30)
        self.service.create_wallet('mining.json', 'test-only password').result(timeout=15)
        self.service.mine_one().result(timeout=20)
        self.service.cancel_mining().result(timeout=10)
        self.assertEqual(1, self.service.status().result(timeout=10)['node']['height'])

    def test_wallet_failure_does_not_close_node(self):
        self.service.start().result(timeout=30)
        self.service.create_wallet('existing.json', 'test-only password').result(timeout=15)
        self.service.lock_wallet().result(timeout=10)
        with self.assertRaises(RuntimeError):
            self.service.open_wallet('existing.json', 'wrong password').result(timeout=15)
        self.assertEqual(0, self.service.status().result(timeout=10)['node']['height'])

    def test_stop_before_start_and_command_after_stop(self):
        self.assertTrue(self.service.stop().result(timeout=1)['stopped'])
        with self.assertRaises(RuntimeError):self.service.start().result(timeout=1)
        with self.assertRaises(RuntimeError):self.service.status().result(timeout=1)

    def test_cancelled_read_does_not_break_later_replies(self):
        self.service.start().result(timeout=30)
        requests = [self.service.status() for _ in range(8)]
        for request in requests:request.cancel()
        self.assertEqual(0, self.service.status().result(timeout=10)['node']['height'])

    def test_close_during_start_waits_for_child_exit(self):
        self.service.start()
        self.assertTrue(self.service.stop().result(timeout=30)['stopped'])
        self.assertFalse(self.service._process.is_alive())

    def test_disconnect_reports_pending_failure_and_child_closes(self):
        self.service.start().result(timeout=30)
        # The fixture child is disposable; verify a crash cannot leave the UI
        # waiting forever for a result or cause a payment retry.
        self.service._process.terminate()
        self.service._process.join(timeout=10)
        with self.assertRaises(RuntimeError):
            self.service.status().result(timeout=10)


if __name__ == '__main__':
    unittest.main()
