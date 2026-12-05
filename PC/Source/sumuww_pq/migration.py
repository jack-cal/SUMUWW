"""Explicit fee-confirmed movement of mature coins to a PQ wallet."""
from sumuww.transaction import Transaction,TxInput,TxOutput
from sumuww.primitives import checked_amount_sum,coinbase_is_mature
from sumuww.fees import PaymentPlan,virtual_size,estimate_fee
from .crypto import require

def plan(chain,source_script,target_script):
    from .wallet import is_pq as is_script
    height=chain._row(chain.tip_hash)[2]+1
    require(chain.pq_policy is not None and chain.pq_policy.active_at(height),
            'The scheduled post-quantum rules are not active')
    require(is_script(target_script),'A post-quantum recipient is required')
    require(target_script!=source_script,'Use a different post-quantum wallet')
    pending={(i.prev_txid, i.prev_index) for tx in chain.mempool_transactions() for i in tx.inputs}
    inputs=[];prevouts=[]
    for point,coin in chain.list_utxos(source_script):
        if point in pending or coin.coinbase and not coinbase_is_mature(coin.height,height):continue
        inputs.append(TxInput(*point));prevouts.append(coin.output)
    require(inputs,'No mature confirmed coins are available to migrate')
    require(len(inputs)<=5000,'Migrate a smaller input batch first')
    total=checked_amount_sum(o.value for o in prevouts)
    witness=(bytes(3310),bytes(1952)) if is_script(source_script) else (bytes(71),bytes(33))
    padded=tuple(TxInput(i.prev_txid,i.prev_index,witness=witness) for i in inputs)
    size=virtual_size(Transaction(2,padded,(TxOutput(total,target_script),)))
    require(size<=100_000,'Migration exceeds the transaction size limit')
    quote=estimate_fee(chain,size)
    fee=quote['fee_units'];require(total>fee,'Available coins do not cover the migration fee')
    quote['estimated_vsize']=size
    tx=Transaction(2,tuple(inputs),(TxOutput(total-fee,target_script),))
    return PaymentPlan(tx,tuple(prevouts),quote,chain.network.genesis.block_hash().hex())
