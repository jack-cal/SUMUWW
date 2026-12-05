"""Network-bound encrypted node identities; no implicit plaintext fallback."""
from pathlib import Path
import os
import secrets
import stat
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from sumuww.keystore import _publish_exclusively
from .backend import MLDSA65PrivateKey,MLKEM768PrivateKey
from .crypto import Identity,canonical,parse,raw,require

FORMAT='SUMUWW-PQ-IDENTITY-1'


def password_key(password,salt):
    require(type(password) is str and 12<=len(password)<=1024,'Identity password length')
    encoded=password.encode('utf-8');require(len(encoded)<=1024,'Identity password byte length')
    return Scrypt(salt=raw(salt,16),length=32,n=131072,r=8,p=1).derive(encoded)


def create(path,network,*,password=None,master_key=None):
    raw(network,32)
    require((password is None)!=(master_key is None),'Select password or protected system key')
    identity=Identity()
    header={'format':FORMAT,'network':network,'node':identity.node_id,
            'kdf':'scrypt-131072-8-1' if password is not None else 'protected-key',
            'salt':secrets.token_hex(16),'nonce':secrets.token_hex(12)}
    key=password_key(password,header['salt']) if password is not None else master_key
    require(type(key) is bytes and len(key)==32,'Protected system key size')
    secret=identity.signing.private_bytes_raw()+identity.encryption.private_bytes_raw()
    data=canonical({'header':header,'ciphertext':AESGCM(key).encrypt(raw(header['nonce'],12),secret,canonical(header)).hex()})
    _publish_exclusively(path,data)
    return identity


def load(path,network,*,password=None,master_key=None):
    raw(network,32)
    require((password is None)!=(master_key is None),'Select password or protected system key')
    path=Path(path);info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and not path.is_symlink() and info.st_size<=4096,'Identity must be a bounded regular file')
    require(not getattr(info,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',1024),'Identity reparse point refused')
    with path.open('rb') as source:data=source.read(4097)
    require(len(data)<=4096,'Identity file size')
    value=parse(data);require(type(value) is dict and set(value)=={'header','ciphertext'},'Identity fields')
    h=value['header'];require(type(h) is dict and set(h)=={'format','network','node','kdf','salt','nonce'},'Identity metadata')
    require(h['format']==FORMAT and h['network']==network,'Identity network mismatch')
    raw(h['node'],32);raw(h['salt'],16)
    if password is not None:
        require(h['kdf']=='scrypt-131072-8-1','Identity requires protected system key')
        key=password_key(password,h['salt'])
    else:
        require(h['kdf']=='protected-key' and type(master_key) is bytes and len(master_key)==32,'Identity requires its system key')
        key=master_key
    secret=AESGCM(key).decrypt(raw(h['nonce'],12),raw(value['ciphertext'],112),canonical(h))
    identity=Identity(MLDSA65PrivateKey.from_seed_bytes(secret[:32]),MLKEM768PrivateKey.from_seed_bytes(secret[32:]))
    require(identity.node_id==h['node'],'Identity public commitment mismatch')
    return identity
