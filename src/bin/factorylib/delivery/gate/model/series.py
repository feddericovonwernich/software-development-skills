"""The contextual review series.

The resolver observes the series (the original contextual host, its runtime and its settlement) and
asks contextual_route; a dispatch for the seat is then checked against the route with admit_contextual.
Before that, and at preparation, impossible_contextual refuses from the ledger alone a dispatch that no
route could admit (ADR-019).
"""
import hashlib
import json
import re

from ....core import Failure


def unsettled(previous):
    """Whether the last contextual assignment has an accepted verdict but no settlement of its native turn."""
    return 'preceding_verdict_digest' in previous and 'settlement_digest' not in previous


def replaces(assignment, previous):
    """Whether a native reservation replaces the reviewer of the last contextual assignment."""
    return 'restart_reason' in assignment and all(
        assignment.get(key) == previous[key] for key in ('restart_from', 'preceding_reservation_digest'))


def unsettled_turn(previous, runtime, instance):
    """Why an accepted verdict without its turn settlement still holds the series, or None (ADR-043).

    The lane settles its turn after it publishes the verdict, so an interruption in between loses the
    settlement for good. The verdict stands without it only once its reviewer is proven gone: until then the
    turn may still be running.
    """
    if not unsettled(previous) or runtime == 'missing' and instance in ('gone', 'different_boot'):
        return None
    if runtime != 'missing':
        step = ('Wait for it to settle. If it does not, the owner checks the recorded pane: closes it if it is still this '
                "reviewer's, or waits until whoever uses it now has left it")
    elif instance == 'live':
        step = 'Its pane is gone but its recorded process still runs: the owner verifies that process and ends it'
    else:
        step = ('Its pane is gone and its process cannot be observed from here: resolve from the container or PID namespace '
                'it ran in. A restart of this machine proves it gone only if another factory did not record it; what another '
                'factory recorded finishes there')
    return (f"The original reviewer's verdict is accepted, but its turn is not settled. {step}. Then inspect the review again: a fresh "
            'reviewer replaces it once it is proven gone')


def contextual_route(previous, authority, runtime, instance):
    """The legal route for the next contextual assignment after `previous`, the last one in the series.

    authority is the writer classification of the previous dispatch, runtime its pane state (settled,
    working, blocked, ...) and instance whether its process is live. Returns dict(action, reason) with,
    for routes that start a review, the writer it needs ('original' or 'fresh') and the round ('later'
    for a continuation, which must not reuse the previous round).
    """
    if authority == 'held' and runtime in ('working', 'blocked') and instance == 'live':
        return dict(action='wait', reason='The original contextual reviewer is busy')
    turn = unsettled_turn(previous, runtime, instance)
    if turn:
        return dict(action='hold', reason=turn)
    if authority == 'held':
        return dict(action='hold', reason='Reconcile conflicting or unavailable reviewer identity and runtime')
    if runtime == 'settled' and 'retirement_digest' not in previous:
        return dict(action='continue', writer='original', round='later', reason='Verified the settled contextual session')
    if 'retirement_digest' in previous:
        return dict(action='replace', writer='fresh', restart_reason='retired',
                    reason='Unpublished reviewer execution explicitly retired')
    if authority == 'legacy_unknown':
        return dict(action='request_decision', writer='fresh',
                    reason='Confirm inactivity of the historical reviewer on another boot')
    return dict(action='replace', writer='fresh', restart_reason='pane_lost', reason=f'Previous reviewer absent ({authority})')


# Why a contextual dispatch cannot be admitted, and the action that would make one admissible (ADR-019).
# A continuation of the live original needs a strictly later round and a distinct assignment (open_round);
# a dispatch for a writer the route does not admit is settled and prepared again for the right one.
CAUSES = ('round_order', 'assignment_reused', 'writer_mismatch', 'model_mismatch', 'host_invalidated')


def _held(cause, required_action, reason):
    return dict(cause=cause, required_action=required_action, reason=reason)


def _continuation_fault(target, round_number, assignment):
    """Why the original reviewer cannot continue in this dispatch, or None: its round, assignment or model."""
    if target['round'] <= round_number:
        return _held('round_order', 'open_round', f'A continuation of the original contextual reviewer needs a round '
                     f'later than {round_number}: open the next round on the same binding with a distinct assignment, '
                     'and fill both seats there')
    if target['assignment'] == assignment:
        return _held('assignment_reused', 'open_round', f'A continuation needs an assignment distinct from {assignment}')
    if target.get('model'):
        return _held('model_mismatch', 'continue', 'A continuation keeps the original reviewer and its model; settle '
                     'this dispatch as never launched and continue without a retry model')
    return None


def ledger_facts(previous, *, names, round_number, assignment):
    """What the contextual ledger alone says about the next assignment after `previous`, before any runtime.

    previous describes the last assignment in the series (None before the first); names are its writers;
    round_number and assignment identify it. continuable says whether any route could still continue it:
    a retired or never-started reviewer can only be replaced.
    """
    if previous is None:
        return None
    return dict(predecessor=previous['predecessor_name'], names=sorted(names), round=round_number, assignment=assignment,
                continuable='retirement_digest' not in previous and not previous.get('unstarted'))


def impossible_contextual(facts, target):
    """Why no route could ever admit this contextual dispatch, or None (ADR-019).

    facts come from ledger_facts; target has the dispatch's writer, round, assignment and model. Decided from
    the ledger alone, so `dispatch prepare` refuses only what every runtime observation would refuse: a used
    writer that is not the original, the original when it can only be replaced, or a continuation of the
    original in an earlier or equal round, by the same assignment, or on a retry model. A fresh writer is
    never refused here: a replacement may admit it.
    """
    if facts is None or target['writer'] not in facts['names']:
        return None
    if target['writer'] != facts['predecessor'] or not facts['continuable']:
        return _held('writer_mismatch', 'replace', f"Writer {target['writer']} already reviewed in this series and "
                     'cannot continue it; prepare another attempt, which the factory names for a fresh contextual reviewer'
                     + ('' if not facts['continuable'] else
                        f" or, while {facts['predecessor']} is live, continue it in a later round"))
    return _continuation_fault(target, facts['round'], facts['assignment'])


def admit_contextual(route, target, previous, *, names, round_number, assignment, invalid):
    """Hold a dispatch the route cannot accept: dict(action='hold', cause, required_action, reason), or None.

    round_number and assignment identify the previous contextual assignment; names are the writers
    already used in the series. Only an invalidated host is reconciled (reconcile_host); a dispatch in the
    wrong round, assignment, writer or model is settled as never launched and prepared again.
    """
    held = None
    if route['action'] == 'continue':
        if invalid:
            held = _held('host_invalidated', 'reconcile_host', 'The original contextual host was invalidated; '
                         'reconcile its host before it receives another assignment')
        else:
            held = _continuation_fault(target, round_number, assignment)
        if not held and target['writer'] != previous['predecessor_name']:
            held = _held('writer_mismatch', 'continue', 'Settle this dispatch as never launched '
                         'and prepare another attempt, which the factory names for the original contextual reviewer')
    elif route.get('writer') == 'fresh' and target['writer'] in names:
        held = _held('writer_mismatch', 'replace', 'Settle this dispatch as never launched '
                     'and prepare another attempt, which the factory names for a fresh contextual reviewer')
    return dict(action='hold', **held) if held else None


# The routes on which a contextual reviewer may launch.
LAUNCH_ACTIONS = ('start', 'continue', 'replace')


def fingerprint(*values):
    """The identity of a series or review pair: the SHA-256 of its JSON values, as records.ts computes it."""
    # records.ts hashes JSON.stringify(values), including string ordinals.
    return hashlib.sha256(json.dumps(values, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def expected_reservation(fields, item, series, audit_digest):
    """The native reservation a registered contextual assignment must have; audit_digest(path) observes its audit manifest."""
    run, ticket, gate, binding = (fields[k] for k in ('run', 'ticket', 'gate', 'binding'))
    number = str(fields['round'])
    audit = item['dispatch'] + '.audit.json'
    return dict(run=run, ticket=ticket, gate=gate, round=number, review_scope=fields['scope'], series=series,
                review_pair_id=fingerprint(run, ticket, gate, number, binding), review_binding_id=binding,
                name=item['writer'], assignment_id=item['assignment'], attempt=str(item['attempt']),
                dispatch=item['dispatch'], verdict=item['outcome'], dispatch_digest=item['sha256'],
                audit_manifest=audit, audit_digest=audit_digest(audit))


def valid_host(host, pane, name, digest):
    """Whether a host acknowledgment names this reviewer, reservation and session; pane is the match of its pane id."""
    return not (not pane or pane[1] != host['workspace'] or host['name'] != name or host['reservationDigest'] != digest
                or not re.fullmatch('[a-zA-Z0-9_-]{1,96}', host['session']) or not isinstance(host['instance'], dict))


def check_settlement(receipt, host, assignment, verdict, reservation, host_digest):
    """Refuse a contextual settlement that differs from the reservation, host or verdict it settles."""
    expected = dict(host, assignment=assignment, turn=receipt['turn'], reservationDigest=reservation, hostDigest=host_digest)
    if verdict is not None:
        expected['verdictDigest'] = verdict
    if not isinstance(receipt['turn'], str) or not receipt['turn'].strip() or receipt != expected:
        raise Failure('review_held', 'Contextual settlement conflicts with the reservation, host or verdict')


def unstarted(info):
    """Whether an execution was retired before its writer ever started."""
    # The verified retirement event retains the activation pin if the writer ever activated.
    return (info['state'] == 'retired' and 'record_sha256' not in info
            and not info['outcome_sha256'] and not info['receipt_sha256'])


def check_review_token(token):
    """Refuse a malformed contextual launch token."""
    if not re.fullmatch('[a-f0-9]{64}', token):
        raise Failure('review_held', 'Invalid contextual launch token')


def check_successor(fields, item, ordinal, prior_key, prior_binding):
    """Refuse a contextual assignment that does not follow its predecessor, or rebinds its round."""
    if ((fields['round'], item['attempt']) <= ordinal or (item['assignment'], item['attempt']) == prior_key
            or fields['round'] == ordinal[0] and fields['binding'] != prior_binding):
        raise Failure('review_held', 'Invalid contextual successor order or binding')


def check_restart(assignment, previous):
    """Refuse a restart without a predecessor, with an unknown reason, or whose reason disagrees with a retirement."""
    if (not previous or assignment['restart_reason'] not in ('pane_lost', 'owner_approved', 'retired')
            or ('retirement_digest' in previous) != (assignment['restart_reason'] == 'retired')):
        raise Failure('review_held', 'Invalid contextual restart')


def check_restart_approval(approval):
    """Refuse an owner-approved restart without its approval digest."""
    if not re.fullmatch('[a-f0-9]{64}', approval):
        raise Failure('review_held', 'Missing historical restart evidence')


def check_fresh_writer(writer, names):
    """Refuse a contextual replacement by a writer already used in the series."""
    if writer in names:
        raise Failure('review_held', 'A contextual replacement must have a fresh writer')


def check_fresh_session(session, sessions):
    """Refuse a contextual replacement in a session already used in the series."""
    if session in sessions:
        raise Failure('review_held', 'A contextual replacement must use a fresh session')


def check_continuation(item, host, fields, ordinal, prior_key, previous):
    """Refuse a continuation of an unsettled turn, by another writer than the original host's, or in the same round
    or assignment."""
    if unsettled(previous):
        raise Failure('review_held', 'A continuation needs the settlement of the preceding turn')
    if item['writer'] != host['name'] or fields['round'] == ordinal[0] or item['assignment'] == prior_key[0]:
        raise Failure('review_held', 'Continuation differs from the original contextual host or round')


def first_route():
    """The route of the first contextual review in a series, for a registered dispatch or for the next one.

    One shape for both (ADR-012): a fresh writer, with no writers used yet.
    """
    return dict(action='start', writer='fresh', reason='First contextual review in the series', used_writers=[])


def series_decision(route, previous, refs, target, *, names, round_number, assignment, invalid):
    """The decision for a contextual dispatch, or for the next one when target has none, after its route.

    previous describes the last assignment in the series; names are its writers; round_number and
    assignment identify it; refs are its session references and invalid whether its host was invalidated.
    """
    if target['dispatch'] is None:
        return dict(route, predecessor=previous['predecessor_name'], previous_round=round_number,
                    previous_assignment=assignment, used_writers=sorted(names))
    held = admit_contextual(route, target, previous, names=names, round_number=round_number, assignment=assignment,
                            invalid=invalid) if route['action'] not in ('wait', 'hold') else None
    if held:
        return dict(previous, **held)
    if route['action'] == 'continue' and 'path' in refs:
        previous['session_file'] = refs['path']
    if route['action'] == 'continue' and 'harness' in refs:
        # The reviewer continues on its own harness, whatever the model map says now (ADR-030).
        previous['harness'] = refs['harness']
    return dict(previous, **{key: value for key, value in route.items() if key not in ('writer', 'round')})


def check_contextual_dispatch(target, pinned):
    """Refuse a dispatch that is not a registered full contextual review in this delivery (pinned: its record matches)."""
    if (not pinned or target['role'] != 'contextual-a' or target['mode'] != 'full'
            or not re.fullmatch('[a-z][a-z0-9_-]{0,31}', target['writer'])):
        raise Failure('review_held', 'Expected a registered full contextual review dispatch in this delivery')


def check_retry_model(model, target):
    """Refuse a dispatch whose model differs from its retry's."""
    if model != target.get('model'):
        raise Failure('review_held', 'Dispatch differs from the retry model')


def owner_approved(decision, receipt):
    """Turn a request for decision into a replacement once the owner confirmed the historical reviewer inactive."""
    decision.update(action='replace', reason='Confirmed inactivity of the historical reviewer',
                    restart_reason='owner_approved', restart_approval_digest=receipt)


def check_launch(decision):
    """Refuse to launch a contextual reviewer unless its route starts, continues or replaces one."""
    if decision['action'] not in LAUNCH_ACTIONS:
        raise Failure('review_held', decision['reason'])


def contextual_recommendation(link, fields, seat, route):
    """The route review resolve will admit for a missing contextual verdict, as a recommendation (ADR-004, ADR-019).

    A live original reviewer that must reassess this round continues in the next round on the same binding,
    with a distinct assignment and both seats (open_round); it is never retired for that.
    """
    attempt = seat['attempt'] + 1 if seat else 1
    action = route['action']
    if action == 'continue' and fields['round'] <= route['previous_round']:
        number = route['previous_round'] + 1
        return dict(round=link, action='open_round', canBlock=False, nextRound=number, binding=fields['binding'],
                    writer=route['predecessor'], excludeAssignments=[route['previous_assignment']],
                    seats=['contextual-a', 'fresh-b'], reason=(
                        'The original contextual reviewer is settled and live, and a continuation needs a later round. '
                        f"Create round {number} on the same binding, prepare contextual-a there, which the factory names for the "
                        f"original reviewer {route['predecessor']}, with an assignment other than {route['previous_assignment']}, "
                        'and a fresh-b review. Do not retire the live reviewer.'))
    if action in ('start', 'replace', 'continue'):
        writer = route['predecessor'] if action == 'continue' else None
        who = (f'for the original contextual reviewer {writer}' if writer else
               'for a fresh contextual reviewer' + (f" (not {', '.join(route['used_writers'])})" if route['used_writers'] else ''))
        return dict(round=link, action='prepare', canBlock=False, attempt=attempt, writer=writer,
                    excludeWriters=route['used_writers'] if not writer else [], reason=(
                        f"{route['reason']}. Prepare contextual-a on this round, which the factory names {who}, then review resolve DISPATCH. "
                        'Keep the accepted fresh-b verdict.'))
    return dict(round=link, action=action, canBlock=action == 'request_decision', reason=route['reason'])
