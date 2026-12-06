"""Protect the node vault's wrapping key with the platform account keystore."""
from pathlib import Path
import os
import secrets
import sys
from hashlib import sha256
from sumuww.keystore import _publish_exclusively
from .crypto import canonical,parse,raw,require
from . import vault


def _windows(data,network,encrypt):
    import ctypes as c
    from ctypes import wintypes as w
    class Blob(c.Structure):_fields_=[('size',w.DWORD),('data',c.POINTER(c.c_ubyte))]
    def blob(value):
        buffer=(c.c_ubyte*len(value)).from_buffer_copy(value)
        return Blob(len(value),buffer),buffer
    source,source_buffer=blob(data);entropy,entropy_buffer=blob(b'SUMUWW-PQ-NODE-KEY-1\0'+raw(network,32));target=Blob()
    crypt=c.WinDLL('crypt32',use_last_error=True);kernel=c.WinDLL('kernel32',use_last_error=True)
    kernel.LocalFree.argtypes=[c.c_void_p];kernel.LocalFree.restype=c.c_void_p
    if encrypt:
        method=crypt.CryptProtectData
        method.argtypes=[c.POINTER(Blob),w.LPCWSTR,c.POINTER(Blob),c.c_void_p,c.c_void_p,w.DWORD,c.POINTER(Blob)]
        method.restype=w.BOOL
        ok=method(c.byref(source),'SUMUWW node key',c.byref(entropy),None,None,1,c.byref(target))
    else:
        method=crypt.CryptUnprotectData
        method.argtypes=[c.POINTER(Blob),c.c_void_p,c.POINTER(Blob),c.c_void_p,c.c_void_p,w.DWORD,c.POINTER(Blob)]
        method.restype=w.BOOL
        ok=method(c.byref(source),None,c.byref(entropy),None,None,1,c.byref(target))
    if not ok:raise OSError('The Windows account cannot unlock this node identity')
    try:return c.string_at(target.data,target.size)
    finally:
        if target.data:c.memset(target.data,0,target.size);kernel.LocalFree(target.data)
        c.memset(source_buffer,0,len(data))


def _android(data,network,encrypt):
    from java import jclass,jarray,jbyte
    KeyStore=jclass('java.security.KeyStore');Cipher=jclass('javax.crypto.Cipher')
    store=KeyStore.getInstance('AndroidKeyStore');store.load(None)
    alias='sumuww.pq.node.'+network
    if not store.containsAlias(alias):
        require(encrypt,'Android device key is missing; original identity is preserved')
        KeyGenerator=jclass('javax.crypto.KeyGenerator')
        Builder=jclass('android.security.keystore.KeyGenParameterSpec$Builder')
        generator=KeyGenerator.getInstance('AES','AndroidKeyStore')
        spec=Builder(alias,3).setKeySize(256).setBlockModes('GCM').setEncryptionPaddings('NoPadding').build()
        generator.init(spec);generator.generateKey()
    cipher=Cipher.getInstance('AES/GCM/NoPadding');key=store.getKey(alias,None)
    def java_bytes(value):return jarray(jbyte)([(b if b<128 else b-256) for b in value])
    if encrypt:
        cipher.init(Cipher.ENCRYPT_MODE,key)
        cipher.updateAAD(java_bytes(b'SUMUWW-PQ-NODE-KEY-1\0'+raw(network,32)))
        return bytes(cipher.getIV())+bytes(cipher.doFinal(java_bytes(data)))
    require(len(data)==60,'Android wrapped key size')
    spec=jclass('javax.crypto.spec.GCMParameterSpec')(128,java_bytes(data[:12]))
    cipher.init(Cipher.DECRYPT_MODE,key,spec)
    cipher.updateAAD(java_bytes(b'SUMUWW-PQ-NODE-KEY-1\0'+raw(network,32)))
    return bytes(cipher.doFinal(java_bytes(data[12:])))


def load_or_create(directory,network,*,password=None):
    raw(network,32);directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    identity_path=directory/'node-identity.pq'
    if password is None:password=os.environ.get('SUMUWW_NODE_PASSWORD')
    if password is not None:
        if identity_path.exists():return vault.load(identity_path,network,password=password)
        return vault.create(identity_path,network,password=password)
    if sys.platform=='win32':protect=_windows
    else:
        try:import java
        except ImportError:raise ValueError('This platform requires an explicit node-vault password') from None
        protect=_android
    master_path=directory/'node-key.protected'
    if master_path.exists():
        require(not master_path.is_symlink() and master_path.stat().st_size<=4096,'Protected-key file')
        wrapped=master_path.read_bytes();master=protect(wrapped,network,False)
    else:
        require(not identity_path.exists(),'Device key is missing; original node identity is preserved')
        master=secrets.token_bytes(32);_publish_exclusively(master_path,protect(master,network,True))
    require(len(master)==32,'Unwrapped device key size')
    if identity_path.exists():return vault.load(identity_path,network,master_key=master)
    return vault.create(identity_path,network,master_key=master)
