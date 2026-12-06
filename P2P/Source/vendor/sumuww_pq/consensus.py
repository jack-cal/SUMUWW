"""Height-dependent transaction and reward output rules."""
from cryptography.exceptions import InvalidSignature
from sumuww.errors import InvalidTransaction
from .wallet import is_pq, verify_input
from . import contracts

ACTIVATION = 101
PQ_OUTPUTS_ONLY = 111

class Policy:
    def __init__(self,network=None,activation=ACTIVATION,outputs_only=PQ_OUTPUTS_ONLY):
        from sumuww.profiles import PQ_LAB
        profile=network or PQ_LAB
        self.network=profile.genesis.block_hash().hex()
        self.wallet_only=profile.name=='dora'
        self.activation=activation;self.outputs_only=outputs_only

    def active_at(self, height):
        return self.activation is None or height >= self.activation

    def check_outputs(self, outputs, height):
        if self.active_at(height) and self.outputs_only is None:
            return
        for output in outputs:
            pq = is_pq(output.script_pubkey) or (not self.wallet_only and contracts.is_contract(output.script_pubkey))
            if pq and not self.active_at(height):
                raise InvalidTransaction('PQ outputs are not active at this height')
            if self.outputs_only is not None and height >= self.outputs_only and not pq:
                if output.value == 0 and output.script_pubkey.startswith(b'\x6a'):
                    continue
                raise InvalidTransaction('New spendable outputs must use PQ keys')

    def authorize(self, transaction, index, coins, height):
        contract=not self.wallet_only and contracts.is_contract(coins[index].output.script_pubkey)
        if not is_pq(coins[index].output.script_pubkey) and not contract:
            # Keep pre-upgrade coins spendable using their original authorization.
            # After height 111, spending migrates them to PQ outputs. They are NOT
            # claimed quantum-safe until that migration is confirmed.
            return False
        if not self.active_at(height):
            raise InvalidTransaction('PQ spending not active')
        try:
            verifier=contracts.verify_input if contract else verify_input
            return verifier(transaction,index,tuple(c.output for c in coins),self.network)
        except (ValueError,TypeError,IndexError,KeyError,InvalidSignature) as error:
            raise InvalidTransaction('Invalid PQ spending signature') from error
