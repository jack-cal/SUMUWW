"""Offline test vector shared by the Windows and Android wallet checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from sumuww import keystore
from sumuww.hd import entropy_to_mnemonic
from sumuww.profiles import SUMUWW
from sumuww.transaction import Transaction, TxInput, TxOutput
from sumuww_pq.app_wallet import SEED_MARKER
from sumuww_pq.wallet import sign_input, verify_input

def check(directory):
    with TemporaryDirectory(dir=directory) as folder:
        root = Path(folder)
        password = 'only-a-disposable-test-password'
        words = entropy_to_mnemonic(bytes(32))
        backup = SEED_MARKER + '\n' + words
        recovered = keystore.recover_hd_wallet(root/'fixture.json', password, backup, network=SUMUWW)
        assert recovered.address == 'sumuww1zdmc6ee5r8q0ng904j8pzxp453hek76upm089cy8lrdshp9g8krzsl3l9d7'
        legacy = keystore.recover_hd_wallet(root/'legacy.json', password, words, network=SUMUWW)
        assert legacy.address != recovered.address and legacy.script_pubkey.startswith(b'\x00\x14')
        sender = keystore.create_hd_wallet(root/'sender.json', password, network=SUMUWW)
        words = keystore.export_mnemonic(root/'sender.json', password, network=SUMUWW)
        assert words.split()[0] == SEED_MARKER and len(words.split()) == 25
        restored = keystore.recover_hd_wallet(root/'restored.json', password+'2', words, network=SUMUWW)
        assert restored.address == sender.address
        previous = [TxOutput(100000, sender.script_pubkey)]
        tx = Transaction(2, (TxInput(bytes(32), 0),), (TxOutput(98000, recovered.script_pubkey),))
        network = SUMUWW.genesis.block_hash().hex()
        signed = sign_input(tx, 0, previous, restored, network)
        assert verify_input(Transaction.deserialize(signed.serialize()), 0, previous, network)
