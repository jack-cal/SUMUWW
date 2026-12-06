import asyncio
from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path
import tempfile
import shutil
import threading
import unittest

from sumuww.chain import Chain
from sumuww.peer import PeerNode
from sumuww.wallet import RegtestKey, sign_p2wpkh
from sumuww.address import encode_address
from sumuww.transaction import Transaction, TxInput, TxOutput
from sumuww.rpc import RpcServer, load_or_create_token
from sumuww_pq.crypto import Identity
from sumuww_pq.wallet import Wallet, sign_input, TX_CONTEXT
from sumuww.profiles import PQ_LAB
from sumuww_integration.transactions import create_package, inspect_package, attach_signatures, finalize_package, estimated_vsize
from sumuww_exchange.service import Exchange, NodeClient, IntegrationError


def signatures(package, wallet):
    view=inspect_package(package,'pq-lab')
    return [dict(input_index=i['input_index'],public_key=wallet.public.hex(),
                 signature_hex=wallet.key.sign(bytes.fromhex(i['message_hex']),bytes.fromhex(i['context_hex'])).hex())
            for i in view['inputs']]


class ExchangePQTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.key=Wallet();self.recipient=Wallet();self.identity=Identity();self.ready=Future()
        old=RegtestKey.from_int(43842)
        with Chain(self.root/'node.sqlite',network='pq-lab',pq_link_activation=101) as chain:
            previous=chain.mine(old.script_pubkey,100)[0].transactions[0]
            tx=Transaction(2,(TxInput(previous.txid(),0),),(TxOutput(previous.outputs[0].value-10000,self.key.script),))
            tx=sign_p2wpkh(tx,0,previous.outputs[0],old,low_r=True)
            chain.boundary.set_identity(self.identity);chain.submit_transaction(tx);chain.mine(self.key.script,1)
            self.funding=tx
        shutil.copyfile(self.root/'node.sqlite',self.root/'mirror.sqlite')
        self.thread=threading.Thread(target=self.run_node,daemon=True);self.thread.start();self.ready.result(30)
        self.exchange=Exchange(self.root/'exchange.sqlite',self.rpc,network='pq-lab',confirmations=2)
        self.addCleanup(self.close)

    def run_node(self):
        async def run():
            self.loop=asyncio.get_running_loop();self.stop=asyncio.Event()
            self.node=PeerNode(self.root/'node.sqlite',network='pq-lab',pq_link_activation=101,
                pq_identity=self.identity,pq_auto=False,discover_peers=False)
            self.server=RpcServer(lambda:self.node,load_or_create_token(self.root/'rpc.token'),port=0)
            await self.node.start();await self.server.start()
            self.mirror=PeerNode(self.root/'mirror.sqlite',network='pq-lab',pq_link_activation=101,
                pq_identity=Identity(),pq_auto=False,discover_peers=False,peers=(self.node.address,),poll_interval=.05)
            await self.mirror.start()
            for _ in range(400):
                if self.node.synchronization_info()['sync_state']=='ready':break
                await asyncio.sleep(.05)
            else:raise AssertionError('Authenticated peer did not synchronize')
            self.rpc=NodeClient('http://%s:%s/rpc'%self.server.address,self.root/'rpc.token');self.ready.set_result(True)
            try:await self.stop.wait()
            finally:await self.server.stop();await self.mirror.stop();await self.node.stop()
        try:asyncio.run(run())
        except BaseException as e:
            if not self.ready.done():self.ready.set_exception(e)
            else:raise

    def operate(self,action):
        async def run():
            result=action(self.node.chain)
            for _ in range(400):
                if self.mirror.chain.tip_hash==self.node.chain.tip_hash and self.node.synchronization_info()['sync_state']=='ready':return result
                await asyncio.sleep(.05)
            raise AssertionError('Peer did not acknowledge updated chain')
        return asyncio.run_coroutine_threadsafe(run(),self.loop).result(30)

    def sync(self):
        for _ in range(20):
            state=self.exchange.sync()
            if state['caught_up']:return state
        self.fail('Scanner did not catch up')

    def close(self):
        self.exchange.close();self.loop.call_soon_threadsafe(self.stop.set);self.thread.join(30)
        self.assertFalse(self.thread.is_alive());self.temp.cleanup()

    def test_rpc_deposit_withdrawal_confirmation_and_restart(self):
        self.exchange.register('customer',self.key.address);self.operate(lambda c:c.mine(self.key.script,1));self.sync()
        self.assertEqual(self.exchange.events()[0]['amount_units'],self.funding.outputs[0].value)
        self.assertTrue(self.rpc.call('validateaddress',{'address':self.key.address})['isvalid'])
        row=self.exchange.prepare('pq-1',self.key.address,self.recipient.address,100_000_000,fee_rate=2,max_fee_units=100_000)
        view=inspect_package(row['package'],'pq-lab')
        signed=self.exchange.attach('pq-1',signatures(row['package'],self.key))
        tx=finalize_package(signed['package'],'pq-lab')
        self.assertEqual(view['estimated_vsize'],(tx.weight()+3)//4)
        self.assertEqual(view['fee_units'],2*view['estimated_vsize'])
        self.assertEqual(tx.serialize(False).hex(),row['package']['unsigned_tx'])
        self.exchange.broadcast('pq-1');self.operate(lambda c:c.mine(self.key.script,2));self.sync()
        self.assertEqual(self.exchange.refresh('pq-1')['state'],'confirmed')
        self.exchange.close();self.exchange=Exchange(self.root/'exchange.sqlite',self.rpc,network='pq-lab',confirmations=2)
        self.assertEqual(self.exchange.refresh('pq-1')['signed'],signed['signed'])
        self.assertEqual(self.operate(lambda c:c.balance(self.recipient.script)),100_000_000)

    def test_no_change_fee_and_wrong_authorization_rejected(self):
        probe=Transaction(2,(TxInput(self.funding.txid(),0),),(TxOutput(1,self.recipient.script),))
        fee=estimated_vsize(probe,[self.key.script])
        package=create_package('pq-lab',[(self.funding.serialize().hex(),0)],
            [{'address':self.recipient.address,'amount_units':self.funding.outputs[0].value-fee}],self.key.address,fee_rate=1)
        view=inspect_package(package,'pq-lab');self.assertEqual(len(view['outputs']),1);self.assertEqual(view['fee_units'],fee)
        with self.assertRaises(ValueError):inspect_package(package,'sumuww')
        with self.assertRaises(Exception):attach_signatures(package,'pq-lab',signatures(package,self.recipient))
        valid=signatures(package,self.key)
        changed=create_package('pq-lab',[(self.funding.serialize().hex(),0)],
            [{'address':self.recipient.address,'amount_units':self.funding.outputs[0].value-fee-1}],self.key.address,fee_units=fee+1)
        with self.assertRaises(Exception):attach_signatures(changed,'pq-lab',valid)
        finalized=finalize_package(attach_signatures(package,'pq-lab',valid),'pq-lab')
        self.rpc.call('sendrawtransaction',{'hex':finalized.serialize().hex()})

    def test_withdraw_old_deposit_after_cutoff_and_keep_pq_change(self):
        self.operate(lambda chain:chain.mine(self.key.script,12))
        self.sync()
        old=RegtestKey.from_int(43842)
        source=encode_address(old.script_pubkey,network='pq-lab')
        args=('old-deposit',source,self.recipient.address,100_000_000)
        limits=dict(fee_rate=2,max_fee_units=100_000)
        with self.assertRaisesRegex(IntegrationError,'change addresses'):
            self.exchange.prepare(*args,**limits)
        row=self.exchange.prepare(*args,change_address=self.key.address,**limits)
        review=inspect_package(row['package'],'pq-lab')
        self.assertEqual([v['address'] for v in review['outputs']],[self.recipient.address,self.key.address])
        self.assertEqual(review['fee_units'],2*review['estimated_vsize'])
        with self.assertRaises(IntegrationError):
            self.exchange.prepare(*args,change_address=self.recipient.address,**limits)
        auth=[dict(input_index=item['input_index'],public_key=old.pubkey.hex(),
                   signature_der=old.sign_digest(bytes.fromhex(item['digest_hex']),low_r=True).hex())
              for item in review['inputs']]
        signed=self.exchange.attach(args[0],auth)
        raw=Transaction.deserialize(bytes.fromhex(signed['signed']))
        self.assertEqual(raw.serialize(False).hex(),row['package']['unsigned_tx'])
        self.exchange.broadcast(args[0])
        self.operate(lambda chain:chain.mine(self.key.script,2))
        self.sync()
        self.assertEqual(self.exchange.refresh(args[0])['state'],'confirmed')
        self.assertEqual(self.operate(lambda chain:chain.balance(self.recipient.script)),args[3])
        self.assertTrue(self.operate(lambda chain:dict(chain.list_utxos())[(raw.txid(),1)].output==raw.outputs[1]))

