"""Mine, migrate, send and reconstruct randomness on four loopback PQ peers."""
from contextlib import ExitStack
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import tempfile
import time

from sumuww.block import Block
from sumuww.profiles import PQ_LAB
from sumuww.transaction import Transaction,TxInput,TxOutput
from sumuww.wallet import RegtestKey,sign_p2wpkh
from . import __version__
from .crypto import Identity, require, canonical
from .wallet import Wallet, quote
from .transport import PeerServer, request
from .node import worker
from .evidence import event_selected,sample,pack_link,verify_link
from . import threshold
from . import agreement
from . import threshold_runtime

def run():
    start = time.perf_counter()
    network = PQ_LAB.genesis.block_hash().hex()
    identities = sorted([Identity() for _ in range(4)],key=lambda i:i.node_id)
    contacts = [i.contact(network) for i in identities]
    client = Identity()
    alice,bob = Wallet(),Wallet()
    legacy = RegtestKey.from_int(1234567)  # Public fixture for valueless lab coins only.
    with tempfile.TemporaryDirectory(prefix='sumuww-pq-lab-') as directory, ExitStack() as stack:
        peers = []
        for index,identity in enumerate(identities):
            path = Path(directory)/f'node{index}.sqlite'
            def factory(path=path,identity=identity): return worker(path,identity,network,contacts)
            peer = PeerServer(identity,network,[client.contact(network)],factory)
            stack.callback(peer.close)
            peers.append(peer)
        def call(index,operation,**fields):
            return request(client,contacts[index],network,peers[index].address,{'operation':operation,**fields})
        def propagate(blocks,source=0):
            for index in range(4):
                if index != source: call(index,'blocks',blocks=blocks)
        blocks = call(0,'mine',script=legacy.script_pubkey.hex(),count=100)
        propagate(blocks)
        anchor = Block.deserialize(bytes.fromhex(blocks[-1])).block_hash().hex()
        ctx = threshold.context(network,threshold.slot_for(network,101,anchor),anchor,contacts)
        proposer = [i.node_id for i in identities].index(agreement.leader(ctx,0))
        def peer_call(node,operation,**fields):
            return call([i.node_id for i in identities].index(node),operation,**fields)
        peers[proposer].close()
        cert = threshold_runtime.coordinate(ctx,peer_call)
        require(cert['view'] > 0, 'Missing proposer was not replaced')
        proposer_path = Path(directory)/f'node{proposer}.sqlite'
        returned = PeerServer(identities[proposer],network,[client.contact(network)],
            lambda p=proposer_path,i=identities[proposer]: worker(p,i,network,contacts))
        stack.callback(returned.close)
        peers[proposer] = returned
        early_rejected = False
        try: call(0,'threshold-open',certificate=cert,source=anchor)
        except ValueError: early_rejected = True
        require(early_rejected, 'Beacon opened before a source block was validated')
        first = Block.deserialize(bytes.fromhex(blocks[0])).transactions[0]
        migration = Transaction(2,(TxInput(first.txid(),0),),(TxOutput(first.outputs[0].value-10000,alice.script),))
        migration = sign_p2wpkh(migration,0,first.outputs[0],legacy,low_r=True)
        call(0,'submit',transaction=migration.serialize().hex())
        migrated_blocks = call(0,'mine',script=alice.script.hex())
        propagate(migrated_blocks)
        confirmed = quote([(migration.txid(),0,migration.outputs[0])],[TxOutput(100_000_000,bob.script)],alice.script,2,network)
        transaction = confirmed.sign([alice])
        for index in range(4): call(index,'submit',transaction=transaction.serialize().hex())
        sent_blocks = call(0,'mine',script=alice.script.hex())
        propagate(sent_blocks)
        require(all(call(i,'balance',script=bob.script.hex()) == 100_000_000 for i in range(4)), 'Receiver balance disagrees')
        parent = Block.deserialize(bytes.fromhex(migrated_blocks[0]))
        child = Block.deserialize(bytes.fromhex(sent_blocks[0]))
        openings = [call(i,'threshold-open',certificate=cert,source=parent.block_hash().hex()) for i in range(4)]
        seed = agreement.result(cert,openings[:2])
        witnesses = sample(seed,[i.node_id for i in identities])
        indices = [[i.node_id for i in identities].index(w) for w in witnesses]
        frames = [call(i,'link',parent=parent.block_hash().hex(),child=child.block_hash().hex(),height=101) for i in indices]
        proof = pack_link(frames,network,parent.block_hash().hex(),child.block_hash().hex(),101)
        verify_link(proof,network,parent,child,101,witnesses)
        # Evidence byte verification and beacon are tested separately: no fork score.
        snapshot = [call(i,'info') for i in range(4)]
        require(all(info == snapshot[0] for info in snapshot), 'Peer state mismatch')
        forged = replace(transaction,outputs=(TxOutput(transaction.outputs[0].value+1,bob.script),)+transaction.outputs[1:])
        rejected = 0
        for index in range(4):
            try: call(index,'submit',transaction=forged.serialize().hex())
            except ValueError: rejected += 1
        require(rejected == 4, 'Tampered transaction accepted')
        require([call(i,'info') for i in range(4)] == snapshot, 'Rejected transaction changed state')
        # A dealer goes offline; a different holder restarts with the same key
        # and encrypted durable state. All requests still traverse the PQ wire.
        peers[0].close()
        peers[1].close()
        path = Path(directory)/'node1.sqlite'
        restarted = PeerServer(identities[1],network,[client.contact(network)],
            lambda: worker(path,identities[1],network,contacts))
        stack.callback(restarted.close)
        peers[1] = restarted
        recovered_seed,recovered = threshold_runtime.reconstruct(cert,parent.block_hash().hex(),peer_call)
        require(recovered_seed == seed, 'Automatic threshold recovery changed output')
        require(recovered[0] == openings[1], 'Restart changed an opening')
        for index in (1,2,3):
            require(call(index,'threshold-result',certificate=cert,source=parent.block_hash().hex(),openings=recovered)
                    == seed.hex(), 'Recovered threshold result disagrees')
            require(call(index,'info') == snapshot[index], 'Beacon recovery changed chain state')
        result = {'version':__version__,'network':'pq-lab','nodes':4,'height':snapshot[0]['height'],
                  'same_tip_and_utxos':True,'legacy_to_pq_migration':True,
                  'pq_transfer_confirmed':True,'receiver_amount_atoms':100_000_000,
                  'transaction_vbytes':confirmed.vsize,'fee_atoms':confirmed.fee,
                  'signature_bytes_including_hash_type':3310,'change_outputs':len(transaction.outputs)-1,
                  'encrypted_authenticated_peer_requests':True,'tampered_transactions_rejected':rejected,
                  'three_split_witness_signatures_verified':True,'threshold_candidate_completed':True,
                  'threshold_dealer_offline_recovery':True,'threshold_holder_restart_recovery':True,
                  'threshold_openings_required':2,'threshold_ready_quorum':3,
                  'threshold_missing_proposer_automatically_replaced':True,
                  'threshold_early_opening_rejected':early_rejected,
                  'threshold_agreement_view':cert['view'],
                  'threshold_manifest_distributed_before_source_mined':True,
                  'generation_agreement_and_production_fork_scoring_integrated':False,
                  'beacon_event_selected':event_selected(seed),'beacon_used_for_fork_scoring':False,
                  'elapsed_seconds':round(time.perf_counter()-start,3)}
    return result
