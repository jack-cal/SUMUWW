"""PoW-anchored membership and fresh, precommitted per-height randomness.

Fresh sharing cannot provide BLS's reusable arbitrary-input threshold signature.
Each certificate therefore commits a future source height BEFORE that source is
mined. A generation replacement affects future certificates only. Old anchors
remain available for old connections and cannot be overwritten by a new roster.
"""
import zlib
from .crypto import canonical,parse,digest,raw,require,verify,contact_key,MAX_FRAME
from . import threshold,agreement

POLICY='SUMUWW-PQ-ANCHORED-LINKS-1'
TAG=b'SMWQ\x01'
PRODUCER_TAG=b'SMWP\x01'
NO_PREVIOUS='00'*32
MIN_GENERATION_BLOCKS=12
MAX_FUTURE_HEIGHTS=64
MAX_ANCHOR_BYTES=800_000

def committee(network,round_hash,contacts):
    """Keep the complete responsive roster for this generation."""
    raw(network,32);raw(round_hash,32)
    by_id={c['payload']['node']:c for c in contacts}
    require(len(by_id)==len(contacts) and len(by_id)>=3,'Three distinct responsive nodes required')
    for c in by_id.values():contact_key(c,network)
    return [by_id[node] for node in sorted(by_id)]


def generation(network,root,previous,round_hash,contacts):
    for value in (network,root,previous,round_hash):raw(value,32)
    threshold.parameters(len(contacts))
    for contact in contacts:contact_key(contact,network)
    ordered=sorted(contacts,key=lambda c:c['payload']['node'])
    require(len({c['payload']['node'] for c in ordered})==len(ordered),'Duplicate generation member')
    return {'policy':POLICY,'network':network,'root':root,'previous':previous,
            'round':round_hash,'members':ordered}


def check_generation_context(ctx):
    require(type(ctx) is dict and set(ctx)=={'policy','network','root','previous','round','members'},'Generation context fields')
    require(generation(ctx['network'],ctx['root'],ctx['previous'],ctx['round'],ctx['members'])==ctx,'Generation context')


def generation_vote(identity,locks,ctx):
    check_generation_context(ctx)
    require(identity.node_id in [c['payload']['node'] for c in ctx['members']],'Generation voter outside roster')
    slot=digest([POLICY,ctx['network'],ctx['root'],ctx['previous'],ctx['round']])
    return locks.sign(identity,ctx['network'],'pq-generation',slot,{'generation':digest(ctx)})


def generation_certificate(ctx,votes):
    check_generation_context(ctx)
    ids=[c['payload']['node'] for c in ctx['members']]
    _,quorum=threshold.parameters(len(ids))
    require(type(votes) is list and quorum<=len(votes)<=len(ids),'Generation approval quorum')
    ordered=sorted(votes,key=lambda f:f['payload']['node'])
    seen=[]
    for frame in ordered:
        require(verify(frame,ctx['network'],'pq-generation')=={'generation':digest(ctx)},'Generation approval context')
        seen.append(frame['payload']['node'])
    require(len(set(seen))==len(seen) and set(seen)<=set(ids),'Generation approval identities')
    return {'context':ctx,'votes':ordered}


def check_generation(cert):
    require(type(cert) is dict and set(cert)=={'context','votes'},'Generation certificate fields')
    require(generation_certificate(cert['context'],cert['votes'])==cert,'Generation certificate order')
    return cert['context']


def slot_context(ctx,height):
    check_generation_context(ctx)
    require(type(height) is int and height>=1,'Future source height')
    slot=digest([POLICY,'source-height',digest(ctx),height])
    return threshold.context(ctx['network'],slot,ctx['round'],ctx['members'])


def slot_record(ctx,height,cert):
    actual,_=agreement.check_certificate(cert)
    require(actual==slot_context(ctx,height),'Precommitted slot context')
    return {'height':height,'certificate':cert}


def producer_output(node_id):
    from sumuww.transaction import TxOutput
    return TxOutput(0,b'\x6a\x25'+PRODUCER_TAG+raw(node_id,32))


def producer(block):
    outputs=[o for o in block.transactions[0].outputs if o.script_pubkey.startswith(b'\x6a\x25'+PRODUCER_TAG)]
    require(len(outputs)==1 and outputs[0].value==0 and len(outputs[0].script_pubkey)==39,'One PQ producer commitment required')
    return outputs[0].script_pubkey[7:].hex()


def outputs(payload):
    from sumuww.transaction import TxOutput
    data=zlib.compress(canonical(payload));key=raw(digest(payload),32)
    parts=[data[i:i+8000] for i in range(0,len(data),8000)]
    require(len(data)+len(parts)*49<=MAX_ANCHOR_BYTES,'PQ anchor exceeds block budget')
    result=[]
    for index,part in enumerate(parts):
        body=TAG+key+index.to_bytes(4,'big')+len(parts).to_bytes(4,'big')+part
        result.append(TxOutput(0,b'\x6a\x4d'+len(body).to_bytes(2,'little')+body))
    return tuple(result)


def payload(block):
    parts=[];key=None;total=None;size=0
    for output in block.transactions[0].outputs:
        s=output.script_pubkey
        if s.startswith(b'\x6a\x4d') and s[4:9]==TAG:
            require(output.value==0 and 49<len(s)<=8049 and int.from_bytes(s[2:4],'little')==len(s)-4,'PQ anchor chunk')
            k=s[9:41];index=int.from_bytes(s[41:45],'big');count=int.from_bytes(s[45:49],'big')
            require(index==len(parts) and 1<=count<=100 and (key is None or (key==k and total==count)),'PQ anchor chunk order')
            size+=len(s);require(size<=MAX_ANCHOR_BYTES,'PQ anchor byte budget')
            key=k;total=count;parts.append(s[49:])
    if not parts:return None
    require(len(parts)==total,'Incomplete PQ anchor')
    decoder=zlib.decompressobj();data=decoder.decompress(b''.join(parts),MAX_FRAME+1)
    require(len(data)<=MAX_FRAME and decoder.eof and not decoder.unconsumed_tail and not decoder.unused_data,'PQ anchor expansion')
    value=parse(data);require(digest(value)==key.hex(),'PQ anchor digest')
    return value


def verify_payload(value,path,activation,network):
    """Validate using only this block's ancestors, never local time/discovery."""
    require(type(value) is dict and set(value)=={'generation','slots'},'PQ anchor fields')
    require(type(value['slots']) is list and len(value['slots'])<=MAX_FUTURE_HEIGHTS,'PQ slot batch')
    height=len(path);require(height>=activation,'PQ anchor before activation')
    prior=latest_generation(path,activation)
    ctx=prior[1]['context'] if prior else None
    if value['generation'] is not None:
        ctx=check_generation(value['generation'])
        require(ctx['network']==network and ctx['root']==path[activation-1][0][0].hex(),'Generation activation ancestry')
        require(ctx['previous']==(prior[0][0].hex() if prior else NO_PREVIOUS),'Stale generation predecessor')
        ancestors={row[0].hex():row[2] for row,_ in path}
        require(ctx['round'] in ancestors,'Generation round is not an ancestor')
        minimum=prior[0][2]+MIN_GENERATION_BLOCKS if prior else activation-1
        require(ancestors[ctx['round']]>=minimum,'Generation recovery too early')
    require(ctx is not None,'An anchored generation is required')
    heights=[]
    for record in value['slots']:
        require(type(record) is dict and set(record)=={'height','certificate'},'Slot record fields')
        h=record['height'];require(type(h) is int and height<h<=height+MAX_FUTURE_HEIGHTS,'Slot must precede its source block')
        require(slot_record(ctx,h,record['certificate'])==record,'Slot certificate')
        require(find_slot(path,activation,h) is None,'Future height already precommitted')
        heights.append(h)
    require(heights==sorted(set(heights)),'Duplicate or unordered future slots')
    require(value['generation'] is not None or heights,'Empty PQ anchor')


def latest_generation(path,activation):
    for row,block in reversed(path[activation:]):
        value=payload(block)
        if value is not None and value['generation'] is not None:return row,value['generation']
    return None


def activity_electorate(path,activation):
    generation=latest_generation(path,activation)
    require(generation is not None,'Activity round needs an anchored generation')
    return [c['payload']['node'] for c in generation[1]['context']['members']]


def find_slot(path,activation,height):
    # Search old generations too: recovery cannot reroll a committed height.
    # A certificate must be mined strictly before its slot and at most the
    # consensus future window ahead. Older blocks cannot contain this height.
    for row,block in reversed(path[max(activation,height-MAX_FUTURE_HEIGHTS):min(height,len(path))]):
        value=payload(block)
        if value is not None:
            for record in value['slots']:
                if record['height']==height:return row,record
    return None
