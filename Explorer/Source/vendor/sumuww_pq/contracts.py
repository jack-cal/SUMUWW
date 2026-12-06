"""Bounded ML-DSA multisignature, time locks and hash-time-lock contracts.

The existing Chain enforces transaction finality and relative coin age. This
module checks the output's exact template, required keys and lock constraints.
It is not a general-purpose script interpreter.
"""
from dataclasses import replace
from hashlib import sha256
from .crypto import canonical,parse,require,raw,PUBLIC_SIZE,SIGNATURE_SIZE
from .backend import MLDSA65PublicKey
from .wallet import signing_message

PREFIX=b'\x53\x20'
CONTEXT=b'SUMUWW-PQ-CONTRACT-1'
MAX_TEMPLATE=65_536


def is_contract(script):return type(script) is bytes and len(script)==34 and script[:2]==PREFIX


def multisig(required,public_keys,lock_kind='none',lock_value=0):
    value={'version':1,'kind':'multisig','required':required,
           'keys':[p.hex() for p in public_keys],'lock':lock_kind,'value':lock_value}
    validate(value)
    return value


def htlc(secret_hash,receiver,refund,height):
    value={'version':1,'kind':'htlc','hash':secret_hash.hex(),
           'receiver':receiver.hex(),'refund':refund.hex(),'height':height}
    validate(value)
    return value


def validate(template):
    require(type(template) is dict and type(template.get('version')) is int and template['version']==1,'Contract version')
    kind=template.get('kind')
    if kind=='multisig':
        require(set(template)=={'version','kind','required','keys','lock','value'},'Multisig fields')
        keys=template['keys'];count=template['required'];lock=template['lock'];value=template['value']
        require(type(keys) is list and 1<=len(keys)<=16 and len(set(keys))==len(keys),'Multisig key count')
        for key in keys:raw(key,PUBLIC_SIZE)
        require(type(count) is int and 1<=count<=len(keys),'Multisig threshold')
        require(type(value) is int and type(lock) is str,'Lock types')
        valid={'none':value==0,'height':1<=value<500_000_000,
               'time':500_000_000<=value<=0xffffffff,'relative_height':1<=value<=65535,
               'relative_time':512<=value<=65535*512 and value%512==0}
        require(lock in valid and valid[lock],'Contract lock range')
    elif kind=='htlc':
        require(set(template)=={'version','kind','hash','receiver','refund','height'},'HTLC fields')
        raw(template['hash'],32);raw(template['receiver'],PUBLIC_SIZE);raw(template['refund'],PUBLIC_SIZE)
        require(template['receiver']!=template['refund'],'Distinct HTLC keys required')
        require(type(template['height']) is int and 17<=template['height']<500_000_000,'Refund height')
    else:raise ValueError('Unsupported PQ contract')
    require(len(canonical(template))<=MAX_TEMPLATE,'Contract size')
    return template


def script(template):
    validate(template)
    return PREFIX+sha256(CONTEXT+b'\0'+canonical(template)).digest()


def _check_lock(tx,index,kind,value):
    item=tx.inputs[index]
    if kind in ('height','time'):
        require((tx.lock_time<500_000_000)==(kind=='height') and tx.lock_time>=value
                and item.sequence!=0xffffffff,'Absolute contract lock')
    elif kind in ('relative_height','relative_time'):
        require(tx.version>=2 and not item.sequence&(1<<31),'Relative lock disabled')
        require(bool(item.sequence&(1<<22))==(kind=='relative_time'),'Relative lock unit')
        require(item.sequence&65535 >= (value//512 if kind=='relative_time' else value),'Relative lock duration')


def _message(tx,index,spent,network,template,branch):
    return signing_message(tx,index,spent,network)+b'\0'+canonical({'contract':template,'branch':branch})


def _selection(template,tx,index,branch,secret):
    if template['kind']=='multisig':
        require(branch=='multisig' and secret==b'','Multisig branch')
        _check_lock(tx,index,template['lock'],template['value'])
        return template['keys'],template['required']
    if branch=='claim':
        require(type(secret) is bytes and len(secret)==32 and sha256(secret).hexdigest()==template['hash'],'HTLC preimage')
        return [template['receiver']],1
    require(branch=='refund' and secret==b'','HTLC branch')
    _check_lock(tx,index,'height',template['height'])
    return [template['refund']],1


def sign(tx,index,spent,network,template,wallets,*,branch=None,secret=b''):
    validate(template)
    branch=branch or ('multisig' if template['kind']=='multisig' else 'claim')
    require(spent[index].script_pubkey==script(template),'Contract does not own input')
    allowed,count=_selection(template,tx,index,branch,secret)
    require(len(wallets)==count,'Required signer count')
    indexes=[allowed.index(wallet.public.hex()) for wallet in wallets]
    require(indexes==sorted(set(indexes)),'Unique signers in key order required')
    message=_message(tx,index,spent,network,template,branch)
    signatures=[{'key':i,'signature':wallet.key.sign(message,CONTEXT).hex()} for i,wallet in zip(indexes,wallets)]
    auth=canonical({'branch':branch,'secret':secret.hex(),'signatures':signatures})
    inputs=list(tx.inputs);inputs[index]=replace(inputs[index],witness=(canonical(template),auth))
    result=replace(tx,inputs=tuple(inputs))
    verify_input(result,index,spent,network)
    return result


def verify_input(tx,index,spent,network):
    witness=tx.inputs[index].witness
    require(len(witness)==2 and len(witness[0])<=MAX_TEMPLATE and len(witness[1])<=16*(SIGNATURE_SIZE*2+100),'Contract witness size')
    template=validate(parse(witness[0]))
    require(spent[index].script_pubkey==script(template),'Contract commitment mismatch')
    auth=parse(witness[1])
    require(type(auth) is dict and set(auth)=={'branch','secret','signatures'},'Contract authorization fields')
    require(type(auth['secret']) is str and len(auth['secret']) in (0,64),'Preimage size')
    secret=raw(auth['secret'],len(auth['secret'])//2)
    allowed,count=_selection(template,tx,index,auth['branch'],secret)
    signatures=auth['signatures']
    require(type(signatures) is list and len(signatures)==count,'Contract signature threshold')
    previous=-1;message=_message(tx,index,spent,network,template,auth['branch'])
    for entry in signatures:
        require(type(entry) is dict and set(entry)=={'key','signature'},'Contract signature fields')
        key=entry['key'];require(type(key) is int and previous<key<len(allowed),'Duplicate or unordered signer')
        MLDSA65PublicKey.from_public_bytes(raw(allowed[key],PUBLIC_SIZE)).verify(raw(entry['signature'],SIGNATURE_SIZE),message,CONTEXT)
        previous=key
    return True
