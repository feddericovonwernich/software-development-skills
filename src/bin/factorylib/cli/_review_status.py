"""Gather the facts of each pending gate decision's review and ask GateRound for its status (ADR-016)."""
import os
from pathlib import Path

from ..core import Failure
from ..delivery.gate import REVIEWERS, latest_seats, review_status
from ..delivery.ticket import effects_unknown
from .handoff import _validate, writer_ledger
from .hold import holds_at

_INVALID = (OSError, ValueError, TypeError, KeyError, IndexError)
_RETRY = ('round', 'roundStalls', 'haltEquivalent', 'exhausted', 'held', 'unknown', 'actions')


def _error(exc):
    return dict(code=getattr(exc, 'code', type(exc).__name__), message=str(exc))


def seat(link, item):
    """One reviewer assignment's state, from its ledger entry and originals, and its accepted verdict."""
    from .dispatch import launch_status
    seat = {key: item[key] for key in ('assignment', 'attempt', 'writer', 'dispatch', 'prerequisite') if key in item}
    try:
        state = launch_status(item)
    except Failure as exc:
        state = 'claimed'
        if exc.code != 'outcome_missing':
            seat['error'] = _error(exc)
    if state == 'accepted':
        verdict, _ = _validate(link, item['assignment'], item['attempt'])
        seat.update(state='accepted', verdict=verdict.get('verdict'), outcome=item['outcome'],
                    outcome_sha256=item['outcome_sha256'])
    elif state == 'settled':
        seat['state'] = 'settled'
    elif os.path.lexists(item['outcome']):
        seat['state'] = 'submitted'
    elif state == 'claimed' or os.path.lexists(item['dispatch'] + '.launch.json'):
        seat['state'] = 'active'
    else:
        seat['state'] = 'prepared'
    return seat


def _prerequisite(ledgers):
    """The prerequisite the decision's latest reviewer was dispatched under: its authoritative review budget."""
    for fields in ledgers:
        reviewers = [item for item in fields['assignments'] if item['role'] in REVIEWERS]
        if reviewers:
            return reviewers[-1].get('prerequisite')
    return None


def _retry(root, prerequisite):
    from . import retry
    if not prerequisite:
        return None
    state = retry.project(root, prerequisite)
    return {key: state[key] for key in _RETRY}


def _preflight(opened, link):
    from .gate import review_readiness
    try:
        return review_readiness(opened, link)
    except (Failure, *_INVALID) as exc:
        return dict(ready=None, findings=[], error=_error(exc))


def facts(opened, brief, link, fields, ledgers, route, unknown):
    """The facts GateRound decides one pending review from (ADR-016)."""
    from .review import approval
    root = Path(opened['delivery_root'])
    seats = {role: seat(link, item) for role, item in latest_seats(fields['assignments']).items() if role in REVIEWERS}
    decision = approval(link, fields['binding'])
    prerequisite = _prerequisite(ledgers)
    return dict(record=opened['record'], round=link, number=fields['round'], gate=fields['gate'], scope=fields['scope'],
                mode=fields['mode'], binding=fields['binding'], seats=seats,
                approval=dict(approved=decision['approved'],
                              failure=decision['failure'] and _error(decision['failure'])),
                approved=decision['approved'], preflight=_preflight(opened, link), prerequisite=prerequisite,
                retry=_retry(root, prerequisite), route=route, effects_unknown=unknown)


def reviews(opened, brief):
    """One review status per (gate, scope) whose latest round is a review round that is not approved.

    In the order objective inspect lists reviewRecovery: latest rounds first. A decision whose facts cannot
    be gathered reports reconcile with the error, instead of hiding the others.
    """
    from .objective import review_routes
    root = Path(opened['delivery_root'])
    routes = dict(review_routes(opened, brief))
    unknown = effects_unknown(holds_at(root))
    history = {}
    for link in brief['rounds']:
        fields = writer_ledger(link, root, opened['record'])
        history.setdefault((fields['gate'], fields['scope']), []).append((link, fields))
    statuses = []
    for link in reversed(brief['rounds']):
        fields = writer_ledger(link, root, opened['record'])
        rounds = history[fields['gate'], fields['scope']]
        if rounds[-1][0] != link or 'manifest' not in fields:
            continue
        ledgers = [prior for _, prior in reversed(rounds)]
        try:
            current = facts(opened, brief, link, fields, ledgers, routes.get(link), unknown)
        except (Failure, *_INVALID) as exc:
            statuses.append(dict(round=link, gate=fields['gate'], scope=fields['scope'], route=routes.get(link),
                                 next=dict(action='reconcile', actor='coordinator', canBlock=False,
                                           reason=f'Cannot inspect this review: {exc}', command=None)))
            continue
        if current.pop('approved'):
            continue
        statuses.append(review_status(current))
    return statuses


def recovery(statuses):
    """reviewRecovery: the contextual routes of the pending reviews, a derived subset of their statuses."""
    return [status['route'] for status in statuses if status.get('route')]
