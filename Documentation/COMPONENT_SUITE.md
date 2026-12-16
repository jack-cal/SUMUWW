# SUMUWW component suite — 16 December 2026

Update every validating full node and ordinary wallet before **block 9,600**. The connection-proof candidate certificate and renewal rules activate at that height.

| Component | Version | Download | Source |
|---|---|---|---|
| Windows full node, wallet and miner | 0.57.80 | [Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-PC-0.57.80.zip) | [Source](../PC/Source) |
| Android full node, wallet and miner | 0.7.15 | [Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-Android-0.7.15.apk) | [Source](../Android/Source) |
| Windows ordinary wallet | 1.0.21 | [Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-Wallet-1.0.21.zip) | [Source](../Wallet/Desktop) |
| Android ordinary wallet | 1.1.20 | [Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-Wallet-Android-1.1.20.apk) | [Source](../Wallet/Source) |
| Local block explorer | 0.4.13 | [Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-Explorer-0.4.13.exe) | [Source](../Explorer/Source) |
| P2P Full — SMW/BTC trading | 0.3.8 | [Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-P2P-Full-0.3.8.zip) | [Source](../P2P/Source) |
| P2P Light — SMW/BTC trading | 0.3.8 | [Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-P2P-Light-0.3.8.zip) | [Source](../P2P/Source) |

## Installation and existing data

Extract each complete Windows ZIP. Keep encrypted wallet backups and existing data directories. Ordinary wallets validate and synchronize the chain locally; Explorer reads a selected node database without changing it. The full-node/miner applications and ordinary wallets have separate interfaces and profiles.

The Windows full node and both ordinary wallets aim for 10 outbound peers. Most connections relay blocks and transactions. A verified backup can relay blocks, and a spare slot can briefly check an 11th peer. Up to 117 inbound connections are possible, or 115 with 10 outbound. The default limit is 125 in total.

Android ordinary wallet 1.1.14 uses org.sumuww.wallet.current and a newly generated signing key. The Android node 0.6.103 also uses this new signing identity. Neither package can update an installation signed with a different key. Keep the installed app and its data until an encrypted wallet backup and a working recovery method are secured.

P2P Full requires synchronized unpruned Bitcoin Core with txindex. Light verifies Bitcoin headers and transaction inclusion using TLS servers and is not full Bitcoin validation. Both require a synchronized SUMUWW node and the height-9100 HTLC rule. Read the [setup and recovery guide](../P2P/Source/BITCOIN_SETUP.md).

## Current behavior

Android 0.6.103 starts its own validating node and CPU miner. After the first local verification it resumes at the last verified block. It rechecks the stored history if the record is missing or inconsistent. The first check can take several minutes.

On restart, the Windows node resumes from the last locally verified block and validates new blocks. The first upgrade from an older database performs a full local check. The node also checks the stored history if its verification record is missing or inconsistent. The Windows node mines locally, validates completed blocks received from peers and relays them. It rejects mobile mining work requests and solution submissions.

Fees use live local pending-queue observations. Block issuance, fees and total rewards are reported separately; wallet-specific received amounts are not confused with block totals. Transaction replacement records survive restart. The node exposes signed-transaction checks/submission, chain queries and ordered data records. The source reference does not hold private keys or provide a separate signing application.

Multisig/output-lock validation is available only for explicitly activated isolated tests. No public activation is scheduled. Existing valid history, wallet formats, issuance and halvings are preserved. The source-block 9,600 proof rule requires updated validating software. The current height-9000 rules and the separate height-9100 HTLC rule still apply.

All 34 existing UI languages and language preferences are retained. [Current node documentation](../PC/Source/docs).

[Current payment policy](PAYMENT_POLICY.md) · [16 November release notes](RELEASE_NOTES_20261116.md)

After a valid version reply, the node gives its peer time to acknowledge it. If two outgoing connections reach the same node, it keeps an available route until one has synchronized.
