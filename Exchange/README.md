# SUMUWW Exchange Integration 0.1.0

[Download the complete package](https://github.com/jack-cal/SUMUWW/releases/download/exchange-v0.1.0/SUMUWW-Exchange-0.1.0.zip) · [Release and checksums](https://github.com/jack-cal/SUMUWW/releases/tag/exchange-v0.1.0)

Connect an exchange's existing deposit ledger and signing system to a SUMUWW node. This package provides persistent deposit indexing, ordered deposit/reversal events, UTXO reservation, external signing packages, and withdrawal submission with the same transaction after a timeout or restart.

Compatible node: **SUMUWW 0.57.72**. The distribution includes the unchanged node source, transaction SDK, an installable Python wheel, configuration, integration tests and an event-consumer example. The integration does not change SUMUWW consensus or the desktop application.

## Network

| Field | Value |
|---|---|
| Asset / smallest unit | SMW / yugeon |
| Decimal places | 8; 1 SMW = 100,000,000 yugeon |
| Genesis | `00000032e243a8c71b449b13c2da733dd329f308a75aa4358f3f22707a28af97` |
| Address format | Native P2WPKH; `sumuww` Bech32 prefix |
| Memo / destination tag | None |
| P2P / example RPC port | 18444 / 18443 |
| Transaction signature | secp256k1 ECDSA, strict DER, SIGHASH_ALL |
| Mining reward maturity | Spend height minus creation height must be at least 100 |

Select `sumuww` in configuration. The existing node reports its internal network identifier as `dora`; the adapter checks the canonical profile and genesis. Bitcoin addresses and other networks are rejected.

## Install

Use Python 3.12 or later in a dedicated virtual environment. In the extracted release directory:

```text
python -m venv .venv
```

Activate it using `.venv\Scripts\activate` on Windows or `source .venv/bin/activate` on Linux/macOS, then:

```text
python -m pip install wheels/sumuww_exchange-0.1.0-py3-none-any.whl
python -m sumuww_exchange --version
```

Dependency installation uses PyPI. Native cryptographic dependencies must support the host's Python and operating system. `requirements-node.txt` contains the node's complete pinned dependency list. `PROVENANCE.json` identifies the bundled source and `SHA256SUMS.txt` covers the files.

For development from this repository, build the release with `tools/build_package.py --output DIRECTORY --node-archive PATH`, using the matching PC source archive. Run the same tests against the extracted package before distributing it.

## Start the node

On a node host, use the released headless node:

```text
SUMUWW-node.exe peer --database data/node.sqlite --network sumuww --listen 0.0.0.0:18444 --allow-internet --rpc --rpc-port 18443 --rpc-token-file data/rpc-token
```

For a source deployment, extract the archive in `node-source`, install its `requirements.txt`, and use its node entry point with the same arguments:

```text
python sumuww_node_entry.py peer --database data/node.sqlite --network sumuww --listen 0.0.0.0:18444 --allow-internet --rpc --rpc-port 18443 --rpc-token-file data/rpc-token
```

Run the adapter on this host. RPC accepts authenticated IPv4 loopback connections only. The client does not forward its token through HTTP proxies or redirects. Restrict the service account and token-file permissions to the node and exchange operators. Keep public web clients separate from this administrative interface.

Copy `config.example.json` to `config.json`, then set the node token path, journal path and required confirmation count. Relative paths resolve against the configuration file's directory. **Six confirmations is an example policy, not an assurance of finality.** Set the exchange's own deposit policy before creating the journal. The journal refuses a different network or confirmation setting on reopening.

```text
python -m sumuww_exchange --config config.json health
python -m sumuww_exchange --config config.json run
```

`run` scans existing history in batches, then polls every ten seconds. It emits JSON status to stdout and failures to stderr. It does not create addresses, sign payments or automatically submit withdrawals. The node must report healthy, synchronized peers before new deposit credits or withdrawal submission. Stop with Ctrl+C. Run under the exchange's existing process supervisor for restart and alerting.

## Deposit addresses and credits

Generate P2WPKH deposit keys in the exchange's own custody system and register the corresponding address:

```text
python -m sumuww_exchange --config config.json register --account customer-123 --address SUMUWW_DEPOSIT_ADDRESS --birthday 1
python -m sumuww_exchange --config config.json sync
python -m sumuww_exchange --config config.json events --after 0 --limit 100
```

`birthday` is the first block height to consider. The index retains historical P2WPKH outputs, including spent outputs, so registering an address after the initial scan also finds its earlier deposits. Address ownership and birthday cannot be reassigned. Register deposit addresses only; registering an exchange change address would also classify its change as an incoming deposit.

Ordinary deposits become eligible after the configured confirmations. Coinbase deposits also require maturity for spending in the next block. No deposit credit is emitted while the scanner is behind the selected node tip. All amounts are integer yugeon; do not use floating-point SMW values.

Events are ordered by `sequence` and carry a content-bound `event_id`:

| Type | Consumer action |
|---|---|
| `deposit_confirmed` | Credit the specified account, amount and output |
| `deposit_reversed` | Reverse the earlier credit; apply the exchange's debt/hold policy if funds have already moved |
| `chain_reorganized` | Hold deposit crediting and withdrawals while reconciling the changed chain |

Deposit events contain `account`, `address`, `txid`, `output_index`, `amount_units`, `blockhash`, `height`, `coinbase`, `revision`, `genesis_hash`, `event_id` and `sequence`. An output reconfirmed after reversal gets a new revision and event ID.

Consume events **in sequence**, and commit the processed event ID, ledger change and cursor in the same database transaction. Delivery is replayable; exactly-once ledger effects require this consumer behavior. Do not deduplicate only by transaction ID: a transaction can pay multiple outputs, and a reversed output can reconfirm.

`examples/consume_events.py` demonstrates atomic application and duplicate rejection in a separate SQLite ledger:

```text
python -m sumuww_exchange --config config.json --output events.json events --after 0
python examples/consume_events.py --ledger example-ledger.sqlite --events events.json
```

The example records deposit deltas; it is not an exchange trading ledger. Integrate the same transaction boundary into the exchange's existing ledger, including withdrawal holds and reorganization handling.

## Withdrawals

Authorize the recipient, amount, fee limit and source address in the exchange's own system. Allocate an immutable request ID for each withdrawal:

```text
python -m sumuww_exchange --config config.json --output withdrawal-123.json prepare --request-id withdrawal-123 --source SUMUWW_CUSTODY_ADDRESS --recipient SUMUWW_RECIPIENT_ADDRESS --amount-units 100000000 --fee-rate 1 --max-fee-units 10000
```

The adapter selects mature unreserved outputs, reserves them transactionally, calculates the fee and creates change only when funded. Reusing an ID with identical parameters returns the stored transaction; changing its parameters is rejected. Fee rate is an explicit integer yugeon/vB; obtain the node's current recommendation through `estimatefee` before preparing. `--change-min-units` sets a minimum acceptable change amount. Amounts and rates above are examples, not current fee quotes.

The JSON contains the original authorized `request`, the `package` and its `review`. Review all outputs and the fee, not only the package ID. The external signer must validate the package against independently authorized withdrawal instructions. Never send private keys or wallet passwords to this adapter.

For every input, sign `review.inputs[].digest_hex` directly with secp256k1 ECDSA. Do not hash that 32-byte value again. Return strict DER without the sighash suffix and a compressed 33-byte public key:

```json
[
  {"input_index": 0, "public_key": "COMPRESSED_PUBLIC_KEY_HEX", "signature_der": "DER_SIGNATURE_HEX"}
]
```

The adapter verifies each signature and adds SIGHASH_ALL. This JSON format is `sumuww-external-signing-v1`, not PSBT. External-signature size estimates allow up to 73 bytes including sighash; the desktop wallet's own low-R signing policy remains unchanged. Smaller actual signatures can produce a slightly higher effective fee rate.

```text
python -m sumuww_exchange --config config.json attach --request-id withdrawal-123 --signatures-file signatures.json
python -m sumuww_exchange --config config.json broadcast --request-id withdrawal-123
python -m sumuww_exchange --config config.json refresh --request-id withdrawal-123
python -m sumuww_exchange --config config.json withdrawal --request-id withdrawal-123
```

`attach` persists the complete signed transaction before any network submission. On timeout, retry `broadcast` with **the same request ID**. It first queries the existing transaction and otherwise submits exactly the stored bytes. It never constructs a second payment or automatically increases fees. A conflict or node rejection leaves the request and reservations available for investigation.

States are `prepared`, `signed`, `broadcast`, `confirmed`, `not_found` and `reorg_review`. `not_found` does not mean safe cancellation: a transaction might still be held by other peers. Reservations are retained after preparation and are not automatically released, even for confirmed or abandoned requests. This prevents reuse of inputs already exported for offline signing. There is no fee-bump or cancellation command in this version. Refresh submitted withdrawals periodically; `run` does not refresh every withdrawal automatically.

## Chain reorganization

The scanner compares stored block hashes with the node's active chain. Changed history is rolled back and replayed atomically, and earlier credited deposits are reversed when they no longer qualify. Processing pauses. A withdrawal previously confirmed on a displaced block also causes a pause even when its confirmation was observed ahead of the scanner.

Consume all events, reconcile deposit reversals and withdrawal states with the exchange ledger, then acknowledge the current epoch and last event from `status`:

```text
python -m sumuww_exchange --config config.json status
python -m sumuww_exchange --config config.json resume --epoch 1 --acknowledged-event 25
python -m sumuww_exchange --config config.json sync
```

The epoch and event values above are placeholders. `resume` checks that they match the current journal and synchronized node. The operator's acknowledgement asserts that the exchange has completed reconciliation; the adapter cannot inspect an external ledger. Eligible deposits can then be credited again under new event IDs.

## Persistence and recovery

Use a local filesystem with reliable SQLite locking and keep one persistent journal per integration. Multiple local processes use the same journal and its reservations; never use independent journals to spend the same custody address. Back up the adapter and exchange ledger/cursor as a coordinated recovery point.

```text
python -m sumuww_exchange --config config.json backup --destination exchange-backup.sqlite
```

The backup command includes committed WAL data and checks SQLite integrity. Do not copy only an active `.sqlite` file while omitting its WAL. Restore by stopping adapter processes, retaining the old journal for recovery, and pointing configuration to the verified backup. Reconcile its cursor and pending withdrawals with the exchange ledger before resuming. Deleting a journal loses reservations and event history.

## Test

From the extracted package:

```text
python -m unittest discover -s tests -v
```

The tests start a real authenticated HTTP RPC node on loopback, mine an isolated regtest chain using public test keys, and exercise deposits, confirmations, reorganization, external signatures, duplicate requests, input reservations, response loss and restart. They do not access personal wallets, submit mainnet transactions or contact an exchange.

The exchange supplies its custody signer, account authorization, ledger integration, confirmation policy, operational monitoring and production acceptance tests. This package supplies the SUMUWW integration component; it does not grant an exchange listing or configure an exchange's private infrastructure.
