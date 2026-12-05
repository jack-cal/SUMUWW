"""Explicit, network-bound schedules for isolated upgrade tests."""
from dataclasses import dataclass
from .crypto import canonical,parse,require

WALLET_UPGRADE_FORMAT = 'SUMUWW-PQ-WALLET-UPGRADE-1'

@dataclass(frozen=True)
class Upgrade:
    network: str
    genesis: str
    activation: int
    outputs_only: int

    def validate(self,profile):
        require(self.network==profile.name and self.genesis==profile.genesis.block_hash().hex(),'PQ upgrade network mismatch')
        require(type(self.activation) is int and type(self.outputs_only) is int
                and 1<=self.activation<=self.outputs_only<2**31,'PQ upgrade activation range')
        require(profile.name!='dora','Public wallet signatures do not use a local activation schedule')
        return self

    def record(self):
        return {'format':WALLET_UPGRADE_FORMAT,'network':self.network,'genesis':self.genesis,
                'activation':self.activation,'outputs_only':self.outputs_only}

    @classmethod
    def load(cls,path,profile):
        from pathlib import Path
        import json
        file=Path(path)
        require(not file.is_symlink() and file.stat().st_size<=4096,'PQ upgrade file')
        def pairs(items):
            result={}
            for key,value in items:
                require(key not in result,'Duplicate PQ upgrade field')
                result[key]=value
            return result
        def invalid(value):raise ValueError('Invalid PQ upgrade number')
        value=json.loads(file.read_text(encoding='utf-8'),object_pairs_hook=pairs,parse_constant=invalid)
        require(type(value) is dict and set(value)=={'format','network','genesis','activation','outputs_only'}
                and value['format']==WALLET_UPGRADE_FORMAT,'PQ upgrade fields')
        return cls(*(value[k] for k in ('network','genesis','activation','outputs_only'))).validate(profile)

    def persist(self,chain):
        c=chain.connection;value=canonical(self.record())
        c.execute('SAVEPOINT pq_transaction_setup')
        try:
            c.execute('CREATE TABLE IF NOT EXISTS pq_transaction_config (one INTEGER PRIMARY KEY CHECK(one=1), config BLOB NOT NULL)')
            old=c.execute('SELECT config FROM pq_transaction_config WHERE one=1').fetchone()
            if old is None:
                require(not c.execute('SELECT 1 FROM blocks WHERE height>=? LIMIT 1',(self.activation,)).fetchone(),
                        'Preserve existing post-activation history; the schedule cannot reinterpret accepted blocks')
                c.execute('INSERT INTO pq_transaction_config VALUES (1,?)',(value,))
            else:require(old[0]==value,'PQ upgrade schedule differs from the persisted rules')
            c.execute('RELEASE pq_transaction_setup')
        except BaseException:
            c.execute('ROLLBACK TO pq_transaction_setup');c.execute('RELEASE pq_transaction_setup');raise
