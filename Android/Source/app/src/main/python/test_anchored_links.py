from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from sumuww.chain import Chain
from sumuww.wallet import RegtestKey
from sumuww.errors import StorageError
from sumuww.profiles import PQ_LAB
from sumuww_pq.crypto import Identity
from sumuww_pq.wallet import Wallet
from sumuww_pq.evidence import SignLocks,event_selected
from sumuww_pq import anchoring as a,connection as p,threshold as t,agreement as g

NETWORK=PQ_LAB.genesis.block_hash().hex()


def decide(ctx,stores):
    value=t.manifest(ctx,[s.deal(ctx) for s in stores])
    leader=next(s for s in stores if s.identity.node_id==g.leader(ctx,0))
    proposal=leader.propose(ctx,0,value)
    prepares=g.prepared(ctx,value,[s.prepare(ctx,proposal) for s in stores])
    return g.certificate(ctx,value,[s.commit(ctx,value,prepares) for s in stores])


class AnchoredLinkTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.path=Path(self.temp.name)
        self.chain=Chain(self.path/'chain.sqlite',network='pq-lab',pq_link_activation=101,full_verification=True)
        self.addCleanup(self.chain.close)
        self.wallet=Wallet();self.ids=[Identity() for _ in range(4)]
        self.locks=SignLocks(self.path/'locks.sqlite');self.addCleanup(self.locks.close)
        self.chain.mine(RegtestKey.from_int(876543).script_pubkey,100)
        self.root=self.chain.tip_hash.hex();self.chain.boundary.set_identity(self.ids[0])
        self.ctx=a.generation(NETWORK,self.root,a.NO_PREVIOUS,self.root,[i.contact(NETWORK) for i in self.ids])
        self.generation=a.generation_certificate(self.ctx,[a.generation_vote(i,self.locks,self.ctx) for i in self.ids])

    def stores(self,ctx,prefix):
        result=[g.AgreementStore(self.path/f'{prefix}-{n}.sqlite',i) for n,i in enumerate(self.ids)]
        for s in result:self.addCleanup(s.close)
        return result

    def anchor(self,selected=False):
        # Test-only construction chooses a fixture that exercises the 20% branch.
        # Network opening is separately checked through open_committed below.
        for attempt in range(64):
            height=self.chain.info()['height']+2
            ctx=a.slot_context(self.ctx,height);stores=self.stores(ctx,str(height))
            cert=decide(ctx,stores)
            record=a.slot_record(self.ctx,height,cert)
            self.chain.boundary.prepare_anchor({'generation':None if attempt else self.generation,'slots':[record]})
            anchor=self.chain.mine(self.wallet.script,1)[0]
            if not attempt:self.anchor_block=anchor
            self.assertEqual(a.payload(anchor)['slots'],[record])
            self.source=self.chain.mine(self.wallet.script,1)[0]
            openings=[s.open(cert) for s in stores[:2]]
            random=p.edge_random(NETWORK,height,anchor.block_hash().hex(),g.result(cert,openings))
            if not selected or event_selected(random):break
        else:self.fail('No selected event in 64 independent test slots')
        self.chain.boundary.set_identity(self.ids[1])
        self.target=self.chain.mine(self.wallet.script,1)[0]
        return record,stores,openings,random

    def proof(self,record,openings,random):
        source=self.source.block_hash().hex();target=self.target.block_hash().hex();ctx=record['certificate']['context']
        active=[p.active(i,NETWORK,source,target) for i in self.ids]
        votes=[p.selection_vote(i,self.locks,NETWORK,source,target,ctx,active,[n.node_id for n in self.ids]) for i in self.ids]
        selection=p.selection_certificate(NETWORK,source,target,ctx,active,votes)
        chosen=p.selected(selection,ctx,NETWORK,source,target,random)
        body=p.message(NETWORK,source,target,record['height'],self.source.header.previous_hash.hex(),selection,random)
        ids={i.node_id:i for i in self.ids}
        witnesses=p.bundle(body,[p.witness(ids[node],self.locks,body,chosen) for node in chosen])
        core={'openings':openings,'selection':selection,'witnesses':witnesses}
        receipt=p.source_receipt(self.ids[0],self.locks,NETWORK,core)
        return {'core':core,'source_receipt':receipt,'target_receipt':p.target_receipt(self.ids[1],self.locks,NETWORK,core,receipt)}

    def test_paired_proof_fork_scoring_and_restart(self):
        record,stores,openings,random=self.anchor(selected=True)
        proof=self.proof(record,openings,random)
        self.assertTrue(self.chain.boundary.add_proof(proof))
        self.assertEqual(self.chain.boundary.score(self.chain._path(self.chain.tip_hash)),1)
        self.assertFalse(self.chain.boundary.add_proof(proof))
        # More cumulative PoW still wins, even over a completed proof.
        competing=self.chain.make_block(self.wallet.script,[],parent_hash=self.source.block_hash(),extra_nonce=700)
        self.chain.accept_block(competing)
        self.assertEqual(self.chain.tip_hash,self.target.block_hash())
        extension=self.chain.make_block(self.wallet.script,[],parent_hash=competing.block_hash(),extra_nonce=701)
        self.chain.accept_block(extension);self.assertEqual(self.chain.tip_hash,extension.block_hash())
        state=self.chain.state_commitment();self.chain.close()
        with Chain(self.path/'chain.sqlite',network='pq-lab',pq_link_activation=101,full_verification=True) as reopened:
            self.assertEqual(reopened.state_commitment(),state)
            self.assertEqual(len(reopened.boundary.all_proofs()),1)
            reopened.boundary.verify_storage()
        with self.assertRaises(StorageError):Chain(self.path/'chain.sqlite',network='pq-lab')

    def test_recovery_keeps_old_committed_slot_and_keys(self):
        record,_,_,_=self.anchor()
        current=self.chain.info()['height']
        if current<113:self.chain.mine(self.wallet.script,113-current)
        round_hash=self.chain.tip_hash.hex()
        replacement=[Identity() for _ in range(4)]
        ctx=a.generation(NETWORK,self.root,self.anchor_block.block_hash().hex(),round_hash,[i.contact(NETWORK) for i in replacement])
        cert=a.generation_certificate(ctx,[a.generation_vote(i,self.locks,ctx) for i in replacement])
        self.chain.boundary.prepare_anchor({'generation':cert,'slots':[]})
        self.chain.mine(self.wallet.script,1)
        path=self.chain._path(self.chain.tip_hash)
        self.assertEqual(a.latest_generation(path,101)[1],cert)
        self.assertEqual(a.find_slot(path,101,record['height'])[1],record)

    def test_recovery_too_early_and_wrong_predecessor(self):
        self.anchor()
        for previous in (a.NO_PREVIOUS,self.anchor_block.block_hash().hex()):
            ctx=a.generation(NETWORK,self.root,previous,self.anchor_block.block_hash().hex(),self.ctx['members'])
            cert=a.generation_certificate(ctx,[a.generation_vote(i,self.locks,ctx) for i in self.ids])
            with self.assertRaises(ValueError):self.chain.boundary.prepare_anchor({'generation':cert,'slots':[]})

    def test_missing_source_cannot_open_committed_slot(self):
        ctx=a.slot_context(self.ctx,102);stores=self.stores(ctx,'early');cert=decide(ctx,stores)
        self.chain.boundary.prepare_anchor({'generation':self.generation,'slots':[a.slot_record(self.ctx,102,cert)]})
        self.chain.mine(self.wallet.script,1)
        with self.assertRaises(Exception):self.chain.boundary.open_committed(stores[0],'ef'*32)
        source=self.chain.mine(self.wallet.script,1)[0]
        opened=self.chain.boundary.open_committed(stores[0],source.block_hash().hex())
        self.assertEqual(opened,stores[0].open(cert))

    def test_slot_not_valid_at_or_after_its_source_height(self):
        ctx=a.slot_context(self.ctx,101);stores=self.stores(ctx,'past');cert=decide(ctx,stores)
        with self.assertRaisesRegex(ValueError,'precede'):
            self.chain.boundary.prepare_anchor({'generation':self.generation,'slots':[a.slot_record(self.ctx,101,cert)]})

    def test_tampered_producer_receipt_rejected(self):
        record,_,openings,random=self.anchor(selected=True)
        proof=self.proof(record,openings,random);bad=deepcopy(proof)
        bad['source_receipt']=self.ids[2].signed(NETWORK,'pq-source-receipt',proof['source_receipt']['payload']['body'])
        with self.assertRaises(ValueError):self.chain.boundary.add_proof(bad)
        self.assertEqual(self.chain.boundary.all_proofs(),[])
        self.assertTrue(self.chain.boundary.add_proof(proof))

    def test_candidate_omission_and_reordered_bundles(self):
        record,_,openings,random=self.anchor(selected=True)
        proof=self.proof(record,openings,random)
        source=self.source.block_hash().hex();target=self.target.block_hash().hex();ctx=record['certificate']['context']
        active=[p.active(i,NETWORK,source,target) for i in self.ids[:3]]
        with self.assertRaisesRegex(ValueError,'differs'):
            p.selection_vote(self.ids[0],self.locks,NETWORK,source,target,ctx,active,[i.node_id for i in self.ids])
        extra=active+[p.active(self.ids[3],NETWORK,source,target)]
        with self.assertRaisesRegex(ValueError,'differs'):
            p.selection_vote(self.ids[0],self.locks,NETWORK,source,target,ctx,extra,[i.node_id for i in self.ids[:3]])
        bad=deepcopy(proof);bad['core']['witnesses']['public'].reverse()
        with self.assertRaises(ValueError):self.chain.boundary.add_proof(bad)

    def test_generation_roster_cannot_be_changed_without_quorum(self):
        bad=deepcopy(self.generation);bad['context']['members'][0]=Identity().contact(NETWORK)
        with self.assertRaises(ValueError):self.chain.boundary.prepare_anchor({'generation':bad,'slots':[]})

    def test_mining_does_not_wait_for_generation_or_connection_proof(self):
        blocks=self.chain.mine(self.wallet.script,3)
        self.assertEqual(len(blocks),3)
        self.assertTrue(all(a.payload(b) is None for b in blocks))
