"""PQ identities, encrypted relay and anchored RPC on SUMUWW's existing peers.

The existing PeerNode retains endpoint opt-ins, discovery, byte/work quotas,
block synchronization and shutdown. No second listener or public admin API is
created. All signing requests are checked against independently validated blocks.
"""
import asyncio
from collections import OrderedDict
import secrets
import time
from cryptography.exceptions import InvalidSignature,InvalidTag
from .crypto import canonical,parse,digest,raw,require,verify,contact_key
from .session import Offer,accept
from .evidence import SignLocks
from . import anchoring as a,agreement as g,threshold as t,connection as p
from sumuww.boundary_transport import PartReceiver
from sumuww.link_selection import MAX_ROUND_LAG


class PQPeerRuntime:
    def __init__(self,node):
        self.node=node;self.state=node.chain.boundary;self.network=self.state.network
        self.keys=node.pq_identity
        require(self.keys is not None,'Protected PQ node identity is required')
        self.state.set_identity(self.keys)
        self.legacy=None
        if self.state.legacy is not None and self.state.legacy.activation is not None:
            from .legacy_transport import runtime
            self.legacy=runtime(node)
        self.contact=self.keys.contact(self.network)
        self.contacts={};self.parts=PartReceiver();self.proofs={};self.deferred={}
        self.providers={};self.support_tasks={};self.support_retry={}
        self.calls={};self.tasks=set();self.seen=OrderedDict();self.closed=False;self.last_error=None
        self._base=str(node.database)+'.pq';self.tick=None
        self._next_background=0
        self.request_timeout=30
        self._incoming=asyncio.Semaphore(8)
        self._crypto_tasks=set()
        self._sharing_failures=0
        for contact in self.state.local('pq_contacts') or []:self.add_contact(contact,save=False)
        self.add_contact(self.contact)

    def spawn(self,coroutine):
        task=asyncio.create_task(coroutine);self.tasks.add(task)
        def finished(task):
            self.tasks.discard(task)
            if not task.cancelled() and task.exception():self.last_error=type(task.exception()).__name__
        task.add_done_callback(finished)
        return task

    def sessions(self):
        return [s for s in self.node._sessions.values() if s.ready and getattr(s,'pq_channel',None)
                and not s.pq_channel.closed and s.boundary_policy==a.POLICY and not s.writer.is_closing()]

    def add_contact(self,contact,save=True):
        contact_key(contact,self.network);node=contact['payload']['node'];old=self.contacts.get(node)
        # ML-DSA signatures are randomized; compare the authenticated key/body.
        require(old is None or (old['public']==contact['public'] and old['payload']==contact['payload']),'Identity changed encryption key')
        if old is None:
            self.contacts[node]=contact
            if save:self.state.set_local('pq_contacts',list(self.contacts.values()))

    def info(self):
        return {'activation_height':self.state.activation,'block_policy':a.POLICY,
                'signing_node_id':self.keys.node_id,'authenticated_connected_nodes':len(self.sessions()),
                'discovered_nodes':len(self.contacts),'pending_links':len(self.deferred),'last_error':self.last_error,
                'selection_probability':0.2,'selection_activation_height':self.state.activation,
                'stored_complete_proofs':self.node.chain.connection.execute('SELECT COUNT(*) FROM link_proofs').fetchone()[0]}

    def pending_candidate(self):return None

    def job_counts(self):
        counts={'total':0,'not_selected':0,'awaiting_lottery':0,'selected_pending':0,'selected_complete':0}
        for (body,) in self.node.chain.connection.execute("SELECT body FROM link_local WHERE name GLOB 'pq_job:*'"):
            job=parse(body);counts['total']+=1
            if job.get('selected') is True:
                key='selected_complete' if job.get('done') else 'selected_pending'
            else:key='not_selected' if job.get('done') else 'awaiting_lottery'
            counts[key]+=1
        return counts

    def job_details(self,limit=100):
        rows=[]
        for name,body in self.node.chain.connection.execute("SELECT name,body FROM link_local WHERE name GLOB 'pq_job:*'"):
            job=parse(body)
            if job.get('done'):continue
            height=self.node.chain._row(bytes.fromhex(name[7:]))[2]
            phase=('receipt' if 'core' in job else 'witnesses' if 'selection' in job else
                   'selection' if 'candidates' in job else 'participants' if 'openings' in job else 'beacon')
            rows.append({'height':height,'phase':phase,'received':6 if 'core' in job else 0,
                'candidates':len(job.get('candidates',[])),'approvals':len(job.get('selection',{}).get('votes',[])),
                'required_approvals':job.get('required_approvals'),'attempts':job.get('attempts',0),
                'last_attempt':job.get('last_attempt'),'last_progress':job.get('last_progress'),
                'next_retry':None,'last_error':job.get('last_error')})
        return sorted(rows,key=lambda row:row['height'],reverse=True)[:max(0,min(100,int(limit)))]

    async def _hello_frame(self,session,phase,extra):
        body={'policy':a.POLICY,'ownNonce':str(self.node.nonce),'peerNonce':str(session.nonce),
              'contact':self.contact,'phase':phase,'handshake':extra}
        frame=self.keys.signed(self.network,'pq-hello',body)
        if self.legacy is not None:
            from .legacy_transport import wrap
            frame=wrap(self.legacy,self.node,session,frame)
        await self.node._send(session,'bhello',canonical(frame))

    async def hello(self,session,**kwargs):
        if session.boundary_hello_sent:return
        session.boundary_hello_sent=True
        session.pq_send_lock=asyncio.Lock();session.pq_channel=None
        if session.outgoing is not None:await self._hello_frame(session,'request',None)

    async def _send(self,session,frame):
        async with session.pq_send_lock:
            await self.node._send(session,'bcall',canonical(session.pq_channel.encrypt(frame)))

    async def broadcast(self,frame,exclude=None):
        async def send(session):
            try:await self._send(session,frame)
            except (OSError,TimeoutError,ValueError):pass
        await asyncio.gather(*(send(s) for s in self.sessions() if s is not exclude))

    def frame(self,kind,body):
        return self.keys.signed(self.network,'pq-gossip',{'kind':kind,'nonce':secrets.token_hex(16),'body':body})

    async def publish(self,kind,body):await self.receive(self.frame(kind,body),None)

    async def sync(self,session):
        for contact in tuple(self.contacts.values()):await self._send(session,self.frame('contact',contact))
        for proof in self.state.all_proofs():await self._send(session,self.frame('proof',proof))

    async def handle(self,session,command,payload):
        if command=='bpart':
            complete=self.parts.receive(session,payload)
            if complete is not None:await self.handle(session,*complete)
            return
        if command=='bhello':
            frame=parse(payload)
            if 'public' not in frame:
                require(self.legacy is not None,'Legacy transport is unavailable on this network')
                from .legacy_transport import unwrap
                inner=unwrap(frame,self.network,self.node,session)
                if inner is None:
                    require(getattr(session,'pq_channel',None) is None,'Authenticated PQ session cannot downgrade')
                    # Our initial compatible hello already included the classical
                    # contact. Incoming legacy sessions still need a reply.
                    await self.legacy.handle(session,command,payload)
                    return
                frame=inner
            body=verify(frame,self.network,'pq-hello')
            require(type(body) is dict and set(body)=={'policy','ownNonce','peerNonce','contact','phase','handshake'}
                    and body['policy']==a.POLICY and body['ownNonce']==str(session.nonce)
                    and body['peerNonce']==str(self.node.nonce),'PQ handshake connection binding')
            node=frame['payload']['node'];require(body['contact']['payload']['node']==node,'PQ hello identity')
            self.add_contact(body['contact']);await self.hello(session)
            require(session.boundary_id in (None,node),'PQ session identity changed')
            session.boundary_id=node;session.boundary_policy=a.POLICY
            phase=body['phase']
            if phase=='request':
                require(session.outgoing is None and not hasattr(session,'pq_offer') and body['handshake'] is None,'Unexpected handshake request')
                session.pq_offer=Offer(self.keys,self.network)
                await self._hello_frame(session,'offer',session.pq_offer.frame)
            elif phase=='offer':
                require(session.outgoing is not None and session.pq_channel is None,'Unexpected handshake offer')
                reply,session.pq_channel=accept(self.keys,self.network,body['handshake'],node)
                await self._hello_frame(session,'response',reply)
                self.spawn(self.sync(session));self.spawn(self.publish('contact',self.contact))
            elif phase=='response':
                require(session.outgoing is None and session.pq_channel is None and hasattr(session,'pq_offer'),'Unexpected handshake response')
                session.pq_channel=session.pq_offer.finish(body['handshake'],node)
                del session.pq_offer
                self.spawn(self.sync(session));self.spawn(self.publish('contact',self.contact))
            else:raise ValueError('Unknown PQ handshake phase')
            return
        if self.legacy is not None:
            from sumuww.link_crypto import POLICY as LEGACY_POLICY
            if session.boundary_policy==LEGACY_POLICY:
                await self.legacy.handle(session,command,payload)
                return
        require(session.boundary_policy==a.POLICY and getattr(session,'pq_channel',None) is not None,'PQ session handshake required')
        if command=='bcall':
            frame=session.pq_channel.decrypt(parse(payload))
            # Bound queued crypto work as well as the already bounded byte stream.
            async with self._incoming:await self.receive(frame,session)
        elif command=='bblock':
            from sumuww.boundary_runtime import decode_block
            encoded,envelope=decode_block(payload)
            require(envelope['policy']==a.POLICY,'Wrong PQ block attachment policy')
            for proof in envelope['links']:self.defer(proof,session.boundary_id)
            await self.node._received_block(session,encoded)
        else:raise ValueError('Unsupported PQ relay command')

    async def receive(self,frame,source):
        body=verify(frame,self.network,'pq-gossip')
        require(type(body) is dict and set(body)=={'kind','nonce','body'},'PQ gossip fields');raw(body['nonce'],16)
        key=digest(frame)
        if key in self.seen:return
        self.seen[key]=True
        if len(self.seen)>16384:self.seen.popitem(last=False)
        kind,value=body['kind'],body['body'];sender=frame['payload']['node']
        if kind=='contact':self.add_contact(value)
        elif kind=='proof':self.defer(value,sender)
        elif kind=='request':
            require(type(value) is dict and set(value)=={'target','method','arguments'},'PQ request fields')
            if value['target']==self.keys.node_id:
                require(len(self.tasks)<64,'Pending request budget')
                self.spawn(self.respond(key,sender,value))
        elif kind=='reply':
            require(type(value) is dict and set(value)=={'request','ok','value'},'PQ reply fields')
            pending=self.calls.get(value['request'])
            if pending and sender==pending[0] and not pending[1].done():pending[1].set_result(value)
        else:raise ValueError('Unknown PQ gossip kind')
        await self.broadcast(frame,source)

    def defer(self,proof,provider):
        key=digest(proof)
        require(len(self.deferred)<128 or key in self.deferred,'Pending proof budget')
        body=self.proof_message(proof)
        for field in ('source','target'):raw(body[field],32)
        require(type(body['height']) is int and body['height']>=1,'Proof height')
        self.deferred[key]=proof;self.providers[key]=provider

    def proof_message(self,proof):
        require(type(proof) is dict,'Connection proof object')
        if 'message' in proof:
            require(self.state.legacy is not None,'No legacy connection rules')
            body=proof['message']
            require(body['height']<self.state.activation,'Legacy proof after activation')
            return body
        return proof['core']['witnesses']['message']

    def proof_round(self,proof):
        if 'core' in proof:return proof['core']['selection']['body']['round']
        certificate=proof.get('selection')
        return certificate['proposal']['context']['round'] if certificate else proof['message']['target']

    async def fetch_support(self,key,proof):
        from sumuww.block import Block
        try:
            target=bytes.fromhex(self.proof_round(proof))
            pending=[];seen=set();size=0
            while not self.node.chain.has_block(target):
                require(len(pending)<256,'Proof ancestry block budget')
                require(target not in seen,'Cyclic proof ancestry');seen.add(target)
                encoded=await self.request(self.providers[key],'block',hash=target.hex())
                require(type(encoded) is str and len(encoded)<=2*4_000_000,'Proof block size')
                data=bytes.fromhex(encoded);size+=len(data)
                require(size<=16*1024*1024,'Proof ancestry byte budget')
                block=Block.deserialize(data)
                require(block.block_hash()==target and block.serialize()==data,'Proof history hash mismatch')
                pending.append(block);target=block.header.previous_hash
            for block in reversed(pending):self.node.chain.accept_block(block)
        finally:
            self.support_tasks.pop(key,None);self.support_retry[key]=time.monotonic()+30

    async def request(self,recipient,method,**arguments):
        require(not self.closed,'PQ runtime is closed')
        if recipient==self.keys.node_id:return await self.execute(self.keys.node_id,method,arguments)
        require(len(self.calls)<64,'Outstanding request budget')
        frame=self.frame('request',{'target':recipient,'method':method,'arguments':arguments})
        key=digest(frame);future=asyncio.get_running_loop().create_future();self.calls[key]=(recipient,future)
        try:
            await self.receive(frame,None)
            # Generation votes probe members before replying. Their probes must
            # expire earlier than the outer approval request.
            timeout=min(10,self.request_timeout) if method=='ping' else self.request_timeout
            response=await asyncio.wait_for(future,timeout)
            require(response['ok'],'Remote PQ request rejected')
            return response['value']
        finally:self.calls.pop(key,None)

    async def respond(self,key,sender,request):
        # Do not hold a crypto admission slot while requesting another peer:
        # candidate approval performs independent probes and must not deadlock.
        try:value=await self.execute(sender,request['method'],request['arguments']);ok=True
        except Exception as error:value=type(error).__name__;ok=False
        await self.publish('reply',{'request':key,'ok':ok,'value':value})

    async def _crypto(self,action):
        def run():
            store=g.AgreementStore(self._base+'.agreement.sqlite',self.keys)
            locks=SignLocks(self._base+'.locks.sqlite')
            try:return action(store,locks)
            finally:locks.close();store.close()
        async with self._incoming:
            task=asyncio.create_task(asyncio.to_thread(run));self._crypto_tasks.add(task)
            task.add_done_callback(self._crypto_tasks.discard)
            # Cancellation does not stop a native/SQLite worker. Retain it until
            # the owning runtime has drained every outstanding operation.
            return await asyncio.shield(task)

    def _edge(self,source,target):
        chain=self.node.chain;ar=chain._row(bytes.fromhex(source));br=chain._row(bytes.fromhex(target))
        require(self.state.enabled(ar[2]) and br[1]==ar[0] and br[2]==ar[2]+1,'Validated direct child required')
        found=a.find_slot(chain._path(ar[1]),self.state.activation,ar[2])
        require(found is not None,'Prior committed random slot required')
        return ar,br,found[1]

    def _activity_round(self,source,target,round_hash,fresh=True):
        self._edge(source,target);chain=self.node.chain
        path=chain._path(bytes.fromhex(round_hash))
        require(any(r[0].hex()==target for r,_ in path),'Activity round must include target')
        if fresh:
            active=chain._path(chain.tip_hash)
            require(any(r[0].hex()==round_hash for r,_ in active) and len(active)-len(path)<=MAX_ROUND_LAG,'Stale activity round')
        return a.activity_electorate(path,self.state.activation)

    def _slot(self,arguments):
        chain=self.node.chain;path=chain._path(chain.tip_hash)
        anchor=a.latest_generation(path,self.state.activation)
        require(anchor is not None and anchor[0][0].hex()==arguments['anchor'],'Stale generation anchor')
        height=arguments['height'];ctx=arguments['context']
        require(type(height) is int and len(path)<=height<=len(path)+a.MAX_FUTURE_HEIGHTS,'Future slot height')
        require(a.slot_context(anchor[1]['context'],height)==ctx,'Anchored membership context')
        require(a.find_slot(path,self.state.activation,height) is None,'Slot already anchored')
        return ctx

    async def execute(self,sender,method,arguments):
        require(type(arguments) is dict,'Request arguments')
        chain=self.node.chain
        if method=='ping':raw(arguments['nonce'],32);return arguments['nonce']
        if method=='block':return chain.get_block(bytes.fromhex(arguments['hash'])).serialize().hex()
        if method=='generation-vote':
            ctx=arguments['context'];a.check_generation_context(ctx)
            # Validate the ancestry rules without inventing an approval quorum.
            path=chain._path(chain.tip_hash);prior=a.latest_generation(path,self.state.activation)
            require(ctx['network']==self.network and ctx['root']==path[self.state.activation-1][0][0].hex(),'Generation root')
            require(ctx['previous']==(prior[0][0].hex() if prior else a.NO_PREVIOUS),'Generation predecessor')
            heights={r[0].hex():r[2] for r,_ in path}
            require(ctx['round'] in heights and heights[ctx['round']]>=
                    (prior[0][2]+a.MIN_GENERATION_BLOCKS if prior else self.state.activation-1),'Generation recovery ancestry')
            require(len(path)-1-heights[ctx['round']]<=6,'Stale generation proposal')
            nonce=secrets.token_hex(32)
            live=await self.replies(tuple(self.contacts),'ping',nonce=nonce)
            observed=[self.contacts[n] for n,value in live.items() if value==nonce]
            chosen=a.committee(self.network,ctx['round'],observed)
            require([c['payload']['node'] for c in chosen]==[c['payload']['node'] for c in ctx['members']],
                    'Generation committee differs from independently observed candidates')
            return await self._crypto(lambda _,locks:a.generation_vote(self.keys,locks,ctx))
        if method.startswith('threshold-'):
            ctx=self._slot(arguments);require(sender in t.members(ctx),'Threshold requester outside roster')
            def action(store,_):
                if method=='threshold-deal':return store.deal(ctx)
                if method=='threshold-status':return store.status(ctx)
                if method=='threshold-propose':return store.propose(ctx,arguments['view'],arguments['manifest'],arguments.get('changes'))
                if method=='threshold-prepare':return store.prepare(ctx,arguments['proposal'])
                if method=='threshold-commit':return store.commit(ctx,arguments['manifest'],arguments['prepared'])
                if method=='threshold-view-change':return store.view_change(ctx,arguments['view'])
                raise ValueError('Unsupported threshold operation')
            return await self._crypto(action)
        if method=='open':
            row=chain._row(bytes.fromhex(arguments['source']))
            found=a.find_slot(chain._path(row[1]),self.state.activation,row[2])
            require(found is not None,'No committed slot for validated source')
            return await self._crypto(lambda store,_:store.open(found[1]['certificate']))
        if method=='activity':
            voters=self._activity_round(arguments['source'],arguments['target'],arguments['round_hash'])
            source_block=chain.get_block(bytes.fromhex(arguments['source']))
            require(sender==a.producer(source_block) or sender in voters,'Activity requester is not a producer or anchored voter')
            return p.active(self.keys,self.network,arguments['source'],arguments['target'],arguments['round_hash'],arguments['nonce'])
        if method=='selection-vote':
            source,target=arguments['source'],arguments['target'];_,_,record=self._edge(source,target)
            require(sender==a.producer(chain.get_block(bytes.fromhex(source))),'Only source producer proposes candidates')
            body=p.selection_body(self.network,source,target,record['certificate']['context'],arguments['candidates'])
            voters=self._activity_round(source,target,body['round'])
            require(self.keys.node_id in voters,'Not an anchored selection voter')
            records=arguments['contacts']
            require([entry['payload']['node'] for entry in records]==
                    [entry['payload']['node'] for entry in body['candidates']],'Candidate contacts differ')
            for contact in records:self.add_contact(contact)
            observed=await self.activity(source,target,body['round'],body['nonce'])
            known=[f['payload']['node'] for f in observed]
            return await self._crypto(lambda _,locks:p.selection_vote(self.keys,locks,self.network,source,target,
                record['certificate']['context'],arguments['candidates'],known,voters))
        if method in ('witness','target-receipt'):
            source,target=arguments['source'],arguments['target'];ar,br,record=self._edge(source,target)
            source_block=chain.get_block(ar[0]);target_block=chain.get_block(br[0])
            require(sender==a.producer(source_block),'Only source producer requests attachment signatures')
            if method=='witness':
                voters=self._activity_round(source,target,arguments['selection']['body']['round'])
                chosen,body=p.selection_for_edge(arguments['openings'],arguments['selection'],self.network,
                    source_block,target_block,ar[2],record,voters)
                return await self._crypto(lambda _,locks:p.witness(self.keys,locks,body,chosen))
            require(self.keys.node_id==a.producer(target_block),'Only target producer signs its receipt')
            core=arguments['core'];receipt=arguments['receipt']
            voters=self._activity_round(source,target,core['selection']['body']['round'])
            p.verify_core(core,self.network,source_block,target_block,ar[2],record,voters)
            require(verify(receipt,self.network,'pq-source-receipt',sender)=={'attachment':digest(core)},'Source attachment receipt')
            return await self._crypto(lambda _,locks:p.target_receipt(self.keys,locks,self.network,core,receipt))
        raise ValueError('Unsupported PQ request')

    async def activity(self,source,target,round_hash=None,nonce=None):
        round_hash=round_hash or self.node.chain.tip_hash.hex()
        nonce=nonce or secrets.token_hex(32)
        semaphore=asyncio.Semaphore(8)
        async def one(node):
            async with semaphore:
                try:
                    frame=await self.request(node,'activity',source=source,target=target,round_hash=round_hash,nonce=nonce)
                    require(verify(frame,self.network,'pq-active',node)=={'source':source,'target':target,'round':round_hash,'nonce':nonce},'Activity response')
                    return frame
                except (ValueError,OSError,TimeoutError,InvalidSignature,InvalidTag):return None
        values=await asyncio.gather(*(one(node) for node in tuple(self.contacts)))
        return [v for v in values if v is not None]

    async def replies(self,ids,method,*,on_reply=None,**arguments):
        semaphore=asyncio.Semaphore(8)
        async def one(node):
            async with semaphore:
                try:
                    value=await self.request(node,method,**arguments)
                    if on_reply is not None:on_reply(node,value)
                    return node,value
                except (ValueError,OSError,TimeoutError,InvalidSignature,InvalidTag):return node,None
        return dict((node,value) for node,value in await asyncio.gather(*(one(n) for n in ids)) if value is not None)

    async def prepare_generation(self):
        chain=self.node.chain;path=chain._path(chain.tip_hash)
        require(len(path)>=self.state.activation,'Generation before activation root')
        prior=a.latest_generation(path,self.state.activation)
        if prior:
            require(path[-1][0][2]>=prior[0][2]+a.MIN_GENERATION_BLOCKS,'Generation recovery interval')
        nonce=secrets.token_hex(32)
        responsive=await self.replies(tuple(self.contacts),'ping',nonce=nonce)
        ids=sorted(n for n,value in responsive.items() if value==nonce)
        selected=a.committee(self.network,path[-1][0][0].hex(),[self.contacts[n] for n in ids])
        ids=[c['payload']['node'] for c in selected]
        ctx=a.generation(self.network,path[self.state.activation-1][0][0].hex(),
            prior[0][0].hex() if prior else a.NO_PREVIOUS,path[-1][0][0].hex(),selected)
        votes=await self.replies(ids,'generation-vote',context=ctx)
        valid=[]
        for node,vote in votes.items():
            try:
                require(verify(vote,self.network,'pq-generation',node)=={'generation':digest(ctx)},'Generation reply')
                valid.append(vote)
            except (ValueError,InvalidSignature):pass
        cert=a.generation_certificate(ctx,valid)
        self.state.prepare_anchor({'generation':cert,'slots':[]})
        return cert

    async def prepare_slot(self,height):
        from .threshold_runtime import coordinate
        chain=self.node.chain;anchor=a.latest_generation(chain._path(chain.tip_hash),self.state.activation)
        require(anchor is not None,'Generation has not been mined')
        ctx=a.slot_context(anchor[1]['context'],height)
        require(self.keys.node_id in t.members(ctx),'Only an anchored committee member coordinates sharing')
        pending=self.state.local('pq_pending_anchor')
        if pending:
            try:
                a.verify_payload(pending,chain._path(chain.tip_hash),self.state.activation,self.network)
                for record in pending['slots']:
                    if record['height']==height and record['certificate']['context']==ctx:return record
            except (ValueError,KeyError,TypeError):pass
        loop=asyncio.get_running_loop()
        def call(node,method,**fields):
            require(not self.closed,'PQ runtime is closed')
            future=asyncio.run_coroutine_threadsafe(self.request(node,method,
                anchor=anchor[0][0].hex(),height=height,**fields),loop)
            try:return future.result(35)
            except BaseException:future.cancel();raise
        worker=asyncio.create_task(asyncio.to_thread(coordinate,ctx,call))
        self._crypto_tasks.add(worker);worker.add_done_callback(self._crypto_tasks.discard)
        cert=await asyncio.shield(worker)
        record=a.slot_record(anchor[1]['context'],height,cert)
        self.state.prepare_anchor({'generation':None,'slots':[record]})
        return record

    async def complete_connection(self,source,target):
        from .evidence import event_selected
        ar,br,record=self._edge(source,target);chain=self.node.chain
        require(a.producer(chain.get_block(ar[0]))==self.keys.node_id,'Only own source is scheduled')
        name='pq_job:'+source;job=self.state.local(name)
        if job is None:job={'target':target,'done':False};self.state.set_local(name,job)
        require(job['target']==target,'Connection job cannot switch target')
        if job['done']:return job.get('proof')
        if job.get('candidates'):
            old=job['candidates'][0]['payload']['body']
            renew=job.get('renew_selection') or 'selection' not in job or 'nonce' not in old
            try:self._activity_round(source,target,old['round'])
            except ValueError:renew=True
            if renew:
                self.state.set_local('pq_archived_job:'+source+':'+digest(job['candidates']),job)
                for key in ('candidates','selection','core','pieces','renew_selection'):job.pop(key,None)
                self.state.set_local(name,job)
        cert=record['certificate'];ctx=cert['context'];ids=t.members(ctx)
        job['required_approvals']=ctx['quorum']
        if 'openings' not in job:
            challenge=secrets.token_hex(32)
            activity=await self.replies(tuple(self.contacts),'ping',nonce=challenge)
            require(sum(reply==challenge for reply in activity.values())>=3,'Three responsive witnesses required')
            replies=await self.replies(ids,'open',source=source);openings=[]
            for node,frame in sorted(replies.items()):
                try:
                    require(frame['payload']['node']==node,'Opening identity')
                    t.check_opening({'context':ctx,'manifest':cert['manifest']},frame);openings.append(frame)
                except (ValueError,KeyError,TypeError,InvalidSignature):pass
            random=p.edge_random(self.network,ar[2],ar[1].hex(),g.result(cert,openings))
            job['openings']=openings;job['selected']=event_selected(random)
            if not job['selected']:job['done']=True
            self.state.set_local(name,job)
        if job['done']:return None
        random=p.edge_random(self.network,ar[2],ar[1].hex(),g.result(cert,job['openings']))
        if 'candidates' not in job:
            job['candidates']=await self.activity(source,target)
            require(len(job['candidates'])>=3,'Active witnesses pending')
            self.state.set_local(name,job)
        voters=self._activity_round(source,target,job['candidates'][0]['payload']['body']['round'])
        job['required_approvals']=t.parameters(len(voters))[1]
        if 'selection' not in job:
            proposal=p.selection_body(self.network,source,target,ctx,job['candidates'])
            contacts=[self.contacts[f['payload']['node']] for f in proposal['candidates']]
            replies=await self.replies(voters,'selection-vote',source=source,target=target,candidates=proposal['candidates'],contacts=contacts)
            expected={'selection':digest(proposal)}
            votes=[]
            for node,vote in replies.items():
                try:
                    require(verify(vote,self.network,'pq-selection',node)==expected,'Selection reply');votes.append(vote)
                except (ValueError,InvalidSignature):pass
            job['selection']=p.selection_certificate(self.network,source,target,ctx,job['candidates'],votes,voters)
            self.state.set_local(name,job)
        if 'core' not in job:
            chosen=p.selected(job['selection'],ctx,self.network,source,target,random,voters)
            pieces=job.setdefault('pieces',{})
            body=p.message(self.network,source,target,ar[2],ar[1].hex(),job['selection'],random)
            def save_piece(node,frame):
                if not isinstance(frame,dict):return
                try:require(verify(frame,self.network,'pq-connection',node)==body,'Witness connection context')
                except (ValueError,KeyError,TypeError,InvalidSignature):return
                pieces[node]=frame
                self.state.set_local(name,job)
            await self.replies([node for node in chosen if node not in pieces],'witness',on_reply=save_piece,
                source=source,target=target,openings=job['openings'],selection=job['selection'])
            if any(node not in pieces for node in chosen):
                job['renew_selection']=True
                self.state.set_local(name,job)
                raise ValueError('Witness signatures pending')
            core={'openings':job['openings'],'selection':job['selection'],
                  'witnesses':p.bundle(body,[pieces[node] for node in chosen])}
            p.verify_core(core,self.network,chain.get_block(ar[0]),chain.get_block(br[0]),ar[2],record,voters)
            job['core']=core;self.state.set_local(name,job)
        core=job['core']
        receipt=await self._crypto(lambda _,locks:p.source_receipt(self.keys,locks,self.network,core))
        target_node=a.producer(chain.get_block(br[0]))
        target_receipt=await self.request(target_node,'target-receipt',source=source,target=target,core=core,receipt=receipt)
        proof={'core':core,'source_receipt':receipt,'target_receipt':target_receipt}
        self.state.add_proof(proof);job.update(done=True,proof=proof);self.state.set_local(name,job)
        await self.publish('proof',proof)
        return proof

    async def background(self):
        chain=self.node.chain;path=chain._path(chain.tip_hash)
        if len(path)<self.state.activation or len(self.contacts)<3:return
        pending=self.state.local('pq_pending_anchor')
        waiting_anchor=False
        if pending:
            try:a.verify_payload(pending,path,self.state.activation,self.network);waiting_anchor=True
            except (ValueError,KeyError,TypeError):pass
        current=a.latest_generation(path,self.state.activation)
        if current is None:
            if not waiting_anchor:await self.prepare_generation()
            return
        # A deterministic proposer reduces duplicate work; failover is selected
        # from live authenticated replies, without changing the agreed slot.
        ids=[c['payload']['node'] for c in current[1]['context']['members']]
        nonce=secrets.token_hex(32);live=await self.replies(ids,'ping',nonce=nonce)
        live=sorted(n for n,value in live.items() if value==nonce)
        _,quorum=t.parameters(len(ids))
        if not waiting_anchor:
            try:
                if len(live)<quorum:
                    if path[-1][0][2]>=current[0][2]+a.MIN_GENERATION_BLOCKS:await self.prepare_generation()
                elif live[0]==self.keys.node_id:
                    # The next block can carry a commitment for the block after it.
                    for height in range(len(path)+1,len(path)+a.MAX_FUTURE_HEIGHTS+1):
                        if a.find_slot(path,self.state.activation,height) is None:
                            await self.prepare_slot(height)
                            self._sharing_failures=0
                            break
            except (ValueError,OSError,TimeoutError) as error:
                self.last_error=type(error).__name__
                self._sharing_failures+=1
                # A peer may answer a health ping but fail the sharing protocol.
                # Recover only future slots, after repeated failures and the same
                # PoW interval required for an unavailable committee.
                if self._sharing_failures>=3 and path[-1][0][2]>=current[0][2]+a.MIN_GENERATION_BLOCKS:
                    try:
                        await self.prepare_generation()
                        self._sharing_failures=0
                    except (ValueError,OSError,TimeoutError):pass
        for row,block in path[self.state.activation:]:
            if a.producer(block)!=self.keys.node_id:continue
            found=a.find_slot(path[:row[2]],self.state.activation,row[2])
            if found is None:continue
            job=self.state.local('pq_job:'+row[0].hex())
            if job and job['done']:continue
            children=chain.connection.execute('SELECT hash FROM blocks WHERE parent=? ORDER BY hash',(row[0],)).fetchall()
            if not children:continue
            target=job['target'] if job else children[0][0].hex()
            name='pq_job:'+row[0].hex()
            job=job or {'target':target,'done':False}
            job['attempts']=job.get('attempts',0)+1;job['last_attempt']=int(time.time())
            self.state.set_local(name,job)
            try:
                await self.complete_connection(row[0].hex(),target)
                job=self.state.local(name);job['last_error']=None;job['last_progress']=int(time.time())
            except (ValueError,OSError,TimeoutError) as error:
                job=self.state.local(name);job['last_error']=type(error).__name__
                self.last_error=type(error).__name__
            self.state.set_local(name,job)
            # Failed old jobs must not starve later source blocks.

    async def refresh(self):
        if self.closed:return
        if self.legacy is not None:await self.legacy.refresh()
        self.parts.expire(max(60,self.node.timeout))
        for key,proof in tuple(self.deferred.items()):
            try:
                body=self.proof_message(proof)
                required=[body['source'],body['target'],self.proof_round(proof)]
                if not all(self.node.chain.has_block(bytes.fromhex(h)) for h in required):
                    if (key in self.providers and key not in self.support_tasks and len(self.support_tasks)<4
                            and time.monotonic()>=self.support_retry.get(key,0)
                            and self.node.chain._row(self.node.chain.tip_hash)[2]>=body['height']-1):
                        self.support_tasks[key]=self.spawn(self.fetch_support(key,proof))
                    continue
                changed=self.state.add_proof(proof);self.deferred.pop(key,None)
                self.providers.pop(key,None);self.support_retry.pop(key,None)
                if changed:self.spawn(self.publish('proof',proof))
            except Exception as error:
                self.last_error=type(error).__name__;self.deferred.pop(key,None)
                self.providers.pop(key,None);self.support_retry.pop(key,None)
        if self.node.pq_auto and time.monotonic()>=self._next_background and (self.tick is None or self.tick.done()):
            self._next_background=time.monotonic()+10
            self.tick=self.spawn(self.background())

    async def close(self):
        self.closed=True;self.parts.close()
        for session in tuple(self.node._sessions.values()):
            channel=getattr(session,'pq_channel',None)
            if channel:channel.close()
        tasks=tuple(self.tasks)
        for _,future in tuple(self.calls.values()):
            if not future.done():future.cancel()
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        await asyncio.gather(*tuple(self._crypto_tasks),return_exceptions=True)
        if self.legacy is not None:await self.legacy.close()
        for _,future in self.calls.values():
            if not future.done():future.cancel()
