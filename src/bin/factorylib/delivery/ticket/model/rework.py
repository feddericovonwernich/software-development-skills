"""Rework: whether an objective's completed attempt must be worked on again, and what its halted budget lets it do (ADR-049).

A review that asks for a change makes the work of the attempts it bound necessary again: that of the attempt that wrote
what it rejected, and that of the attempt whose proof a later correction left behind. Pure: a state is the content digest
of one checkout path, None for an absent one and UNKNOWN for one that no record or observation shows.

A record is what one attempt says of the checkout: changed, {path: state} as its outcome measured it; captured,
{path: digests} of the files it handed in as evidence, which it may have captured at any moment; began(path), the state it
was dispatched with; and unread, whether no reliable measurement exists, as for an attempt interrupted before its outcome.
"""
from ...retry import STALL_LIMIT, review_resolution

UNKNOWN = object()


def _left(record, name):
    """The state an attempt left a path in: what it measured, else the state it began with. A capture hides the path from
    the measurement, so one that differs from that state leaves it unknown."""
    if record['unread']:
        return UNKNOWN
    if name in record['changed']:
        return record['changed'][name]
    began = record['began'](name)
    return UNKNOWN if record['captured'].get(name, {began}) != {began} else began


def _shows(record, name, state):
    """Whether an attempt recorded this state of a path, by either publication route."""
    return (name in record['changed'] and record['changed'][name] == state
            or state in record['captured'].get(name, ()))


def added(paths, patches):
    """The paths a correction may have added to what the review bound: those of a later patch that hands in every reviewed
    file again, beside one of them and of its kind (same folder, same suffix). GateRound knows the tests by that patch, so
    with another file in it they need a new proof. patches: the paths of each patch."""
    def kind(name):
        folder, _, base = name.rpartition('/')
        return folder, base.rpartition('.')[2]

    beside = {kind(name) for name in paths}
    return {name for names in patches if paths and names >= paths.keys() for name in names - paths.keys()
            if kind(name) in beside}


def corrected(paths, latest, later, present, new=()):
    """Whether a reviewed path was corrected after the review: it differs from what the review bound, and it is what a
    later completed attempt of the decision recorded. A path in new counts only if the latest attempt left it absent.

    paths: {path: the state the review bound}, UNKNOWN where a patch gives no bytes: then what the latest attempt left
    stands for it; present(path) observes the checkout. A change that was reverted, that an unfinished attempt left or
    that nobody recorded corrects nothing.
    """
    fresh = {name: None for name in new if _left(latest, name) is None}
    for name, reviewed in {**paths, **fresh}.items():
        before = _left(latest, name) if reviewed is UNKNOWN else reviewed
        after = present(name)
        if (before is not UNKNOWN and after is not UNKNOWN and after != before
                and any(_shows(record, name, after) for record in later)):
            return True
    return False


def authored(paths, latest, others, present):
    """Whether the attempt wrote a reviewed path: it recorded the bytes the review bound and did not begin with them.
    Where a patch gives no bytes, it recorded what it measured, or what it handed in and the
    checkout still holds.

    A checkout shows that a path changed, not who changed it. So nobody else may explain the change: another worker of the
    decision that did not begin with those bytes either, and that recorded them or left no measurement, makes it unproven.
    """
    for name, reviewed in paths.items():
        if reviewed is UNKNOWN:
            now = present(name)
            wrote = latest['changed'].get(name, now if _shows(latest, name, now) else UNKNOWN)
        else:
            wrote = reviewed if _shows(latest, name, reviewed) else UNKNOWN
        if wrote is UNKNOWN or latest['began'](name) in (wrote, UNKNOWN):
            continue
        if not any(other['began'](name) != wrote and (other['unread'] or _shows(other, name, wrote))
                   for other in others):
            return True
    return False


def identity(attempt):
    """An attempt as RetryBudget names the one it resolved."""
    return attempt['assignment'], attempt['attempt'], attempt['dispatch']


def completed_actions(attempts, state, *, earned, reopened, retired):
    """What a completed attempt without checkpoints leaves to do on a halted budget: (actions, fields of the decision).

    earned() holds the attempt when its work is required again; RetryBudget says whether its success admits the dispatch.
    Otherwise the objective waits for its review. Where the budget is exhausted and the coordinator opened more producer
    work on the decision after the attempt (reopened()), the owner may renew it; another worker can make that
    unnecessary, so the objective only says that a reset is available and never stops the ticket itself.
    """
    accepted = earned()
    if review_resolution(state, accepted):
        return ['repair'], dict(resolvedProgress=True)
    if (state['pending'] or {}).get('resolution') and accepted:
        return state['actions'], {}
    renew = bool(state['exhausted'] and reopened() and exhaustion_demonstrated(state['records'], attempts, retired))
    return ['review'], dict(resetAvailable=renew)


def exhaustion_demonstrated(records, attempts, retired=frozenset):
    """Whether the stalls and escalations of the current retry round settled real, matching originals.

    Every stall that halted the round needs one. After the halt, an attempt verified as never launched (retired(), as
    identities (assignment, attempt)) has none to show: it is accepted once another attempt that the halted budget admitted
    has one (ADR-049). A round whose reservations were all retired before launch demonstrates nothing.
    """
    start = next((i + 1 for i in reversed(range(len(records))) if records[i]['disposition'] == 'reset'), 0)
    records = records[start:]
    originals = {(a['assignment'], a['attempt']): a for a in attempts if a['disposition'] != 'PENDING'}
    prepared = {(r['assignment'], r['attempt']): r['dispatch'] for r in records if r['disposition'] == 'prepared'}
    ran = any(key in originals and originals[key]['dispatch'] == dispatch for key, dispatch in prepared.items())
    stalls = 0
    for record in records:
        kind = record['disposition']
        halted = stalls >= STALL_LIMIT
        stalls += kind == 'stalled'
        if kind in ('stalled', 'upgraded', 'retained', 'strategy'):
            key = record['assignment'], record['attempt']
            original = originals.get(key)
            if original is None and halted and ran and key in retired():
                continue
            if not original or (kind == 'stalled' and original['disposition'] == 'COMPLETE'):
                return False
            if kind != 'stalled' and prepared.get(key) != original['dispatch']:
                return False
    return True
