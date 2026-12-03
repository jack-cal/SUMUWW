import asyncio
from concurrent.futures import Future
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

from sumuww.address import encode_address
from sumuww.block import GENESIS_TIME
from sumuww.peer import PeerNode
from sumuww.primitives import COIN, hash_to_display
from sumuww.rpc import RpcServer, load_or_create_token
from sumuww.wallet import RegtestKey
from sumuww_integration.transactions import create_package, inspect_package, attach_signatures, finalize_package
from sumuww_exchange.service import Exchange, NodeClient, IntegrationError


def signatures(package, key):
    view = inspect_package(package, "regtest")
    return [dict(input_index=i["input_index"], public_key=key.pubkey.hex(),
                 signature_der=key.sign_digest(bytes.fromhex(i["digest_hex"]), low_r=True).hex()) for i in view["inputs"]]


class Harness:
    def __init__(self, root):
        self.root = root
        self.ready = Future()
        self.key = RegtestKey.from_int(17)
        self.recipient = RegtestKey.from_int(18)
        self.source = encode_address(self.key.script_pubkey)
        self.address = encode_address(self.recipient.script_pubkey)
        self.token = root / "rpc-token"
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()
        self.ready.result(timeout=60)

    def run(self):
        async def start():
            self.loop = asyncio.get_running_loop()
            self.stop_event = asyncio.Event()
            self.node = PeerNode(self.root / "node.sqlite", port=0, network="regtest", clock=lambda: GENESIS_TIME + 10000)
            self.blocks = self.node.chain.mine(self.key.script_pubkey, 100)
            self.server = RpcServer(lambda: self.node, load_or_create_token(self.token), port=0)
            await self.node.start()
            await self.server.start()
            self.url = "http://%s:%s/rpc" % self.server.address
            self.rpc = NodeClient(self.url, self.token)
            self.ready.set_result(True)
            try:
                await self.stop_event.wait()
            finally:
                await self.server.stop()
                await self.node.stop()
        try:
            asyncio.run(start())
        except BaseException as error:
            if not self.ready.done():
                self.ready.set_exception(error)
            else:
                raise

    def operate(self, fn):
        async def perform():
            return fn(self.node.chain)
        return asyncio.run_coroutine_threadsafe(perform(), self.loop).result(timeout=60)

    def mine(self, count=1):
        return self.operate(lambda chain: chain.mine(self.key.script_pubkey, count))

    def pay(self, amount=COIN):
        previous = self.blocks[0].transactions[0]
        package = create_package("regtest", [(previous.serialize().hex(), 0)],
                                 [dict(address=self.address, amount_units=amount)], self.source, fee_units=500)
        tx = finalize_package(attach_signatures(package, "regtest", signatures(package, self.key)), "regtest")
        result = self.rpc.call("sendrawtransaction", dict(hex=tx.serialize().hex()))
        self.mine()
        return result["txid"]

    def fork(self, count=3):
        def make(chain):
            parent = self.blocks[-1].block_hash()
            for i in range(count):
                block = chain.make_block(self.key.script_pubkey, transactions=(), parent_hash=parent, extra_nonce=501+i)
                chain.accept_block(block)
                parent = block.block_hash()
        self.operate(make)

    def close(self):
        self.loop.call_soon_threadsafe(self.stop_event.set)
        self.thread.join(timeout=30)
        assert not self.thread.is_alive()


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="sumuww-exchange-test-")
        self.root = Path(self.temp.name)
        self.h = Harness(self.root)
        self.e = self.open()

    def open(self, path=None):
        return Exchange(path or self.root / "exchange.sqlite", self.h.rpc, network="regtest", confirmations=2)

    def tearDown(self):
        self.e.close()
        self.h.close()
        self.temp.cleanup()

    def sync(self):
        for _ in range(100):
            state = self.e.sync()
            if state["caught_up"]:
                return state
        self.fail("Did not catch up")

    def prepare(self, request="withdraw-1", **kwargs):
        return self.e.prepare(request, self.h.source, self.h.address, kwargs.pop("amount", COIN),
                              fee_rate=kwargs.pop("fee_rate", 1), max_fee_units=kwargs.pop("max_fee", 10000), **kwargs)

    def test_deposit_confirmations_restart_and_no_duplicate(self):
        self.e.register("customer-1", self.h.address)
        self.h.pay()
        self.sync()
        self.assertEqual(self.e.events(), [])
        self.h.mine()
        self.sync()
        events = self.e.events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "deposit_confirmed")
        self.assertEqual(events[0]["amount_units"], COIN)
        self.e.close()
        self.e = self.open()
        self.sync()
        self.assertEqual(self.e.events(), events)

    def test_historical_address_registration_and_ownership(self):
        self.h.pay()
        self.h.mine()
        self.sync()
        self.e.register("customer", self.h.address)
        self.sync()
        self.assertEqual(len(self.e.events()), 1)
        self.e.register("customer", self.h.address)
        with self.assertRaises(IntegrationError):
            self.e.register("someone-else", self.h.address)
        self.assertEqual(len(self.e.events()), 1)

    def test_coinbase_maturity_and_birthday(self):
        self.e.register("miner", self.h.source, birthday=1)
        self.sync()
        credits = self.e.events(limit=1000)
        self.assertEqual(len(credits), 1)  # Height 1 only: mature for the next block.
        self.assertTrue(credits[0]["coinbase"])
        self.h.mine()
        self.sync()
        self.assertEqual(len(self.e.events(limit=1000)), 2)

    def test_reorg_reversal_pause_reconfirm(self):
        self.e.register("customer", self.h.address)
        txid = self.h.pay()
        self.h.mine()
        self.sync()
        self.h.fork()
        state = self.sync()
        self.assertTrue(state["paused"])
        self.assertEqual([e["type"] for e in self.e.events()],
                         ["deposit_confirmed", "chain_reorganized", "deposit_reversed"])
        with self.assertRaises(IntegrationError):
            self.prepare()
        with self.assertRaises(IntegrationError):
            self.e.resume(state["reorg_epoch"], 1)
        self.h.mine(2)
        self.sync()
        self.assertEqual(len(self.e.events()), 3)
        self.e.resume(state["reorg_epoch"], self.e.status()["last_event"])
        self.sync()
        last = self.e.events()[-1]
        self.assertEqual((last["type"], last["txid"], last["revision"]), ("deposit_confirmed", txid, 3))
        self.assertEqual(len({e["event_id"] for e in self.e.events()}), 4)

    def test_snapshot_change_rolls_back_whole_batch(self):
        self.e.register("customer", self.h.address)
        self.h.pay()
        self.h.mine()
        original = self.e.stable
        self.e.stable = lambda before: (_ for _ in ()).throw(IntegrationError("Changed tip"))
        with self.assertRaises(IntegrationError):
            self.e.sync()
        self.assertEqual(self.e.status()["indexed_height"], -1)
        self.assertEqual(self.e.events(), [])
        self.e.stable = original
        self.sync()
        self.assertEqual(len(self.e.events()), 1)

    def test_pagination_and_batches(self):
        self.e.register("miner", self.h.source)
        state = self.e.sync(10)
        self.assertFalse(state["caught_up"])
        self.assertEqual(self.e.events(), [])
        self.sync()
        self.h.mine(4)
        self.sync()
        first = self.e.events(limit=2)
        rest = self.e.events(after=first[-1]["sequence"], limit=100)
        self.assertEqual(len(first + rest), 5)
        self.assertEqual(len({e["event_id"] for e in first + rest}), 5)

    def test_withdrawal_end_to_end_and_immutable_request(self):
        self.sync()
        row = self.prepare()
        self.assertEqual(row, self.prepare())
        with self.assertRaises(IntegrationError):
            self.prepare(amount=2*COIN)
        signed = self.e.attach("withdraw-1", signatures(row["package"], self.h.key))
        result = self.e.broadcast("withdraw-1")
        self.assertEqual((result["txid"], result["state"]), (signed["txid"], "broadcast"))
        self.h.mine(2)
        result = self.e.refresh("withdraw-1")
        self.assertEqual(result["state"], "confirmed")
        self.assertEqual(result["confirmations"], 2)
        self.h.fork()
        self.sync()
        self.assertEqual(self.e.withdrawal("withdraw-1")["state"], "reorg_review")
        with self.assertRaises(IntegrationError):
            self.e.broadcast("withdraw-1")

    def test_two_connections_cannot_reserve_same_coin(self):
        self.sync()
        row = self.prepare()
        other = self.open()
        try:
            with self.assertRaises(IntegrationError):
                other.prepare("second", self.h.source, self.h.address, COIN, fee_rate=1, max_fee_units=10000)
            self.assertEqual(other.withdrawal("withdraw-1")["txid"], row["txid"])
        finally:
            other.close()

    def test_invalid_signature_and_signatures_bound_to_outputs(self):
        self.sync()
        row = self.prepare()
        with self.assertRaises(ValueError):
            self.e.attach("withdraw-1", signatures(row["package"], self.h.recipient))
        self.assertEqual(self.e.withdrawal("withdraw-1")["state"], "prepared")
        with self.assertRaises(IntegrationError):
            self.e.broadcast("withdraw-1")
        valid = signatures(row["package"], self.h.key)
        self.e.attach("withdraw-1", valid)
        self.assertEqual(self.e.attach("withdraw-1", valid)["state"], "signed")

    def test_submission_timeout_restarts_same_transaction(self):
        self.sync()
        row = self.prepare()
        self.e.attach("withdraw-1", signatures(row["package"], self.h.key))
        original = self.h.rpc.call
        submissions = []
        def timeout_once(method, params=None):
            result = original(method, params)
            if method == "sendrawtransaction":
                submissions.append(params["hex"])
                raise OSError("Simulated response loss after acceptance")
            return result
        self.h.rpc.call = timeout_once
        with self.assertRaises(OSError):
            self.e.broadcast("withdraw-1")
        self.e.close()
        self.e = self.open()
        self.assertEqual(self.e.withdrawal("withdraw-1")["state"], "signed")
        result = self.e.broadcast("withdraw-1")
        self.assertEqual(result["txid"], row["txid"])
        self.assertEqual(len(submissions), 1)
        self.assertEqual(result["signed"], submissions[0])

    def test_backup_and_policy_identity(self):
        self.sync()
        row = self.prepare()
        self.e.backup(self.root / "backup.sqlite")
        other = self.open(self.root / "backup.sqlite")
        try:
            self.assertEqual(other.withdrawal("withdraw-1"), row)
        finally:
            other.close()
        with self.assertRaises(IntegrationError):
            Exchange(self.root / "exchange.sqlite", self.h.rpc, network="regtest", confirmations=3)
        with self.assertRaises(IntegrationError):
            self.e.backup(self.root / "backup.sqlite")

    def test_bad_parameters_and_fee_cap(self):
        self.sync()
        for amount in (0, -1, 1.5, True):
            with self.assertRaises(IntegrationError):
                self.prepare(amount=amount)
        with self.assertRaises(IntegrationError):
            self.prepare(max_fee=1)
        with self.assertRaises(ValueError):
            self.e.register("wrong-network", encode_address(self.h.recipient.script_pubkey, network="sumuww"))
        self.assertEqual(self.e.db.execute("SELECT COUNT(*) FROM reservations").fetchone()[0], 0)

    def test_wrong_rpc_network_rejected(self):
        other = Exchange(self.root / "public.sqlite", self.h.rpc, network="sumuww")
        try:
            with self.assertRaises(IntegrationError):
                other.sync()
            self.assertEqual(other.status()["indexed_height"], -1)
        finally:
            other.close()

    def test_tampered_block_bytes_abort_without_credit(self):
        original = self.h.rpc.call
        def tamper(method, params=None):
            result = original(method, params)
            if method == "getblock" and params.get("verbose") is False:
                raw = bytearray.fromhex(result)
                raw[76] ^= 1
                return raw.hex()
            return result
        self.h.rpc.call = tamper
        with self.assertRaises(IntegrationError):
            self.e.sync()
        self.assertEqual(self.e.indexed()[0], -1)

    def test_conflicting_spend_does_not_release_reserved_inputs(self):
        self.sync()
        row = self.prepare()
        signed = self.e.attach("withdraw-1", signatures(row["package"], self.h.key))
        self.h.pay(2*COIN)
        self.sync()
        with self.assertRaises(ValueError):
            self.e.broadcast("withdraw-1")
        self.assertEqual(self.e.withdrawal("withdraw-1")["signed"], signed["signed"])
        self.assertEqual(self.e.db.execute("SELECT COUNT(*) FROM reservations").fetchone()[0], 1)

    def test_reorg_repeated_same_branch_has_distinct_revisions(self):
        self.e.register("customer", self.h.address)
        self.h.pay()
        self.h.mine()
        self.sync()
        self.h.fork()
        state = self.sync()
        self.e.resume(state["reorg_epoch"], state["last_event"])
        self.h.mine(2)
        self.sync()
        revisions = [e["revision"] for e in self.e.events() if "revision" in e]
        self.assertEqual(revisions, [1,2,3])
        self.sync()
        self.assertEqual(len(self.e.events()), 4)

    def test_exact_amount_has_no_change_output(self):
        self.sync()
        # One input + one output at an external-signature upper bound of 73 bytes.
        row = self.prepare(amount=50*COIN-110)
        self.assertEqual(len(row["review"]["outputs"]), 1)
        self.assertEqual(row["review"]["fee_units"], 110)

    def test_cli_against_real_rpc(self):
        config = self.root / "config.json"
        config.write_text(json.dumps(dict(network="regtest", rpc_url=self.h.url, rpc_token_file=str(self.h.token),
                                         database=str(self.root / "cli.sqlite"), confirmations=2)), encoding="utf-8")
        result = subprocess.run([sys.executable, "-m", "sumuww_exchange", "--config", str(config), "health"], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["node_height"], 100)
        bad = subprocess.run([sys.executable, "-m", "sumuww_exchange", "--config", str(config), "prepare", "--help"], capture_output=True, text=True, timeout=30)
        self.assertEqual(bad.returncode, 0)


if __name__ == "__main__":
    unittest.main()
