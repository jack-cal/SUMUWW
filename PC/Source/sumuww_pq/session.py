"""Mutually authenticated ML-KEM sessions with ephemeral receiver keys.

Long-lived node keys authenticate the handshake, never derive traffic keys.
Both directions bind the transcript, direction and monotonically increasing
sequence. Failed authentication permanently closes the session. Secret-memory
erasure is subject to the Python runtime's limitations.
"""
import secrets
from hashlib import sha256
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .backend import MLKEM768PrivateKey, MLKEM768PublicKey
from .crypto import canonical, parse, digest, raw, require, verify, MAX_FRAME

DOMAIN='SUMUWW-PQ-SESSION-1'
MAX_RECORDS=1 << 20


class Session:
    def __init__(self, secret, transcript, initiator):
        material=HKDF(algorithm=hashes.SHA256(),length=64,
            salt=raw(transcript,32),info=DOMAIN.encode()).derive(secret)
        self.session_id=transcript
        self.outgoing=0 if initiator else 1
        keys=(material[:32],material[32:])
        self._send=AESGCM(keys[self.outgoing])
        self._receive=AESGCM(keys[1-self.outgoing])
        self.sent=self.received=0
        self.closed=False

    def close(self):
        self.closed=True
        self._send=self._receive=None

    def encrypt(self, body):
        require(not self.closed and self.sent<MAX_RECORDS,'Session is closed or exhausted')
        data=canonical(body)
        require(len(data)<=MAX_FRAME//2-256,'Session plaintext size')
        header={'session':self.session_id,'direction':self.outgoing,'sequence':self.sent}
        nonce=self.outgoing.to_bytes(4,'big')+self.sent.to_bytes(8,'big')
        result={**header,'ciphertext':self._send.encrypt(nonce,data,canonical(header)).hex()}
        self.sent+=1
        return result

    def decrypt(self, frame):
        try:
            require(not self.closed and self.received<MAX_RECORDS,'Session is closed or exhausted')
            require(type(frame) is dict and set(frame)=={'session','direction','sequence','ciphertext'},'Record fields')
            header={k:frame[k] for k in ('session','direction','sequence')}
            require(header=={'session':self.session_id,'direction':1-self.outgoing,'sequence':self.received},'Record sequence or direction')
            require(type(frame['ciphertext']) is str and 32<=len(frame['ciphertext'])<=MAX_FRAME-256,'Record ciphertext size')
            ct=raw(frame['ciphertext'],len(frame['ciphertext'])//2)
            nonce=(1-self.outgoing).to_bytes(4,'big')+self.received.to_bytes(8,'big')
            body=parse(self._receive.decrypt(nonce,ct,canonical(header)))
            self.received+=1
            return body
        except BaseException:
            self.close()
            raise


class Offer:
    """One-use ephemeral key. A failed/repeated finish cannot reuse it."""
    def __init__(self, identity, network):
        self.network=network
        self._key=MLKEM768PrivateKey.generate()
        self.frame=identity.signed(network,'session-offer',{
            'protocol':DOMAIN,'nonce':secrets.token_hex(32),
            'kem':self._key.public_key().public_bytes_raw().hex()})

    def finish(self, reply, expected_peer=None):
        key,self._key=self._key,None
        require(key is not None,'Handshake already consumed')
        body=verify(reply,self.network,'session-accept',expected_peer)
        require(type(body) is dict and set(body)=={'protocol','offer','nonce','kem'}
            and body['protocol']==DOMAIN and body['offer']==digest(self.frame),'Handshake transcript')
        raw(body['nonce'],32)
        secret=key.decapsulate(raw(body['kem'],1088))
        return Session(secret,digest([self.frame,reply]),False)


def accept(identity, network, offer, expected_peer):
    body=verify(offer,network,'session-offer',expected_peer)
    require(type(body) is dict and set(body)=={'protocol','nonce','kem'}
        and body['protocol']==DOMAIN,'Handshake offer fields')
    raw(body['nonce'],32)
    key=MLKEM768PublicKey.from_public_bytes(raw(body['kem'],1184))
    secret,ct=key.encapsulate()
    reply=identity.signed(network,'session-accept',{
        'protocol':DOMAIN,'offer':digest(offer),'nonce':secrets.token_hex(32),'kem':ct.hex()})
    return reply,Session(secret,digest([offer,reply]),True)
