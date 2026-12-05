"""Versioned ML-DSA-65 envelopes and ML-KEM-768 authenticated sealed messages."""
from dataclasses import dataclass, field
from hashlib import sha256
import json
import secrets
from collections import OrderedDict
from threading import Lock

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from .backend import MLDSA65PrivateKey, MLDSA65PublicKey, MLKEM768PrivateKey, MLKEM768PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

SUITE = 'SUMUWW-PQ-LAB-1/ML-DSA-65/ML-KEM-768/AES-256-GCM'
SIGN_CONTEXT = b'SUMUWW-PQ-LAB-1/envelope'
PUBLIC_SIZE, SIGNATURE_SIZE = 1952, 3309
MAX_FRAME = 4_000_000
_verified = OrderedDict()
_verified_lock = Lock()

def require(condition, message):
    if not condition:
        raise ValueError(message)

def canonical(value):
    def check(item, depth=0):
        require(depth <= 20, 'Excessive message nesting')
        if item is None or type(item) in (str, bool):
            return
        if type(item) is int:
            require(abs(item) <= 2**53-1, 'Integer outside interoperable range')
        elif type(item) is list:
            for entry in item: check(entry, depth+1)
        elif type(item) is dict:
            require(all(type(key) is str for key in item), 'Non-string object key')
            for entry in item.values(): check(entry, depth+1)
        else:
            raise ValueError('Unsupported message type')
    check(value)
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    require(len(data) <= MAX_FRAME, 'Message exceeds byte limit')
    return data

def parse(data):
    require(type(data) is bytes and len(data) <= MAX_FRAME, 'Message exceeds byte limit')
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, 'Duplicate JSON key')
            result[key] = value
        return result
    value = json.loads(data, object_pairs_hook=pairs)
    require(canonical(value) == data, 'Noncanonical message')
    return value

def raw(value, length):
    require(type(value) is str and len(value) == length*2, 'Incorrect hex length')
    result = bytes.fromhex(value)
    require(result.hex() == value, 'Noncanonical hex')
    return result

def digest(value):
    return sha256(canonical(value)).hexdigest()

def identifier(public):
    require(type(public) is bytes and len(public) == PUBLIC_SIZE, 'Invalid ML-DSA public key')
    return sha256(b'SUMUWW-PQ-NODE-1\0' + public).hexdigest()

@dataclass(repr=False)
class Identity:
    signing: object = field(default_factory=MLDSA65PrivateKey.generate, repr=False)
    encryption: object = field(default_factory=MLKEM768PrivateKey.generate, repr=False)

    @property
    def public(self): return self.signing.public_key().public_bytes_raw()

    @property
    def node_id(self): return identifier(self.public)

    def signed(self, network, kind, body):
        raw(network, 32)
        require(type(kind) is str and 1 <= len(kind) <= 64, 'Invalid message domain')
        payload = {'suite': SUITE, 'network': network, 'kind': kind, 'node': self.node_id, 'body': body}
        signature = self.signing.sign(canonical(payload), SIGN_CONTEXT)
        return {'payload': payload, 'public': self.public.hex(), 'signature': signature.hex()}

    def contact(self, network):
        return self.signed(network, 'contact', {'kem': self.encryption.public_key().public_bytes_raw().hex()})

def verify(frame, network, kind, expected=None):
    require(type(frame) is dict and set(frame) == {'payload', 'public', 'signature'}, 'Envelope fields')
    p = frame['payload']
    require(type(p) is dict and set(p) == {'suite', 'network', 'kind', 'node', 'body'}, 'Payload fields')
    raw(network, 32)
    require(p['suite'] == SUITE and p['network'] == network and p['kind'] == kind, 'Wrong protocol, network or message domain')
    public = raw(frame['public'], PUBLIC_SIZE)
    require(p['node'] == identifier(public), 'Node key does not match identity')
    require(expected is None or p['node'] == expected, 'Unexpected peer identity')
    signature=raw(frame['signature'], SIGNATURE_SIZE);data=canonical(p)
    cache_key=sha256(public+signature+data).digest()
    with _verified_lock:cached=cache_key in _verified
    if not cached:
        MLDSA65PublicKey.from_public_bytes(public).verify(signature,data,SIGN_CONTEXT)
        with _verified_lock:
            _verified[cache_key]=True
            if len(_verified)>8192:_verified.popitem(last=False)
    return p['body']

def contact_key(contact, network):
    body = verify(contact, network, 'contact')
    require(type(body) is dict and set(body) == {'kem'}, 'Contact fields')
    return MLKEM768PublicKey.from_public_bytes(raw(body['kem'], 1184))

def _encryption_key(secret, header):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=sha256(canonical(header)).digest(),
                info=b'SUMUWW-PQ-LAB-1/sealed-message').derive(secret)

def seal(sender, recipient, network, body):
    key = contact_key(recipient, network)
    secret, kem = key.encapsulate()
    header = {'suite': SUITE, 'network': network, 'sender': sender.node_id,
              'recipient': recipient['payload']['node'], 'kem': kem.hex(),
              'nonce': secrets.token_bytes(12).hex(), 'id': secrets.token_hex(32)}
    ciphertext = AESGCM(_encryption_key(secret, header)).encrypt(raw(header['nonce'], 12), canonical(body), canonical(header))
    return sender.signed(network, 'sealed', {'header': header, 'ciphertext': ciphertext.hex()})

def unseal(recipient, frame, network, expected_sender):
    body = verify(frame, network, 'sealed', expected_sender)
    require(type(body) is dict and set(body) == {'header', 'ciphertext'}, 'Sealed message fields')
    h = body['header']
    require(type(h) is dict and set(h) == {'suite', 'network', 'sender', 'recipient', 'kem', 'nonce', 'id'}, 'Sealed header fields')
    require(h['suite'] == SUITE and h['network'] == network and h['sender'] == expected_sender and h['recipient'] == recipient.node_id, 'Sealed context mismatch')
    raw(h['id'], 32)
    require(type(body['ciphertext']) is str and 32 <= len(body['ciphertext']) <= 2*MAX_FRAME, 'Ciphertext size')
    ciphertext = raw(body['ciphertext'], len(body['ciphertext'])//2)
    secret = recipient.encryption.decapsulate(raw(h['kem'], 1088))
    return parse(AESGCM(_encryption_key(secret, h)).decrypt(raw(h['nonce'], 12), ciphertext, canonical(h)))
