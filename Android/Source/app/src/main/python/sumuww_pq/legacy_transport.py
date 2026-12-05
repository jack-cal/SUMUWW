"""Historical links and preactivation peers retain their original authorization."""
from sumuww.link_crypto import POLICY,canonical,verify_frame
from sumuww.link_runtime import LinkRuntime
from .crypto import require


class State:
    def __init__(self,combined):
        self.combined=combined
        self.original=combined.legacy
        self.end_height=combined.activation

    def __getattr__(self,name):return getattr(self.original,name)

    def enabled(self,height):return height<self.end_height and self.original.enabled(height)

    def all_proofs(self):
        return [p for p in self.combined.all_proofs() if 'message' in p]

    def add_proof(self,proof):
        require(type(proof) is dict and 'message' in proof,'Legacy proof required')
        return self.combined.add_proof(proof)

    def proof(self,block_hash):
        envelope=self.combined.proof(block_hash)
        values=[] if envelope is None else [p for p in envelope['links'] if 'message' in p]
        return {'policy':POLICY,'links':values} if values else None


class Proxy:
    def __init__(self,target,**values):self._target=target;self.__dict__.update(values)
    def __getattr__(self,name):return getattr(self._target,name)


def runtime(node):
    state=State(node.chain.boundary)
    return LinkRuntime(Proxy(node,chain=Proxy(node.chain,boundary=state)))


def wrap(legacy,node,session,pq):
    payload={'domain':'sumuww-link-hello-v1','network':legacy.network,
        'nodeId':legacy.keys.node_id,'ownNonce':str(node.nonce),'peerNonce':str(session.nonce),
        'blockPolicy':POLICY,'contact':legacy.contact,'pq':pq}
    if getattr(session,'block_relay_only',False):payload['relay']='blocks'
    return legacy.keys.signed(payload)


def unwrap(frame,network,node,session):
    payload=verify_frame(frame)
    require(payload.get('domain')=='sumuww-link-hello-v1' and payload.get('network')==network
        and payload.get('blockPolicy')==POLICY and payload.get('ownNonce')==str(session.nonce)
        and payload.get('peerNonce')==str(node.nonce),'Legacy handshake binding')
    return payload.get('pq')
