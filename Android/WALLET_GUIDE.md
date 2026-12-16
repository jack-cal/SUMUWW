# Android wallet guide · SUMUWW 0.7.15

## Create your first wallet

1. Open **Settings → Open, create or recover wallet**. Stop mining first if it is running.
2. Tap **New wallet**, enter a wallet password and enter it again to confirm. New wallets use post-quantum signatures by default.
3. In **Settings**, tap **Export encrypted backup** and save the backup file.

## Move SMW from an existing wallet

1. Stop mining. Open **Settings → Open, create or recover wallet**. Unlock your original wallet (`wallet.json`) with its password. If it is already unlocked, continue to the next step.
2. In **Wallet management**, tap **Send → PQ** and enter your original wallet password. The app prepares the transfer to `wallet-pq.json`. If this is your first transfer, it creates that separate wallet using the same password.
3. Review the receiving address, amount and fee. Tap **Send** to transfer your confirmed, spendable SMW after the fee is deducted.
4. Once the transfer is submitted, the app selects the receiving wallet automatically. Its confirmed balance updates when the transaction is included in a block. Use **Export encrypted backup** to save this wallet separately from your original backup.

To switch wallets later, select **Lock wallet** in **Wallet management**, then tap `wallet.json` for the original wallet or `wallet-pq.json` for the new wallet. Enter the password to open it. Mining rewards that are still maturing in the original wallet can be moved once they become spendable.

## Send the full available balance

When you enter the full available balance, the wallet deducts the fee from that balance. Review the recipient amount, fee and total before sending.
