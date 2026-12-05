"""PQ wallet-file/seed adapter for the existing desktop and Android wallet API."""
from dataclasses import dataclass,field
from hashlib import sha256
import secrets
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag
from sumuww.profiles import get_network
from sumuww.hd import entropy_to_mnemonic,mnemonic_to_entropy
from .backend import MLDSA65PrivateKey
from .wallet import script,encode_address
from .crypto import canonical,parse,raw,require

FORMAT='sumuww-pq-wallet'
SCHEME='SUMUWW-MLDSA65-HKDF-SHA512-1'
SEED_MARKER='[SUMUWW-PQ-1]'

def recovery_words(text):
    """A recovery marker prevents interpreting PQ entropy as a legacy wallet."""
    require(type(text) is str and len(text)<=1024,'Recovery phrase size')
    words=text.split()
    marked=bool(words and words[0]==SEED_MARKER)
    if marked:words=words[1:]
    require(len(words)==24,'Recovery requires exactly 24 words')
    return marked,' '.join(words)


@dataclass(frozen=True,repr=False)
class PQWalletKey:
    _entropy: bytes=field(repr=False)
    network: object=field(repr=False)
    is_hd: bool=True
    index: int=0
    change: bool=False
    _key: object=field(init=False,repr=False,compare=False)

    def __post_init__(self):
        object.__setattr__(self,'network',get_network(self.network))
        require(type(self._entropy) is bytes and len(self._entropy)==32,'PQ wallet seed size')
        require(type(self.is_hd) is bool and type(self.change) is bool and type(self.index) is int and 0<=self.index<2**31,'PQ wallet derivation')
        require(self.is_hd or (self.index==0 and not self.change),'Single-key wallet has no child keys')
        seed=self._entropy
        if self.is_hd:
            seed=HKDF(algorithm=hashes.SHA512(),length=32,salt=self.network.genesis.block_hash(),
                info=SCHEME.encode()+b'\0'+bytes([self.change])+self.index.to_bytes(4,'big')).derive(seed)
        object.__setattr__(self,'_key',MLDSA65PrivateKey.from_seed_bytes(seed))

    @property
    def key(self):return self._key
    @property
    def public(self):return self._key.public_key().public_bytes_raw()
    @property
    def pubkey(self):return self.public
    @property
    def script_pubkey(self):return script(self.public)
    @property
    def script(self):return self.script_pubkey
    @property
    def address(self):return encode_address(self.script,hrp=self.network.address_hrp)
    @property
    def wallet_version(self):return 3
    @property
    def derivation_path(self):return f'{SCHEME}/{int(self.change)}/{self.index}'
    def child(self,index,*,change=False):
        require(self.is_hd,'Single-key wallet has no derivation root')
        return type(self)(self._entropy,self.network,True,index,change)
    derive=child
    def __repr__(self):return f'PQWalletKey(address={self.address!r}, wallet_version=3)'


def create(path,password_raw,profile,*,hd=False,entropy=None):
    from sumuww.keystore import _derive_key,_publish_exclusively
    key=PQWalletKey(entropy if entropy is not None else secrets.token_bytes(32),profile,hd)
    header={'format':FORMAT,'version':3,'genesis':key.network.genesis.block_hash().hex(),
            'profile':key.network.profile_id,'hrp':key.network.address_hrp,'hd':hd,'scheme':SCHEME,
            'public':sha256(key.public).hexdigest(),'salt':secrets.token_hex(16),'nonce':secrets.token_hex(12),
            'kdf':'scrypt-131072-8-1'}
    encrypted=AESGCM(_derive_key(password_raw,raw(header['salt'],16))).encrypt(raw(header['nonce'],12),key._entropy,canonical(header))
    _publish_exclusively(path,canonical({'header':header,'ciphertext':encrypted.hex()}))
    return key


def unlock(data,password_raw,profile):
    from sumuww.keystore import _derive_key,WalletAuthenticationError,WalletFormatError
    try:
        require(len(data)<=4096,'PQ wallet file size');value=parse(data)
        require(type(value) is dict and set(value)=={'header','ciphertext'},'PQ wallet fields')
        h=value['header'];profile=get_network(profile)
        require(type(h) is dict and set(h)=={'format','version','genesis','profile','hrp','hd','scheme','public','salt','nonce','kdf'},'PQ wallet header')
        require(h['format']==FORMAT and type(h['version']) is int and h['version']==3 and
                h['genesis']==profile.genesis.block_hash().hex() and h['profile']==profile.profile_id and
                h['hrp']==profile.address_hrp and type(h['hd']) is bool and h['scheme']==SCHEME and
                h['kdf']=='scrypt-131072-8-1','PQ wallet identity or network')
        raw(h['public'],32)
        secret=AESGCM(_derive_key(password_raw,raw(h['salt'],16))).decrypt(raw(h['nonce'],12),raw(value['ciphertext'],48),canonical(h))
        key=PQWalletKey(secret,profile,h['hd'])
        require(sha256(key.public).hexdigest()==h['public'],'PQ wallet public commitment')
        return key
    except InvalidTag:raise WalletAuthenticationError('wallet password or encrypted contents do not match') from None
    except (TypeError,ValueError,KeyError):raise WalletFormatError('PQ wallet format or network is invalid') from None


def recognizes(data):
    # Format detection never decrypts, expands attacker parameters or changes a
    # legacy file. The strict parser above remains responsible for acceptance.
    import json
    try:
        value=json.loads(data)
        return type(value) is dict and type(value.get('header')) is dict and value['header'].get('format')==FORMAT
    except (ValueError,TypeError,RecursionError):return False
