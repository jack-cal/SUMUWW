"""Read-only indexing fixtures; transaction consensus is tested in the node."""
import unittest
from hashlib import sha256
import server
import test_explorer as support
from sumuww.transaction import Transaction,TxInput,TxOutput
from sumuww.primitives import hash_to_display
from sumuww_pq.wallet import Wallet
from sumuww_pq import contracts
from sumuww_pq.crypto import canonical

class PQReaderTests(unittest.TestCase):
    setUp=support.ExplorerTests.setUp
    tearDown=support.ExplorerTests.tearDown
    make=support.ExplorerTests.make
    add=support.ExplorerTests.add

    def test_addresses_balances_history_and_contract_are_read_only(self):
        wallets=[Wallet() for _ in range(3)]
        template=contracts.multisig(2,[w.public for w in wallets], 'relative_height',7)
        outputs=(TxOutput(100000,wallets[0].script),TxOutput(100000,contracts.script(template)))
        funding=Transaction(2,(TxInput(self.tx.txid(),0),),outputs)
        parent=self.make(self.two,3,transactions=(funding,));self.add(parent,3)
        spending=Transaction(2,(TxInput(funding.txid(),1,witness=(canonical(template),b'fixture')),),
            (TxOutput(90000,wallets[1].script),))
        self.c.execute('INSERT INTO mempool(txid,raw) VALUES (?,?)',(spending.txid(),spending.serialize()))
        self.c.commit();before=sha256(self.db.read_bytes()).digest()
        self.explorer.refresh(force=True)
        funding_view=self.explorer.run('transaction',hash_to_display(funding.txid()))
        for output,view in zip(outputs,funding_view['outputs']):
            self.assertEqual(server.decode_address(view['address'],network='sumuww'),output.script_pubkey)
            result=self.explorer.run('address',view['address'])
            self.assertGreaterEqual(result['total_transactions'],1)
        info=self.explorer.run('transaction',hash_to_display(spending.txid()))['inputs'][0]['spending_conditions']
        self.assertEqual(info['algorithm'],'ML-DSA-65');self.assertEqual(info['required_signatures'],2)
        self.assertTrue(info['decoded_only']);self.assertEqual(info['lock_value'],7)
        self.assertEqual(sha256(self.db.read_bytes()).digest(),before)

if __name__=='__main__':unittest.main()
