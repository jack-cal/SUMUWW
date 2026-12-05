from copy import deepcopy
from itertools import combinations
from pathlib import Path
import sqlite3
import tempfile
import unittest

from cryptography.exceptions import InvalidSignature, InvalidTag

from sumuww_pq.crypto import Identity, digest, seal, unseal
from sumuww_pq import threshold as t

NETWORK = '1a' * 32


class ThresholdTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix='sumuww-pq-threshold-')
        cls.ids = sorted([Identity() for _ in range(7)], key=lambda i: i.node_id)
        cls.ctx = t.context(NETWORK, 'ab' * 32, 'cd' * 32,
                            [i.contact(NETWORK) for i in cls.ids])
        cls.stores = [t.ThresholdStore(str(Path(cls.directory.name) / f'{index}.sqlite'), i)
                      for index, i in enumerate(cls.ids)]
        cls.deals = [store.deal(cls.ctx) for store in cls.stores]
        cls.manifest = t.manifest(cls.ctx, cls.deals)
        cls.approvals = [store.ready(cls.ctx, cls.manifest) for store in cls.stores]
        cls.cert = t.certificate(cls.ctx, cls.manifest, cls.approvals[:5])
        cls.openings = [store.open(cls.cert) for store in cls.stores]
        cls.seed = t.result(cls.cert, cls.openings[:3])

    @classmethod
    def tearDownClass(cls):
        for store in cls.stores:
            store.close()
        cls.directory.cleanup()

    def new_store(self, identity):
        directory = tempfile.TemporaryDirectory(prefix='sumuww-pq-holder-')
        self.addCleanup(directory.cleanup)
        store = t.ThresholdStore(str(Path(directory.name) / 'holder.sqlite'), identity)
        self.addCleanup(store.close)
        return store

    def resign(self, index, frame, kind):
        return self.ids[index].signed(NETWORK, kind, frame['payload']['body'])

    def test_every_threshold_subset_same_output(self):
        for subset in combinations(self.openings, 3):
            self.assertEqual(t.result(self.cert, list(subset)), self.seed)

    def test_minimum_four_member_configuration(self):
        ids = self.ids[:4]
        ctx = t.context(NETWORK, '12' * 32, 'cd' * 32, [i.contact(NETWORK) for i in ids])
        stores = [self.new_store(i) for i in ids]
        proposed = t.manifest(ctx, [s.deal(ctx) for s in stores[:3]])
        cert = t.certificate(ctx, proposed, [s.ready(ctx, proposed) for s in stores[:3]])
        openings = [s.open(cert) for s in stores[1:]]
        outputs = {t.result(cert, list(pair)) for pair in combinations(openings, 2)}
        self.assertEqual(len(outputs), 1)

    def test_dealers_can_be_offline_during_reconstruction(self):
        # A qualified dealer never has to reveal its own value.
        self.assertEqual(t.result(self.cert, self.openings[4:]), self.seed)

    def test_order_and_extra_valid_rows_do_not_change_output(self):
        self.assertEqual(t.result(self.cert, list(reversed(self.openings))), self.seed)

    def test_quorum_certificate_subset_does_not_change_output(self):
        alternate = t.certificate(self.ctx, self.manifest, self.approvals[2:])
        self.assertEqual(t.result(alternate, self.openings), self.seed)
        self.assertEqual(self.stores[0].open(alternate), self.openings[0])

    def test_randomized_ready_signatures_do_not_change_output(self):
        frames = [self.ids[i].signed(NETWORK, 'threshold-ready', f['payload']['body'])
                  for i, f in enumerate(self.approvals[:5])]
        cert = t.certificate(self.ctx, self.manifest, frames)
        self.assertEqual(t.result(cert, self.openings), self.seed)

    def test_insufficient_openings_rejected_without_reroll(self):
        with self.assertRaisesRegex(ValueError, 'Insufficient'):
            t.result(self.cert, self.openings[:2])

    def test_duplicate_holder_cannot_meet_threshold(self):
        with self.assertRaisesRegex(ValueError, 'Duplicate opening'):
            t.result(self.cert, [self.openings[0]] * 3)

    def test_missing_ready_quorum_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Ready quorum'):
            t.certificate(self.ctx, self.manifest, self.approvals[:4])

    def test_duplicate_ready_signatures_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Duplicate ready'):
            t.certificate(self.ctx, self.manifest, [self.approvals[0]] * 5)

    def test_inadequate_dealer_quorum_rejected(self):
        with self.assertRaisesRegex(ValueError, 'dealer quorum'):
            t.manifest(self.ctx, self.deals[:4])

    def test_duplicate_dealer_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Duplicate dealer'):
            t.manifest(self.ctx, [self.deals[0]] * 5)

    def test_wrong_row_even_with_valid_holder_signature_rejected(self):
        frame = deepcopy(self.openings[0])
        frame['payload']['body']['rows'][0][0] = t.encode(1)
        frame = self.resign(0, frame, 'threshold-open')
        with self.assertRaisesRegex(ValueError, 'Invalid row'):
            t.result(self.cert, [frame] + self.openings[1:3])

    def test_invalid_extra_opening_not_silently_ignored(self):
        frame = deepcopy(self.openings[-1])
        frame['payload']['body']['rows'][0][0] = t.encode(0)
        frame = self.resign(6, frame, 'threshold-open')
        with self.assertRaisesRegex(ValueError, 'Invalid row'):
            t.result(self.cert, self.openings[:3] + [frame])

    def test_holder_cannot_relabel_another_holders_row(self):
        forged = self.ids[0].signed(NETWORK, 'threshold-open', self.openings[1]['payload']['body'])
        with self.assertRaisesRegex(ValueError, 'Invalid row'):
            t.result(self.cert, [forged] + self.openings[1:3])

    def test_scalar_only_reveal_rejected(self):
        frame = deepcopy(self.openings[0])
        frame['payload']['body']['rows'][0] = frame['payload']['body']['rows'][0][:1]
        frame = self.resign(0, frame, 'threshold-open')
        with self.assertRaisesRegex(ValueError, 'degree'):
            t.result(self.cert, [frame] + self.openings[1:3])

    def test_uncommitted_dealer_cannot_be_omitted_on_reconstruction(self):
        frame = deepcopy(self.openings[0])
        frame['payload']['body']['rows'].pop()
        frame = self.resign(0, frame, 'threshold-open')
        with self.assertRaisesRegex(ValueError, 'dealer count'):
            t.result(self.cert, [frame] + self.openings[1:3])

    def test_unsigned_tampering_rejected(self):
        frame = deepcopy(self.openings[0]); frame['signature'] = '00' * 3309
        with self.assertRaises(InvalidSignature):
            t.result(self.cert, [frame] + self.openings[1:3])

    def test_unrecognized_identity_rejected(self):
        frame = Identity().signed(NETWORK, 'threshold-open', self.openings[0]['payload']['body'])
        with self.assertRaisesRegex(ValueError, 'outside roster'):
            t.result(self.cert, [frame] + self.openings[1:3])

    def test_cross_slot_certificate_rejected(self):
        cert = deepcopy(self.cert); cert['context']['slot'] = 'ef' * 32
        with self.assertRaises(ValueError):
            t.result(cert, self.openings)

    def test_cross_network_certificate_rejected(self):
        cert = deepcopy(self.cert); cert['context']['network'] = 'ee' * 32
        with self.assertRaises(ValueError):
            t.result(cert, self.openings)

    def test_context_roster_bounds_and_order(self):
        with self.assertRaises(ValueError):
            t.context(NETWORK, 'ab' * 32, 'cd' * 32, self.ctx['members'][:2])
        minimum=t.context(NETWORK, 'ab' * 32, 'cd' * 32, self.ctx['members'][:3])
        self.assertEqual((minimum['threshold'],minimum['quorum']),(2,3))
        ctx = deepcopy(self.ctx); ctx['members'].reverse()
        with self.assertRaisesRegex(ValueError, 'Noncanonical'):
            t.members(ctx)

    def test_noncanonical_field_element_rejected(self):
        with self.assertRaisesRegex(ValueError, 'range'):
            t.decode(t.FIELD.to_bytes(66, 'big').hex())
        with self.assertRaises(ValueError):
            t.decode('00')
        with self.assertRaises(ValueError):
            t.encode(True)

    def test_asymmetric_matrix_rejected(self):
        deal = deepcopy(self.deals[0]); deal['payload']['body']['matrix'][1][2] = 'ff' * 48
        deal = self.resign(0, deal, 'threshold-deal')
        with self.assertRaisesRegex(ValueError, 'Asymmetric'):
            t.check_deal(self.ctx, deal)

    def test_dealer_cannot_plant_unverifiable_origin_commitment(self):
        deal = deepcopy(self.deals[0]); deal['payload']['body']['matrix'][0][0] = 'ff' * 48
        deal = self.resign(0, deal, 'threshold-deal')
        with self.assertRaisesRegex(ValueError, 'origin'):
            t.check_deal(self.ctx, deal)

    def test_private_wrong_row_rejected_before_ready(self):
        dealer, holder = self.ids[0], self.ids[1]
        deal = deepcopy(self.deals[0]); body = deal['payload']['body']
        share = unseal(holder, body['shares'][1], NETWORK, dealer.node_id)
        share['row'][0] = t.encode(0)
        body['shares'][1] = seal(dealer, self.ctx['members'][1], NETWORK, share)
        forged = dealer.signed(NETWORK, 'threshold-deal', body)
        proposed = t.manifest(self.ctx, [forged] + self.deals[1:])
        with self.assertRaisesRegex(ValueError, 'Invalid row'):
            self.new_store(holder).ready(self.ctx, proposed)

    def test_private_share_recipient_mismatch_rejected(self):
        deal = deepcopy(self.deals[0]); body = deal['payload']['body']
        body['shares'][0], body['shares'][1] = body['shares'][1], body['shares'][0]
        deal = self.resign(0, deal, 'threshold-deal')
        with self.assertRaisesRegex(ValueError, 'recipient'):
            t.check_deal(self.ctx, deal)

    def test_restart_preserves_ready_deal_and_opening(self):
        other = t.ThresholdStore(str(Path(self.directory.name) / '0.sqlite'), self.ids[0])
        try:
            self.assertEqual(other.deal(self.ctx), self.deals[0])
            self.assertEqual(other.ready(self.ctx, self.manifest), self.approvals[0])
            self.assertEqual(other.open(self.cert), self.openings[0])
        finally:
            other.close()

    def test_cannot_sign_different_manifest_for_same_slot(self):
        alternate = t.manifest(self.ctx, self.deals[:5])
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            self.stores[0].ready(self.ctx, alternate)

    def test_cannot_reroll_same_slot_with_changed_parent(self):
        ctx = deepcopy(self.ctx); ctx['parent'] = 'fa' * 32
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            self.stores[0].deal(ctx)

    def test_store_rejects_different_identity(self):
        with self.assertRaisesRegex(ValueError, 'identity mismatch'):
            t.ThresholdStore(str(Path(self.directory.name) / '0.sqlite'), self.ids[1])

    def test_persisted_rows_are_authenticated_ciphertext(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.sqlite'
            store = t.ThresholdStore(str(path), self.ids[0])
            store.ready(self.ctx, self.manifest); store.close()
            data = path.read_bytes()
            row = self.openings[0]['payload']['body']['rows'][0][0].encode()
            self.assertNotIn(row, data)
            connection = sqlite3.connect(path)
            connection.execute("UPDATE state SET payload=zeroblob(length(payload))")
            connection.commit(); connection.close()
            store = t.ThresholdStore(str(path), self.ids[0])
            try:
                with self.assertRaises(InvalidTag):
                    store.ready(self.ctx, self.manifest)
            finally:
                store.close()

    def test_interpolation_matches_known_polynomial(self):
        polynomial = [123, 456, 789]
        for indices in combinations(range(1, 8), 3):
            self.assertEqual(t.interpolate_zero([(i, t.evaluate(polynomial, i)) for i in indices]), 123)
        with self.assertRaises(ValueError):
            t.interpolate_zero([(1, 2), (1, 2)])
        with self.assertRaises(ValueError):
            t.interpolate_zero([(0, 2)])


if __name__ == '__main__':
    unittest.main()
