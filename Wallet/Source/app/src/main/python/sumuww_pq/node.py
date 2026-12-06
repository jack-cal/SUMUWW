"""Small lab peer using the actual SUMUWW block/UTXO engine."""
from contextlib import contextmanager

from sumuww.block import Block
from sumuww.chain import Chain
from sumuww.transaction import Transaction
from .crypto import require
from .evidence import SignLocks, make_link
from . import threshold
from . import agreement

@contextmanager
def worker(path, identity, network, beacon_roster=None):
    # The lab harness supplies a fixed roster. Network requests cannot choose
    # or replace it. Production discovery and PoW anchoring remain separate.
    approved = (threshold.context(network,'00'*32,'00'*32,beacon_roster)['members']
                if beacon_roster is not None else None)
    with Chain(path,network='pq-lab',full_verification=True) as chain:
        locks = SignLocks(str(path)+'.locks')
        try:
            threshold_store = agreement.AgreementStore(str(path)+'.threshold', identity)
        except BaseException:
            locks.close()
            raise
        def check_threshold_anchor(ctx, source=None):
            threshold.members(ctx)
            require(approved is not None and ctx['members'] == approved, 'Unapproved threshold roster')
            require(ctx['network'] == network, 'Threshold network mismatch')
            parent = bytes.fromhex(ctx['parent'])
            row = chain.connection.execute('SELECT height FROM blocks WHERE hash=?', (parent,)).fetchone()
            require(row is not None, 'Threshold parent has not been validated')
            require(ctx['slot'] == threshold.slot_for(network, row[0]+1, ctx['parent']), 'Threshold slot mismatch')
            if source is not None:
                known = chain.connection.execute('SELECT height,raw FROM blocks WHERE hash=?', (bytes.fromhex(source),)).fetchone()
                require(known is not None and known[0] == row[0]+1 and
                        Block.deserialize(known[1]).header.previous_hash == parent,
                        'Threshold source has not been validated')
        def handle(command):
            require(type(command) is dict and 'operation' in command, 'Missing operation')
            op = command['operation']
            if op == 'info':
                return {'height':chain.info()['height'],'tip':chain.tip_hash.hex(),
                        'utxo':chain.state_commitment()}
            if op == 'mine':
                count = command.get('count',1)
                require(type(count) is int and 1 <= count <= 100, 'Mining batch limit')
                return [b.serialize().hex() for b in chain.mine(bytes.fromhex(command['script']),count)]
            if op == 'blocks':
                require(type(command['blocks']) is list and len(command['blocks']) <= 100, 'Block batch limit')
                for data in command['blocks']:
                    chain.accept_block(Block.deserialize(bytes.fromhex(data)))
                return chain.info()['height']
            if op == 'submit':
                return chain.submit_transaction(Transaction.deserialize(bytes.fromhex(command['transaction']))).hex()
            if op == 'balance':
                return chain.balance(bytes.fromhex(command['script']))
            if op == 'link':
                # Only sign an actual parent/child pair already independently validated.
                parent,child = bytes.fromhex(command['parent']),bytes.fromhex(command['child'])
                rows = list(chain.connection.execute('SELECT height,raw FROM blocks WHERE hash IN (?,?)',(parent,child)))
                found = {Block.deserialize(raw).block_hash():(height,Block.deserialize(raw)) for height,raw in rows}
                require(parent in found and child in found, 'Missing validated blocks')
                require(found[child][1].header.previous_hash == parent and found[parent][0] == command['height'] and found[child][0] == command['height']+1, 'Wrong edge')
                return make_link(identity,locks,network,command['parent'],command['child'],command['height'])
            if op == 'threshold-deal':
                check_threshold_anchor(command['context'])
                return threshold_store.deal(command['context'])
            if op == 'threshold-status':
                check_threshold_anchor(command['context'])
                return threshold_store.status(command['context'])
            if op == 'threshold-propose':
                check_threshold_anchor(command['context'])
                return threshold_store.propose(command['context'],command['view'],command['manifest'],command.get('changes'))
            if op == 'threshold-prepare':
                check_threshold_anchor(command['context'])
                return threshold_store.prepare(command['context'],command['proposal'])
            if op == 'threshold-commit':
                check_threshold_anchor(command['context'])
                return threshold_store.commit(command['context'],command['manifest'],command['prepared'])
            if op == 'threshold-view-change':
                check_threshold_anchor(command['context'])
                return threshold_store.view_change(command['context'],command['view'])
            if op == 'threshold-open':
                cert = command['certificate']
                check_threshold_anchor(cert['context'], command['source'])
                return threshold_store.open(cert)
            if op == 'threshold-result':
                cert = command['certificate']
                check_threshold_anchor(cert['context'], command['source'])
                return agreement.result(cert, command['openings']).hex()
            raise ValueError('Unsupported lab operation')
        try: yield handle
        finally:
            threshold_store.close()
            locks.close()
