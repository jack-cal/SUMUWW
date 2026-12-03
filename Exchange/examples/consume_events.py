"""Example atomic event consumption. Adapt to the exchange's existing ledger."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


def apply_events(database, events):
    db = sqlite3.connect(database, isolation_level=None)
    try:
        db.execute("PRAGMA synchronous=FULL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS consumed (event_id TEXT PRIMARY KEY, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS balances (account TEXT PRIMARY KEY, units INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS cursor (id INTEGER PRIMARY KEY CHECK(id=1), sequence INTEGER NOT NULL, genesis TEXT);
            INSERT OR IGNORE INTO cursor VALUES (1,0,NULL);
        """)
        db.execute("BEGIN IMMEDIATE")
        try:
            sequence, genesis = db.execute("SELECT sequence,genesis FROM cursor").fetchone()
            for item in events:
                event = dict(item)
                number = event.pop("sequence")
                event_id = event.pop("event_id")
                body = json.dumps(event, sort_keys=True, separators=(",", ":"), allow_nan=False)
                if sha256(body.encode()).hexdigest() != event_id:
                    raise ValueError("Event ID does not match contents")
                old = db.execute("SELECT body FROM consumed WHERE event_id=?", (event_id,)).fetchone()
                if old:
                    if old[0] != body or number > sequence:
                        raise ValueError("Inconsistent repeated event")
                    continue
                if number != sequence + 1:
                    raise ValueError("Read events in order without skipping a sequence")
                if genesis is None:
                    genesis = event["genesis_hash"]
                if genesis != event["genesis_hash"]:
                    raise ValueError("Event network changed")
                if event["type"] in ("deposit_confirmed", "deposit_reversed"):
                    amount = event["amount_units"]
                    if type(amount) is not int or amount <= 0:
                        raise ValueError("Invalid amount")
                    delta = amount if event["type"] == "deposit_confirmed" else -amount
                    db.execute("INSERT INTO balances VALUES (?,?) ON CONFLICT(account) DO UPDATE SET units=units+excluded.units",
                               (event["account"], delta))
                elif event["type"] != "chain_reorganized":
                    raise ValueError("Unsupported event type")
                db.execute("INSERT INTO consumed VALUES (?,?)", (event_id, body))
                sequence = number
            db.execute("UPDATE cursor SET sequence=?,genesis=?", (sequence, genesis))
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        return dict(cursor=sequence, balances=dict(db.execute("SELECT account,units FROM balances")))
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger", required=True, type=Path)
    parser.add_argument("--events", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(apply_events(args.ledger, json.loads(args.events.read_text(encoding="utf-8"))), indent=2))
