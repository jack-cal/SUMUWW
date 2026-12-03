from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

path = Path(__file__).resolve().parents[1] / "examples/consume_events.py"
spec = importlib.util.spec_from_file_location("consume_events", path)
consumer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(consumer)


def event(sequence, kind="deposit_confirmed", **kwargs):
    body = dict(type=kind, genesis_hash="test-genesis", account="customer", amount_units=100, revision=sequence, **kwargs)
    digest = sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return dict(body, event_id=digest, sequence=sequence)


class ConsumerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "ledger.sqlite"

    def tearDown(self):
        self.temp.cleanup()

    def test_replay_and_reversal_apply_once(self):
        first = event(1)
        self.assertEqual(consumer.apply_events(self.db, [first])["balances"], {"customer": 100})
        self.assertEqual(consumer.apply_events(self.db, [first])["balances"], {"customer": 100})
        result = consumer.apply_events(self.db, [first, event(2, "deposit_reversed"), event(3)])
        self.assertEqual(result, dict(cursor=3, balances={"customer": 100}))

    def test_failure_rolls_back_cursor_and_balance(self):
        with self.assertRaises(ValueError):
            consumer.apply_events(self.db, [event(1), event(3)])
        self.assertEqual(consumer.apply_events(self.db, []), dict(cursor=0, balances={}))

    def test_modified_amount_rejected(self):
        item = event(1)
        item["amount_units"] = 1000
        with self.assertRaises(ValueError):
            consumer.apply_events(self.db, [item])


if __name__ == "__main__":
    unittest.main()
