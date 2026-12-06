"""Portable FIPS 203/204 backend for the desktop and Android runtimes."""
import ctypes as C
import os
import sys
from pathlib import Path
import secrets
import threading

from cryptography.exceptions import InvalidSignature

_library = None
_lock = threading.Lock()


def library():
    global _library
    if _library is not None:
        return _library
    with _lock:
        if _library is not None:
            return _library
        explicit = os.environ.get('SUMUWW_PQ_NATIVE_LIBRARY')
        filename = 'sumuww_pq.dll' if os.name == 'nt' else 'libsumuww_pq.dylib' if sys.platform=='darwin' else 'libsumuww_pq.so'
        candidates = ([explicit] if explicit else
            [str(Path(__file__).parent / filename), str(Path(__file__).parents[1] / 'native' / filename), filename])
        loaded = None
        for path in candidates:
            try:
                loaded = C.CDLL(path)
                break
            except OSError:
                if explicit:
                    raise
        if loaded is None:
            raise RuntimeError('The SUMUWW post-quantum native library is not installed')
        loaded.smw_pq_abi.argtypes = []
        loaded.smw_pq_abi.restype = C.c_int
        if loaded.smw_pq_abi() != 1:
            raise RuntimeError('Unsupported SUMUWW post-quantum library ABI')
        for name, pairs in {'smw_dsa_public': 2, 'smw_dsa_sign': 5, 'smw_dsa_verify': 4,
                            'smw_kem_public': 2, 'smw_kem_enc': 4, 'smw_kem_dec': 3}.items():
            function = getattr(loaded, name)
            function.argtypes = [arg for _ in range(pairs) for arg in (C.c_void_p, C.c_size_t)]
            function.restype = C.c_int
        _library = loaded
        return loaded


def _bytes(value, size=None):
    if type(value) is not bytes or (size is not None and len(value) != size):
        raise ValueError('Invalid post-quantum key or message size')
    return value


def _call(name, values, output_sizes=()):
    inputs = [C.create_string_buffer(value, len(value)) for value in values]
    outputs = [C.create_string_buffer(size) for size in output_sizes]
    buffers = inputs + outputs
    args = [item for buffer in buffers for item in (buffer, len(buffer))]
    try:
        code = getattr(library(), name)(*args)
        if code:
            if name == 'smw_dsa_verify':
                raise InvalidSignature
            raise ValueError('Post-quantum native operation failed: ' + str(code))
        return tuple(buffer.raw for buffer in outputs)
    finally:
        for buffer in buffers:
            C.memset(C.addressof(buffer), 0, len(buffer))


class MLDSA65PublicKey:
    def __init__(self, public):
        self._public = _bytes(public, 1952)

    @classmethod
    def from_public_bytes(cls, public):
        return cls(public)

    def public_bytes_raw(self):
        return self._public

    def verify(self, signature, data, context=b''):
        if len(_bytes(context)) > 255:
            raise ValueError('ML-DSA context exceeds 255 bytes')
        _call('smw_dsa_verify', [self._public, _bytes(signature, 3309), _bytes(data), context])


class MLDSA65PrivateKey:
    def __init__(self, seed):
        self._seed = _bytes(seed, 32)
        self._public = None

    @classmethod
    def generate(cls):
        return cls(secrets.token_bytes(32))

    @classmethod
    def from_seed_bytes(cls, seed):
        return cls(seed)

    def private_bytes_raw(self):
        return self._seed

    def public_key(self):
        if self._public is None:
            self._public = MLDSA65PublicKey(_call('smw_dsa_public', [self._seed], [1952])[0])
        return self._public

    def sign(self, data, context=b''):
        if len(_bytes(context)) > 255:
            raise ValueError('ML-DSA context exceeds 255 bytes')
        return _call('smw_dsa_sign', [self._seed, _bytes(data), context, secrets.token_bytes(32)], [3309])[0]


class MLKEM768PublicKey:
    def __init__(self, public):
        self._public = _bytes(public, 1184)

    @classmethod
    def from_public_bytes(cls, public):
        return cls(public)

    def public_bytes_raw(self):
        return self._public

    def encapsulate(self):
        ct, secret = _call('smw_kem_enc', [self._public, secrets.token_bytes(32)], [1088, 32])
        return secret, ct


class MLKEM768PrivateKey:
    def __init__(self, seed):
        self._seed = _bytes(seed, 64)
        self._public = None

    @classmethod
    def generate(cls):
        return cls(secrets.token_bytes(64))

    @classmethod
    def from_seed_bytes(cls, seed):
        return cls(seed)

    def private_bytes_raw(self):
        return self._seed

    def public_key(self):
        if self._public is None:
            self._public = MLKEM768PublicKey(_call('smw_kem_public', [self._seed], [1184])[0])
        return self._public

    def decapsulate(self, ciphertext):
        return _call('smw_kem_dec', [self._seed, _bytes(ciphertext, 1088)], [32])[0]
