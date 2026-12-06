"""Dedicated encrypted trade keys; existing wallet files are never modified."""
import base64, hashlib, hmac, secrets, threading
from pathlib import Path
from coincurve import PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from ..vault import _key, _unb64, _read, _write_new, _json
from ..orders import canonical
from sumuww.wallet import RegtestKey
from sumuww.address import encode_address, _bech32_encode, _convert_bits
from .pq_settlement import MarketKey

COINS=('SMW','BTC')
# Accept the previous encrypted format without discarding its inactive keys.
LEGACY_COIN_SETS=({'SMW','BTC','XRP'},{'SMW','BTC','ETH','BNB','XRP'})

class TradeVault:
    def __init__(self,path,network='mainnet'):
        self.path=Path(path);self.network=network;self.mutex=threading.RLock();self.payload=None
        self.use_pq = lambda: self.network == 'mainnet'
        self.pending_upgrade = None

    def _decode(self,raw,password):
        e=_json(raw)
        if set(e)!={'format','network','salt','nonce','ciphertext'} or e['format'] not in ('sumuww-trade-vault-v2','sumuww-trade-vault-v3') or e['network']!=self.network:
            raise ValueError('Wrong encrypted trading wallet or network.')
        key=_key(password,_unb64(e['salt'],16));aad=canonical({k:v for k,v in e.items() if k!='ciphertext'})
        try:p=_json(AESGCM(key).decrypt(_unb64(e['nonce'],12),_unb64(e['ciphertext']),aad))
        except Exception:raise ValueError('Incorrect password or damaged wallet.') from None
        if not isinstance(p,dict):raise ValueError('Invalid trading keys.')
        fields=set(p)
        if e['format']=='sumuww-trade-vault-v3':
            if 'SMW_PQ' not in fields or len(bytes.fromhex(p['SMW_PQ']))!=32:raise ValueError('Invalid SMW key.')
            fields.remove('SMW_PQ')
        if fields not in (set(COINS),*LEGACY_COIN_SETS):raise ValueError('Invalid trading keys.')
        for coin in fields-{'XRP'}:PrivateKey(bytes.fromhex(p[coin]))
        # Retired seeds remain opaque encrypted backup data, never signing keys.
        if 'XRP' in p and (not isinstance(p['XRP'],str) or not 1<=len(p['XRP'])<=128):raise ValueError('Invalid legacy key record.')
        return p

    def _encrypt(self,payload,password):
        e={'format':'sumuww-trade-vault-v3','network':self.network,'salt':base64.b64encode(secrets.token_bytes(16)).decode(),'nonce':base64.b64encode(secrets.token_bytes(12)).decode()}
        key=_key(password,_unb64(e['salt'],16))
        e['ciphertext']=base64.b64encode(AESGCM(key).encrypt(_unb64(e['nonce']),canonical(payload),canonical(e))).decode()
        raw=canonical(e)
        if self._decode(raw,password)!=payload:raise ValueError('Unable to verify encrypted wallet.')
        return raw

    def create(self,password):
        with self.mutex:
            if self.path.exists():raise ValueError('Trading wallet already exists.')
            payload={c:PrivateKey().secret.hex() for c in COINS}
            payload['SMW_PQ']=secrets.token_hex(32)
            _write_new(self.path,self._encrypt(payload,password))
            self.payload=payload;return self.state()

    def unlock(self,password):
        with self.mutex:
            self.lock();self.payload=self._decode(_read(self.path),password)
            if 'SMW_PQ' not in self.payload:
                updated=dict(self.payload,SMW_PQ=secrets.token_hex(32))
                self.pending_upgrade=(updated,self._encrypt(updated,password))
            return self.state()

    def lock(self):
        with self.mutex:self.payload=None;self.pending_upgrade=None

    def key(self,coin,pq=None):
        with self.mutex:
            if self.payload is None:raise ValueError('Unlock the trading wallet first.')
            if coin not in COINS:raise ValueError('Unsupported coin.')
            legacy=RegtestKey.from_int(int(self.payload[coin],16))
            if coin=='SMW' and (self.use_pq() if pq is None else pq):
                if 'SMW_PQ' not in self.payload:
                    raise ValueError('Save an encrypted trading wallet backup to enable the new SMW address.')
                return MarketKey(bytes.fromhex(self.payload['SMW_PQ']),legacy)
            return legacy

    def public(self,coin,pq=None):
        key=self.key(coin,pq)
        if coin=='SMW':
            value={'address':encode_address(key.script_pubkey,network='dora' if self.network=='mainnet' else 'regtest'),'pubkey':key.pubkey.hex()}
            if isinstance(key,MarketKey):value['type']='ml-dsa-65'
            return value
        if coin=='BTC':return {'address':_bech32_encode('bc' if self.network=='mainnet' else 'bcrt',[0]+_convert_bits(key.script_pubkey[2:],8,5,pad=True)),'pubkey':key.pubkey.hex()}

    def secret(self,session,pq=None):
        with self.mutex:
            self.key('SMW',False)
            field='SMW_PQ' if (self.use_pq() if pq is None else pq) else 'SMW'
            return hmac.new(bytes.fromhex(self.payload[field]),b'SUMUWW atomic swap v2\0'+bytes.fromhex(session),hashlib.sha256).digest()

    def state(self):
        with self.mutex:
            coins=COINS if self.payload is not None else ()
            if self.payload is not None and (self.use_pq() is None or self.use_pq() and self.pending_upgrade):coins=('BTC',)
            return {'exists':self.path.exists(),'locked':self.payload is None,'network':self.network,
                    'pq_backup_needed':bool(self.use_pq() and self.pending_upgrade),
                    'addresses':{c:self.public(c)['address'] for c in coins}}

    def seal(self,context,value):
        with self.mutex:
            self.key('SMW',False)
            field='SMW_PQ' if 'SMW_PQ' in self.payload else 'SMW'
            key=hmac.new(bytes.fromhex(self.payload[field]),b'SUMUWW private journal v2',hashlib.sha256).digest()
            nonce=secrets.token_bytes(12)
            return ('pq1.' if field=='SMW_PQ' else '')+base64.b64encode(nonce+AESGCM(key).encrypt(nonce,canonical(value),context.encode())).decode()

    def unseal(self,context,value):
        with self.mutex:
            self.key('SMW',False)
            field='SMW_PQ' if value.startswith('pq1.') else 'SMW'
            value=value.removeprefix('pq1.')
            key=hmac.new(bytes.fromhex(self.payload[field]),b'SUMUWW private journal v2',hashlib.sha256).digest()
            raw=base64.b64decode(value,validate=True)
            return _json(AESGCM(key).decrypt(raw[:12],raw[12:],context.encode()))

    def backup_bytes(self):
        return self.pending_upgrade[1] if self.pending_upgrade else _read(self.path)

    def finish_backup(self):
        if self.pending_upgrade:
            payload,raw=self.pending_upgrade
            target=self.path.with_name('.'+secrets.token_hex(12)+'.upgrade')
            _write_new(target,raw)
            try:target.replace(self.path)
            finally:target.unlink(missing_ok=True)
            self.payload=payload;self.pending_upgrade=None

    def backup(self,destination):
        with self.mutex:
            if Path(destination).resolve()==self.path.resolve():raise ValueError('Choose another backup path.')
            _write_new(destination,self.backup_bytes());self.finish_backup();return {'encrypted_backup':True}

    def restore(self,source,password):
        with self.mutex:
            if self.path.exists():raise ValueError('Restore only into a new trading-wallet directory.')
            raw=_read(source);self._decode(raw,password);_write_new(self.path,raw)
            return self.unlock(password)
