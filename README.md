# SUMUWW (SMW)

Validating full nodes and ordinary wallets enforce the connection-proof candidate certificate and renewal rules from **block 9,600**.

SUMUWW is an independent SHA-256d proof-of-work coin with asynchronous connection proofs. Nodes select the chain with the most cumulative work that preserves verified connection checkpoints. Existing wallets, valid chain history, issuance and halvings are preserved.

## Exchange integration

[SUMUWW Exchange Integration 0.1.1](Exchange/README.md) provides deposit tracking and externally signed withdrawals for exchange systems.

[Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261207-pq-wallets/SUMUWW-Exchange-0.1.1.zip) · [Source and setup](Exchange) · [Release](https://github.com/jack-cal/SUMUWW/releases/tag/updates-20261207-pq-wallets)

## Current downloads — 16 December 2026

| Component | Version | Download | Source |
|---|---|---|---|
| Windows full node, wallet and miner | 0.57.80 | [Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-PC-0.57.80.zip) | [Source](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-Windows-Source-0.57.80.zip) |
| Android full node, wallet and miner | 0.7.15 | [Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-Android-0.7.15.apk) | [Source](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-Android-Source-0.7.15.zip) |
| Windows ordinary wallet | 1.0.21 | [Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-Wallet-1.0.21.zip) | [Source](Wallet/Desktop) |
| Android ordinary wallet | 1.1.20 | [Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-Wallet-Android-1.1.20.apk) | [Source](Wallet/Source) |
| Local block explorer | 0.4.13 | [Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-Explorer-0.4.13.exe) | [Source](Explorer/Source) |
| P2P Full — SMW/BTC trading | 0.3.8 | [Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-P2P-Full-0.3.8.zip) | [Source](P2P/Source) |
| P2P Light — SMW/BTC trading | 0.3.8 | [Download](https://github.com/jack-cal/SUMUWW/releases/download/updates-20261216-android-wallet/SUMUWW-P2P-Light-0.3.8.zip) | [Source](P2P/Source) |

[Release notes](https://github.com/jack-cal/SUMUWW/releases/tag/updates-20261216-android-wallet) · [Payment policy](Documentation/PAYMENT_POLICY.md) · [Whitepaper 2.5](Documentation/Whitepaper/WHITEPAPER.md) · [34-language reading editions](Documentation/Whitepaper/i18n/index.html) · [Installation and compatibility](Documentation/COMPONENT_SUITE.md)

## Latest changes

- Android and Android Wallet now deduct the fee from the full available balance before sending. The confirmation screen shows the recipient amount, fee and total.
- The PC and Android apps now include Whitepaper 2.5 in all 34 languages.
- Updated the P2P and Explorer source checksums and corrected the command-line peer configuration test.

- Invalid connection proofs no longer delay subsequent proofs. Repeated handshakes start synchronization only once per connection. Indexed address queries and separate mobile wallet reads keep peer communication responsive.

- Reconnecting peers no longer trigger repeat signature checks for identical, previously verified connection proofs. PC GPU mining no longer pauses between hardware batches.

- Wallets now compare input combinations and select the lowest combined cost among the candidates, accounting for the payment fee and the estimated cost of spending change later.

- Removed I2P from the PC and Android applications and standalone wallets. Direct and Tor remain available. Existing I2P settings use Tor after the update.

- The PC wallet now deducts the fee when you enter the entire available balance. Review the recipient amount, fee and total before confirming. [Transfer limits](PC/WALLET_GUIDE.md).

- New wallets use ML-DSA-65 post-quantum signatures. Existing wallets can send SMW to a new wallet, and the new wallet can receive transfers and mining rewards immediately.
- On Android, Send → PQ prepares a transfer to a separate post-quantum wallet and shows the amount and fee before confirmation.
- A verified connection proof fixes the link between two consecutive blocks as a checkpoint. A competing chain cannot replace that link even with more cumulative work.
- The desktop node reuses compatible verification records when opening existing block data. The update button indicates when a newer desktop version is available.

**Android signing compatibility:** the node 0.6.103 and wallet 1.1.14 APKs use a new release key. They cannot update installations signed with a different certificate. Preserve the installed app and its data until an encrypted wallet backup and a working recovery method are secured.

The Windows full node and ordinary wallets retain local full validation, encrypted wallet backup and recovery, saved language preferences and all 34 UI languages.

## SMW/BTC trading starts at SUMUWW block 9100

**Conditional exchange transactions are enabled from SUMUWW block 9100.** Both
P2P editions require a current synchronized local SUMUWW full node. Setup,
wallet creation can happen earlier. In P2P 0.3.6, posting requires confirmed
paying funds and fees on an active paying chain.

**Full requires your own synchronized, unpruned Bitcoin Core with `txindex=1`.**
It downloads and retains Bitcoin history in addition to the trading application.
**Light does not require a local Bitcoin full node**; it verifies headers and
transaction inclusion proofs supplied by TLS servers and has different trust
and availability limits. Full and Light participants can trade with each other.

Read the **[Bitcoin full-node setup, disk requirements, Light setup and block-9100
guide](P2P/Source/BITCOIN_SETUP.md)** before funding. It explains configuration,
authentication, synchronization, operating costs, cancellation and recovery.

## Rules from block 9,000

The upgraded consensus rules apply at height **9,000 inclusive**. Blocks produced by legacy software under the old, pre-upgrade rules at height 9,000 or above are rejected by upgraded nodes and cannot extend the upgraded chain. Continued mining on a legacy branch does not make those blocks acceptable.

Valid historical blocks through **8,999 remain usable**, including the valid prefix of a mixed synchronization batch whose later legacy continuation is invalid. Existing wallets, coins, valid history, issuance and halvings are preserved. Update both miners and validating nodes before activation. This is validation by block rules, not a blanket rejection based only on an advertised software version.

## Protocol and documentation

[Whitepaper](Documentation/Whitepaper/WHITEPAPER.md) · [Connection proofs](Documentation/Whitepaper/CONNECTION_PROOFS_9000.md)

The original issuance and halving schedule is preserved. Valid history through 8999 remains usable. From 9000, every block requires a producer-key commitment; random connection events use a 20% probability, and DGW recalculates every ten blocks with a 24-block observation window. Completed signatures are not a mining or block-acceptance prerequisite. The exact-template HTLC spending rule activates at 9100.

All 34 UI languages remain selectable. Saved language preferences are preserved.

[Ordinary wallets](Wallet/README.md) · [Explorer](Explorer/README.md) · [P2P](P2P/README.md) · [Installation and compatibility](Documentation/COMPONENT_SUITE.md)

[Automatic beacon recovery](Documentation/BEACON_RECOVERY.md) is included in this release.
