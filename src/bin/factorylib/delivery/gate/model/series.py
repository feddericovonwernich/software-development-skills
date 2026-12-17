"""The contextual review series.

The resolver observes the series (the original contextual host, its runtime and its settlement) and
asks contextual_route; a dispatch for the seat is then checked against the route with admit_contextual.
"""
import hashlib
import json
import re

from ....core import Failure


def contextual_route(previous, authority, runtime, instance):
    """The legal route for the next contextual assignment after `previous`, the last one in the series.

    authority is the writer classification of the previous dispatch, runtime its pane state (settled,
    working, blocked, ...) and instance whether its process is live. Returns dict(action, reason) with,
    for routes that start a review, the writer it needs ('original' or 'fresh') and the round ('later'
    for a continuation, which must not reuse the previous round).
    """
    if authority == 'held':
        if runtime in ('working', 'blocked') and instance == 'live':
            return dict(action='wait', reason='The original contextual reviewer is busy')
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


def admit_contextual(route, target, previous, *, names, round_number, assignment, invalid):
    """Hold a dispatch the route cannot accept: dict(action='hold', ...), or None when it may proceed.

    round_number and assignment identify the previous contextual assignment; names are the writers
    already used in the series.
    """
    if route['action'] == 'continue':
        if invalid or target.get('model') or target['round'] <= round_number or target['assignment'] == assignment:
            return dict(action='hold', reason='The live reviewer cannot receive this assignment; reconcile its host')
        if target['writer'] != previous['predecessor_name']:
            return dict(action='hold', required_action='continue', reason='Settle this dispatch as never launched '
                        'and prepare another attempt with the original contextual writer')
    elif route.get('writer') == 'fresh' and target['writer'] in names:
        return dict(action='hold', required_action='replace', reason='Settle this dispatch as never launched '
                    'and prepare another attempt with a fresh contextual writer')
    return None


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


def check_continuation(item, host, fields, ordinal, prior_key):
    """Refuse a continuation by another writer than the original host's, or in the same round or assignment."""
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
        return dict(route, predecessor=previous['predecessor_name'], previous_round=round_number, used_writers=sorted(names))
    held = admit_contextual(route, target, previous, names=names, round_number=round_number, assignment=assignment,
                            invalid=invalid) if route['action'] not in ('wait', 'hold') else None
    if held:
        return dict(previous, **held)
    if route['action'] == 'continue' and 'path' in refs:
        previous['session_file'] = refs['path']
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
    """The route review resolve will admit for a missing contextual verdict, as a recommendation (ADR-004)."""
    attempt = seat['attempt'] + 1 if seat else 1
    action = route['action']
    if action == 'continue' and fields['round'] <= route['previous_round']:
        return dict(round=link, action='hold', canBlock=False, reason=(
            'The original contextual reviewer is settled and live, and a continuation needs a later round. '
            'Retire its execution to replace it on this round, or continue it in a later round.'))
    if action in ('start', 'replace', 'continue'):
        writer = route['predecessor'] if action == 'continue' else None
        who = (f'with the original contextual writer {writer}' if writer else
               'with a fresh contextual writer' + (f" (not {', '.join(route['used_writers'])})" if route['used_writers'] else ''))
        return dict(round=link, action='prepare', canBlock=False, attempt=attempt, writer=writer,
                    excludeWriters=route['used_writers'] if not writer else [], reason=(
                        f"{route['reason']}. Prepare contextual-a on this round {who}, then review resolve DISPATCH. "
                        'Keep the accepted fresh-b verdict.'))
    return dict(round=link, action=action, canBlock=action == 'request_decision', reason=route['reason'])
