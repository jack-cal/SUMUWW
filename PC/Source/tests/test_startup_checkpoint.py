"""Startup uses a locally validated tip; stored history can still be audited explicitly."""
from contextlib import closing
from pathlib import Path
import hashlib
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from sumuww.chain import Chain
from sumuww.errors import StorageError
from sumuww.wallet import RegtestKey
from sumuww.link_state import LinkState


class StartupCheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / 'node.sqlite'
        self.script = RegtestKey.from_int(1).script_pubkey
        with Chain(self.db) as chain:
            self.assertFalse(chain.resumed_from_checkpoint)
            chain.mine(self.script, 3)
            self.tip = chain.tip_hash
            self.utxos = chain.state_commitment()

    def test_add_wallet_index_without_replaying_verified_history(self):
        with Chain(self.db) as previous:
            with previous.connection:
                previous.connection.execute('DROP INDEX utxos_script_outpoint')
                previous._save_checkpoint()
        with patch.object(Chain, 'verify_persisted_state', side_effect=AssertionError('historical replay')):
            with Chain(self.db) as migrated:
                self.assertTrue(migrated.resumed_from_checkpoint)
                self.assertEqual(self.utxos, migrated.state_commitment())
                plan = migrated.connection.execute(
                    'EXPLAIN QUERY PLAN SELECT txid,idx,value FROM utxos '
                    'WHERE script=? ORDER BY txid,idx LIMIT ? OFFSET ?', (self.script, 2, 0))
                self.assertIn('SEARCH utxos USING INDEX utxos_script_outpoint', ' '.join(row[3] for row in plan))
            with Chain(self.db) as restarted:
                self.assertTrue(restarted.resumed_from_checkpoint)
                self.assertEqual(self.tip, restarted.tip_hash)

    def test_restart_and_verified_extension_never_replay_the_prefix(self):
        with patch.object(Chain, '_replay', side_effect=AssertionError('historical replay')):
            with Chain(self.db) as first, Chain(self.db) as second:
                self.assertTrue(first.resumed_from_checkpoint and second.resumed_from_checkpoint)
                self.assertEqual(first.tip_hash, self.tip)
                self.assertEqual(first.state_commitment(), self.utxos)
                second.mine(self.script, 1)
                self.assertEqual(first.tip_hash, second.tip_hash)
            with Chain(self.db) as after:
                self.assertTrue(after.resumed_from_checkpoint)
                self.assertEqual(after.summary()['height'], 4)

    def test_migration_then_manual_full_verification(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('DROP TABLE validation_checkpoint')
            db.commit()
        with Chain(self.db) as migrated:
            self.assertFalse(migrated.resumed_from_checkpoint)
            self.assertEqual(migrated.state_commitment(), self.utxos)
        with Chain(self.db, full_verification=True) as checked:
            self.assertFalse(checked.resumed_from_checkpoint)
        with Chain(self.db) as restarted:
            self.assertTrue(restarted.resumed_from_checkpoint)

    def test_rolled_back_write_preserves_checkpoint(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('UPDATE utxos SET value=0')
            db.rollback()
        with Chain(self.db) as chain:
            self.assertTrue(chain.resumed_from_checkpoint)
            self.assertEqual(chain.state_commitment(), self.utxos)

    def test_schema_replacement_cannot_hide_unvalidated_edits(self):
        with closing(sqlite3.connect(self.db)) as db:
            name = 'resume_guard_utxos_update'
            sql = db.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()[0]
            db.execute(f'DROP TRIGGER {name}')
            db.execute('UPDATE utxos SET value=0')
            db.execute(sql)
            db.commit()
        with self.assertRaises(StorageError):
            Chain(self.db)

    def old_public_database(self, *, missing_guard=False):
        path = self.db.with_name('public.sqlite')
        with Chain(path, network='dora') as chain:
            rules = ('resume-v1', chain.network, chain.boundary.activation,
                     chain.boundary.selection_activation, chain.htlc_activation, None)
            legacy = hashlib.sha256(repr(rules).encode()).digest()
            tip = chain.tip_hash
        with closing(sqlite3.connect(path)) as db:
            db.execute('DROP TABLE link_finalized_prefix')
            if missing_guard:
                db.execute('DROP TRIGGER resume_guard_utxos_update')
            cookie = db.execute('PRAGMA schema_version').fetchone()[0]
            db.execute('UPDATE validation_checkpoint SET rules=?, schema_cookie=?', (legacy,cookie))
            db.commit()
        return path, tip

    def test_legacy_receipt_migrates_atomically_and_normal_restart_reuses_it(self):
        path, tip = self.old_public_database()
        with patch.object(LinkState, 'restore_proven_chain', side_effect=StorageError('interrupted upgrade')):
            with self.assertRaisesRegex(StorageError, 'interrupted upgrade'):
                Chain(path, network='dora')
        with closing(sqlite3.connect(path)) as db:
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='link_finalized_prefix'").fetchone())
        with patch.object(Chain, 'verify_persisted_state', side_effect=AssertionError('unexpected replay')):
            for _ in range(2):
                with Chain(path, network='dora') as chain:
                    self.assertTrue(chain.resumed_from_checkpoint)
                    self.assertEqual(chain.tip_hash, tip)

    def test_legacy_receipt_requires_all_original_invalidation_guards(self):
        path, _ = self.old_public_database(missing_guard=True)
        with Chain(path, network='dora') as chain:
            self.assertFalse(chain.resumed_from_checkpoint)

    def test_changed_old_balance_is_still_rechecked(self):
        path, _ = self.old_public_database()
        with closing(sqlite3.connect(path)) as db:
            db.execute("INSERT INTO utxos VALUES(?,0,1,?,0,0)", (bytes(32),self.script))
            db.commit()
        with self.assertRaises(StorageError):
            Chain(path, network='dora')

