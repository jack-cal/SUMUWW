"""Certified active candidates, split PQ witness signatures and paired receipts."""
from hashlib import sha256
from sumuww.link_crypto import slot as connection_slot
from sumuww.link_selection import witness_lock
from .crypto import canonical,digest,raw,require,verify,identifier,SUITE,PUBLIC_SIZE,SIGNATURE_SIZE
from .evidence import split_signatures,join_signatures,sample,event_selected
from . import threshold,agreement,anchoring


def active(identity,network,source,target,round_hash=None,nonce=None):
    raw(source,32);raw(target,32)
    round_hash=round_hash or target;raw(round_hash,32)
    nonce=nonce or round_hash;raw(nonce,32)
    return identity.signed(network,'pq-active',{'source':source,'target':target,'round':round_hash,'nonce':nonce})


def selection_body(network,source,target,slot_ctx,presences):
    require(type(presences) is list and len(presences)>=3,'Three active candidate identities required')
    canonical(presences)
    ordered=sorted(presences,key=lambda f:f['payload']['node']);ids=[]
    round_hash=ordered[0]['payload']['body']['round'];raw(round_hash,32)
    nonce=ordered[0]['payload']['body']['nonce'];raw(nonce,32)
    for frame in ordered:
        require(verify(frame,network,'pq-active')=={'source':source,'target':target,'round':round_hash,'nonce':nonce},'Candidate presence connection')
        ids.append(frame['payload']['node'])
    require(len(set(ids))==len(ids),'Duplicate candidate')
    return {'source':source,'target':target,'slot':threshold.members(slot_ctx) and slot_ctx['slot'],
            'context':digest(slot_ctx),'round':round_hash,'nonce':nonce,'candidates':ordered}


def selection_vote(identity,locks,network,source,target,ctx,presences,known_active,electorate=None):
    body=selection_body(network,source,target,ctx,presences)
    voters=threshold.members(ctx) if electorate is None else electorate
    require(identity.node_id in voters,'Selection voter outside anchored roster')
    candidates={f['payload']['node'] for f in body['candidates']}
    # No neighbor-only shortlist. An honest voter includes all locally verified
    # active identities for this exact connection, not merely selected peers.
    require(set(known_active)==candidates,'Candidate set differs from independently observed active nodes')
    return locks.sign(identity,network,'pq-selection',digest([ctx['slot'],source,target,body['round'],body['nonce']]),{'selection':digest(body)})


def selection_certificate(network,source,target,ctx,presences,votes,electorate=None):
    body=selection_body(network,source,target,ctx,presences)
    ids=threshold.members(ctx) if electorate is None else electorate
    require(type(votes) is list and threshold.parameters(len(ids))[1]<=len(votes)<=len(ids),'Selection approval quorum')
    ordered=sorted(votes,key=lambda f:f['payload']['node']);seen=[]
    for frame in ordered:
        require(verify(frame,network,'pq-selection')=={'selection':digest(body)},'Selection approval')
        seen.append(frame['payload']['node'])
    require(len(set(seen))==len(seen) and set(seen)<=set(ids),'Selection voter identities')
    return {'body':body,'votes':ordered}


def selected(cert,ctx,network,source,target,random,electorate=None):
    require(type(cert) is dict and set(cert)=={'body','votes'},'Candidate certificate fields')
    require(selection_certificate(network,source,target,ctx,cert['body']['candidates'],cert['votes'],electorate)==cert,'Candidate certificate context')
    require(event_selected(random),'Random event does not request a proof')
    return sample(random,[f['payload']['node'] for f in cert['body']['candidates']])


def edge_random(network,height,parent,secret):
    slot=connection_slot(network,height,parent)
    return sha256(bytes.fromhex(slot)+secret).digest()


def message(network,source,target,height,parent,selection,random):
    return {'network':network,'source':source,'target':target,'height':height,
            'slot':connection_slot(network,height,parent),'selection':digest(selection),'random':random.hex()}


def witness(identity,locks,body,selected_ids):
    require(identity.node_id in selected_ids,'Identity not selected')
    return locks.sign(identity,body['network'],'pq-connection',witness_lock(body),body)


def bundle(body,frames):
    require(type(frames) is list and len(frames)==3,'Three witness signatures required')
    for frame in frames:require(verify(frame,body['network'],'pq-connection')==body,'Witness connection context')
    return {'message':body,'public':[f['public'] for f in frames],
            'bundles':split_signatures([raw(f['signature'],SIGNATURE_SIZE) for f in frames])}


def source_receipt(identity,locks,network,core):
    attachment=digest(core)
    return locks.sign(identity,network,'pq-source-receipt',attachment,{'attachment':attachment})


def target_receipt(identity,locks,network,core,receipt):
    body={'attachment':digest(core),'source_receipt':digest(receipt)}
    return locks.sign(identity,network,'pq-target-receipt',digest(body),body)


def selection_for_edge(openings,selection,network,source,target,height,record,electorate=None):
    cert=record['certificate'];ctx=cert['context'];parent=source.header.previous_hash.hex()
    random=edge_random(network,height,parent,agreement.result(cert,openings))
    a,b=source.block_hash().hex(),target.block_hash().hex()
    require(target.header.previous_hash==source.block_hash() and record['height']==height,'Direct child connection')
    chosen=selected(selection,ctx,network,a,b,random,electorate)
    return chosen,message(network,a,b,height,parent,selection,random)


def verify_core(core,network,source,target,height,record,electorate=None):
    require(type(core) is dict and set(core)=={'openings','selection','witnesses'},'Attachment fields')
    chosen,expected=selection_for_edge(core['openings'],core['selection'],network,source,target,height,record,electorate)
    witnesses=core['witnesses'];require(type(witnesses) is dict and set(witnesses)=={'message','public','bundles'} and witnesses['message']==expected,'Witness message')
    require(type(witnesses['public']) is list and len(witnesses['public'])==3,'Witness key count')
    ids=[identifier(raw(p,PUBLIC_SIZE)) for p in witnesses['public']]
    require(ids==chosen,'Wrong selected witnesses')
    for node,public,signature in zip(ids,witnesses['public'],join_signatures(witnesses['bundles'])):
        frame={'payload':{'suite':SUITE,'network':network,'kind':'pq-connection','node':node,'body':expected},
               'public':public,'signature':signature.hex()}
        verify(frame,network,'pq-connection',node)
    return source.block_hash(),target.block_hash(),expected['slot']


def verify_proof(proof,network,source,target,height,record,electorate=None):
    require(type(proof) is dict and set(proof)=={'core','source_receipt','target_receipt'},'Paired proof fields')
    core=proof['core'];result=verify_core(core,network,source,target,height,record,electorate)
    require(verify(proof['source_receipt'],network,'pq-source-receipt',anchoring.producer(source))=={'attachment':digest(core)},'Source receipt')
    require(verify(proof['target_receipt'],network,'pq-target-receipt',anchoring.producer(target))==
            {'attachment':digest(core),'source_receipt':digest(proof['source_receipt'])},'Target receipt')
    return result
