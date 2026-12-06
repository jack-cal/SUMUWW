"""Laboratory single-slot prepare/commit agreement for threshold manifests.

Rotating proposers and quorum view-change reports preserve a prepared value.
This module assumes a fixed authenticated roster, at most f Byzantine members,
durable honest state, and an eventual network delay bound for liveness. The
network driver must advance stalled views; this is not public discovery, a
complete production BFT service, or a security proof of the combined beacon.
"""
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .crypto import canonical, parse, digest, require, verify, unseal
from . import threshold as t

DOMAIN = 'SUMUWW-PQ-MANIFEST-AGREEMENT-1'
MAX_VIEW = 1_000_000


def view_number(view):
    require(type(view) is int and 0 <= view <= MAX_VIEW, 'Agreement view range')


def leader(ctx, view):
    view_number(view)
    ids = t.members(ctx)
    return ids[(int(ctx['slot'], 16) + view) % len(ids)]


def vote_body(ctx, view, manifest_id):
    view_number(view)
    from .crypto import raw
    raw(manifest_id, 32)
    return {'domain': DOMAIN, 'round': digest(ctx), 'view': view, 'manifest': manifest_id}


def check_votes(ctx, view, manifest_id, frames, kind):
    ids = t.members(ctx)
    require(type(frames) is list and ctx['quorum'] <= len(frames) <= len(ids), 'Agreement quorum')
    expected = vote_body(ctx, view, manifest_id)
    nodes = []
    for frame in frames:
        require(verify(frame, ctx['network'], kind) == expected, 'Agreement vote mismatch')
        node = frame['payload']['node']
        require(node in ids, 'Agreement voter outside roster')
        nodes.append(node)
    require(nodes == sorted(set(nodes)), 'Duplicate or unordered agreement voters')


def prepared(ctx, proposed, votes):
    t.check_manifest(ctx, proposed)
    require(type(votes) is list and votes, 'Prepare votes required')
    view = votes[0]['payload']['body']['view']
    ordered = sorted(votes, key=lambda f: f['payload']['node'])
    check_votes(ctx, view, digest(proposed), ordered, 'threshold-prepare')
    return {'view': view, 'manifest': digest(proposed), 'votes': ordered}


def check_prepared(ctx, cert):
    require(type(cert) is dict and set(cert) == {'view', 'manifest', 'votes'}, 'Prepared certificate fields')
    check_votes(ctx, cert['view'], cert['manifest'], cert['votes'], 'threshold-prepare')


def required_value(ctx, view, changes):
    view_number(view)
    if view == 0:
        require(changes == [], 'Initial view has no change reports')
        return None
    ids = t.members(ctx)
    require(type(changes) is list and ctx['quorum'] <= len(changes) <= len(ids), 'View-change quorum')
    nodes, candidates = [], []
    for frame in changes:
        body = verify(frame, ctx['network'], 'threshold-view-change')
        require(type(body) is dict and set(body) == {'domain', 'round', 'view', 'prepared'}
                and body['domain'] == DOMAIN and body['round'] == digest(ctx)
                and body['view'] == view, 'View-change context mismatch')
        node = frame['payload']['node']
        require(node in ids, 'View-change voter outside roster')
        nodes.append(node)
        if body['prepared'] is not None:
            check_prepared(ctx, body['prepared'])
            require(body['prepared']['view'] < view, 'Prepared view is not earlier')
            candidates.append(body['prepared'])
    require(nodes == sorted(set(nodes)), 'Duplicate or unordered view-change voters')
    if not candidates:
        return None
    highest = max(cert['view'] for cert in candidates)
    values = {cert['manifest'] for cert in candidates if cert['view'] == highest}
    require(len(values) == 1, 'Conflicting prepared certificates')
    return values.pop()


def proposal(identity, ctx, view, proposed, changes=None):
    t.check_manifest(ctx, proposed)
    changes = sorted(changes or [], key=lambda f: f['payload']['node'])
    require(identity.node_id == leader(ctx, view), 'Wrong agreement proposer')
    chosen = required_value(ctx, view, changes)
    require(chosen is None or chosen == digest(proposed), 'Prepared manifest must be retained')
    body = {**vote_body(ctx, view, digest(proposed)), 'changes': digest(changes)}
    return {'manifest': proposed, 'changes': changes,
            'proposal': identity.signed(ctx['network'], 'threshold-proposal', body)}


def check_proposal(ctx, proposed):
    require(type(proposed) is dict and set(proposed) == {'manifest', 'changes', 'proposal'}, 'Proposal fields')
    manifest = proposed['manifest']
    t.check_manifest(ctx, manifest)
    body = verify(proposed['proposal'], ctx['network'], 'threshold-proposal')
    require(type(body) is dict and set(body) == {'domain', 'round', 'view', 'manifest', 'changes'}, 'Proposal body')
    view = body['view']
    require(proposed['proposal']['payload']['node'] == leader(ctx, view), 'Wrong agreement proposer')
    require(body == {**vote_body(ctx, view, digest(manifest)), 'changes': digest(proposed['changes'])}, 'Proposal binding')
    chosen = required_value(ctx, view, proposed['changes'])
    require(chosen is None or chosen == digest(manifest), 'Prepared manifest must be retained')
    return view, manifest


def certificate(ctx, proposed, commits):
    t.check_manifest(ctx, proposed)
    require(type(commits) is list and commits, 'Commit votes required')
    view = commits[0]['payload']['body']['view']
    ordered = sorted(commits, key=lambda f: f['payload']['node'])
    check_votes(ctx, view, digest(proposed), ordered, 'threshold-commit')
    return {'context': ctx, 'manifest': proposed, 'view': view, 'commits': ordered}


def check_certificate(cert):
    require(type(cert) is dict and set(cert) == {'context', 'manifest', 'view', 'commits'}, 'Agreed certificate fields')
    require(certificate(cert['context'], cert['manifest'], cert['commits']) == cert,
            'Noncanonical agreed certificate')
    return cert['context'], cert['manifest']


def result(cert, openings):
    ctx, proposed = check_certificate(cert)
    return t.recover(ctx, proposed, openings)


class AgreementStore(t.ThresholdStore):
    def ready(self, *args):
        raise ValueError('One-phase readiness is disabled; prepare and commit are required')

    def _mutate(self, ctx, action):
        require(self.identity.node_id in t.members(ctx), 'Agreement identity outside roster')
        key = (ctx['network'], ctx['slot'], 'agreement')
        aad = canonical([DOMAIN, self.identity.node_id, *key])
        self.db.execute('BEGIN IMMEDIATE')
        try:
            existing = self.db.execute('SELECT nonce,payload FROM state WHERE network=? AND slot=? AND stage=?', key).fetchone()
            if existing:
                state = parse(AESGCM(self.key).decrypt(*existing, aad))
                require(state['round'] == digest(ctx), 'Conflicting agreement context')
            else:
                state = {'round': digest(ctx), 'view': 0, 'prepared': None, 'prepare': None,
                         'commit': None, 'change': None, 'propose': None,
                         'decided': None, 'opening': None,
                         'value': None, 'prepared_manifest': None, 'final_certificate': None}
            value = action(state)
            nonce = secrets.token_bytes(12)
            payload = AESGCM(self.key).encrypt(nonce, canonical(state), aad)
            self.db.execute('INSERT OR REPLACE INTO state VALUES (?,?,?,?,?)', key + (nonce, payload))
            self.db.execute('COMMIT')
            return value
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    @staticmethod
    def _advance(state, view):
        require(view >= state['view'], 'Stale agreement view')
        if view > state['view']:
            state.update(view=view, prepare=None, commit=None, change=None, propose=None)

    @staticmethod
    def _decision(state, manifest_id):
        require(state['decided'] in (None, manifest_id), 'Conflicting decided manifest')

    def _rows(self, ctx, proposed):
        ids = t.members(ctx)
        require(self.identity.node_id in ids, 'Holder outside roster')
        index = ids.index(self.identity.node_id) + 1
        result = []
        for deal in proposed['deals']:
            body = deal['payload']['body']
            share = unseal(self.identity, body['shares'][index - 1], ctx['network'], deal['payload']['node'])
            require(type(share) is dict and set(share) == {'round', 'commitments', 'index', 'row'}
                    and share['round'] == digest(ctx) and share['index'] == index and
                    share['commitments'] == digest({'round': body['round'], 'matrix': body['matrix']}),
                    'Private share context mismatch')
            t.check_row(ctx, deal, index, share['row'])
            result.append(share['row'])
        return result

    def _cache_manifest(self, ctx, proposed):
        key = digest(proposed)
        self._once(ctx, 'manifest/' + key, key, lambda: proposed)
        return key

    def _load_manifest(self, ctx, key):
        if key is None:
            return None
        record_key = (ctx['network'], ctx['slot'], 'manifest/' + key)
        row = self.db.execute('SELECT nonce,payload FROM state WHERE network=? AND slot=? AND stage=?', record_key).fetchone()
        require(row is not None, 'Cached manifest unavailable')
        aad = canonical([t.POLICY, self.identity.node_id, *record_key])
        saved = parse(AESGCM(self.key).decrypt(*row, aad))
        require(saved['request'] == digest([ctx, key]) and digest(saved['value']) == key, 'Cached manifest binding')
        return saved['value']

    def propose(self, ctx, view, proposed, changes=None):
        frame = proposal(self.identity, ctx, view, proposed, changes)
        def action(state):
            self._advance(state, view)
            self._decision(state, digest(proposed))
            if state['propose'] is not None:
                require(state['propose']['manifest'] == proposed, 'Conflicting local proposal')
                return state['propose']
            state['propose'] = frame
            return frame
        return self._mutate(ctx, action)

    def prepare(self, ctx, proposed):
        view, manifest = check_proposal(ctx, proposed)
        self._rows(ctx, manifest)
        manifest_id = self._cache_manifest(ctx, manifest)
        body = vote_body(ctx, view, digest(manifest))
        def action(state):
            self._advance(state, view)
            self._decision(state, digest(manifest))
            if state['prepare'] is not None:
                require(state['prepare']['payload']['body'] == body, 'Conflicting prepare vote')
                return state['prepare']
            state['prepare'] = self.identity.signed(ctx['network'], 'threshold-prepare', body)
            state['value'] = manifest_id
            return state['prepare']
        return self._mutate(ctx, action)

    def commit(self, ctx, proposed, prepare_cert):
        t.check_manifest(ctx, proposed)
        check_prepared(ctx, prepare_cert)
        require(prepare_cert['manifest'] == digest(proposed), 'Prepared manifest mismatch')
        manifest_id = self._cache_manifest(ctx, proposed)
        # A prepare quorum establishes >= f+1 honest valid holders. A member
        # with a bad private packet can ratify that evidence; requiring its own
        # row again would let a dealer strand an otherwise prepared value.
        view = prepare_cert['view']
        body = vote_body(ctx, view, digest(proposed))
        def action(state):
            self._advance(state, view)
            self._decision(state, digest(proposed))
            if state['commit'] is not None:
                require(state['commit']['payload']['body'] == body, 'Conflicting commit vote')
                return state['commit']
            if state['prepared'] is not None and state['prepared']['view'] == view:
                require(state['prepared']['manifest'] == digest(proposed), 'Conflicting prepared value')
            state['prepared'] = prepare_cert
            state['prepared_manifest'] = manifest_id
            state['value'] = manifest_id
            state['commit'] = self.identity.signed(ctx['network'], 'threshold-commit', body)
            return state['commit']
        return self._mutate(ctx, action)

    def view_change(self, ctx, view):
        view_number(view)
        def action(state):
            if view == state['view'] and state['change'] is not None:
                return state['change']
            require(view > state['view'], 'View change must advance')
            self._advance(state, view)
            body = {'domain': DOMAIN, 'round': digest(ctx), 'view': view, 'prepared': state['prepared']}
            state['change'] = self.identity.signed(ctx['network'], 'threshold-view-change', body)
            return state['change']
        return self._mutate(ctx, action)

    def open(self, cert):
        ctx, proposed = check_certificate(cert)
        rows = self._rows(ctx, proposed)
        manifest_id = self._cache_manifest(ctx, proposed)
        def action(state):
            self._decision(state, digest(proposed))
            state['decided'] = digest(proposed)
            state['value'] = manifest_id
            if state.get('final_certificate') is None:
                state['final_certificate'] = {'view': cert['view'], 'commits': cert['commits']}
            if state['opening'] is None:
                state['opening'] = self.identity.signed(ctx['network'], 'threshold-open',
                    {'round': digest(ctx), 'manifest': digest(proposed), 'rows': rows})
            return state['opening']
        return self._mutate(ctx, action)

    def status(self, ctx):
        def action(state):
            result = {name: state.get(name) for name in
                    ('view', 'prepare', 'commit', 'change', 'prepared',
                     'value', 'prepared_manifest', 'decided')}
            final = state.get('final_certificate')
            if final is not None:
                result['final_certificate'] = {'context': ctx,
                    'manifest': self._load_manifest(ctx, state['decided']), **final}
                result['value'] = result['prepared_manifest'] = None
            else:
                result['final_certificate'] = None
                result['prepared_manifest'] = self._load_manifest(ctx, state.get('prepared_manifest'))
                result['value'] = (None if state.get('value') == state.get('prepared_manifest')
                                   else self._load_manifest(ctx, state.get('value')))
            return result
        return self._mutate(ctx, action)
