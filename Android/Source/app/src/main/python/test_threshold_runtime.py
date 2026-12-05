from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from sumuww.block import Block
from sumuww.profiles import PQ_LAB
from sumuww.wallet import RegtestKey
from sumuww_pq.crypto import Identity, canonical, MAX_FRAME
from sumuww_pq.node import worker
from sumuww_pq.transport import PeerServer, request
from sumuww_pq import threshold as t, agreement as a, threshold_runtime as runtime

NETWORK = PQ_LAB.genesis.block_hash().hex()


class CandidateRotationTests(unittest.TestCase):
    def test_every_quorum_reaches_every_proposer_across_retries(self):
        from itertools import product
        from math import comb

        for members in range(3, 10):
            quorum = members - (members - 1) // 3
            for available in range(quorum, members + 1):
                count = comb(available, quorum)
                pairs = {
                    (view % members, runtime.candidate_index(view, count, members))
                    for view in range(members * (count + members))
                }
                self.assertEqual(pairs, set(product(range(members), range(count))))

    def test_retry_continues_past_initial_candidate_window(self):
        indexes = [runtime.candidate_index(view, 21, 7) for view in range(32)]
        self.assertEqual(set(indexes), set(range(21)))


class Cluster:
    def __init__(self, count):
        self.stack = ExitStack()
        self.directory = Path(self.stack.enter_context(tempfile.TemporaryDirectory(prefix='pq-threshold-wire-')))
        self.ids = sorted([Identity() for _ in range(count)], key=lambda i: i.node_id)
        self.contacts = {i.node_id: i.contact(NETWORK) for i in self.ids}
        self.client = Identity()
        self.peers = {}
        for index, identity in enumerate(self.ids):
            path = self.directory / f'{index}.sqlite'
            peer = PeerServer(identity, NETWORK, [self.client.contact(NETWORK)],
                              lambda p=path, i=identity: worker(p, i, NETWORK, list(self.contacts.values())))
            self.stack.callback(peer.close)
            self.peers[identity.node_id] = peer
        self.script = RegtestKey.from_int(10101).script_pubkey.hex()
        blocks = self.mine()
        self.parent = Block.deserialize(bytes.fromhex(blocks[0])).block_hash().hex()
        self.ctx = t.context(NETWORK, t.slot_for(NETWORK, 2, self.parent), self.parent, list(self.contacts.values()))

    def close(self):
        self.stack.close()

    def call(self, node, operation, **fields):
        return request(self.client, self.contacts[node], NETWORK, self.peers[node].address,
                       {'operation': operation, **fields})

    def mine(self):
        node = self.ids[0].node_id
        blocks = self.call(node, 'mine', script=self.script)
        for other in self.peers:
            if other != node:
                self.call(other, 'blocks', blocks=blocks)
        return blocks

    def finish(self, cert, call=None):
        source = Block.deserialize(bytes.fromhex(self.mine()[0])).block_hash().hex()
        return runtime.reconstruct(cert, source, call or self.call), source


class ThresholdRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.cluster = Cluster(4)
        self.addCleanup(self.cluster.close)
        self.ctx = self.cluster.ctx

    def test_full_protocol_over_encrypted_peer_connections(self):
        cert = runtime.coordinate(self.ctx, self.cluster.call)
        (seed, openings), source = self.cluster.finish(cert)
        self.assertEqual(len(seed), 32)
        self.assertEqual(a.result(cert, openings[:2]), seed)
        self.assertEqual(runtime.coordinate(self.ctx, self.cluster.call), cert)
        for identity in self.cluster.ids:
            self.assertEqual(self.cluster.call(identity.node_id, 'threshold-result',
                             certificate=cert, source=source, openings=openings[:2]), seed.hex())

    def test_known_parent_required(self):
        ctx = deepcopy(self.ctx)
        ctx['parent'] = 'ef' * 32
        ctx['slot'] = t.slot_for(NETWORK, 2, ctx['parent'])
        with self.assertRaises(ValueError):
            self.cluster.call(self.cluster.ids[0].node_id, 'threshold-deal', context=ctx)

    def test_slot_must_match_actual_source_height_and_parent(self):
        ctx = deepcopy(self.ctx)
        ctx['slot'] = t.slot_for(NETWORK, 3, ctx['parent'])
        with self.assertRaises(ValueError):
            self.cluster.call(self.cluster.ids[0].node_id, 'threshold-deal', context=ctx)

    def test_reveal_requires_source_block_already_validated(self):
        cert = runtime.coordinate(self.ctx, self.cluster.call)
        for source in ('ef' * 32, self.ctx['parent']):
            with self.assertRaises(runtime.Pending):
                runtime.reconstruct(cert, source, self.cluster.call)

    def test_one_phase_ready_operation_not_exposed(self):
        with self.assertRaises(ValueError):
            self.cluster.call(self.cluster.ids[0].node_id, 'threshold-ready', context=self.ctx, manifest={})

    def test_obsolete_all_member_operations_not_exposed(self):
        for operation in ('beacon-commit', 'beacon-approve', 'beacon-reveal'):
            with self.assertRaises(ValueError):
                self.cluster.call(self.cluster.ids[0].node_id, operation, context=self.ctx)

    def test_request_cannot_replace_the_approved_roster(self):
        attacker_contacts = [Identity().contact(NETWORK) for _ in range(3)]
        attacker_contacts.append(self.cluster.contacts[self.cluster.ids[0].node_id])
        ctx = t.context(NETWORK, self.ctx['slot'], self.ctx['parent'], attacker_contacts)
        with self.assertRaises(ValueError):
            self.cluster.call(self.cluster.ids[0].node_id, 'threshold-deal', context=ctx)

    def test_missing_quorum_preserves_slot_and_can_resume(self):
        allowed = {i.node_id for i in self.cluster.ids[:2]}
        def half(node, operation, **fields):
            if node not in allowed:
                raise ConnectionError('simulated outage')
            return self.cluster.call(node, operation, **fields)
        with self.assertRaises(runtime.Pending):
            runtime.coordinate(self.ctx, half)
        cert = runtime.coordinate(self.ctx, self.cluster.call)
        (seed, _), _ = self.cluster.finish(cert)
        self.assertEqual(len(seed), 32)

    def test_single_view_budget_resumes_after_unavailable_proposer(self):
        unavailable = a.leader(self.ctx, 1)

        def available(node, operation, **fields):
            if node == unavailable:
                raise ConnectionError('Peer is offline')
            return self.cluster.call(node, operation, **fields)

        with self.assertRaises(runtime.Pending):
            runtime.coordinate(self.ctx, available, max_views=1)
        cert = runtime.coordinate(self.ctx, available, max_views=1)
        self.assertEqual(cert['view'], 2)
        (seed, _), _ = self.cluster.finish(cert, available)
        self.assertEqual(len(seed), 32)

    def test_invalid_prepare_and_commit_responses_do_not_block_honest_quorum(self):
        bad = self.cluster.ids[-1].node_id
        def corrupt(node, operation, **fields):
            reply = self.cluster.call(node, operation, **fields)
            if node == bad and operation in ('threshold-prepare', 'threshold-commit'):
                reply['signature'] = '00' * 3309
            return reply
        cert = runtime.coordinate(self.ctx, corrupt)
        (seed, _), _ = self.cluster.finish(cert)
        self.assertEqual(len(seed), 32)
        self.assertEqual(len(cert['commits']), 3)

    def test_invalid_opening_skipped_when_valid_threshold_remains(self):
        cert = runtime.coordinate(self.ctx, self.cluster.call)
        bad = self.cluster.ids[-1].node_id
        def corrupt(node, operation, **fields):
            reply = self.cluster.call(node, operation, **fields)
            if node == bad and operation == 'threshold-open':
                reply['signature'] = '00' * 3309
            return reply
        (seed, openings), _ = self.cluster.finish(cert, corrupt)
        self.assertEqual(len(openings), 3)
        self.assertEqual(a.result(cert, openings), seed)

    def test_decided_certificate_retrieved_with_only_one_member_online(self):
        cert = runtime.coordinate(self.ctx, self.cluster.call)
        self.cluster.finish(cert)
        survivor = self.cluster.ids[0].node_id
        def alone(node, operation, **fields):
            if node != survivor:
                raise ConnectionError('simulated outage')
            return self.cluster.call(node, operation, **fields)
        self.assertEqual(runtime.coordinate(self.ctx, alone), cert)

    def test_incorrect_source_branch_height_rejected(self):
        cert = runtime.coordinate(self.ctx, self.cluster.call)
        self.cluster.mine()
        wrong = Block.deserialize(bytes.fromhex(self.cluster.mine()[0])).block_hash().hex()
        with self.assertRaises(runtime.Pending):
            runtime.reconstruct(cert, wrong, self.cluster.call)


class SevenNodeWireTests(unittest.TestCase):
    def test_seven_nodes_two_unresponsive_three_openings(self):
        cluster = Cluster(7)
        self.addCleanup(cluster.close)
        offline = {a.leader(cluster.ctx, 0), a.leader(cluster.ctx, 1)}
        def available(node, operation, **fields):
            if node in offline:
                raise ConnectionError('simulated outage')
            return cluster.call(node, operation, **fields)
        cert = runtime.coordinate(cluster.ctx, available)
        self.assertEqual(cert['view'], 2)
        self.assertEqual(len(cert['commits']), 5)
        self.assertLess(len(canonical(cert)) * 2 + 20_000, MAX_FRAME)
        (seed, openings), _ = cluster.finish(cert, available)
        self.assertEqual(len(openings), 5)
        for start in range(3):
            self.assertEqual(a.result(cert, openings[start:start + 3]), seed)
        # The final certificate is retrieved from durable state without a new
        # sharing or a different result; no repeated copies overflow the wire.
        self.assertEqual(runtime.coordinate(cluster.ctx, available), cert)


if __name__ == '__main__':
    unittest.main()
