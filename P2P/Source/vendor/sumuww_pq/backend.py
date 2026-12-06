"""Same standardized algorithms on OpenSSL and the portable native backend."""
import os

choice = os.environ.get('SUMUWW_PQ_BACKEND', 'auto')
if choice not in ('auto', 'openssl', 'native'):
    raise RuntimeError('Unknown post-quantum backend')
if choice != 'native':
    try:
        from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey, MLDSA65PublicKey
        from cryptography.hazmat.primitives.asymmetric.mlkem import MLKEM768PrivateKey, MLKEM768PublicKey
        NAME = 'openssl'
    except ImportError:
        if choice == 'openssl':
            raise
        choice = 'native'
if choice == 'native':
    from .native_backend import MLDSA65PrivateKey, MLDSA65PublicKey, MLKEM768PrivateKey, MLKEM768PublicKey
    NAME = 'native'
