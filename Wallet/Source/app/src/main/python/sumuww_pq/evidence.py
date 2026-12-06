"""PQ connection evidence and an explicitly all-member commit/reveal experiment.

This beacon is NOT threshold BLS, is abortable by a single member, and MUST NOT
be used for production fork scoring. It is only an isolated protocol experiment.
"""
from hashlib import sha256
import secrets
import sqlite3
import zlib

from .crypto import canonical, digest, raw, require, verify, SIGNATURE_SIZE

class SignLocks:
    """Durable sign-once slots; randomized ML-DSA retries return original bytes."""
    def __init__(self, path):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS locks (node TEXT, network TEXT, kind TEXT, slot TEXT, body BLOB, frame BLOB, PRIMARY KEY(node,network,kind,slot))')

    def close(self): self.db.close()

    def sign(self, identity, network, kind, slot, body):
        from .crypto import parse
        key = (identity.node_id, network, kind, slot)
        encoded = canonical(body)
        self.db.execute('BEGIN IMMEDIATE')
        try:
            row = self.db.execute('SELECT body,frame FROM locks WHERE node=? AND network=? AND kind=? AND slot=?',key).fetchone()
            if row:
                require(row[0] == encoded, 'Conflicting signature refused')
                frame = parse(row[1])
            else:
                frame = identity.signed(network,kind,body)
                self.db.execute('INSERT INTO locks VALUES (?,?,?,?,?,?)',key+(encoded,canonical(frame)))
            self.db.execute('COMMIT')
            return frame
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

def round_context(network, slot, parent, contacts):
    raw(network,32);raw(slot,32);raw(parent,32)
    require(type(contacts) is list and 3 <= len(contacts) <= 32, 'Lab beacon requires 3 to 32 participants')
    contacts = sorted(contacts,key=lambda c:c['payload']['node'])
    ids = []
    for contact in contacts:
        from .crypto import contact_key
        contact_key(contact,network)
        ids.append(contact['payload']['node'])
    require(len(set(ids)) == len(ids), 'Duplicate beacon identity')
    return {'policy':'SUMUWW-PQ-ALL-REVEAL-LAB-1','network':network,'slot':slot,'parent':parent,'members':contacts}

def validate_context(ctx):
    require(type(ctx) is dict and set(ctx) == {'policy','network','slot','parent','members'}, 'Beacon context fields')
    require(round_context(ctx['network'],ctx['slot'],ctx['parent'],ctx['members']) == ctx, 'Noncanonical beacon context')
    return [c['payload']['node'] for c in ctx['members']]

def commitment(ctx, node, secret):
    require(type(secret) is bytes and len(secret) == 32, 'Secret must be 32 bytes')
    return sha256(b'SUMUWW-PQ-REVEAL-1\0'+canonical([digest(ctx),node])+secret).hexdigest()

def make_commit(identity, locks, ctx, secret):
    require(identity.node_id in validate_context(ctx), 'Not in beacon roster')
    body = {'round':digest(ctx),'commitment':commitment(ctx,identity.node_id,secret)}
    return locks.sign(identity,ctx['network'],'beacon-commit',ctx['slot'],body)

def check_commits(ctx, commits):
    ids = validate_context(ctx)
    require(type(commits) is list and len(commits) == len(ids), 'Every member must commit')
    for node,frame in zip(ids,commits):
        body = verify(frame,ctx['network'],'beacon-commit',node)
        require(type(body) is dict and set(body) == {'round','commitment'} and body['round'] == digest(ctx), 'Commitment context mismatch')
        raw(body['commitment'],32)
    return ids

def approve_commits(identity, locks, ctx, commits):
    require(identity.node_id in check_commits(ctx,commits), 'Not in roster')
    return locks.sign(identity,ctx['network'],'beacon-lock',ctx['slot'],{'round':digest(ctx),'commits':digest(commits)})

def check_locks(ctx, commits, approvals):
    ids = check_commits(ctx,commits)
    require(type(approvals) is list and len(approvals) == len(ids), 'Every member must lock the same commitment set')
    for node,frame in zip(ids,approvals):
        require(verify(frame,ctx['network'],'beacon-lock',node) == {'round':digest(ctx),'commits':digest(commits)}, 'Commitment set disagreement')
    return ids

def reveal(identity, locks, ctx, commits, approvals, secret):
    ids = check_locks(ctx,commits,approvals)
    require(identity.node_id in ids, 'Not in roster')
    own = commits[ids.index(identity.node_id)]['payload']['body']
    require(own['commitment'] == commitment(ctx,identity.node_id,secret), 'Wrong reveal secret')
    return locks.sign(identity,ctx['network'],'beacon-reveal',ctx['slot'],{'round':digest(ctx),'commits':digest(commits),'secret':secret.hex()})

def beacon_result(transcript):
    require(type(transcript) is dict and set(transcript) == {'context','commits','approvals','reveals'}, 'Beacon transcript fields')
    ctx, commits, approvals, reveals = (transcript[k] for k in ('context','commits','approvals','reveals'))
    ids = check_locks(ctx,commits,approvals)
    require(type(reveals) is list and len(reveals) == len(ids), 'Incomplete beacon; no fallback or reroll')
    secrets_list = []
    for node,frame,commit in zip(ids,reveals,commits):
        body = verify(frame,ctx['network'],'beacon-reveal',node)
        require(type(body) is dict and set(body) == {'round','commits','secret'} and body['round'] == digest(ctx) and body['commits'] == digest(commits), 'Reveal context mismatch')
        secret = raw(body['secret'],32)
        require(commit['payload']['body']['commitment'] == commitment(ctx,node,secret), 'Invalid reveal commitment')
        secrets_list.append(body['secret'])
    # Output depends on committed secrets, not randomized signature encodings.
    return sha256(b'SUMUWW-PQ-BEACON-LAB-1\0'+canonical([digest(ctx),secrets_list])).digest()

def event_selected(seed):
    require(type(seed) is bytes and len(seed) == 32, 'Beacon seed size')
    return int.from_bytes(seed,'big') < (1 << 256)//5

def sample(seed, candidates):
    from sumuww.link_crypto import sample as draw_witnesses
    require(type(seed) is bytes and len(seed) == 32, 'Beacon seed size')
    require(type(candidates) is list and candidates == sorted(set(candidates)) and len(candidates) >= 3, 'Sorted distinct candidates required')
    return draw_witnesses(seed.hex(), candidates)

def split_signatures(signatures):
    require(len(signatures) == 3 and all(type(s) is bytes and len(s) == SIGNATURE_SIZE for s in signatures), 'Three ML-DSA signatures required')
    middle = SIGNATURE_SIZE//2
    result = []
    for data in (b''.join(s[:middle] for s in signatures),b''.join(s[middle:] for s in signatures)):
        compressed = zlib.compress(data)
        result.append({'encoding':'zlib' if len(compressed) < len(data) else 'raw',
                       'data':(compressed if len(compressed)<len(data) else data).hex()})
    return result

def join_signatures(bundles):
    require(type(bundles) is list and len(bundles) == 2, 'Two signature bundles required')
    pieces = []
    for bundle,length in zip(bundles,(3*(SIGNATURE_SIZE//2),3*(SIGNATURE_SIZE-SIGNATURE_SIZE//2))):
        require(type(bundle) is dict and set(bundle) == {'encoding','data'}, 'Bundle fields')
        require(type(bundle['data']) is str and len(bundle['data']) <= length*2, 'Bundle size')
        data = raw(bundle['data'],len(bundle['data'])//2)
        if bundle['encoding'] == 'zlib':
            decoder = zlib.decompressobj()
            data = decoder.decompress(data,length+1)
            require(decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail, 'Invalid or excessive compressed bundle')
        else:
            require(bundle['encoding'] == 'raw', 'Unknown bundle encoding')
        require(len(data) == length, 'Wrong signature bundle length')
        pieces.append(data)
    front,back = SIGNATURE_SIZE//2,SIGNATURE_SIZE-SIGNATURE_SIZE//2
    return [pieces[0][i*front:(i+1)*front]+pieces[1][i*back:(i+1)*back] for i in range(3)]

def make_link(identity, locks, network, parent, child, height):
    raw(parent,32);raw(child,32)
    require(type(height) is int and height >= 1, 'Link height')
    body = {'parent':parent,'child':child,'height':height}
    # Lock per parent/height, so a different child cannot be signed on retry.
    return locks.sign(identity,network,'connection',digest([parent,height]),body)

def pack_link(frames, network, parent, child, height):
    require(type(frames) is list and len(frames) == 3, 'Three witness frames required')
    ids = [f['payload']['node'] for f in frames]
    require(len(set(ids)) == 3, 'Repeated witness')
    for frame in frames:
        require(verify(frame,network,'connection') == {'parent':parent,'child':child,'height':height}, 'Wrong edge')
    return {'network':network,'parent':parent,'child':child,'height':height,
            'public':[frame['public'] for frame in frames],
            'bundles':split_signatures([raw(frame['signature'],SIGNATURE_SIZE) for frame in frames])}

def verify_link(proof, network, parent_block, child_block, height, witnesses):
    from .crypto import identifier, PUBLIC_SIZE, SUITE
    require(type(proof) is dict and set(proof) == {'network','parent','child','height','public','bundles'}, 'Proof fields')
    require(proof['network'] == network and proof['parent'] == parent_block.block_hash().hex() and proof['child'] == child_block.block_hash().hex() and child_block.header.previous_hash == parent_block.block_hash() and proof['height'] == height, 'Wrong block connection')
    require(type(proof['public']) is list and len(proof['public']) == 3 and len(set(witnesses)) == 3, 'Witness count')
    ids = [identifier(raw(key,PUBLIC_SIZE)) for key in proof['public']]
    require(ids == witnesses, 'Wrong selected witness order')
    body = {'parent':proof['parent'],'child':proof['child'],'height':height}
    for node,public,signature in zip(ids,proof['public'],join_signatures(proof['bundles'])):
        verify({'payload':{'suite':SUITE,'network':network,'kind':'connection','node':node,'body':body},'public':public,'signature':signature.hex()},network,'connection',node)
    return True
