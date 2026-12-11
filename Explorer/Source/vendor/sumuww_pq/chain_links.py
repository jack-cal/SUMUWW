"""PQ connection rules in the existing block engine and equal-work fork choice."""
from dataclasses import replace
from sumuww.link_state import LinkState
from sumuww.errors import StorageError,InvalidBlock
from .crypto import canonical,parse,digest,require
from . import anchoring as a,connection


class PQLinkState(LinkState):
    def __init__(self,chain,activation,legacy=None,*,read_only=False):
        super().__init__(chain,None)
        self.legacy=legacy
        require(type(activation) is int and activation>=1,'PQ link activation height')
        self.activation=self.selection_activation=activation
        self.identity_key=None
        if read_only:return
        c=chain.connection
        c.execute('SAVEPOINT pq_link_setup')
        try:
            c.execute('CREATE TABLE IF NOT EXISTS pq_link_config (one INTEGER PRIMARY KEY CHECK(one=1), config BLOB NOT NULL)')
            config=canonical({'policy':a.POLICY,'activation':activation,'network':self.network})
            old=c.execute('SELECT config FROM pq_link_config WHERE one=1').fetchone()
            if old is None:
                if c.execute('SELECT 1 FROM blocks WHERE height>=? LIMIT 1',(activation,)).fetchone():
                    raise StorageError('Existing post-activation history is preserved; PQ rules cannot reinterpret it')
                c.execute('INSERT INTO pq_link_config VALUES (1,?)',(config,))
            elif old[0]!=config:raise StorageError('PQ connection rules differ from this database')
            c.execute('CREATE TABLE IF NOT EXISTS link_proofs (id TEXT PRIMARY KEY, source BLOB NOT NULL, target BLOB NOT NULL, slot TEXT NOT NULL, body BLOB NOT NULL)')
            c.execute('CREATE INDEX IF NOT EXISTS link_proof_source ON link_proofs(source)')
            c.execute('CREATE INDEX IF NOT EXISTS link_proof_target ON link_proofs(target)')
            c.execute('CREATE TABLE IF NOT EXISTS link_local (name TEXT PRIMARY KEY, body BLOB NOT NULL)')
            c.execute('RELEASE pq_link_setup')
        except BaseException:
            c.execute('ROLLBACK TO pq_link_setup');c.execute('RELEASE pq_link_setup');raise

    def identity(self):
        raise RuntimeError('PQ identity must be supplied by the protected identity store')

    def prefer(self,path,old_path):
        if max(path[-1][0][2],old_path[-1][0][2])<self.activation and self.legacy is not None:
            return self.legacy.prefer(path,old_path)
        return super().prefer(path,old_path)

    def set_identity(self,identity):
        self.identity_key=identity

    def prepare_anchor(self,value):
        path=self.chain._path(self.chain.tip_hash)
        a.verify_payload(value,path,self.activation,self.network)
        a.outputs(value)
        self.set_local('pq_pending_anchor',value)

    def fee_view(self, chain):
        legacy = self.legacy.fee_view(chain) if self.legacy is not None else None
        return PQLinkState(chain, self.activation, legacy, read_only=True)

    def template_coinbase(self,coinbase,path):
        return self._coinbase(coinbase,path,estimate=False)

    def fee_coinbase(self,coinbase,path):
        return self._coinbase(coinbase,path,estimate=True)

    def _coinbase(self,coinbase,path,*,estimate):
        if not self.enabled(len(path)):
            return self.legacy.template_coinbase(coinbase,path) if self.legacy else coinbase
        require(estimate or self.identity_key is not None,'Protected PQ producer identity is locked')
        # Producer commitments have fixed length. Fee queries need no private key;
        # real mining still requires the protected producer identity above.
        producer=self.identity_key.node_id if self.identity_key is not None else '00'*32
        outputs=coinbase.outputs+(a.producer_output(producer),)
        pending=self.local('pq_pending_anchor')
        if pending is not None:
            try:
                a.verify_payload(pending,path,self.activation,self.network)
                outputs+=a.outputs(pending)
            except (ValueError,KeyError,TypeError):pass
        return replace(coinbase,outputs=outputs)

    def validate(self,block,path):
        if not self.enabled(len(path)):
            if self.legacy:self.legacy.validate(block,path)
            return
        try:
            a.producer(block);value=a.payload(block)
            if value is not None:a.verify_payload(value,path,self.activation,self.network)
        except Exception as error:
            raise InvalidBlock('Invalid PQ connection commitment') from error

    def verify_proof(self,proof):
        if type(proof) is dict and 'message' in proof:
            require(self.legacy is not None,'Legacy connection rules unavailable')
            source,target,slot=self.legacy.verify_proof(proof)
            require(self.chain._row(target)[2]<self.activation,'Legacy connection crosses PQ activation')
            return source,target,slot
        body=proof['core']['witnesses']['message']
        ar=self.chain._row(bytes.fromhex(body['source']));br=self.chain._row(bytes.fromhex(body['target']))
        require(self.enabled(ar[2]) and br[1]==ar[0] and br[2]==ar[2]+1,'PQ link must bind a direct child')
        # Only certificates in the source's ancestry count, strictly before it.
        found=a.find_slot(self.chain._path(ar[1]),self.activation,ar[2])
        require(found is not None,'Randomness was not committed before the source block')
        round_path=self.chain._path(bytes.fromhex(proof['core']['selection']['body']['round']))
        require(any(row[0]==br[0] for row,_ in round_path),'Activity round must include the exact target')
        voters=a.activity_electorate(round_path,self.activation)
        return connection.verify_proof(proof,self.network,self.chain.get_block(ar[0]),self.chain.get_block(br[0]),ar[2],found[1],voters)

    def proof(self,block_hash):
        rows=self.chain.connection.execute('SELECT body FROM link_proofs WHERE source=? OR target=? ORDER BY id',(block_hash,block_hash)).fetchall()
        return {'policy':a.POLICY,'links':[parse(r[0]) for r in rows]} if rows else None

    def ingest(self,envelope):
        if envelope is None:return
        require(type(envelope) is dict and set(envelope)=={'policy','links'} and envelope['policy']==a.POLICY,'PQ attachment policy')
        require(type(envelope['links']) is list,'PQ attachment list')
        canonical(envelope)
        for proof in envelope['links']:self.add_proof(proof)

    def open_committed(self,store,source_hash):
        row=self.chain._row(bytes.fromhex(source_hash))
        require(self.enabled(row[2]),'Source precedes PQ activation')
        found=a.find_slot(self.chain._path(row[1]),self.activation,row[2])
        require(found is not None,'No prior committed randomness for source')
        return store.open(found[1]['certificate'])
