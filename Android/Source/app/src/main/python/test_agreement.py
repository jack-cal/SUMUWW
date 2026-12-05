from copy import deepcopy
from itertools import combinations
from pathlib import Path
import tempfile
import unittest

from cryptography.exceptions import InvalidSignature

from sumuww_pq.crypto import Identity, digest, unseal, seal
from sumuww_pq import agreement as a, threshold as t

NETWORK = '1b' * 32


class AgreementTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='sumuww-pq-agreement-')
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.ids = sorted([Identity() for _ in range(4)], key=lambda i: i.node_id)
        self.ctx = t.context(NETWORK, 'ab' * 32, 'cd' * 32,
                             [i.contact(NETWORK) for i in self.ids])
        self.stores = [a.AgreementStore(str(self.path / f'{i}.sqlite'), identity)
                       for i, identity in enumerate(self.ids)]
        for store in self.stores:
            self.addCleanup(store.close)
        self.deals = [store.deal(self.ctx) for store in self.stores]
        self.first = t.manifest(self.ctx, self.deals)
        self.second = t.manifest(self.ctx, self.deals[:3])

    def lead(self, view):
        return [i.node_id for i in self.ids].index(a.leader(self.ctx, view))

    def proposal(self, view=0, value=None, changes=None):
        return self.stores[self.lead(view)].propose(self.ctx, view, value or self.first, changes)

    def prepare(self, proposal, holders=range(4)):
        votes = [self.stores[i].prepare(self.ctx, proposal) for i in holders]
        return a.prepared(self.ctx, proposal['manifest'], votes)

    def commit(self, value, prepared, holders=range(4)):
        votes = [self.stores[i].commit(self.ctx, value, prepared) for i in holders]
        return a.certificate(self.ctx, value, votes)

    def changes(self, view, holders=range(4)):
        return [self.stores[i].view_change(self.ctx, view) for i in holders]

    def test_complete_agreement_then_any_two_reconstruct(self):
        cert = self.commit(self.first, self.prepare(self.proposal()))
        openings = [s.open(cert) for s in self.stores]
        self.assertEqual(len({a.result(cert, list(pair)) for pair in combinations(openings, 2)}), 1)

    def test_missing_proposer_replaced_with_online_quorum(self):
        offline = self.lead(0)
        online = [i for i in range(4) if i != offline]
        value = t.manifest(self.ctx, [self.deals[i] for i in online])
        changes = self.changes(1, online)
        proposed = self.proposal(1, value, changes)
        cert = self.commit(value, self.prepare(proposed, online), online)
        self.assertEqual(len(a.result(cert, [self.stores[i].open(cert) for i in online[:2]])), 32)

    def test_split_unprepared_proposals_recover_in_next_view(self):
        identity = self.ids[self.lead(0)]
        first = a.proposal(identity, self.ctx, 0, self.first)
        second = a.proposal(identity, self.ctx, 0, self.second)
        votes1 = [s.prepare(self.ctx, first) for s in self.stores[:2]]
        votes2 = [s.prepare(self.ctx, second) for s in self.stores[2:]]
        for value, votes in ((self.first, votes1), (self.second, votes2)):
            with self.assertRaisesRegex(ValueError, 'quorum'):
                a.prepared(self.ctx, value, votes)
        proposed = self.proposal(1, self.second, self.changes(1))
        cert = self.commit(self.second, self.prepare(proposed))
        self.assertEqual(len(a.result(cert, [s.open(cert) for s in self.stores[:2]])), 32)

    def test_committed_value_survives_every_view_change_quorum(self):
        prepared = self.prepare(self.proposal())
        committed = self.commit(self.first, prepared, range(3))
        changes = self.changes(1)
        for quorum in combinations(changes, 3):
            self.assertEqual(a.required_value(self.ctx, 1, list(quorum)), digest(self.first))
            with self.assertRaisesRegex(ValueError, 'retained'):
                a.proposal(self.ids[self.lead(1)], self.ctx, 1, self.second, list(quorum))
        continued = self.proposal(1, self.first, changes)
        final = self.commit(self.first, self.prepare(continued))
        openings = [s.open(final) for s in self.stores[:2]]
        self.assertEqual(a.result(committed, openings), a.result(final, openings))

    def test_only_local_uncommitted_prepare_can_be_superseded(self):
        prepared = self.prepare(self.proposal())
        self.stores[0].commit(self.ctx, self.first, prepared)
        changes = self.changes(1, (1, 2, 3))
        # No decision quorum existed; three reports without a prepared value
        # permit a new proposal. The omitted replica accepts that valid view.
        proposed = self.proposal(1, self.second, changes)
        cert = self.commit(self.second, self.prepare(proposed))
        self.assertEqual(len(a.result(cert, [s.open(cert) for s in self.stores[:2]])), 32)

    def test_late_old_view_commit_refused(self):
        prepared = self.prepare(self.proposal())
        self.changes(1)
        with self.assertRaisesRegex(ValueError, 'Stale'):
            self.stores[0].commit(self.ctx, self.first, prepared)

    def test_repeated_votes_are_byte_identical(self):
        proposed = self.proposal()
        vote = self.stores[0].prepare(self.ctx, proposed)
        self.assertEqual(vote, self.stores[0].prepare(self.ctx, proposed))
        prepared = self.prepare(proposed)
        vote = self.stores[0].commit(self.ctx, self.first, prepared)
        self.assertEqual(vote, self.stores[0].commit(self.ctx, self.first, prepared))
        change = self.stores[0].view_change(self.ctx, 1)
        self.assertEqual(change, self.stores[0].view_change(self.ctx, 1))

    def test_conflicting_prepare_in_same_view_refused(self):
        self.stores[0].prepare(self.ctx, self.proposal())
        other = a.proposal(self.ids[self.lead(0)], self.ctx, 0, self.second)
        with self.assertRaisesRegex(ValueError, 'Conflicting prepare'):
            self.stores[0].prepare(self.ctx, other)

    def test_local_proposer_cannot_equivocate(self):
        self.proposal()
        with self.assertRaisesRegex(ValueError, 'Conflicting local proposal'):
            self.proposal(value=self.second)

    def test_wrong_proposer_refused(self):
        with self.assertRaisesRegex(ValueError, 'Wrong agreement proposer'):
            a.proposal(self.ids[(self.lead(0) + 1) % 4], self.ctx, 0, self.first)

    def test_forged_proposer_signature_refused(self):
        proposed = self.proposal(); proposed['proposal']['signature'] = '00' * 3309
        with self.assertRaises(InvalidSignature):
            self.stores[0].prepare(self.ctx, proposed)

    def test_missing_view_change_quorum_refused(self):
        with self.assertRaisesRegex(ValueError, 'View-change quorum'):
            self.proposal(1, changes=self.changes(1)[:2])

    def test_duplicate_view_change_voter_refused(self):
        change = self.stores[0].view_change(self.ctx, 1)
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            self.proposal(1, changes=[change] * 3)

    def test_stale_view_change_report_refused(self):
        changes = self.changes(1)
        with self.assertRaisesRegex(ValueError, 'context mismatch'):
            self.proposal(2, changes=changes)

    def test_forged_prepared_certificate_in_view_change_refused(self):
        proposed = self.proposal(); prepared = self.prepare(proposed)
        changes = self.changes(1)
        body = deepcopy(changes[0]['payload']['body'])
        body['prepared'] = deepcopy(prepared)
        body['prepared']['votes'][0]['signature'] = '00' * 3309
        changes[0] = self.ids[0].signed(NETWORK, 'threshold-view-change', body)
        with self.assertRaises(InvalidSignature):
            self.proposal(1, changes=changes)

    def test_mix_of_different_views_cannot_form_certificate(self):
        prepared0 = self.prepare(self.proposal())
        first = [s.commit(self.ctx, self.first, prepared0) for s in self.stores]
        proposed = self.proposal(1, self.first, self.changes(1))
        prepared1 = self.prepare(proposed)
        second = [s.commit(self.ctx, self.first, prepared1) for s in self.stores]
        with self.assertRaisesRegex(ValueError, 'vote mismatch'):
            a.certificate(self.ctx, self.first, first[:2] + second[2:])

    def test_one_phase_ready_path_disabled(self):
        with self.assertRaisesRegex(ValueError, 'disabled'):
            self.stores[0].ready(self.ctx, self.first)

    def test_one_phase_certificate_not_accepted_as_agreement(self):
        with self.assertRaisesRegex(ValueError, 'fields'):
            a.result({'context': self.ctx, 'manifest': self.first, 'approvals': []}, [])

    def test_restart_keeps_prepared_value_and_votes(self):
        proposed = self.proposal(); prepared = self.prepare(proposed)
        committed = self.stores[0].commit(self.ctx, self.first, prepared)
        reopened = a.AgreementStore(str(self.path / '0.sqlite'), self.ids[0])
        try:
            self.assertEqual(reopened.commit(self.ctx, self.first, prepared), committed)
            change = reopened.view_change(self.ctx, 1)
            self.assertEqual(change['payload']['body']['prepared']['manifest'], digest(self.first))
        finally:
            reopened.close()

    def test_opening_retries_do_not_depend_on_certificate_subset(self):
        prepared = self.prepare(self.proposal())
        commits = [s.commit(self.ctx, self.first, prepared) for s in self.stores]
        first = a.certificate(self.ctx, self.first, commits[:3])
        second = a.certificate(self.ctx, self.first, commits[1:])
        self.assertEqual(self.stores[0].open(first), self.stores[0].open(second))

    def test_duplicate_commit_voter_cannot_form_quorum(self):
        prepared = self.prepare(self.proposal())
        vote = self.stores[0].commit(self.ctx, self.first, prepared)
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            a.certificate(self.ctx, self.first, [vote] * 3)

    def test_change_view_bounds(self):
        for value in (-1, True, a.MAX_VIEW + 1):
            with self.assertRaises(ValueError):
                self.stores[0].view_change(self.ctx, value)

    def test_bad_dealer_packet_cannot_strand_a_prepared_value(self):
        deal = deepcopy(self.deals[0])
        body = deal['payload']['body']
        share = unseal(self.ids[3], body['shares'][3], NETWORK, self.ids[0].node_id)
        share['row'][0] = t.encode(0)
        body['shares'][3] = seal(self.ids[0], self.ctx['members'][3], NETWORK, share)
        bad_deal = self.ids[0].signed(NETWORK, 'threshold-deal', body)
        value = t.manifest(self.ctx, [bad_deal] + self.deals[1:])
        proposed = self.proposal(value=value)
        with self.assertRaisesRegex(ValueError, 'Invalid row'):
            self.stores[3].prepare(self.ctx, proposed)
        prepared = self.prepare(proposed, (0, 1, 2))
        # Dealer 0 now withholds. All three honest members can commit the
        # existing prepare quorum; two honest valid holders reconstruct.
        cert = self.commit(value, prepared, (1, 2, 3))
        openings = [self.stores[i].open(cert) for i in (1, 2)]
        self.assertEqual(len(a.result(cert, openings)), 32)
        with self.assertRaisesRegex(ValueError, 'Invalid row'):
            self.stores[3].open(cert)


if __name__ == '__main__':
    unittest.main()
