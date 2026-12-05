"""Isolated hash-committed bivariate sharing and certified reconstruction.

This is a candidate protocol, NOT a threshold VRF or the HashRand protocol.
It tolerates missing holders AFTER a single manifest has a ready certificate.
Manifest agreement/view changes and production anchoring are not implemented
here. A fresh sharing is required for each slot; a revealed secret is never
reused as a key for future slots. No mainnet chain weight uses this module.
"""
from hashlib import sha3_384, sha256
import secrets
import sqlite3

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .crypto import (canonical, parse, digest, raw, require, verify,
                     contact_key, seal, unseal)

POLICY = 'SUMUWW-PQ-BIVARIATE-CANDIDATE-1'
FIELD = (1 << 521) - 1
WIDTH = 66


def slot_for(network, source_height, parent):
    raw(network, 32); raw(parent, 32)
    require(type(source_height) is int and source_height >= 1, 'Source height')
    return digest([POLICY, network, source_height, parent])


def encode(value):
    require(type(value) is int and 0 <= value < FIELD, 'Field element range')
    return value.to_bytes(WIDTH, 'big').hex()


def decode(value):
    integer = int.from_bytes(raw(value, WIDTH), 'big')
    require(integer < FIELD, 'Field element range')
    return integer


def evaluate(coefficients, x):
    result = 0
    for coefficient in reversed(coefficients):
        result = (result * x + coefficient) % FIELD
    return result


def interpolate_zero(points):
    """Interpolate distinct, nonzero field indices at zero."""
    require(type(points) is list and points, 'Missing interpolation points')
    require(all(type(p) is tuple and len(p) == 2 and type(p[0]) is int
                and 0 < p[0] < FIELD and type(p[1]) is int
                and 0 <= p[1] < FIELD for p in points), 'Invalid interpolation point')
    require(len({x for x, _ in points}) == len(points), 'Duplicate interpolation index')
    total = 0
    for x, value in points:
        numerator, denominator = 1, 1
        for other, _ in points:
            if other != x:
                numerator = numerator * (-other) % FIELD
                denominator = denominator * (x - other) % FIELD
        total = (total + value * numerator * pow(denominator, -1, FIELD)) % FIELD
    return total


def parameters(count):
    from sumuww.link_beacon import threshold, quorum
    require(type(count) is int and count >= 3, 'At least three generation members required')
    return threshold(count), quorum(count)


def context(network, slot, parent, contacts):
    raw(network, 32); raw(slot, 32); raw(parent, 32)
    require(type(contacts) is list, 'Roster list required')
    threshold, quorum = parameters(len(contacts))
    for contact in contacts:
        contact_key(contact, network)
    members = sorted(contacts, key=lambda c: c['payload']['node'])
    require(len({c['payload']['node'] for c in members}) == len(members),
            'Duplicate member')
    return {'policy': POLICY, 'network': network, 'slot': slot, 'parent': parent,
            'threshold': threshold, 'quorum': quorum, 'members': members}


def members(ctx):
    require(type(ctx) is dict and set(ctx) == {'policy', 'network', 'slot', 'parent',
            'threshold', 'quorum', 'members'}, 'Context fields')
    require(context(ctx['network'], ctx['slot'], ctx['parent'], ctx['members']) == ctx,
            'Noncanonical threshold context')
    return [contact['payload']['node'] for contact in ctx['members']]


def _commitment(ctx, dealer, i, j, value):
    # F is symmetric; either row must open the identical pair commitment.
    prefix = canonical([POLICY, digest(ctx), dealer, min(i, j), max(i, j)])
    return sha3_384(prefix + bytes.fromhex(encode(value))).hexdigest()


def _deal(identity, ctx):
    ids = members(ctx)
    require(identity.node_id in ids, 'Dealer outside roster')
    degree = ctx['threshold']
    coefficients = [[0] * degree for _ in range(degree)]
    for i in range(degree):
        for j in range(i, degree):
            coefficients[i][j] = coefficients[j][i] = secrets.randbelow(FIELD)
    # For holder x, row[j] is the y^j coefficient of F(x,y).
    rows = [[evaluate([coefficients[i][j] for i in range(degree)], x)
             for j in range(degree)] for x in range(len(ids) + 1)]
    matrix = [[_commitment(ctx, identity.node_id, i, j, evaluate(rows[i], j))
               for j in range(len(ids) + 1)] for i in range(len(ids) + 1)]
    # No holder can validate a commitment to F(0,0) during sharing. Do not let
    # a dealer plant an unchecked commitment that later vetoes reconstruction.
    matrix[0][0] = '0' * 96
    base = {'round': digest(ctx), 'matrix': matrix}
    shares = []
    for index, recipient in enumerate(ctx['members'], start=1):
        shares.append(seal(identity, recipient, ctx['network'],
            {'round': digest(ctx), 'commitments': digest(base), 'index': index,
             'row': [encode(v) for v in rows[index]]}))
    return identity.signed(ctx['network'], 'threshold-deal', {**base, 'shares': shares})


def check_deal(ctx, frame):
    ids = members(ctx)
    body = verify(frame, ctx['network'], 'threshold-deal')
    require(frame['payload']['node'] in ids, 'Dealer outside roster')
    require(type(body) is dict and set(body) == {'round', 'matrix', 'shares'}
            and body['round'] == digest(ctx), 'Deal context mismatch')
    matrix, size = body['matrix'], len(ids) + 1
    require(type(matrix) is list and len(matrix) == size and
            all(type(row) is list and len(row) == size for row in matrix), 'Matrix dimensions')
    for i in range(size):
        for j in range(size):
            raw(matrix[i][j], 48)
            require(matrix[i][j] == matrix[j][i], 'Asymmetric commitments')
    require(matrix[0][0] == '0' * 96, 'Unused matrix origin must be zero')
    require(type(body['shares']) is list and len(body['shares']) == len(ids), 'Share count')
    for index, envelope in enumerate(body['shares']):
        sealed = verify(envelope, ctx['network'], 'sealed', frame['payload']['node'])
        require(type(sealed) is dict and set(sealed) == {'header', 'ciphertext'}, 'Share envelope')
        header = sealed['header']
        require(type(header) is dict and header.get('recipient') == ids[index], 'Share recipient')
    return body


def check_row(ctx, frame, index, row):
    """Full polynomial openings prevent arbitrary scalar-share interpolation."""
    require(type(index) is int and 1 <= index <= len(ctx['members']), 'Holder index')
    require(type(row) is list and len(row) == ctx['threshold'], 'Row degree')
    values = [decode(value) for value in row]
    dealer, matrix = frame['payload']['node'], frame['payload']['body']['matrix']
    for column in range(len(ctx['members']) + 1):
        require(_commitment(ctx, dealer, index, column, evaluate(values, column))
                == matrix[index][column], 'Invalid row opening')
    return values


def manifest(ctx, deals):
    ids = members(ctx)
    require(type(deals) is list and ctx['quorum'] <= len(deals) <= len(ids), 'Qualified dealer quorum')
    for frame in deals:
        check_deal(ctx, frame)
    ordered = sorted(deals, key=lambda d: d['payload']['node'])
    require(len({d['payload']['node'] for d in ordered}) == len(ordered), 'Duplicate dealer')
    result = {'round': digest(ctx), 'deals': ordered}
    canonical(result)
    return result


def check_manifest(ctx, proposed):
    require(type(proposed) is dict and set(proposed) == {'round', 'deals'}, 'Manifest fields')
    require(manifest(ctx, proposed['deals']) == proposed, 'Noncanonical manifest')


def _ready_body(ctx, proposed):
    return {'round': digest(ctx), 'manifest': digest(proposed)}


def certificate(ctx, proposed, approvals):
    check_manifest(ctx, proposed)
    ids = members(ctx)
    require(type(approvals) is list and ctx['quorum'] <= len(approvals) <= len(ids), 'Ready quorum')
    nodes = []
    for frame in approvals:
        body = verify(frame, ctx['network'], 'threshold-ready')
        node = frame['payload']['node']
        require(node in ids and body == _ready_body(ctx, proposed), 'Ready context mismatch')
        nodes.append(node)
    require(len(set(nodes)) == len(nodes), 'Duplicate ready holder')
    return {'context': ctx, 'manifest': proposed,
            'approvals': sorted(approvals, key=lambda f: f['payload']['node'])}


def check_certificate(cert):
    require(type(cert) is dict and set(cert) == {'context', 'manifest', 'approvals'}, 'Certificate fields')
    require(certificate(cert['context'], cert['manifest'], cert['approvals']) == cert,
            'Noncanonical certificate')
    return cert['context'], cert['manifest']


class ThresholdStore:
    """Atomic encrypted slot state; retry/restart returns the original signature.

    The caller supplies a stable identity. This store does not persist its key.
    A backup rollback or cloned identity is outside this local lock guarantee.
    """
    def __init__(self, path, identity):
        self.identity = identity
        self.key = HKDF(algorithm=hashes.SHA256(), length=32,
            salt=bytes.fromhex(identity.node_id), info=(POLICY + '/storage').encode()).derive(
                identity.signing.private_bytes_raw() + identity.encryption.private_bytes_raw())
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS owner (id TEXT PRIMARY KEY)')
        self.db.execute('CREATE TABLE IF NOT EXISTS state (network TEXT, slot TEXT, stage TEXT, '
                        'nonce BLOB, payload BLOB, PRIMARY KEY(network,slot,stage))')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            existing = self.db.execute('SELECT id FROM owner').fetchall()
            require(not existing or existing == [(identity.node_id,)], 'Store identity mismatch')
            if not existing:
                self.db.execute('INSERT INTO owner VALUES (?)', (identity.node_id,))
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def _once(self, ctx, stage, request, create):
        key = (ctx['network'], ctx['slot'], stage)
        aad = canonical([POLICY, self.identity.node_id, *key])
        request_id = digest([ctx, request])
        self.db.execute('BEGIN IMMEDIATE')
        try:
            existing = self.db.execute('SELECT nonce,payload FROM state WHERE network=? AND slot=? AND stage=?', key).fetchone()
            if existing:
                saved = parse(AESGCM(self.key).decrypt(*existing, aad))
                require(saved['request'] == request_id, 'Conflicting threshold slot refused')
                value = saved['value']
            else:
                value = create()
                nonce = secrets.token_bytes(12)
                payload = AESGCM(self.key).encrypt(nonce,
                    canonical({'request': request_id, 'value': value}), aad)
                self.db.execute('INSERT INTO state VALUES (?,?,?,?,?)', key + (nonce, payload))
            self.db.execute('COMMIT')
            return value
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    def deal(self, ctx):
        require(self.identity.node_id in members(ctx), 'Dealer outside roster')
        return self._once(ctx, 'deal', None, lambda: _deal(self.identity, ctx))

    def _prepare(self, ctx, proposed):
        check_manifest(ctx, proposed)
        ids = members(ctx)
        require(self.identity.node_id in ids, 'Holder outside roster')
        index = ids.index(self.identity.node_id) + 1
        def create():
            rows = []
            for frame in proposed['deals']:
                body = frame['payload']['body']
                share = unseal(self.identity, body['shares'][index - 1], ctx['network'], frame['payload']['node'])
                expected = {'round': digest(ctx), 'commitments': digest({'round': body['round'], 'matrix': body['matrix']}),
                            'index': index, 'row': share.get('row') if type(share) is dict else None}
                require(share == expected, 'Private share context mismatch')
                check_row(ctx, frame, index, share['row'])
                rows.append(share['row'])
            return {'rows': rows, 'frame': self.identity.signed(ctx['network'], 'threshold-ready', _ready_body(ctx, proposed))}
        return self._once(ctx, 'ready', proposed, create)

    def ready(self, ctx, proposed):
        return self._prepare(ctx, proposed)['frame']

    def open(self, cert):
        ctx, proposed = check_certificate(cert)
        saved = self._prepare(ctx, proposed)
        # Certificate signature encoding/subset cannot change an opening.
        body = {**_ready_body(ctx, proposed), 'rows': saved['rows']}
        return self._once(ctx, 'open', proposed,
            lambda: self.identity.signed(ctx['network'], 'threshold-open', body))


def check_opening(cert, frame):
    """Caller validates cert once before batch verification."""
    ctx, proposed = cert['context'], cert['manifest']
    ids = [c['payload']['node'] for c in ctx['members']]
    body = verify(frame, ctx['network'], 'threshold-open')
    node = frame['payload']['node']
    require(node in ids, 'Opening holder outside roster')
    require(type(body) is dict and set(body) == {'round', 'manifest', 'rows'}
            and body['round'] == digest(ctx) and body['manifest'] == digest(proposed), 'Opening context mismatch')
    require(type(body['rows']) is list and len(body['rows']) == len(proposed['deals']), 'Opening dealer count')
    index = ids.index(node) + 1
    values = [check_row(ctx, deal, index, row)
              for deal, row in zip(proposed['deals'], body['rows'])]
    return index, values


def result(cert, openings):
    ctx, proposed = check_certificate(cert)
    return recover(ctx, proposed, openings)


def recover(ctx, proposed, openings):
    """Recover ONLY after the caller has validated the appropriate certificate."""
    cert = {'context': ctx, 'manifest': proposed}
    require(type(openings) is list and ctx['threshold'] <= len(openings) <= len(ctx['members']),
            'Insufficient distinct openings')
    valid = [check_opening(cert, frame) for frame in openings]
    require(len({index for index, _ in valid}) == len(valid), 'Duplicate opening holder')
    valid.sort(key=lambda item: item[0])
    basis = valid[:ctx['threshold']]
    recovered = []
    for dealer_index, deal in enumerate(proposed['deals']):
        # F(i,0) is the constant coefficient of the verified row F(i,y).
        value = interpolate_zero([(index, rows[dealer_index][0]) for index, rows in basis])
        recovered.append(value)
    # Includes every qualified dealer, never a responsive dealer subset.
    combined = sum(recovered) % FIELD
    return sha256(canonical([POLICY, digest(ctx), digest(proposed)]) + bytes.fromhex(encode(combined))).digest()
