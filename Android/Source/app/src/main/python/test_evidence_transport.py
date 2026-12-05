from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import socket
import struct
import tempfile
import unittest
import zlib

from cryptography.exceptions import InvalidSignature
from sumuww.profiles import PQ_LAB
from sumuww_pq.crypto import Identity,verify,seal,unseal,digest
from sumuww_pq.evidence import (SignLocks,round_context,make_commit,approve_commits,reveal,
    beacon_result,split_signatures,join_signatures,sample,event_selected,make_link,pack_link,verify_link)
from sumuww_pq.transport import PeerServer,request,write_frame,read_frame
from sumuww_pq.demo import run

NETWORK=PQ_LAB.genesis.block_hash().hex()

class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory(prefix='pq-evidence-')
        self.addCleanup(self.directory.cleanup)
        self.ids=sorted([Identity() for _ in range(3)],key=lambda i:i.node_id)
        self.locks=SignLocks(str(Path(self.directory.name)/'locks.sqlite'))
        self.addCleanup(self.locks.close)
        self.ctx=round_context(NETWORK,'ab'*32,'cd'*32,[i.contact(NETWORK) for i in self.ids])
        self.secrets=[bytes([i])*32 for i in range(3)]
        self.commits=[make_commit(i,self.locks,self.ctx,s) for i,s in zip(self.ids,self.secrets)]
        self.approvals=[approve_commits(i,self.locks,self.ctx,self.commits) for i in self.ids]
        self.reveals=[reveal(i,self.locks,self.ctx,self.commits,self.approvals,s) for i,s in zip(self.ids,self.secrets)]
        self.transcript={'context':self.ctx,'commits':self.commits,'approvals':self.approvals,'reveals':self.reveals}

    def test_beacon_completed_all_participants(self):
        self.assertEqual(len(beacon_result(self.transcript)),32)
        self.assertEqual(beacon_result(self.transcript),beacon_result(deepcopy(self.transcript)))

    def test_missing_reveal_fails_without_fallback(self):
        self.transcript['reveals']=self.reveals[:-1]
        with self.assertRaisesRegex(ValueError,'Incomplete'): beacon_result(self.transcript)

    def test_quorum_is_not_misrepresented_as_all_members(self):
        self.transcript['approvals']=self.approvals[:-1]
        with self.assertRaises(ValueError): beacon_result(self.transcript)

    def test_rogue_member_cannot_replace_a_commitment(self):
        self.transcript['commits'][0]=Identity().signed(NETWORK,'beacon-commit',self.commits[0]['payload']['body'])
        with self.assertRaises(ValueError): beacon_result(self.transcript)

    def test_wrong_reveal_rejected_even_if_author_signed(self):
        body=deepcopy(self.reveals[0]['payload']['body']);body['secret']='ff'*32
        self.transcript['reveals'][0]=self.ids[0].signed(NETWORK,'beacon-reveal',body)
        with self.assertRaisesRegex(ValueError,'commitment'): beacon_result(self.transcript)

    def test_reordered_roster_rejected(self):
        self.ctx['members']=list(reversed(self.ctx['members']))
        with self.assertRaises(ValueError): beacon_result(self.transcript)

    def test_round_replay_rejected(self):
        self.ctx['slot']='ef'*32
        with self.assertRaises(ValueError): beacon_result(self.transcript)

    def test_persistent_double_sign_lock(self):
        first=self.locks.sign(self.ids[0],NETWORK,'connection','slot',{'a':1})
        self.assertEqual(self.locks.sign(self.ids[0],NETWORK,'connection','slot',{'a':1}),first)
        second=SignLocks(str(Path(self.directory.name)/'locks.sqlite'))
        try:
            with self.assertRaisesRegex(ValueError,'Conflicting'): second.sign(self.ids[0],NETWORK,'connection','slot',{'a':2})
            self.assertEqual(second.sign(self.ids[0],NETWORK,'connection','slot',{'a':1}),first)
        finally: second.close()

    def test_signatures_reassemble_including_odd_length(self):
        signatures=[bytes.fromhex(f['signature']) for f in self.reveals]
        bundles=split_signatures(signatures)
        self.assertEqual(join_signatures(bundles),signatures)

    def test_signature_compression_bomb_rejected(self):
        bundles=[{'encoding':'zlib','data':zlib.compress(bytes(1_000_000)).hex()},
                 {'encoding':'raw','data':bytes(4965).hex()}]
        with self.assertRaises(ValueError): join_signatures(bundles)

    def test_trailing_compressed_stream_rejected(self):
        bundles=split_signatures([bytes(3309)]*3)
        bundles[0]['data']+='00'
        with self.assertRaises(ValueError): join_signatures(bundles)

    def test_selection_is_distinct_reproducible_and_bounded(self):
        candidates=sorted(i.node_id for i in self.ids)
        seed=beacon_result(self.transcript)
        chosen=sample(seed,candidates)
        self.assertEqual(len(set(chosen)),3)
        self.assertEqual(chosen,sample(seed,candidates))
        with self.assertRaises(ValueError): sample(seed,candidates[:2])
        with self.assertRaises(ValueError): sample(seed,candidates+[candidates[0]])

    def test_event_threshold(self):
        cutoff=(1 << 256)//5
        self.assertTrue(event_selected((cutoff-1).to_bytes(32,'big')))
        self.assertFalse(event_selected(cutoff.to_bytes(32,'big')))

class TransportTests(unittest.TestCase):
    def setUp(self):
        self.client,self.server_identity=Identity(),Identity()
        self.contact=self.server_identity.contact(NETWORK)
        @contextmanager
        def worker():
            yield lambda body: {'echo':body}
        self.server=PeerServer(self.server_identity,NETWORK,[self.client.contact(NETWORK)],worker)
        self.addCleanup(self.server.close)

    def test_loopback_roundtrip(self):
        self.assertEqual(request(self.client,self.contact,NETWORK,self.server.address,{'ping':1}),{'echo':{'ping':1}})

    def test_external_address_refused(self):
        with self.assertRaisesRegex(ValueError,'loopback'): request(self.client,self.contact,NETWORK,('example.com',443),{})

    def test_replay_to_fresh_connection_rejected(self):
        with socket.create_connection(self.server.address,timeout=5) as stream:
            challenge=verify(read_frame(stream),NETWORK,'challenge')['nonce']
            envelope=seal(self.client,self.contact,NETWORK,{'challenge':challenge,'request':{'test':1}})
            write_frame(stream,envelope)
            self.assertTrue(unseal(self.client,read_frame(stream),NETWORK,self.server_identity.node_id)['ok'])
        with socket.create_connection(self.server.address,timeout=5) as stream:
            read_frame(stream)
            write_frame(stream,envelope)
            self.assertFalse(unseal(self.client,read_frame(stream),NETWORK,self.server_identity.node_id)['ok'])

    def test_unpinned_peer_rejected(self):
        rogue=Identity()
        with socket.create_connection(self.server.address,timeout=5) as stream:
            challenge=verify(read_frame(stream),NETWORK,'challenge')['nonce']
            write_frame(stream,seal(rogue,self.contact,NETWORK,{'challenge':challenge,'request':{}}))
            self.assertEqual(stream.recv(1),b'')

    def test_oversized_frame_rejected(self):
        with socket.create_connection(self.server.address,timeout=5) as stream:
            read_frame(stream)
            stream.sendall(struct.pack('!I',4_000_001))
            self.assertEqual(stream.recv(1),b'')

    def test_fake_server_key_rejected(self):
        with self.assertRaises(ValueError): request(self.client,Identity().contact(NETWORK),NETWORK,self.server.address,{})

class LinkProofTests(unittest.TestCase):
    def setUp(self):
        from sumuww.chain import Chain
        from sumuww.wallet import RegtestKey
        self.directory=tempfile.TemporaryDirectory(prefix='pq-links-')
        self.addCleanup(self.directory.cleanup)
        with Chain(Path(self.directory.name)/'node.sqlite',network='pq-lab') as chain:
            self.parent,self.child,self.other=chain.mine(RegtestKey.from_int(10101).script_pubkey,3)
        self.identities=[Identity() for _ in range(3)]
        self.locks=SignLocks(Path(self.directory.name)/'locks.sqlite')
        self.addCleanup(self.locks.close)
        frames=[make_link(i,self.locks,NETWORK,self.parent.block_hash().hex(),self.child.block_hash().hex(),1) for i in self.identities]
        self.proof=pack_link(frames,NETWORK,self.parent.block_hash().hex(),self.child.block_hash().hex(),1)
        self.witnesses=[i.node_id for i in self.identities]

    def test_exact_edge_proof(self):
        self.assertTrue(verify_link(self.proof,NETWORK,self.parent,self.child,1,self.witnesses))

    def test_different_child_rejected(self):
        with self.assertRaises(ValueError): verify_link(self.proof,NETWORK,self.parent,self.other,1,self.witnesses)

    def test_reordered_witnesses_rejected(self):
        with self.assertRaises(ValueError): verify_link(self.proof,NETWORK,self.parent,self.child,1,list(reversed(self.witnesses)))

    def test_altered_signature_piece_rejected(self):
        signatures=join_signatures(self.proof['bundles'])
        bad=bytearray(signatures[0]);bad[3000]^=1;signatures[0]=bytes(bad)
        self.proof['bundles']=split_signatures(signatures)
        with self.assertRaises(InvalidSignature): verify_link(self.proof,NETWORK,self.parent,self.child,1,self.witnesses)

class EndToEndTests(unittest.TestCase):
    def test_four_node_mining_migration_transfer_and_threshold_recovery(self):
        result=run()
        self.assertTrue(result['same_tip_and_utxos'])
        self.assertEqual(result['nodes'],4)
        self.assertTrue(result['pq_transfer_confirmed'])
        self.assertFalse(result['beacon_used_for_fork_scoring'])
        self.assertTrue(result['threshold_dealer_offline_recovery'])
        self.assertTrue(result['threshold_holder_restart_recovery'])
