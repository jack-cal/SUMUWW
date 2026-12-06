"""ML-DSA wallet, domain-separated witness signing and exact signed quotes."""
from dataclasses import dataclass, field, replace
from hashlib import sha256
import secrets

from .backend import MLDSA65PrivateKey, MLDSA65PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from sumuww.transaction import Transaction, TxInput, TxOutput
from sumuww.address import _convert_bits, _polymod, _hrp_values, _CHARSET, _VALUES
from .crypto import canonical, parse, require, raw, PUBLIC_SIZE, SIGNATURE_SIZE

PREFIX = b'\x52\x20'  # Lab-only witness version 2, 32-byte key commitment.
TX_CONTEXT = b'SUMUWW-PQ-LAB-1/transaction'
ADDRESS_HRP = 'smwpq'

def script(public):
    require(type(public) is bytes and len(public) == PUBLIC_SIZE, 'Invalid ML-DSA public key')
    return PREFIX + sha256(b'SUMUWW-PQ-WALLET-1\0' + public).digest()

def is_pq(output): return len(output) == 34 and output[:2] == PREFIX

def encode_address(output,*,hrp=ADDRESS_HRP):
    require(len(output)==34 and output[:2] in (PREFIX,b'\x53\x20'), 'Expected PQ output')
    require(type(hrp) is str and 1<=len(hrp)<=30 and hrp==hrp.lower() and all(33<=ord(c)<=126 for c in hrp),'Address prefix')
    data = [output[0]-0x50] + _convert_bits(output[2:], 8, 5, pad=True)
    rem = _polymod(_hrp_values(hrp) + data + [0]*6) ^ 0x2bc830a3
    return hrp + '1' + ''.join(_CHARSET[x] for x in data + [(rem >> (5*i)) & 31 for i in range(5,-1,-1)])

def decode_address(text,*,hrp=ADDRESS_HRP):
    require(type(text) is str and len(text) <= 90 and (text == text.lower() or text == text.upper()), 'Invalid address case or length')
    actual, sep, tail = text.lower().rpartition('1')
    require(sep and actual == hrp and len(tail) == 59, 'Wrong lab address prefix or size')
    try: values = [_VALUES[c] for c in tail]
    except KeyError as error: raise ValueError('Invalid address character') from error
    require(_polymod(_hrp_values(hrp) + values) == 0x2bc830a3 and values[0] in (2,3), 'Invalid Bech32m checksum or witness version')
    result = bytes([0x50+values[0],32]) + bytes(_convert_bits(values[1:-6], 5, 8, pad=False))
    require(len(result)==34, 'Wrong address program size')
    return result

@dataclass(repr=False)
class Wallet:
    key: object = field(default_factory=MLDSA65PrivateKey.generate, repr=False)

    @property
    def public(self): return self.key.public_key().public_bytes_raw()
    @property
    def script(self): return script(self.public)
    @property
    def address(self): return encode_address(self.script)

    def backup(self, password):
        require(type(password) is str and len(password) >= 10, 'Use at least ten password characters')
        header = {'format': 'SUMUWW-PQ-wallet-1', 'kdf': 'scrypt-32768-8-1',
                  'salt': secrets.token_hex(16), 'nonce': secrets.token_hex(12), 'address': self.address}
        key = Scrypt(salt=raw(header['salt'],16), length=32, n=32768, r=8, p=1).derive(password.encode())
        encrypted = AESGCM(key).encrypt(raw(header['nonce'],12), self.key.private_bytes_raw(), canonical(header))
        return canonical({'header': header, 'ciphertext': encrypted.hex()})

    @classmethod
    def restore(cls, data, password):
        require(type(data) is bytes and len(data) <= 4096, 'Backup size')
        envelope = parse(data)
        require(type(envelope) is dict and set(envelope) == {'header','ciphertext'}, 'Backup fields')
        h = envelope['header']
        require(type(h) is dict and set(h) == {'format','kdf','salt','nonce','address'}, 'Backup header')
        require(h['format'] == 'SUMUWW-PQ-wallet-1' and h['kdf'] == 'scrypt-32768-8-1', 'Unsupported backup format')
        key = Scrypt(salt=raw(h['salt'],16), length=32, n=32768, r=8, p=1).derive(password.encode())
        seed = AESGCM(key).decrypt(raw(h['nonce'],12), raw(envelope['ciphertext'],48), canonical(h))
        wallet = cls(MLDSA65PrivateKey.from_seed_bytes(seed))
        require(wallet.address == h['address'], 'Backup public key mismatch')
        return wallet

def signing_message(tx, index, spent_outputs, network):
    raw(network,32)
    require(type(index) is int and 0 <= index < len(tx.inputs), 'Input index')
    require(len(spent_outputs) == len(tx.inputs), 'Every previous output is required')
    require(all(not item.script_sig for item in tx.inputs), 'Native witness scriptSig must be empty')
    # Bind ALL input amounts/scripts and outputs, not just the current input.
    return canonical({'network': network, 'version': 1, 'input': index, 'hashType': 1,
                      'transaction': tx.serialize(False).hex(),
                      'spent': [output.serialize().hex() for output in spent_outputs]})

def sign_input(tx, index, spent_outputs, wallet, network):
    require(spent_outputs[index].script_pubkey == wallet.script, 'Wallet does not own input')
    signature = wallet.key.sign(signing_message(tx,index,spent_outputs,network),TX_CONTEXT) + b'\x01'
    inputs = list(tx.inputs)
    inputs[index] = replace(inputs[index], witness=(signature, wallet.public))
    return replace(tx, inputs=tuple(inputs))

def verify_input(tx, index, spent_outputs, network):
    witness = tx.inputs[index].witness
    require(len(witness) == 2 and len(witness[0]) == SIGNATURE_SIZE+1 and witness[0][-1] == 1, 'PQ witness signature size or hash type')
    signature, public = witness
    require(spent_outputs[index].script_pubkey == script(public), 'PQ key commitment mismatch')
    MLDSA65PublicKey.from_public_bytes(public).verify(signature[:-1], signing_message(tx,index,spent_outputs,network),TX_CONTEXT)
    return True

def quoted_vsize(tx):
    inputs = tuple(replace(item, witness=(bytes(SIGNATURE_SIZE)+b'\x01',bytes(PUBLIC_SIZE))) for item in tx.inputs)
    return (replace(tx,inputs=inputs).weight()+3)//4

@dataclass(frozen=True)
class Quote:
    transaction: Transaction
    spent: tuple
    fee: int
    vsize: int
    network: str

    def sign(self, wallets):
        require(len(wallets) == len(self.spent), 'Missing signing wallet')
        tx = self.transaction
        for index,wallet in enumerate(wallets):
            tx = sign_input(tx,index,self.spent,wallet,self.network)
        require(tx.serialize(False) == self.transaction.serialize(False), 'Confirmation template changed')
        require((tx.weight()+3)//4 == self.vsize, 'Signed size differs from confirmed quote')
        return tx

def quote(points, outputs, change_script, rate, network):
    """points: ordered (txid, index, TxOutput). Rate is integer atoms/vbyte."""
    require(type(rate) is int and 1 <= rate <= 1_000_000, 'Invalid fee rate')
    require(points and outputs and all(is_pq(p[2].script_pubkey) for p in points), 'PQ inputs required')
    require(is_pq(change_script), 'PQ change address required')
    require(len({(p[0],p[1]) for p in points}) == len(points), 'Duplicate input')
    require(all(is_pq(o.script_pubkey) and o.value > 0 for o in outputs), 'PQ recipient output required')
    tx = Transaction(3,tuple(TxInput(p[0],p[1]) for p in points),tuple(outputs))
    remaining = sum(p[2].value for p in points)-sum(o.value for o in outputs)
    base_fee = quoted_vsize(tx)*rate
    require(remaining >= base_fee, 'Insufficient funds including fee')
    with_change = replace(tx,outputs=tx.outputs+(TxOutput(0,change_script),))
    change = remaining-quoted_vsize(with_change)*rate
    if change > 0:
        tx = replace(with_change,outputs=tx.outputs+(TxOutput(change,change_script),))
    fee = sum(p[2].value for p in points)-sum(o.value for o in tx.outputs)
    return Quote(tx,tuple(p[2] for p in points),fee,quoted_vsize(tx),network)
