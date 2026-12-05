from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from sumuww.chain import Chain
from sumuww.wallet import RegtestKey
from sumuww.profiles import REGTEST
from sumuww import link_beacon as beacon
from sumuww.link_crypto import Identity,slot,proof_selected,message,compress,digest
from sumuww_pq.upgrade import Upgrade
from sumuww_pq.app_wallet import PQWalletKey

class HistoricalProofTests(unittest.TestCase):
    def test_original_completed_bls_proof_and_fork_weight_survive_upgrade(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);path=root/'chain.sqlite';network=REGTEST.genesis.block_hash().hex()
            keys=[Identity(root/f'key-{i}.sqlite') for i in range(4)]
            miner=RegtestKey.from_int(700)
            try:
                with Chain(path,boundary_activation=3) as chain:
                    chain.mine(miner.script_pubkey,2)
                    contacts=[k.signed({'domain':'sumuww-link-contact-v1','network':network,'nodeId':k.node_id,'encryption':k.encryption_key}) for k in keys]
                    ctx=beacon.context(network,chain.tip_hash.hex(),contacts)
                    manifest=beacon.manifest(ctx,[beacon.make_deal(k,ctx) for k in keys])
                    setup={'manifest':manifest,'ready':sorted([beacon.recover(k,manifest) for k in keys],key=lambda r:r['payload']['nodeId'])}
                    chain.boundary.set_local('ready_setup',setup);chain.mine(miner.script_pubkey,1)
                    for _ in range(64):
                        h=chain.info()['height']+1;s=slot(network,h,chain.tip_hash.hex())
                        sig=beacon.combine(setup,s,[beacon.partial(k,setup,s) for k in keys[:2]])
                        if proof_selected(beacon.verify_beacon(setup,s,sig)):break
                        chain.mine(miner.script_pubkey,1)
                    else:self.fail('No selected legacy fixture')
                    parent=chain.tip_hash
                    a,b=chain.mine(miner.script_pubkey,2)
                    alternate_a=chain.make_block(miner.script_pubkey,parent_hash=parent,extra_nonce=987);chain.accept_block(alternate_a)
                    alternate_b=chain.make_block(miner.script_pubkey,parent_hash=alternate_a.block_hash(),extra_nonce=987);chain.accept_block(alternate_b)
                    owner=chain.boundary.identity()
                    try:
                        body=message(network,a.block_hash().hex(),b.block_hash().hex(),h,parent.hex(),[k.node_id for k in keys[:3]],sig)
                        signs=[bytes.fromhex(k.sign_once(body['slot'],body)) for k in keys[:3]]
                        proof={'message':body,'left':compress(b''.join(s[:32] for s in signs)),'right':compress(b''.join(s[32:] for s in signs))}
                        receipt={'domain':'sumuww-source-attachment-v1',**proof}
                        proof['source_receipt']=owner.sign(receipt)
                        proof['target_receipt']=owner.sign({'domain':'sumuww-target-attachment-v1','source_attachment':digest(receipt),'source_receipt':proof['source_receipt']})
                        chain.boundary.add_proof(proof)
                    finally:owner.close()
                    height=chain.info()['height'];saved=chain.state_commitment()
                schedule=Upgrade('regtest',network,height+2,height+3)
                with Chain(path,boundary_activation=3,pq_upgrade=schedule,full_verification=True) as chain:
                    self.assertEqual(chain.state_commitment(),saved)
                    self.assertEqual(chain.boundary.all_proofs(),[proof]);chain.boundary.verify_storage()
                    self.assertTrue(chain.boundary.prefer(chain._path(b.block_hash()),chain._path(alternate_b.block_hash())))
                    wallet=PQWalletKey(b'x'*32,REGTEST,False)
                    chain.mine(miner.script_pubkey,1)
                    chain.mine(wallet.script,1)
                    self.assertEqual(chain.boundary.score(chain._path(chain.tip_hash)),1)
                with Chain(path,boundary_activation=3,pq_upgrade=schedule,full_verification=True) as chain:
                    chain.boundary.verify_storage();self.assertEqual(chain.boundary.all_proofs(),[proof])
            finally:
                for key in keys:key.close()

if __name__=='__main__':unittest.main()
