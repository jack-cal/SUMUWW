"""SMW market keys and contract witnesses for a node with an active PQ schedule."""
from dataclasses import dataclass

from sumuww_pq import contracts
from sumuww_pq.backend import MLDSA65PrivateKey, MLDSA65PublicKey
from sumuww_pq.crypto import PUBLIC_SIZE, SIGNATURE_SIZE, canonical, parse
from sumuww_pq.wallet import Wallet, script, sign_input
from sumuww.wallet import sign_p2wpkh
from sumuww.transaction import TxOutput

OFFER_CONTEXT = b'SUMUWW-market-key-ownership-v1'


class MarketKey(Wallet):
    def __init__(self, seed, legacy):
        super().__init__(MLDSA65PrivateKey.from_seed_bytes(seed))
        self.legacy = legacy

    @property
    def pubkey(self):
        return self.public

    @property
    def script_pubkey(self):
        return self.script

    def sign_digest(self, digest):
        return self.key.sign(digest, OFFER_CONTEXT)


def pq_offer(key):
    return key.get('type') == 'ml-dsa-65'


def check_offer(key, proof, digest):
    public = bytes.fromhex(key['pubkey'])
    MLDSA65PublicKey.from_public_bytes(public).verify(bytes.fromhex(proof), digest, OFFER_CONTEXT)
    return script(public)


@dataclass
class MarketContract:
    template: dict

    @property
    def refund_height(self):
        return self.template['height']

    @property
    def script_pubkey(self):
        return contracts.script(self.template)

    def witness(self, refund):
        auth = {'branch': 'refund' if refund else 'claim', 'secret': '' if refund else '00' * 32,
                'signatures': [{'key': 0, 'signature': '00' * SIGNATURE_SIZE}]}
        return canonical(self.template), canonical(auth)

    def sign(self, tx, spent, network, key, secret):
        return contracts.sign(tx, 0, spent, network, self.template, [key],
                              branch='refund' if secret is None else 'claim', secret=secret or b'')

    def observe(self, tx, index, spent, network):
        contracts.verify_input(tx, index, spent, network)
        auth = parse(tx.inputs[index].witness[1])
        return auth['secret'] if auth['branch'] == 'claim' else None


def input_witness(coin, key):
    if isinstance(key, MarketKey):
        if coin['script'] == key.script.hex():
            return bytes(SIGNATURE_SIZE + 1), bytes(PUBLIC_SIZE)
        key = key.legacy
    return bytes(73), key.pubkey


def previous_outputs(coins):
    return [TxOutput(c['value'], bytes.fromhex(c['script'])) for c in coins]


def sign_funding(tx, start, previous, key, network):
    for index in range(start, len(tx.inputs)):
        if isinstance(key, MarketKey) and previous[index].script_pubkey == key.script:
            tx = sign_input(tx, index, previous, key, network)
        else:
            owner = key.legacy if isinstance(key, MarketKey) else key
            tx = sign_p2wpkh(tx, index, previous[index], owner)
    return tx
