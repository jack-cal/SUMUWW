"""Bounded laboratory network driver for per-slot manifest agreement.

The driver relays signed evidence; it cannot authorize or change a value.
Multiple retrying drivers may compete and make progress slower. Callers retain
the same context after a timeout. This is not a mainnet discovery service.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from math import comb, gcd
from cryptography.exceptions import InvalidSignature, InvalidTag

from .crypto import digest, require, verify
from . import threshold as t, agreement as a

INVALID = (ValueError, TypeError, KeyError, InvalidSignature, InvalidTag)
STATUS_ERRORS = INVALID + (OSError, TimeoutError, AttributeError)


class Pending(ValueError):
    """The same slot must be retried; no substitute random value is returned."""


def candidate_index(view, candidate_count, member_count):
    # Each pass visits every subset. A period coprime to the leader rotation
    # lets every subset meet every leader, including across bounded retries.
    period = candidate_count
    while gcd(period, member_count) != 1:
        period += 1
    return (view % period) % candidate_count


def quorum_subset(deals, size, index):
    """Select the indexed lexicographic combination without materializing all subsets."""
    selected = []
    for position, deal in enumerate(deals):
        if len(selected) == size:
            break
        remaining = size - len(selected) - 1
        count = comb(len(deals) - position - 1, remaining)
        if index < count:
            selected.append(deal)
        else:
            index -= count
    return selected


def collect(ids, call, operation, **fields):
    result = {}
    with ThreadPoolExecutor(max_workers=min(8,len(ids))) as workers:
        pending = {workers.submit(call, node, operation, **fields): node for node in ids}
        for future in as_completed(pending):
            try:
                result[pending[future]] = future.result()
            except (OSError, ValueError, TimeoutError, InvalidSignature, InvalidTag):
                pass
    return result


def _votes(replies, ctx, view, manifest_id, kind):
    valid = []
    expected = a.vote_body(ctx, view, manifest_id)
    for node, frame in sorted(replies.items()):
        try:
            require(verify(frame, ctx['network'], kind, node) == expected, 'Vote mismatch')
            valid.append(frame)
        except INVALID:
            pass
    return valid


def coordinate(ctx, call, max_views=16):
    ids = t.members(ctx)
    require(type(max_views) is int and 1 <= max_views <= 128, 'View retry bound')
    statuses = collect(ids, call, 'threshold-status', context=ctx)
    cache, states = {}, {}
    for node, state in statuses.items():
        try:
            require(type(state) is dict, 'Status object')
            a.view_number(state['view'])
            if state.get('final_certificate') is not None:
                saved_ctx, _ = a.check_certificate(state['final_certificate'])
                require(saved_ctx == ctx, 'Final certificate context')
                return state['final_certificate']
            for name in ('value', 'prepared_manifest'):
                if state.get(name) is not None:
                    t.check_manifest(ctx, state[name])
                    cache[digest(state[name])] = state[name]
            states[node] = state
        except INVALID:
            continue
    if len(states) < ctx['quorum']:
        raise Pending('Agreement status quorum unavailable; preserve the slot')
    # Finish a durable prior commit quorum before starting another view.
    groups = {}
    for node, state in states.items():
        frame = state.get('commit')
        if frame is None:
            continue
        try:
            body = verify(frame, ctx['network'], 'threshold-commit', node)
            require(body == a.vote_body(ctx, body['view'], body['manifest']), 'Commit context')
            groups.setdefault((body['view'], body['manifest']), []).append(frame)
        except INVALID:
            continue
    for (_, manifest_id), frames in groups.items():
        if len(frames) >= ctx['quorum'] and manifest_id in cache:
            return a.certificate(ctx, cache[manifest_id], frames)
    deals = []
    for node, frame in sorted(collect(ids, call, 'threshold-deal', context=ctx).items()):
        try:
            t.check_deal(ctx, frame)
            require(frame['payload']['node'] == node, 'Dealer response identity')
            deals.append(frame)
        except INVALID:
            continue
    if len(deals) < ctx['quorum']:
        raise Pending('Qualified deals unavailable; preserve the slot')
    subset_count = comb(len(deals), ctx['quorum'])
    manifests = {}

    def manifest_at(index):
        if index not in manifests:
            manifest = t.manifest(ctx, quorum_subset(deals, ctx['quorum'], index))
            manifests[index] = manifest
            cache[digest(manifest)] = manifest
        return manifests[index]
    # One hostile status cannot force a large view jump. Existing prepared
    # certificates in quorum view-change reports determine the retained value.
    base = sorted((s['view'] for s in states.values()), reverse=True)[ctx['quorum'] - 1]
    fresh = base == 0 and all(not s.get('prepare') and not s.get('commit') and not s.get('change')
                              for s in states.values())
    # A one-view retry starting at zero could otherwise make no durable
    # progress if the first proposal never arrived. View one records changes.
    start = 0 if fresh and max_views > 1 else base + 1
    for view in range(start, min(start + max_views, a.MAX_VIEW + 1)):
        changes = []
        if view:
            replies = collect(ids, call, 'threshold-view-change', context=ctx, view=view)
            for node, frame in sorted(replies.items()):
                try:
                    body = verify(frame, ctx['network'], 'threshold-view-change', node)
                    require(type(body) is dict and set(body) == {'domain', 'round', 'view', 'prepared'}
                            and body['domain'] == a.DOMAIN and body['round'] == digest(ctx)
                            and body['view'] == view, 'View-change response')
                    if body['prepared'] is not None:
                        a.check_prepared(ctx, body['prepared'])
                        require(body['prepared']['view'] < view, 'Future prepared value')
                    changes.append(frame)
                except INVALID:
                    continue
            if len(changes) < ctx['quorum']:
                continue
        chosen = a.required_value(ctx, view, changes)
        if chosen:
            if chosen not in cache:
                # A view-change vote contains a signed digest. Fetch its previously
                # stored manifest from the voters instead of enumerating all subsets.
                for node in ids:
                    try:
                        state = call(node, 'threshold-status', context=ctx)
                        value = state.get('prepared_manifest')
                        if value is not None and digest(value) == chosen:
                            t.check_manifest(ctx, value)
                            cache[chosen] = value
                            break
                    except STATUS_ERRORS:
                        continue
            manifest = cache.get(chosen)
        else:
            manifest = manifest_at(candidate_index(view, subset_count, len(ids)))
        if manifest is None:
            raise Pending('Prepared manifest must be retrieved; preserve the slot')
        try:
            proposed = call(a.leader(ctx, view), 'threshold-propose', context=ctx,
                            view=view, manifest=manifest, changes=changes)
            a.check_proposal(ctx, proposed)
            require(proposed['manifest'] == manifest, 'Unexpected proposal')
        except (OSError, ValueError, TimeoutError, TypeError, KeyError, InvalidSignature, InvalidTag):
            continue
        votes = _votes(collect(ids, call, 'threshold-prepare', context=ctx, proposal=proposed),
                       ctx, view, digest(manifest), 'threshold-prepare')
        if len(votes) < ctx['quorum']:
            continue
        prepared = a.prepared(ctx, manifest, votes)
        commits = _votes(collect(ids, call, 'threshold-commit', context=ctx,
                                manifest=manifest, prepared=prepared),
                         ctx, view, digest(manifest), 'threshold-commit')
        if len(commits) >= ctx['quorum']:
            return a.certificate(ctx, manifest, commits)
    raise Pending('Manifest agreement pending; preserve the slot')


def reconstruct(cert, source, call):
    ctx, proposed = a.check_certificate(cert)
    ids = t.members(ctx)
    openings = []
    replies = collect(ids, call, 'threshold-open', certificate=cert, source=source)
    for node, frame in sorted(replies.items()):
        try:
            require(frame['payload']['node'] == node, 'Opening response identity')
            t.check_opening({'context': ctx, 'manifest': proposed}, frame)
            openings.append(frame)
        except INVALID:
            continue
    if len(openings) < ctx['threshold']:
        raise Pending('Threshold openings pending; preserve the slot')
    return a.result(cert, openings), openings
