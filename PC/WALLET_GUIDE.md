# PC wallet guide · SUMUWW 0.57.80

## Create a wallet

1. Stop mining if it is running. Open the **Wallet** tab. If a wallet is already unlocked, click **Lock**.
2. Click **New wallet**. Choose a folder and a new `.json` filename so you can tell it apart from your original wallet.
3. Enter and confirm a password of at least 12 characters. The new wallet uses post-quantum signatures by default. Click **Back up** and save an encrypted copy.

## Move SMW from your original wallet

1. Lock the new wallet. Click **Open wallet**, choose your original wallet file and enter its password.
2. Click **Send → PQ**. Select the post-quantum wallet file you just created and enter **that wallet’s password**. You can also create the receiving wallet at this step by choosing an unused filename and setting a new password.
3. Check the receiving address, the SMW amount and the fee. Click **Yes** to send. This moves the confirmed, spendable coins after the fee is deducted.
4. Once the transfer is submitted, the app switches to the receiving wallet automatically. Its confirmed balance updates when the transaction is included in a block.

Keep both encrypted backups. If your original wallet still has mining rewards that are maturing, you can move them once they become spendable.

## Transfer amount and limits

Enter the full available balance to have the PC wallet deduct the fee and show the amount the recipient will receive. Send → PQ accepts up to 100,000 vB and 5,000 inputs per transaction.

For a regular transfer, the transaction weight limit is 4,000,000 WU (1,000,000 vB). The entire block has the same weight budget, including its required mining reward transaction. Relay also requires sufficient fees and room in the receiving node’s transaction pool. If Send → PQ exceeds its limit, use regular Send to the new wallet address or send smaller amounts in separate transactions.
