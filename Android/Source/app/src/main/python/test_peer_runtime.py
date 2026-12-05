import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock,patch
from sumuww.peer import PeerNode
from sumuww.wallet import RegtestKey
from sumuww_pq.crypto import Identity
from sumuww_pq import anchoring as a


async def until(predicate,timeout=15):
    end=asyncio.get_running_loop().time()+timeout
    while not predicate():
        if asyncio.get_running_loop().time()>end:raise AssertionError('Peer condition timed out')
        await asyncio.sleep(.05)


class PeerRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        asyncio.get_running_loop().slow_callback_duration=2
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.nodes=[]
        for index in range(4):
            peers=(self.nodes[-1].address,) if self.nodes else ()
            node=PeerNode(Path(self.temp.name)/f'{index}.sqlite',network='pq-lab',
                pq_link_activation=1,pq_identity=Identity(),pq_auto=False,peers=peers,poll_interval=.05,
                discover_peers=False,timeout=3)
            self.nodes.append(node)
            await node.start()
        await until(lambda:all(len(n.boundary_runtime.contacts)==4 for n in self.nodes))

    async def asyncTearDown(self):
        await asyncio.gather(*(n.stop() for n in self.nodes))

    async def test_existing_tcp_relay_discovers_all_and_pins_signed_identity(self):
        first,last=self.nodes[0].boundary_runtime,self.nodes[-1].boundary_runtime
        nonce='ab'*32
        self.assertEqual(await first.request(last.keys.node_id,'ping',nonce=nonce),nonce)
        self.assertEqual(set(first.contacts),set(last.contacts))
        self.assertTrue(all(s.pq_channel is not None for n in self.nodes for s in n.boundary_runtime.sessions()))

    async def test_nine_responsive_nodes_share_one_complete_generation(self):
        for index in range(4,9):
            node=PeerNode(Path(self.temp.name)/f'{index}.sqlite',network='pq-lab',
                pq_link_activation=1,pq_identity=Identity(),pq_auto=False,peers=(self.nodes[-1].address,),
                poll_interval=.05,discover_peers=False,timeout=10)
            self.nodes.append(node);await node.start()
        await until(lambda:all(len(n.boundary_runtime.contacts)==9 for n in self.nodes),30)
        first=self.nodes[0];runtime=first.boundary_runtime
        certificate=await runtime.prepare_generation()
        pending=runtime.state.local('pq_pending_anchor')
        members=pending['generation']['context']['members']
        self.assertEqual({member['payload']['node'] for member in members},set(runtime.contacts))
        coordinator=next(n.boundary_runtime for n in self.nodes if n.pq_identity.node_id==members[0]['payload']['node'])
        script=RegtestKey.from_int(165743).script_pubkey
        first.chain.mine(script,1)
        await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash for n in self.nodes),30)
        record=await coordinator.prepare_slot(4)
        # The coordinator's pending record is mined by that same node.
        pending=coordinator.state.local('pq_pending_anchor')
        first.chain.boundary.prepare_anchor(pending)
        first.chain.mine(script,3);source=first.chain.tip_hash.hex()
        first.chain.mine(script,1);target=first.chain.tip_hash.hex()
        await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash for n in self.nodes),30)
        candidates=await runtime.activity(source,target)
        self.assertEqual({f['payload']['node'] for f in candidates},set(runtime.contacts))
        self.assertEqual(record['certificate']['context']['quorum'],7)

    async def test_native_block_sync_with_pq_producer_commitment(self):
        first=self.nodes[0];blocks=first.chain.mine(RegtestKey.from_int(56789).script_pubkey,3)
        await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash for n in self.nodes))
        self.assertEqual(a.producer(blocks[0]),first.pq_identity.node_id)
        self.assertEqual(len({n.chain.state_commitment() for n in self.nodes}),1)

    async def test_shutdown_drains_inflight_private_state_worker(self):
        import threading
        runtime=self.nodes[0].boundary_runtime
        started=threading.Event();release=threading.Event();finished=threading.Event()
        def operation(store,locks):
            started.set();release.wait(5);finished.set()
        task=runtime.spawn(runtime._crypto(operation))
        await until(started.is_set)
        stop=asyncio.create_task(self.nodes[0].stop())
        await asyncio.sleep(.05)
        self.assertFalse(stop.done())
        release.set();await asyncio.wait_for(stop,10)
        self.assertTrue(finished.is_set());self.assertTrue(task.done())
        self.nodes.pop(0)

    async def test_live_but_failed_sharing_recovers_only_after_repeated_failure(self):
        first=self.nodes[0];runtime=first.boundary_runtime
        script=RegtestKey.from_int(56789).script_pubkey
        await runtime.prepare_generation();first.chain.mine(script,13)
        await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash for n in self.nodes))
        coordinator=min((n.boundary_runtime for n in self.nodes),key=lambda r:r.keys.node_id)
        with patch.object(coordinator,'prepare_slot',new_callable=AsyncMock,side_effect=ValueError('Unavailable sharing')):
            await coordinator.background();await coordinator.background()
            self.assertIsNone(coordinator.state.local('pq_pending_anchor'))
            await coordinator.background()
        pending=coordinator.state.local('pq_pending_anchor')
        self.assertIsNotNone(pending['generation'])
        self.assertEqual(coordinator._sharing_failures,0)

    async def test_public_admin_and_unanchored_threshold_requests_rejected(self):
        first,last=self.nodes[0].boundary_runtime,self.nodes[-1].boundary_runtime
        for operation in ('mine','wallet','threshold-open'):
            with self.assertRaises(ValueError):await first.request(last.keys.node_id,operation)

    async def test_runtime_generation_approval_and_mined_anchor(self):
        first=self.nodes[0];runtime=first.boundary_runtime
        root=first.chain.tip_hash.hex()
        ctx=a.generation(runtime.network,root,a.NO_PREVIOUS,root,list(runtime.contacts.values()))
        votes=await asyncio.gather(*(runtime.request(node,'generation-vote',context=ctx) for node in runtime.contacts))
        cert=a.generation_certificate(ctx,votes)
        first.chain.boundary.prepare_anchor({'generation':cert,'slots':[]})
        block=first.chain.mine(RegtestKey.from_int(56789).script_pubkey,1)[0]
        await until(lambda:all(n.chain.tip_hash==block.block_hash() for n in self.nodes))
        for node in self.nodes:
            self.assertEqual(a.latest_generation(node.chain._path(node.chain.tip_hash),1)[1],cert)

    async def test_real_peer_threshold_slot_and_source_completion(self):
        from sumuww_pq import agreement as g
        from sumuww_pq.evidence import event_selected
        first=self.nodes[0];runtime=first.boundary_runtime;script=RegtestKey.from_int(56789).script_pubkey
        await runtime.prepare_generation()
        first.chain.mine(script,1)
        await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash for n in self.nodes))
        record=await runtime.prepare_slot(4)
        first.chain.mine(script,3)
        source=first.chain.tip_hash.hex()
        first.chain.mine(script,1);target=first.chain.tip_hash.hex()
        await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash for n in self.nodes))
        proof=await runtime.complete_connection(source,target)
        job=runtime.state.local('pq_job:'+source)
        self.assertTrue(job['done'])
        from sumuww_pq.connection import edge_random
        block=first.chain.get_block(bytes.fromhex(source))
        random=edge_random(runtime.network,4,block.header.previous_hash.hex(),g.result(record['certificate'],job['openings']))
        self.assertEqual(proof is not None,event_selected(random))
        if proof:
            await until(lambda:all(len(n.chain.boundary.all_proofs())==1 for n in self.nodes))
        self.assertEqual(len({n.chain.state_commitment() for n in self.nodes}),1)

    async def test_selected_complete_proof_is_relayed_and_survives_late_join(self):
        first=self.nodes[0];runtime=first.boundary_runtime;script=RegtestKey.from_int(56789).script_pubkey
        await runtime.prepare_generation();first.chain.mine(script,1)
        await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash for n in self.nodes))
        proof=None
        # Exercise a real selected event without overriding the random function.
        for _ in range(64):
            height=first.chain.info()['height']+3
            await runtime.prepare_slot(height);first.chain.mine(script,3)
            source=first.chain.tip_hash.hex()
            await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash for n in self.nodes))
            self.nodes[1].chain.mine(script,1);target=self.nodes[1].chain.tip_hash.hex()
            await until(lambda:all(n.chain.tip_hash.hex()==target for n in self.nodes))
            request=runtime.request
            missed=[]
            async def intermittent(node,method,**args):
                if method=='witness' and not missed:
                    missed.append(node)
                    raise TimeoutError('Test witness offline')
                return await request(node,method,**args)
            with patch.object(runtime,'request',intermittent):
                try:proof=await runtime.complete_connection(source,target)
                except ValueError as error:
                    self.assertEqual(str(error),'Witness signatures pending')
            if missed:
                before=runtime.state.local('pq_job:'+source)
                self.assertEqual(len(before['pieces']),2)
                self.assertTrue(before['renew_selection'])
                proof=await runtime.complete_connection(source,target)
                self.assertNotEqual(before['selection']['body']['nonce'],proof['core']['selection']['body']['nonce'])
            if proof:break
        self.assertIsNotNone(proof,'No selected event in 64 independent slots')
        await until(lambda:all(len(n.chain.boundary.all_proofs())==1 for n in self.nodes))
        self.assertEqual(runtime.job_counts()['selected_complete'],1)
        round_hash=proof['core']['selection']['body']['round']
        first.chain.mine(script,6)
        self.assertTrue(runtime._activity_round(source,target,round_hash))
        first.chain.mine(script,1)
        with self.assertRaisesRegex(ValueError,'Stale activity round'):
            runtime._activity_round(source,target,round_hash)
        with patch.object(runtime,'activity',side_effect=AssertionError('Completed proof was reselected')):
            self.assertEqual(await runtime.complete_connection(source,target),proof)
        runtime.state.verify_proof(proof)
        # A fully new identity/node downloads both valid chain and public evidence.
        newcomer=PeerNode(Path(self.temp.name)/'late.sqlite',network='pq-lab',pq_link_activation=1,
            pq_identity=Identity(),pq_auto=False,peers=(first.address,),poll_interval=.05,timeout=3,discover_peers=False)
        self.nodes.append(newcomer);await newcomer.start()
        await until(lambda:newcomer.chain.tip_hash==first.chain.tip_hash and len(newcomer.chain.boundary.all_proofs())==1,40)
        self.assertEqual(newcomer.chain.state_commitment(),first.chain.state_commitment())
        self.assertEqual(newcomer.chain.boundary.score(newcomer.chain._path(newcomer.chain.tip_hash)),1)

    async def test_pending_anchor_does_not_stop_existing_source_jobs(self):
        first=self.nodes[0];runtime=first.boundary_runtime;script=RegtestKey.from_int(56789).script_pubkey
        await runtime.prepare_generation();first.chain.mine(script,1)
        await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash for n in self.nodes))
        await runtime.prepare_slot(4);first.chain.mine(script,4)
        await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash for n in self.nodes))
        await runtime.prepare_slot(8)
        with patch.object(runtime,'complete_connection',new_callable=AsyncMock) as complete:
            await runtime.background()
            complete.assert_awaited_once()

    async def test_automatic_generation_replacement_and_restart(self):
        first=self.nodes[0];runtime=first.boundary_runtime;script=RegtestKey.from_int(56789).script_pubkey
        original=await runtime.prepare_generation();first.chain.mine(script,1)
        await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash for n in self.nodes))
        old_record=await runtime.prepare_slot(4);first.chain.mine(script,12)
        await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash for n in self.nodes))
        for node in self.nodes[2:]:await node.stop()
        self.nodes=self.nodes[:2]
        for index in range(2):
            node=PeerNode(Path(self.temp.name)/f'replacement-{index}.sqlite',network='pq-lab',pq_link_activation=1,
                pq_identity=Identity(),pq_auto=False,peers=(first.address,),poll_interval=.05,timeout=3,discover_peers=False)
            self.nodes.append(node);await node.start()
        await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash and len(n.boundary_runtime.contacts)==6 for n in self.nodes),30)
        await runtime.background()
        pending=runtime.state.local('pq_pending_anchor')
        self.assertIsNotNone(pending['generation'])
        new_ids={m['payload']['node'] for m in pending['generation']['context']['members']}
        self.assertEqual(new_ids,{n.pq_identity.node_id for n in self.nodes})
        first.chain.mine(script,1)
        await until(lambda:all(n.chain.tip_hash==first.chain.tip_hash for n in self.nodes))
        path=first.chain._path(first.chain.tip_hash)
        self.assertNotEqual(a.latest_generation(path,1)[1],original)
        self.assertEqual(a.find_slot(path,1,4)[1],old_record)
        certificate=await runtime.prepare_slot(17)
        identity=first.pq_identity;database=first.database;tip=first.chain.tip_hash;endpoint=first.address
        await first.stop();self.nodes.pop(0)
        restarted=PeerNode(database,host=endpoint[0],port=endpoint[1],network='pq-lab',pq_link_activation=1,pq_identity=identity,pq_auto=False,
            peers=(self.nodes[0].address,),poll_interval=.05,timeout=3,discover_peers=False)
        self.nodes.insert(0,restarted);await restarted.start()
        await until(lambda:len(restarted.boundary_runtime.sessions())>0)
        self.assertEqual(restarted.chain.tip_hash,tip)
        self.assertEqual(await restarted.boundary_runtime.prepare_slot(17),certificate)
        restarted.chain.mine(script,1)
        await until(lambda:all(n.chain.tip_hash==restarted.chain.tip_hash for n in self.nodes))
