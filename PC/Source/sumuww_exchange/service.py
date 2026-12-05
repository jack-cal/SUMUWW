"""Persistent deposit events and externally signed withdrawals over node RPC."""
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from sumuww.address import decode_address, encode_address
from sumuww.block import Block
from sumuww.primitives import hash_to_display, merkle_root, MAX_MONEY
from sumuww.profiles import get_network
from sumuww.rpc_client import call, RpcCallError, _url
from sumuww.transaction import Transaction, TxInput, TxOutput
from sumuww_integration.transactions import (
    create_package, inspect_package, attach_signatures, finalize_package,
    estimated_vsize,
)


class IntegrationError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise IntegrationError(message)


def integer(value, minimum=0, maximum=MAX_MONEY):
    require(type(value) is int and minimum <= value <= maximum, "Integer amount or count outside permitted range")
    return value


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


class NodeClient:
    def __init__(self, url, token_file, timeout=30):
        self.url = _url(url)
        self.token_file = Path(token_file)
        self.timeout = timeout

    def call(self, method, params=None):
        return call(self.url, self.token_file, method, params, timeout=self.timeout)


class Exchange:
    """One SQLite journal per integration, shared by scanner and CLI processes.

    The exchange consumes events transactionally with its own account ledger.
    This journal does not hold customer balances or private keys.
    """
    def __init__(self, database, node, *, network="sumuww", confirmations=6):
        self.node = node
        self.network = get_network(network)
        self.genesis = hash_to_display(self.network.genesis.block_hash())
        self.confirmations = integer(confirmations, 1, 100000)
        path = Path(database)
        require(not path.is_symlink(), "Journal must not be a symbolic link")
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS addresses (
            script TEXT PRIMARY KEY, address TEXT UNIQUE NOT NULL, account TEXT NOT NULL, birthday INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS blocks (height INTEGER PRIMARY KEY, hash TEXT UNIQUE NOT NULL);
          CREATE TABLE IF NOT EXISTS outputs (
            point TEXT PRIMARY KEY, txid TEXT NOT NULL, vout INTEGER NOT NULL,
            blockhash TEXT NOT NULL, height INTEGER NOT NULL, script TEXT NOT NULL,
            value INTEGER NOT NULL, coinbase INTEGER NOT NULL);
          CREATE INDEX IF NOT EXISTS outputs_script ON outputs(script);
          CREATE INDEX IF NOT EXISTS outputs_height ON outputs(height);
          CREATE TABLE IF NOT EXISTS deposits (
            point TEXT PRIMARY KEY, record TEXT NOT NULL, credited INTEGER NOT NULL, revision INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS events (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE NOT NULL, body TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS withdrawals (
            request_id TEXT PRIMARY KEY, request TEXT NOT NULL, package TEXT NOT NULL,
            signed TEXT, txid TEXT NOT NULL, state TEXT NOT NULL, blockhash TEXT, confirmations INTEGER NOT NULL DEFAULT 0);
          CREATE TABLE IF NOT EXISTS reservations (point TEXT PRIMARY KEY, request_id TEXT NOT NULL);
        """)
        try:
            with self.transaction():
                identity = canonical(dict(schema=1, genesis=self.genesis, confirmations=self.confirmations))
                saved = self.meta("identity")
                require(saved is None or saved == identity, "Journal network, schema or confirmation policy mismatch")
                self.set_meta("identity", identity)
        except BaseException:
            self.close()
            raise

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def meta(self, key, default=None):
        row = self.db.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
        return default if row is None else row[0]

    def set_meta(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO metadata VALUES (?,?)", (key, str(value)))

    def address(self, address):
        script = decode_address(address, network=self.network)
        require(self.supported_script(script), "Unsupported withdrawal address")
        return encode_address(script, network=self.network), script.hex()

    def supported_script(self, script):
        return ((len(script) == 22 and script[:2] == b"\x00\x14") or
                (len(script) == 34 and script[:2] == b'\x52\x20'))

    def register(self, account, address, birthday=1):
        require(type(account) is str and 1 <= len(account) <= 200, "Supply an account reference of 1-200 characters")
        integer(birthday, 1, 2147483647)
        address, script = self.address(address)
        with self.transaction():
            old = self.db.execute("SELECT account,birthday FROM addresses WHERE script=?", (script,)).fetchone()
            require(old is None or tuple(old) == (account, birthday), "An address cannot be reassigned or change its birthday")
            self.db.execute("INSERT OR IGNORE INTO addresses VALUES (?,?,?,?)", (script, address, account, birthday))
        return dict(account=account, address=address, birthday=birthday)

    def snapshot(self):
        require(self.node.call("getblockhash", {"height": 0}) == self.genesis, "Connected node has a different genesis")
        info = self.node.call("getblockchaininfo")
        require(info["network"] == self.network.name, "Connected node has a different network")
        integer(info["height"], 0, 2147483647)
        return info

    def stable(self, before):
        after = self.snapshot()
        require((after["height"], after["tip"]) == (before["height"], before["tip"]),
                "Chain changed during operation; retry without changing the request ID")
        return after

    def ready(self, info):
        # An isolated regtest node has no need for a public peer connection.
        return self.network.name == "regtest" or (info.get("sync_state") == "ready" and info.get("mining_ready") is True)

    def indexed(self):
        row = self.db.execute("SELECT height,hash FROM blocks ORDER BY height DESC LIMIT 1").fetchone()
        return (-1, None) if row is None else tuple(row)

    def event(self, kind, record):
        body = dict(record, type=kind, genesis_hash=self.genesis)
        event_id = sha256(canonical(body).encode()).hexdigest()
        body["event_id"] = event_id
        self.db.execute("INSERT INTO events(event_id,body) VALUES (?,?)", (event_id, canonical(body)))

    def events(self, after=0, limit=100):
        integer(after, 0, 9223372036854775807)
        integer(limit, 1, 1000)
        return [dict(json.loads(row["body"]), sequence=row["sequence"]) for row in
                self.db.execute("SELECT sequence,body FROM events WHERE sequence>? ORDER BY sequence LIMIT ?", (after, limit))]

    def status(self):
        height, digest = self.indexed()
        return dict(version="0.1.0", genesis_hash=self.genesis, indexed_height=height,
                    indexed_hash=digest, paused=self.meta("paused", "0") == "1",
                    reorg_epoch=int(self.meta("reorg_epoch", "0")), confirmations=self.confirmations,
                    last_event=self.db.execute("SELECT COALESCE(MAX(sequence),0) FROM events").fetchone()[0],
                    addresses=self.db.execute("SELECT COUNT(*) FROM addresses").fetchone()[0])

    def _reconcile(self, height, allow_credit):
        eligible = {}
        for row in self.db.execute("""SELECT o.*,a.address,a.account FROM outputs o
            JOIN addresses a ON a.script=o.script WHERE o.height>=a.birthday"""):
            depth = height - row["height"] + 1
            if depth >= max(self.confirmations, 100 if row["coinbase"] else 1):
                eligible[row["point"]] = dict(account=row["account"], address=row["address"],
                    txid=row["txid"], output_index=row["vout"], amount_units=row["value"],
                    blockhash=row["blockhash"], height=row["height"], coinbase=bool(row["coinbase"]))
        for old in self.db.execute("SELECT * FROM deposits WHERE credited=1").fetchall():
            previous = json.loads(old["record"])
            if eligible.get(old["point"]) != previous:
                revision = old["revision"] + 1
                self.event("deposit_reversed", dict(previous, revision=revision))
                self.db.execute("UPDATE deposits SET credited=0,revision=? WHERE point=?", (revision, old["point"]))
        if not allow_credit:
            return
        for point, record in eligible.items():
            old = self.db.execute("SELECT * FROM deposits WHERE point=?", (point,)).fetchone()
            if old is not None and old["credited"]:
                continue
            revision = 1 if old is None else old["revision"] + 1
            self.event("deposit_confirmed", dict(record, revision=revision))
            self.db.execute("INSERT OR REPLACE INTO deposits VALUES (?,?,1,?)", (point, canonical(record), revision))

    def sync(self, max_blocks=250):
        integer(max_blocks, 1, 10000)
        with self.transaction():
            before = self.snapshot()
            old_height, old_hash = self.indexed()
            common = min(old_height, before["height"])
            while common >= 0:
                saved = self.db.execute("SELECT hash FROM blocks WHERE height=?", (common,)).fetchone()
                if saved and saved[0] == self.node.call("getblockhash", {"height": common}):
                    break
                common -= 1
            if common < old_height:
                epoch = int(self.meta("reorg_epoch", "0")) + 1
                self.set_meta("paused", 1)
                self.set_meta("reorg_epoch", epoch)
                self.event("chain_reorganized", dict(epoch=epoch, common_height=common, previous_tip=old_hash, new_tip=before["tip"]))
                self.db.execute("DELETE FROM outputs WHERE height>?", (common,))
                self.db.execute("DELETE FROM blocks WHERE height>?", (common,))
            end = min(before["height"], common + max_blocks)
            previous = self.db.execute("SELECT hash FROM blocks WHERE height=?", (common,)).fetchone()
            previous = None if previous is None else previous[0]
            for height in range(common + 1, end + 1):
                digest = self.node.call("getblockhash", {"height": height})
                raw = self.node.call("getblock", {"hash": digest, "verbose": False})
                block = Block.deserialize(bytes.fromhex(raw))
                root, duplicate = merkle_root([tx.txid() for tx in block.transactions])
                require(hash_to_display(block.block_hash()) == digest and root == block.header.merkle_root and not duplicate,
                        "Block bytes do not match their hash or Merkle root")
                require(height == 0 or hash_to_display(block.header.previous_hash) == previous, "Noncontiguous block response")
                require(height != 0 or digest == self.genesis, "Invalid genesis response")
                self.db.execute("INSERT INTO blocks VALUES (?,?)", (height, digest))
                if height:
                    for tx in block.transactions:
                        txid = hash_to_display(tx.txid())
                        for index, output in enumerate(tx.outputs):
                            script = output.script_pubkey
                            if output.value > 0 and self.supported_script(script):
                                self.db.execute("INSERT INTO outputs VALUES (?,?,?,?,?,?,?,?)",
                                    (f"{txid}:{index}", txid, index, digest, height, script.hex(), output.value, int(tx.is_coinbase())))
                previous = digest
            after = self.stable(before)
            caught_up = end == before["height"]
            for withdrawal in self.db.execute("SELECT request_id,blockhash FROM withdrawals WHERE blockhash IS NOT NULL").fetchall():
                active = self.db.execute("SELECT height FROM blocks WHERE hash=?", (withdrawal["blockhash"],)).fetchone()
                if active is None and caught_up:
                    # A withdrawal can confirm before the scanner sees its block.
                    # Its disappearance must pause processing even if the scan
                    # checkpoint itself predates the fork.
                    if self.meta("paused", "0") != "1":
                        epoch = int(self.meta("reorg_epoch", "0")) + 1
                        self.set_meta("paused", 1)
                        self.set_meta("reorg_epoch", epoch)
                        self.event("chain_reorganized", dict(epoch=epoch, common_height=common,
                                   previous_tip=withdrawal["blockhash"], new_tip=before["tip"],
                                   withdrawal_request=withdrawal["request_id"]))
                    self.db.execute("UPDATE withdrawals SET state='reorg_review',confirmations=0,blockhash=NULL WHERE request_id=?", (withdrawal["request_id"],))
                elif active is not None:
                    depth = before["height"] - active[0] + 1
                    self.db.execute("UPDATE withdrawals SET state=?,confirmations=? WHERE request_id=?",
                                    ("confirmed" if depth >= self.confirmations else "broadcast", depth, withdrawal["request_id"]))
            # Confirmations use the pinned node tip, not a partially scanned batch.
            self._reconcile(before["height"], caught_up and self.ready(after) and self.meta("paused", "0") != "1")
        return dict(self.status(), node_height=before["height"], caught_up=caught_up, node_ready=self.ready(after))

    def _operational(self):
        info = self.snapshot()
        require(self.ready(info), "Node is not synchronized with healthy peers")
        require(self.indexed() == (info["height"], info["tip"]), "Synchronize the integration journal before processing withdrawals")
        require(self.meta("paused", "0") != "1", "Processing is paused after a chain reorganization")
        return info

    def resume(self, epoch, acknowledged_event):
        integer(epoch, 1, 2147483647)
        integer(acknowledged_event, 0, 9223372036854775807)
        with self.transaction():
            info = self.snapshot()
            require(self.ready(info) and self.indexed() == (info["height"], info["tip"]), "Synchronize before resuming")
            status = self.status()
            require(status["paused"] and epoch == status["reorg_epoch"], "Reorganization epoch is no longer current")
            require(acknowledged_event == status["last_event"], "Acknowledge all current events after reconciling the exchange ledger")
            self.stable(info)
            self.set_meta("paused", 0)
        return self.status()

    def withdrawal(self, request_id):
        row = self.db.execute("SELECT * FROM withdrawals WHERE request_id=?", (request_id,)).fetchone()
        require(row is not None, "Unknown withdrawal request ID")
        result = dict(row)
        result["request"] = json.loads(result["request"])
        result["package"] = json.loads(result["package"])
        result["review"] = inspect_package(result["package"], self.network)
        return result

    def prepare(self, request_id, source, recipient, amount_units, *, fee_rate, max_fee_units,
                change_min_units=1, change_address=None):
        require(type(request_id) is str and 1 <= len(request_id) <= 200, "Supply a stable withdrawal request ID")
        integer(amount_units, 1)
        integer(fee_rate, 1, 1000000)
        integer(max_fee_units, 1)
        integer(change_min_units, 1)
        source, script = self.address(source)
        recipient, recipient_script = self.address(recipient)
        change, change_script = self.address(source if change_address is None else change_address)
        require(source != recipient, "Source and recipient must differ")
        request = dict(source=source, recipient=recipient, amount_units=amount_units,
                       fee_rate=fee_rate, max_fee_units=max_fee_units, change_min_units=change_min_units)
        if change != source:
            request["change_address"] = change
        with self.transaction():
            old = self.db.execute("SELECT request FROM withdrawals WHERE request_id=?", (request_id,)).fetchone()
            if old:
                require(old[0] == canonical(request), "Withdrawal ID already belongs to a different request")
                return self.withdrawal(request_id)
            before = self._operational()
            reserved = {r[0] for r in self.db.execute("SELECT point FROM reservations")}
            candidates, offset = [], 0
            while True:
                page = self.node.call("listunspent", dict(address=source, offset=offset, limit=1000))
                for coin in page["utxos"]:
                    if coin["spendable"] and f'{coin["txid"]}:{coin["index"]}' not in reserved:
                        candidates.append(coin)
                offset += len(page["utxos"])
                if offset >= page["total"]:
                    break
                require(page["utxos"], "Invalid UTXO pagination")
            candidates.sort(key=lambda c: (-c["value_units"], c["txid"], c["index"]))
            selected, total, package = [], 0, None
            for coin in candidates[:1000]:
                raw = self.node.call("getrawtransaction", dict(txid=coin["txid"], verbose=False))
                previous = Transaction.deserialize(bytes.fromhex(raw))
                require(hash_to_display(previous.txid()) == coin["txid"] and 0 <= coin["index"] < len(previous.outputs), "Invalid previous transaction")
                output = previous.outputs[coin["index"]]
                require(output.value == coin["value_units"] and output.script_pubkey.hex() == script, "UTXO does not match source address")
                selected.append((raw, coin["index"]))
                total += output.value
                integer(total, 1)
                probe = Transaction(2, tuple(TxInput(Transaction.deserialize(bytes.fromhex(r)).txid(), i) for r,i in selected),
                                    (TxOutput(amount_units, bytes.fromhex(recipient_script)),))
                input_scripts = [bytes.fromhex(script)] * len(selected)
                no_change_fee = fee_rate * estimated_vsize(probe, input_scripts)
                if total < amount_units + no_change_fee:
                    continue
                with_change = Transaction(2, probe.inputs, probe.outputs + (TxOutput(1, bytes.fromhex(change_script)),))
                change_fee = fee_rate * estimated_vsize(with_change, input_scripts)
                fee = change_fee if total - amount_units - change_fee >= change_min_units else total - amount_units
                require(fee <= max_fee_units, "Calculated fee exceeds the authorized maximum")
                package = create_package(self.network, selected, [dict(address=recipient, amount_units=amount_units)], change, fee_units=fee)
                break
            require(package is not None, "Insufficient unreserved mature funds")
            rules = self.node.call("gethtlcinfo")
            activation, cutoff = rules.get("pq_activation_height"), rules.get("pq_outputs_only_height")
            tx = Transaction.deserialize(bytes.fromhex(package["unsigned_tx"]))
            next_height = before["height"] + 1
            if activation is None and cutoff is None:
                if rules.get("pq_wallet_active") is not True:
                    require(all(output.script_pubkey[:2] != b"\x52\x20" for output in tx.outputs),
                            "The connected node has no active PQ output rules")
            else:
                require(type(activation) is int and activation >= 1 and
                        (cutoff is None or (type(cutoff) is int and activation <= cutoff)),
                        "Invalid node activation schedule")
                from sumuww_pq.consensus import Policy
                from sumuww.errors import InvalidTransaction
                try:
                    Policy(self.network, activation, cutoff).check_outputs(tx.outputs, next_height)
                except InvalidTransaction as error:
                    raise IntegrationError(f"Check the recipient and change addresses: {error}") from error
            self.stable(before)
            review = inspect_package(package, self.network)
            self.db.execute("INSERT INTO withdrawals(request_id,request,package,txid,state) VALUES (?,?,?,?,?)",
                            (request_id, canonical(request), canonical(package), review["txid"], "prepared"))
            for item in review["inputs"]:
                self.db.execute("INSERT INTO reservations VALUES (?,?)", (f'{item["txid"]}:{item["index"]}', request_id))
        return self.withdrawal(request_id)

    def attach(self, request_id, signatures):
        with self.transaction():
            row = self.withdrawal(request_id)
            require(row["state"] in ("prepared", "signed"), "Signatures cannot change after submission")
            if row["state"] == "signed":
                require(row["package"]["signatures"] == signatures, "A different signature set is already stored")
                return row
            package = attach_signatures(row["package"], self.network, signatures)
            tx = finalize_package(package, self.network)
            require(hash_to_display(tx.txid()) == row["txid"], "Signatures changed the transaction ID")
            self.db.execute("UPDATE withdrawals SET package=?,signed=?,state='signed' WHERE request_id=?",
                            (canonical(package), tx.serialize().hex(), request_id))
        return self.withdrawal(request_id)

    def broadcast(self, request_id):
        # Signed bytes are committed by attach() before any network submission.
        with self.transaction():
            row = self.withdrawal(request_id)
            require(row["signed"] is not None, "Attach every input signature before submission")
            self._operational()
            known = None
            try:
                known = self.node.call("getrawtransaction", dict(txid=row["txid"]))
            except RpcCallError as error:
                if error.code != -32001:
                    raise
            if known is None:
                # Never create a replacement after timeout, duplicate or conflict.
                result = self.node.call("sendrawtransaction", dict(hex=row["signed"]))
                require(result.get("accepted") is True and result["txid"] == row["txid"], "Node did not acknowledge the expected transaction")
                state, confirmations, blockhash = "broadcast", 0, None
            else:
                require(known["txid"] == row["txid"] and known["hex"] == row["signed"], "Node returned different signed bytes")
                confirmations = known["confirmations"]
                state = "confirmed" if confirmations >= self.confirmations else "broadcast"
                blockhash = known.get("blockhash")
            self.db.execute("UPDATE withdrawals SET state=?,confirmations=?,blockhash=? WHERE request_id=?",
                            (state, confirmations, blockhash, request_id))
        return self.withdrawal(request_id)

    def refresh(self, request_id):
        with self.transaction():
            before = self.snapshot()
            row = self.withdrawal(request_id)
            require(row["signed"] is not None, "Withdrawal is not signed")
            try:
                known = self.node.call("getrawtransaction", dict(txid=row["txid"]))
            except RpcCallError as error:
                if error.code != -32001:
                    raise
                state, confirmations, blockhash = "not_found", 0, None
            else:
                require(known["hex"] == row["signed"], "Node returned different signed bytes")
                confirmations, blockhash = known["confirmations"], known.get("blockhash")
                state = "confirmed" if confirmations >= self.confirmations else "broadcast"
            self.stable(before)
            self.db.execute("UPDATE withdrawals SET state=?,confirmations=?,blockhash=? WHERE request_id=?",
                            (state, confirmations, blockhash, request_id))
        return self.withdrawal(request_id)

    def backup(self, destination):
        target = Path(destination)
        require(not target.exists() and not target.is_symlink(), "Backup destination already exists")
        # SQLite backup includes committed WAL data; copying the .sqlite file alone does not.
        with target.open("xb"):
            pass
        other = sqlite3.connect(target)
        try:
            self.db.backup(other)
            require(other.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "Backup integrity check failed")
        finally:
            other.close()
        return dict(backup=str(target))
