SUMUWW 0.57.72
Fixed clipped text and table columns by adjusting page layouts, text sizes and wrapping to the window size.

SUMUWW 0.57.71
Enlarged and bolded small text, enlarged the SUMUWW name and centered the top menus. The mining device control now shows the selected CPU or GPU.

SUMUWW 0.57.70
Fixed payment fields being disabled during mining. Text now scales with the window, and the heading reads “Block download”.

SUMUWW 0.57.69
Removed the duplicate Mining menu. The target block time, DGW and difficulty adjustment information now appear in the Overview mining panel.

SUMUWW 0.57.68
Fixed title wrapping and restored the white and dark overview layouts, wallet actions and transfer controls. Connection settings open during mining; stop mining before applying changes.

SUMUWW 0.57.67
Node verification and mining shared execution time with screen drawing, causing interface delays. These tasks now run separately, and page and language changes reuse layouts and batch redraws.

# SUMUWW PC 0.57.54

0.57.66 · Repeated block scans and redundant text rendering slowed the interface. Block discovery now processes new records incrementally, text rendering is cached, and compact layouts align vertical Mongolian menus and reduce unnecessary scrolling.

0.57.65 · Menus now open separate pages. Redundant redraws that delayed scrolling and navigation are removed. The white and dark layouts follow the selected designs.

0.57.64 · Long translated labels and vertical-script menus no longer clip. Errors when applying IP protection or closing during block download are fixed.

0.57.63 · Choose White mode or Dark mode beside the language controls. White mode uses a left menu; Dark mode uses a top menu. The selection is saved for the next launch.

0.57.62 · The startup screen now shows block downloads, received block counts and data size, and newly verified blocks.

On restart, the Windows node resumes from the last locally verified block and validates new blocks. The first upgrade from an older database performs a full local check. The node also checks the stored history if its verification record is missing or inconsistent.

The Windows node mines locally, validates completed blocks received from peers and relays them. It rejects mobile mining work requests and solution submissions.

[Downloads and checksums](https://github.com/jack-cal/SUMUWW/releases/tag/pc-v0.57.54)

## SUMUWW PC 0.57.51

The Windows full node and both ordinary wallets aim for 10 outbound peers. Most connections relay blocks and transactions. A verified backup can relay blocks, and a spare slot can briefly check an 11th peer. Up to 117 inbound connections are possible, or 115 with 10 outbound. The default limit is 125 in total.

[Downloads and checksums](https://github.com/jack-cal/SUMUWW/releases/tag/pc-v0.57.51)

## SUMUWW PC 0.57.49

The full node provides compact mining jobs and wallet queries for the Android light miner. Mining retries temporary database write contention and records an error code if a batch stops unexpectedly.

[Downloads and checksums](https://github.com/jack-cal/SUMUWW/releases/tag/pc-v0.57.49)

---

# SUMUWW Windows 0.57.48

Windows full node, wallet and optional CPU miner. The mining path submits proof-of-work blocks through normal node validation; connection evidence continues asynchronously after block acceptance.

## Downloads and source

[Windows ZIP](https://github.com/jack-cal/SUMUWW/releases/download/pc-v0.57.48/SUMUWW-PC-0.57.48.zip) · [Windows source ZIP](https://github.com/jack-cal/SUMUWW/releases/download/pc-v0.57.48/SUMUWW-Windows-Source-0.57.48.zip) · [Checksums and verification](https://github.com/jack-cal/SUMUWW/releases/tag/pc-v0.57.48)

---

# SUMUWW Windows 0.57.38

Full node, wallet and optional CPU miner. This release includes the recent peer-recovery fixes and the All blocks browser.

## Changes

- Add an All blocks browser covering the locally validated active chain from genesis to tip, with height search and pagination. Mining screens retain the local miner's own progress.
- Keep verified peer contacts available across transient failures, correct double-counted failures, and preserve timeout failures instead of recording them as successes.
- Recover missing listener hints from fully synchronized inbound peers, then independently verify the candidate before using or sharing it. Identity deduplication and full chain validation still apply.
- Allow bounded 120-second public outgoing handshake and established response waits. Short partial-frame and write deadlines remain in place.
- Reuse matching, immutable validated ancestry prefixes and yield between background proof-history jobs to reduce network stalls.
- Retain all 34 UI languages, existing icons, wallets, balances and valid block history. 

## Update

Extract the complete ZIP, close the previous application and run SUMUWW.exe with the existing data directory. Python is bundled. Windows executables do not have a publisher code-signing certificate.

Preserve existing wallets and chain data. Check PC-SHA256SUMS.txt before installing. 

## Block-height compatibility

The height-9000 rules are unchanged: valid legacy blocks through 8999 remain usable, including the valid prefix of mixed synchronization batches. Blocks produced under incompatible old rules at height 9000 or above are rejected by upgraded nodes. Update miners and validating nodes; rejection depends on block rules, not the advertised application version.

Issuance, halvings, 20% connection-proof events and DGW adjustment every 10 blocks remain unchanged. Mining does not wait for witness signatures. The separate SMW/BTC conditional-spend activation remains at height 9100. P2P Full requires a synchronized, unpruned Bitcoin Core with txindex; P2P Light has its own SPV assumptions. This node update does not change either P2P edition.

## Downloads and source

[Program](https://github.com/jack-cal/SUMUWW/releases/download/pc-v0.57.38/SUMUWW-PC-0.57.38-English.zip) · [Source ZIP](https://github.com/jack-cal/SUMUWW/releases/download/pc-v0.57.38/SUMUWW-Windows-Source-0.57.38-English.zip)

---

# SUMUWW Windows 0.57.34

Windows AMD64 full node, wallet and CPU miner. 

## Added and fixed

- Automatically prepare a fresh distributed-randomness key when the current beacon group cannot supply enough valid responses.
- Check participant health with authenticated threshold shares; retry withheld or invalid DKG contributions and unavailable prepared proposals.
- Bind each replacement to its exact predecessor and a round on the same PoW ancestry. Nodes independently validate the public setup and readiness signatures.
- Preserve completed historical proofs under their original key. Recovery does not block PoW mining or redraw old proof jobs.
- Preserve wallets, valid historical blocks, issuance, halvings, the 20% random event probability, cumulative-work priority and DGW/10 from height 9000.

- Show the scheduled height-9000 transition in all 34 languages: per-block DGW before activation, then adjustment every ten blocks.
- Correct Windows executable file-version metadata to 0.57.34 and reject stale version resources during builds.

## Download and update

[Windows ZIP](https://github.com/jack-cal/SUMUWW/releases/download/pc-v0.57.34/SUMUWW-PC-0.57.34-English.zip) · [Windows source ZIP](https://github.com/jack-cal/SUMUWW/releases/download/pc-v0.57.34/SUMUWW-Windows-Source-0.57.34-English.zip)

Extract the complete archive, close the previous program, and run SUMUWW.exe using the existing data directory. Keep the encrypted wallet and node database. The complete portable runtime is included; a separate Python installation is unnecessary. Windows executables do not have a publisher code-signing certificate. Check PC-SHA256SUMS.txt on the release page.

## Compatibility and scope

Recovery requires at least three usable participants, eventual delivery and a mined commitment. Old incomplete jobs may remain incomplete if their original threshold shares are lost. Validating nodes must upgrade before new recovery records are used. 
