"""Bounded input selection for payments from a single wallet script."""

from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache
from math import ceil

from .primitives import checked_amount_sum, encode_compact_size
from .transaction import MAX_TRANSACTION_WEIGHT, Transaction, TxInput, TxOutput


@dataclass(frozen=True)
class PaymentCost:
    fee: int
    change: int
    vsize: int
    requested_fee: int


def payment_weight(input_count, recipient, witness):
    # The serializer supplies the real input and witness sizes. The input
    # counter grows at CompactSize boundaries, including 252 -> 253.
    sample = TxInput(bytes(32), 0, witness=witness)
    one = Transaction(2, (sample,), (recipient,)).weight()
    two = Transaction(2, (sample, sample), (recipient,)).weight()
    return one + (input_count - 1) * (two - one) + 4 * (len(encode_compact_size(input_count)) - 1)


def fund_payment(coins, recipient, change_script, witness, rate, fixed_fee, cap,
                 automatic, minimum_change, future_rate, relay_fee, sweep=False):
    amount = recipient.value
    change_bytes = len(TxOutput(0, change_script).serialize())
    single_weight = payment_weight(1, recipient, witness)
    input_weight = payment_weight(2, recipient, witness) - single_weight
    spend_vbytes = (input_weight + 3) // 4
    future_fee = ceil(future_rate * spend_vbytes)
    values = [coin.output.value for _, coin in coins]
    balance = checked_amount_sum(values)
    if not coins or balance < amount:
        raise ValueError('Insufficient mature confirmed funds after pending spends')

    def required(size):
        return fixed_fee if fixed_fee is not None else ceil(rate * size)

    @lru_cache(maxsize=1024)
    def prices(count):
        weight = single_weight + (count-1)*input_weight + 4*(len(encode_compact_size(count))-1)
        size = (weight + 3) // 4
        single, with_change = required(size), required(size + change_bytes)
        selection = single
        if fixed_fee is None and len(change_script) == 22:
            selection = count * required(spend_vbytes) + required(11 + len(recipient.serialize()))
        creation = 0 if fixed_fee is not None else required(change_bytes)
        need = min(max(single, selection), cap)
        change_need = minimum_change + max(min(with_change, cap), min(selection + creation, cap))
        return size, single, with_change, need, change_need

    error = 'Insufficient mature confirmed funds after pending spends'

    def cost(count, total):
        nonlocal error
        size, single, with_change, need, change_need = prices(count)
        excess = total - amount
        if sweep:
            requested, fee, change = single, min(single, cap), 0
            if total <= fee:
                raise ValueError('Insufficient funds to cover the transaction fee')
        elif excess < need:
            return None
        elif excess >= change_need:
            requested, fee = with_change, min(with_change, cap)
            change = excess - fee
            size += change_bytes
        else:
            requested, fee, change = single, excess, 0
        if size * 4 > MAX_TRANSACTION_WEIGHT:
            error = 'Transaction exceeds the byte/weight budget'
        elif not automatic and requested > cap:
            error = 'Manual fee exceeds the wallet fee limit'
        elif fee > cap:
            return None
        elif fixed_fee is None and fee < relay_fee(size):
            error = 'Relay minimum exceeds the automatic fee limit'
        else:
            return PaymentCost(fee, change, size, requested)
        return None

    if sweep:
        terms = cost(len(coins), balance)
        if terms is None:
            raise ValueError(error)
        return coins, terms

    # Search by value. Ties retain the stable outpoint order of the snapshot.
    ordered = sorted(range(len(coins)), key=values.__getitem__)
    amounts = [values[i] for i in ordered]
    best_rank = best_link = best_terms = None

    def consider(count, total, link):
        nonlocal best_rank, best_link, best_terms
        if total < amount:
            return None
        terms = cost(count, total)
        if terms is not None:
            rank = (terms.fee + (future_fee if terms.change else 0), count, terms.change)
            if best_rank is None or rank < best_rank:
                best_rank, best_link, best_terms = rank, link, terms
        return terms

    for i in ordered[bisect_left(amounts, amount):]:
        consider(1, values[i], (i, None))

    # Check the closest pair at each boundary: one output, or viable change.
    for extra in prices(2)[3:]:
        left, right = 0, len(ordered)-1
        while left < right:
            total = amounts[left] + amounts[right]
            if total < amount + extra:
                left += 1
            else:
                consider(2, total, (ordered[left], (ordered[right], None)))
                right -= 1

    # Guarantee a funding attempt with the fewest possible inputs, even for
    # wallets too large to search exhaustively. Also retain the prior order
    # as a candidate so a previously economical payment can still be found.
    for sequence in (reversed(ordered), range(len(coins))):
        total, link = 0, None
        for count, i in enumerate(sequence, 1):
            total += values[i]
            link = (i, link)
            terms = consider(count, total, link)
            if terms is not None and terms.change:
                break

    # Bounded branch-and-bound for multi-input, low-change combinations.
    # Skip equivalent exclusions when many mining rewards have the same value.
    prefix = [0]
    run_start = []
    for j, value in enumerate(amounts):
        prefix.append(prefix[-1] + value)
        run_start.append(j if j == 0 or amounts[j-1] != value else run_start[-1])
    stack = [(len(ordered)-1, 0, 0, None)]
    for _ in range(30_000):
        if not stack:
            break
        pos, count, total, link = stack.pop()
        if pos < 0 or total + prefix[pos+1] < amount:
            continue
        lower = min(prices(count+1)[1], cap)
        if best_rank is not None and (lower, count+1, 0) >= best_rank:
            continue
        i = ordered[pos]
        stack.append((run_start[pos]-1, count, total, link))
        added = (i, link)
        terms = consider(count+1, total+values[i], added)
        if terms is None or not terms.change:
            stack.append((pos-1, count+1, total+values[i], added))

    if best_terms is None:
        raise ValueError(error)
    selected = []
    while best_link is not None:
        i, best_link = best_link
        selected.append(i)
    return [coins[i] for i in sorted(selected)], best_terms
