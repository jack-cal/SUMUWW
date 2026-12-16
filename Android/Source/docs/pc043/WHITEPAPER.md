# SUMUWW Whitepaper

Edition 2.5 · 5 December 2026

SUMUWW (SMW) is a peer-to-peer currency with its own genesis block and ledger. Miners order payments into blocks through proof of work. Each full node checks the blocks independently. At randomly selected points, witnesses and the producers of two consecutive blocks sign their connection. Once a node verifies the completed proof, that pair anchors the history it can adopt.

## Transactions and ownership

The ledger records unspent transaction outputs (UTXOs). A payment consumes one or more outputs and creates new ones for the recipient and, when needed, for change. Each input must spend an existing, unspent output under its original conditions. Nodes check signatures and amounts and reject duplicate inputs. The difference between the input and output totals is the transaction fee.

New wallets use ML-DSA-65, a post-quantum signature scheme. An output to such a wallet commits to a hash of its public key. To spend it, the owner supplies the public key and a signature that binds the network, the transaction, the input being spent and the amounts and locking conditions of all its inputs. The node checks the public key against the commitment and verifies the signature.

Existing native P2WPKH outputs remain spendable with their original secp256k1 keys. A transfer to a post-quantum address spends the old output under its original rules and creates a new output protected by ML-DSA-65. Previously mined blocks and confirmed payments retain their history.

## Proof of work

Every block header commits to its parent and to its transactions. A valid header’s double SHA-256 (SHA-256d) hash must be at or below the target calculated for that branch. The target block interval is ten minutes. Under the current difficulty rule, Dark Gravity Wave v3 uses the preceding 24 blocks to adjust the target every ten blocks. Between adjustments, the target stays the same.

## Connection proofs

A connection proof binds the hashes of a specific parent block A and its direct child B. The producer of A collects the proof after B is known. Mining, block validation and propagation continue while the proof is assembled.

A distributed randomness beacon determines whether to request a proof, with a 20% probability. The beacon combines threshold BLS signature shares under a group key established by distributed key generation and anchored on the chain before A. The resulting value also selects three distinct witnesses from the responding candidates. For source blocks at height 9,600 and above, more than two thirds of the members of the anchored beacon group must attest the candidate list. A verifier uses the same beacon value and list to reproduce the selection.

Each witness signs the same A–B connection with Ed25519 and splits its 64-byte signature into two halves. The first halves form one bundle and the second halves form another. A bundle is compressed when doing so reduces its size. The producer of A signs the paired attachment, and the producer of B signs a receipt for it. Nodes relay this proof separately from the blocks. A verifier reconstructs all three witness signatures and checks both producers’ signatures against the exact block pair.

## Checkpoints and chain selection

When a node accepts a completed proof for A → B, it records B as a checkpoint. Every chain the node subsequently adopts must contain B at that height and therefore preserve A and the history leading to it. Even a branch with more cumulative work cannot replace that connection.

Beyond the checkpoint, the node selects the valid branch with the most cumulative proof of work. If work is equal, it prefers the branch with more distinct, nonconflicting proven connections, then the smaller tip hash in internal byte order. A later compatible proof can advance the checkpoint. Until a proof is complete, mining continues under the ordinary block rules.

## Issuance and mining rewards

One SMW equals 100,000,000 yugeon, the smallest unit. The subsidy is 50 SMW per block through height 149,999 and 25 SMW starting at height 150,000. It halves every 210,000 blocks thereafter, rounded down to whole yugeon. From height 6,870,000 the subsidy is zero.

The schedule totals **17,999,999.9769 SMW**, including the unspendable 50 SMW genesis reward. The maximum that can enter circulation is **17,999,949.9769 SMW**. A miner may claim up to the subsidy plus the fees of transactions in that block. Fees transfer existing SMW. A mining reward becomes spendable once the spending block is at least 100 heights above the reward block.
