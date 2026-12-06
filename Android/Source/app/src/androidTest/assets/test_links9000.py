"""Native PoW, persisted paired proofs and preserved monetary rules."""
import copy
from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from sumuww.chain import Chain
from sumuww.block import Block,mine_header
from sumuww.wallet import RegtestKey
from sumuww.link_crypto import Identity,canonical,compress,decompress,digest,message,producer,slot,sample,proof_selected
from sumuww import link_beacon as beacon
from sumuww.primitives import subsidy,MAX_MONEY,merkle_root
from sumuww.profiles import SUMUWW

class LinkUpgradeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.root=Path(cls.tmp.name)
        cls.keys=[Identity(cls.root/f'key-{i}.sqlite') for i in range(4)]
        cls.miner=RegtestKey.from_int(700)
        cls.seed=cls.root/'seed.sqlite'
        with Chain(cls.seed,boundary_activation=3) as c:
            c.mine(cls.miner.script_pubkey,2);cls.root_hash=c.tip_hash.hex();cls.network=c.network.genesis.block_hash().hex()
        contacts=[k.signed({'domain':'sumuww-link-contact-v1','network':cls.network,'nodeId':k.node_id,'encryption':k.encryption_key}) for k in cls.keys]
        ctx=beacon.context(cls.network,cls.root_hash,contacts)
        deals=[beacon.make_deal(k,ctx) for k in cls.keys]
        m=beacon.manifest(ctx,deals);ready=[beacon.recover(k,m) for k in cls.keys]
        cls.setup={'manifest':m,'ready':sorted(ready,key=lambda r:r['payload']['nodeId'])};beacon.verify_setup(cls.setup)
    @classmethod
    def tearDownClass(cls):
        for k in cls.keys:k.close()
        cls.tmp.cleanup()
    def setUp(self):
        import sqlite3
        self.scratch=tempfile.TemporaryDirectory();self.addCleanup(self.scratch.cleanup)
        self.path=Path(self.scratch.name)/'chain.sqlite'
        with closing(sqlite3.connect(self.seed)) as old,closing(sqlite3.connect(self.path)) as new:old.backup(new)
        self.chain=Chain(self.path,boundary_activation=3);self.addCleanup(self.chain.close)
        self.chain.boundary.set_local('ready_setup',self.setup)
        self.chain.mine(self.miner.script_pubkey,1)
        self.owner=self.chain.boundary.identity();self.addCleanup(self.owner.close)
    def selected_parent(self):
        for _ in range(256):
            h=self.chain._row(self.chain.tip_hash)[2]+1;s=slot(self.network,h,self.chain.tip_hash.hex())
            partials=[beacon.partial(k,self.setup,s) for k in self.keys[:2]]
            sig=beacon.combine(self.setup,s,partials)
            if proof_selected(beacon.verify_beacon(self.setup,s,sig)):return self.chain.tip_hash,sig
            self.chain.mine(self.miner.script_pubkey)
        self.fail('No selected random event in test sample')
    def pair(self,parent,nonce):
        a=self.chain.make_block(self.miner.script_pubkey,parent_hash=parent,extra_nonce=nonce);self.chain.accept_block(a)
        b=self.chain.make_block(self.miner.script_pubkey,parent_hash=a.block_hash(),extra_nonce=nonce);self.chain.accept_block(b)
        return a,b
    def proof(self,pair,sig,locked=True):
        a,b=pair;h=self.chain._row(a.block_hash())[2];signers=[k.node_id for k in self.keys[:3]]
        m=message(self.network,a.block_hash().hex(),b.block_hash().hex(),h,a.header.previous_hash.hex(),signers,sig)
        signatures=[bytes.fromhex(k.sign_once(m['slot'],m) if locked else k.sign(m)) for k in self.keys[:3]]
        p={'message':m,'left':compress(b''.join(s[:32] for s in signatures)),'right':compress(b''.join(s[32:] for s in signatures))}
        body={'domain':'sumuww-source-attachment-v1',**p};p['source_receipt']=self.owner.sign(body)
        p['target_receipt']=self.owner.sign({'domain':'sumuww-target-attachment-v1','source_attachment':digest(body),'source_receipt':p['source_receipt']})
        return p
    def test_old_economics_and_dgw_are_unchanged(self):
        self.assertEqual([50,50,25,25,12.5],[subsidy(h)/100000000 for h in (8999,149999,150000,359999,360000)])
        self.assertEqual(MAX_MONEY,1799999997690000);self.assertEqual(SUMUWW.dgw_activation_height,8064)
        self.assertEqual(SUMUWW.target_timespan//SUMUWW.retarget_interval,600)
    def test_unique_beacon_recovers_with_missing_share_and_rejects_bad_share(self):
        s='a'*64
        left=beacon.combine(self.setup,s,[beacon.partial(k,self.setup,s) for k in self.keys[:2]])
        right=beacon.combine(self.setup,s,[beacon.partial(k,self.setup,s) for k in self.keys[2:]])
        self.assertEqual(left,right)
        bad=beacon.partial(self.keys[0],self.setup,s);bad['signature']='00'*96
        with self.assertRaises(ValueError):beacon.verify_partial(self.setup,s,bad)
    def test_no_signature_is_needed_to_mine_or_accept(self):
        self.chain.mine(self.miner.script_pubkey,10)
        self.assertEqual(13,self.chain._row(self.chain.tip_hash)[2]);self.assertFalse(self.chain.boundary.required(13))
    def test_replayed_proof_skips_verification_only_for_exact_stored_body(self):
        from unittest.mock import patch
        from cryptography.exceptions import InvalidSignature
        parent, sig = self.selected_parent()
        proof = self.proof(self.pair(parent, 19), sig)
        state = self.chain.boundary
        with patch.object(state, 'verify_proof', wraps=state.verify_proof) as verify:
            self.assertTrue(state.add_proof(proof))
            verify.assert_called_once()
            verify.reset_mock()
            db_changes = self.chain.connection.total_changes
            self.assertFalse(state.add_proof(dict(reversed(tuple(proof.items())))))
            verify.assert_not_called()
            self.assertEqual(self.chain.connection.total_changes, db_changes)
            changed = dict(proof, target_receipt='00' * 64)
            with self.assertRaises(InvalidSignature):
                state.add_proof(changed)
            verify.assert_called_once_with(changed)
        self.assertEqual(state.all_proofs(), [proof])

    def test_paired_proof_and_tamper_and_late_verification(self):
        parent,sig=self.selected_parent();pair=self.pair(parent,1);p=self.proof(pair,sig)
        before=[b.serialize() for b in pair];self.chain.boundary.add_proof(p)
        self.assertEqual(before,[self.chain.get_block(b.block_hash()).serialize() for b in pair])
        self.assertEqual(1,self.chain.boundary.score(self.chain._path(pair[1].block_hash())))
        for changed in ('left','right'):
            bad=copy.deepcopy(p);bad[changed]['data']='00'*96;bad[changed]['codec']='raw'
            with self.assertRaises(Exception):self.chain.boundary.add_proof(bad)
        self.chain.close();self.chain=Chain(self.path,boundary_activation=3);self.addCleanup(self.chain.close)
        self.chain.boundary.verify_storage();self.assertEqual(1,len(self.chain.boundary.all_proofs()))
    def test_proof_and_contact_writes_preserve_verified_block_ancestry(self):
        parent,sig=self.selected_parent();pair=self.pair(parent,101);proof=self.proof(pair,sig)
        path=self.chain._path(self.chain.tip_hash)
        with patch.object(self.chain,'_read_index_path',side_effect=AssertionError('proof reread block history')):
            self.assertTrue(self.chain.boundary.add_proof(proof))
            self.chain.boundary.set_local('contacts',[])
            self.assertFalse(self.chain.boundary.add_proof(proof))
            self.assertEqual(path,self.chain._path(self.chain.tip_hash))
            self.chain.boundary.verify_storage()
        self.assertTrue(self.chain._checkpoint_matches())
    def test_unexpected_trigger_write_still_invalidates_block_ancestry(self):
        path=self.chain._path(self.chain.tip_hash)
        self.chain.connection.execute("CREATE TRIGGER test_local_edit AFTER INSERT ON link_local BEGIN UPDATE blocks SET work='0' WHERE height=1; END")
        self.chain.boundary.set_local('trigger-check',None)
        with self.assertRaises(Exception):self.chain._path(path[-1][0][0])
    def test_real_beacon_in_old_fifty_percent_range_is_rejected(self):
        from sumuww.link_crypto import PROOF_SELECTION_THRESHOLD
        for _ in range(256):
            h=self.chain._row(self.chain.tip_hash)[2]+1;s=slot(self.network,h,self.chain.tip_hash.hex())
            sig=beacon.combine(self.setup,s,[beacon.partial(k,self.setup,s) for k in self.keys[:2]])
            value=int(beacon.verify_beacon(self.setup,s,sig),16)
            if PROOF_SELECTION_THRESHOLD<=value<(1<<255):
                p=self.proof(self.pair(self.chain.tip_hash,71),sig,locked=False)
                with self.assertRaisesRegex(ValueError,'random event does not request'):
                    self.chain.boundary.add_proof(p)
                return
            self.chain.mine(self.miner.script_pubkey)
        self.fail('Test could not find a 20-to-50 percent beacon event')
    def test_late_connection_proof_overrides_heavier_branch_and_survives_restart(self):
        import sqlite3
        parent, signature = self.selected_parent()
        source, target = self.pair(parent, 31)
        proof = self.proof((source, target), signature)
        a, b = source.block_hash(), target.block_hash()
        different = self.chain.make_block(self.miner.script_pubkey, parent_hash=a, extra_nonce=32)
        self.chain.accept_block(different)
        heavier = self.chain.make_block(self.miner.script_pubkey, parent_hash=different.block_hash())
        self.chain.accept_block(heavier)
        further = self.chain.make_block(self.miner.script_pubkey, parent_hash=heavier.block_hash())
        self.assertEqual(self.chain.tip_hash, heavier.block_hash())
        self.assertGreater(int(self.chain._row(heavier.block_hash())[3]), int(self.chain._row(b)[3]))

        # An independent node receives the proof first, then the heavier branch.
        from sumuww.link_crypto import POLICY
        with Chain(self.path.with_name('peer.sqlite'), boundary_activation=3) as peer:
            envelope = json.loads(json.dumps({'policy': POLICY, 'links': [proof]}))
            for row, block in self.chain._path(b)[1:]:
                peer.accept_block(Block.deserialize(block.serialize()),
                                  boundary_envelope=envelope if row[0] == b else None)
            for block in (different, heavier, further):
                self.assertFalse(peer.accept_block(Block.deserialize(block.serialize())))
            self.assertEqual(peer.tip_hash, b)
            self.assertEqual(peer.boundary.finality.current().target, b)

        # A pre-update database has a valid saved proof but selected the heavier side.
        migrated = self.path.with_name('migrated.sqlite')
        with closing(sqlite3.connect(migrated)) as db:
            self.chain.connection.backup(db)
            db.execute('INSERT INTO link_proofs VALUES (?,?,?,?,?)',
                       (digest(proof), a, b, proof['message']['slot'], canonical(proof)))
            db.commit()
        with Chain(migrated, boundary_activation=3) as restored:
            self.assertEqual(restored.tip_hash, b)
            self.assertEqual(restored.boundary.all_proofs(), [proof])

        with Chain(self.path, boundary_activation=3) as miner:
            self.assertIsNone(miner.boundary.finality.current())
            self.chain.boundary.add_proof(proof)
            self.assertEqual(self.chain.tip_hash, b)
            self.assertFalse(miner.accept_block(further))
            self.assertEqual(miner.tip_hash, b)
            self.assertFalse(miner.boundary.add_proof(proof))
            with self.assertRaisesRegex(ValueError,'conflicts with proven history'):
                miner.boundary.check_signing_target(different.block_hash())
            # Both competing continuations here descend from B.
            d = miner.mine(self.miner.script_pubkey, 1)[0]
            e = miner.make_block(self.miner.script_pubkey, parent_hash=b, extra_nonce=301)
            miner.accept_block(e)
            f = miner.make_block(self.miner.script_pubkey, parent_hash=e.block_hash(), extra_nonce=302)
            miner.accept_block(f)
            self.assertNotEqual(d.block_hash(), e.block_hash())
            self.assertEqual(miner.tip_hash, f.block_hash())
            expected_state = miner.state_commitment()
        with Chain(self.path, boundary_activation=3, full_verification=True) as restored:
            self.assertEqual(restored.tip_hash, f.block_hash())
            self.assertEqual(restored.state_commitment(), expected_state)
            self.assertEqual(restored.boundary.finality.current().target, b)
    def test_successive_checkpoints_survive_out_of_order_proof_delivery(self):
        parent, signature = self.selected_parent()
        first = self.pair(parent, 401)
        first_proof = self.proof(first, signature)
        self.chain.boundary.add_proof(first_proof)
        self.assertEqual(self.chain.boundary.finality.current().target, first[1].block_hash())

        parent, signature = self.selected_parent()
        second = self.pair(parent, 402)
        second_proof = self.proof(second, signature)
        self.chain.boundary.add_proof(second_proof)
        last = second[1].block_hash()
        self.assertEqual(self.chain.boundary.finality.current().target, last)

        peer_path = self.path.with_name('out-of-order.sqlite')
        with Chain(peer_path, boundary_activation=3) as peer:
            for _, block in self.chain._path(last)[1:]:
                peer.accept_block(Block.deserialize(block.serialize()))
            self.assertTrue(peer.boundary.add_proof(second_proof))
            self.assertTrue(peer.boundary.add_proof(first_proof))
            self.assertEqual(peer.boundary.finality.current().target, last)
        with Chain(peer_path, boundary_activation=3) as peer:
            child = peer.mine(self.miner.script_pubkey, 1)[0]
            self.assertEqual(child.header.previous_hash, last)
            self.assertEqual(peer.boundary.finality.current().target, last)

    def test_activation_rejects_uncommitted_old_block_without_rewriting_history(self):
        block=self.chain.make_block(self.miner.script_pubkey)
        cb=replace(block.transactions[0],outputs=(block.transactions[0].outputs[0],));txs=(cb,)+block.transactions[1:]
        root,_=merkle_root([t.txid() for t in txs]);bad=Block(mine_header(replace(block.header,merkle_root=root)),txs)
        with self.assertRaises(Exception):self.chain.accept_block(bad)
    def test_compression_bounds_and_entire_candidate_pool(self):
        keys=[format(i,'064x') for i in range(1,102)];chosen=set()
        for i in range(300):chosen.update(sample(format(i,'064x'),keys))
        self.assertEqual(set(keys),chosen)
        payload=bytes(range(96));self.assertEqual(payload,decompress(compress(payload),96))
        with self.assertRaises(ValueError):decompress({'codec':'raw','data':'00'*97},96)

if __name__=='__main__':unittest.main()
