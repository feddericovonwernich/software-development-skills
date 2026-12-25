"""Gather the facts of each pending gate decision's review and ask GateRound for its status (ADR-016)."""
import os
from pathlib import Path

from ..core import Failure
from ..delivery.gate import (
    DISPUTED, REJECTING, REVIEWERS, check_dispute_bound, corrections, current_disposition, dispute_bound_reached, equivalence_key, open_disputes,
    is_checked, latest_seats, read_disposition, rejecting, rejection_route, review_status, ruling_route, technical_digest,
    to_resolve, unsettled_review,
)
from ..delivery.assignment import CHECKER, LAST_LOOK, REVIEW_SEATS, require_on_route
from ..delivery.retry import governed_rows, reset_scope, review_resolution
from ..delivery.ticket import effects_unknown, read_brief
from .handoff import _validate, retained_inputs, writer_ledger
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


def _latest(ledgers, roles=REVIEWERS):
    """The decision's latest reviewer assignment of roles, or None."""
    for _, fields in reversed(ledgers):
        reviewers = [item for item in fields['assignments'] if item['role'] in roles]
        if reviewers:
            return reviewers[-1]
    return None


def _prerequisite(ledgers, roles=REVIEWERS):
    """The prerequisite the decision's latest reviewer of roles was dispatched under: that reviewer's budget."""
    return (_latest(ledgers, roles) or {}).get('prerequisite')


def _retry(opened, root, prerequisite, lane=None, link=None, accepted=(), *, idle=False):
    """The budget's state; for a review lane's own budget, with the capability step only where it can reach the lane's
    next dispatch (ADR-035): reservable is False for a continuing original, None while its series is held. A pending
    attempt that no dispatch of link will spend is reported (staleAttempt): one prepared in another round, settled
    before this round's next dispatch (round: its round file), or one whose dispatch is already settled or accepted
    (accepted: link's accepted dispatch paths), recorded (round: None). seriesHeld: why preparation refuses the next
    dispatch of a contextual lane that is halted, or idle on the round, until its series is reconciled."""
    from . import retry
    if not prerequisite:
        return None
    state = retry.project(root, prerequisite)
    facts = {key: state[key] for key in _RETRY}
    pending = (state['pending'] or {}).get('dispatch')
    if link and pending and not Path(pending).is_relative_to(Path(link).parent):
        rounds = [parent / 'round.md' for parent in Path(pending).parents if (parent / 'round.md').is_file()]
        facts['staleAttempt'] = dict(dispatch=pending, round=str(rounds[0]) if rounds else None,
                                     assignment=state['pending'].get('assignment'), attempt=state['pending'].get('attempt'))
    elif link and pending and (pending in accepted or os.path.lexists(pending + '.settled.md')):
        facts['staleAttempt'] = dict(dispatch=pending, round=None, assignment=state['pending'].get('assignment'),
                                     attempt=state['pending'].get('attempt'))
    if (lane and lane[2] == 'contextual-a' and (idle or state['haltEquivalent'])
            and not (state['pending'] or {}).get('dispatch')):
        # A contextual lane's next dispatch, reserved or not, needs a series preparation can walk and an original that
        # is not left unsettled: otherwise the reservation and the preparation are refused alike, so it is reconciled
        # first (ADR-035, ADR-043).
        from ._review_continuation import preparation_hold
        held = preparation_hold(opened, read_brief(Path(opened['ticket_run']))[0], *lane[:2])
        if held:
            facts['seriesHeld'] = held
    if lane and state['haltEquivalent']:
        # The lane's next dispatch follows its round's resolution as verified progress, as preparation admits it (#187).
        facts['resolvedProgress'] = bool(review_resolution(state, retry.lane_verdicts(opened, prerequisite, lane)))
    if lane and any(action in state['actions'] for action in ('upgrade', 'retain')):
        facts['reservable'] = retry.lane_reservable(retry._original_continues(opened), *lane)
        facts['actions'] = retry.eligible(state, facts['reservable'])
        facts['strategiesUsed'] = state['strategiesUsed']
    return facts


def lane_prerequisites(ledgers, roles):
    """Each review role's budget for the decision (ADR-035): the prerequisite its latest reviewer was dispatched
    under, which admission keeps it on (check_review_budget). ledgers: the decision's rounds, in order. None: the role
    has not been dispatched and may start a budget of its own."""
    return {role: _prerequisite(ledgers, {role}) for role in roles}


def _budgets(opened, root, ledgers, fields, link):
    """Each required review lane's own budget (ADR-035)."""
    budgets = {}
    latest = latest_seats(fields['assignments'])
    accepted = {item['dispatch'] for item in fields['assignments'] if item.get('outcome_sha256')}
    rows = []
    lanes = {*REVIEW_SEATS.get(fields['mode'], ()), *([CHECKER] if is_checked(fields) else [])}
    for role, prerequisite in lane_prerequisites(ledgers, sorted(lanes)).items():
        lane = fields['gate'], fields['scope'], role
        idle = role not in latest or seat(link, latest[role])['state'] in ('accepted', 'settled')
        budgets[role] = dict(prerequisite=prerequisite,
                             retry=_retry(opened, root, prerequisite, lane, link, accepted, idle=idle))
        if prerequisite:
            # Whether a reset could renew this lane alone (RetryBudget's reset_scope), as reset-request admits it.
            from . import retry
            rows = rows or retry.registrations(opened)
            governed = {(row['gate'], row['scope'], row['role']) for row in governed_rows(prerequisite, rows)}
            budgets[role]['renewable'] = reset_scope(governed, lane)
    return budgets


def _preflight(opened, link):
    from .gate import review_readiness
    try:
        return review_readiness(opened, link)
    except (Failure, *_INVALID) as exc:
        return dict(ready=None, findings=[], error=_error(exc))


def _key(fields, root):
    inputs = retained_inputs(fields, root)
    return equivalence_key(fields['gate'], fields['scope'], technical_digest(inputs['inputs']), fields['binding'])


def rejections(opened, rounds):
    """Every accepted rejecting verdict of one decision, in order, with its equivalence key and disposition."""
    root = Path(opened['delivery_root'])
    for link, fields in rounds:
        if 'manifest' not in fields:
            continue
        key = _key(fields, root)
        for item in fields['assignments']:
            if item['role'] not in REVIEWERS or not item.get('outcome_sha256'):
                continue
            verdict, _ = _validate(link, item['assignment'], item['attempt'])
            if verdict.get('verdict') in rejecting(is_checked(fields)):
                record = read_disposition(item['outcome'])
                yield dict(round=link, role=item['role'], assignment=item['assignment'], attempt=item['attempt'],
                           key=key, disposition=record and record['disposition'], record=record)


def _rejection(opened, brief, link, fields, rounds, seats, prerequisites):
    """The route of the round's current rejection, from its disposition and the decision's history (ADR-017).

    prerequisites: each reviewer role's own prerequisite (ADR-035), which a rereview of that role is dispatched under.
    """
    current = {(seat['assignment'], seat['attempt']) for seat in seats.values()
               if seat.get('verdict') in rejecting(is_checked(fields)) and seat.get('state') == 'accepted'}
    if not current:
        return None, None
    history = list(rejections(opened, rounds))
    first = next(i for i, item in enumerate(history) if (item['assignment'], item['attempt']) in current
                 and item['round'] == link)
    mine = [item for item in history[first:] if item['round'] == link and (item['assignment'], item['attempt']) in current]
    disposition = current_disposition([item['record'] for item in mine])
    live = None
    if disposition in DISPUTED and fields['mode'] == 'full' and seats.get('contextual-a'):
        from ._review_recovery import next_route
        following = next_route(opened, brief, fields)
        if following.get('action') == 'continue':
            live = following
    question = next((item['record'].get('question') for item in mine if item['record']), None)
    route = rejection_route(disposition, dict(
        record=opened['record'], round=link, number=fields['round'], binding=fields['binding'],
        roles=sorted(item['role'] for item in mine),
        # The same per-rejection count admission refuses by (dispute_bound_reached).
        disputes=max(open_disputes(history, index, item['key']) for index, item in enumerate(history)
                     if index >= first and item['round'] == link and (item['assignment'], item['attempt']) in current),
        attempts={role: seat['attempt'] + 1 for role, seat in seats.items()}, live=live, question=question,
        # The rereview dispatches the first rejecting role, under that role's own budget (ADR-035).
        prerequisite=prerequisites.get(min(item['role'] for item in mine))))
    return disposition, route


def current_route(opened, brief, link, fields, rounds, seats, prerequisites, answer=None):
    """What stops the round and asks somebody to act: (disposition, route), or (None, None). In a checked round its one
    answer says so, and only a BLOCKED verdict keeps its disposition's route (ADR-051). answer: that answer, once known."""
    if is_checked(fields):
        from . import _checked
        answer = answer or _checked.answer(opened, brief, link, fields)
        if answer['answer'] != 'operational':
            return None, ruling_route(answer, opened['record'], str(link))
    disposition, route = _rejection(opened, brief, link, fields, rounds, seats, prerequisites)
    if _on_route(fields, brief):
        from . import _checked
        limit = _checked.limit_before_rule(opened, brief, link, fields)
        route = ruling_route(limit, opened['record'], str(link)) if limit else route
    return disposition, route


def requested_changes(opened, brief, rounds, outcome):
    """The latest review of one decision, when it bound this producer outcome: its inputs, and the verdicts that ask for a
    change of what it reviewed (GateRound's corrections). Later producer rounds do not answer it. rounds: the decision's
    rounds, in order."""
    root = Path(opened['delivery_root'])
    position = next((i for i in reversed(range(len(rounds))) if 'manifest' in rounds[i][1]), None)
    if position is None:
        return None, []
    link, fields = rounds[position]
    inputs = retained_inputs(fields, root)['inputs']
    if not any(item['sha256'] == outcome for item in inputs.get('producers', [])):
        return inputs, []
    seats = {role: seat(link, item) for role, item in latest_seats(fields['assignments']).items() if role in REVIEWERS}
    answer = None
    if is_checked(fields):
        from . import _checked
        answer = _checked.answer(opened, brief, link, fields)
    _, route = current_route(opened, brief, link, fields, rounds[:position + 1], seats, {}, answer)
    asked = any(to_resolve(answer))
    if asked or (route or {}).get('ruled'):
        # The ruling alone authorizes a correction, once: at the limit or while a question waits, nothing does.
        return inputs, [answer['ruling']] if asked else []
    rejected = [item for item in seats.values() if item['state'] == 'accepted'
                and item['verdict'] in rejecting(is_checked(fields))]
    return inputs, corrections(route, [
        dict(sha256=item['outcome_sha256'], verdict=item['verdict'],
             disposition=(read_disposition(item['outcome']) or {}).get('disposition')) for item in rejected])


def admit_review(opened, brief, fields):
    """Refuse another reviewer for a decision whose repeated disputes need adjudication (ADR-017)."""
    if 'manifest' not in fields:
        return
    root = Path(opened['delivery_root'])
    rounds = [(link, ledger) for link in brief['rounds'] for ledger in [writer_ledger(link, root, opened['record'])]
              if (ledger['gate'], ledger['scope']) == (fields['gate'], fields['scope'])]
    check_dispute_bound(list(rejections(opened, rounds)), _key(fields, root))


def facts(opened, brief, link, fields, ledgers, route, unknown):
    """The facts GateRound decides one pending review from (ADR-016), or None for a checked decision that left the route with
    nothing to settle. ledgers: the decision's rounds, in order."""
    from .review import approval
    root = Path(opened['delivery_root'])
    decision = approval(link, fields['binding'])
    base = dict(record=opened['record'], round=link, number=fields['round'], gate=fields['gate'], scope=fields['scope'],
                mode=fields['mode'], binding=fields['binding'], approved=decision['approved'])
    if decision['approved']:
        found = unsettled_review(dict(base, budgets=_budgets(opened, root, ledgers, fields, link))) if is_checked(fields) else None
        return found or base
    if is_checked(fields) and not _on_route(fields, brief):
        # The route handed what this decision left to another ruling (N3, B2): only its own attempts are still to settle.
        from . import _checked
        return unsettled_review(dict(base, budgets=_budgets(opened, root, ledgers, fields, link)),
                                [item['assignment'] for item in _checked.unfinished(opened, brief, fields)])
    answer = None
    if is_checked(fields):
        from . import _checked
        answer = _checked.answer(opened, brief, link, fields)
    seats = {role: seat(link, item) for role, item in latest_seats(fields['assignments']).items()
             if role in (*REVIEWERS, CHECKER)}
    prerequisite = _prerequisite(ledgers)
    budgets = _budgets(opened, root, ledgers, fields, link)
    # The latest reviewer's budget, as its own lane projects it when the lane is required (ADR-035).
    role = (_latest(ledgers) or {}).get('role')
    latest = budgets.get(role)
    retry = latest['retry'] if latest and latest['prerequisite'] == prerequisite else _retry(
        opened, root, prerequisite, role and (fields['gate'], fields['scope'], role), link)
    disposition, rejection = current_route(opened, brief, link, fields, ledgers, seats,
                                           {role: budget['prerequisite'] for role, budget in budgets.items()}, answer)
    # The decision-wide bound admission refuses by (admit_review), asked even without a current rejection.
    bound = dispute_bound_reached(list(rejections(opened, ledgers)), _key(fields, root))
    return dict(base, seats=seats, **({'answer': answer} if answer else {}),
                approval=dict(approved=decision['approved'],
                              failure=decision['failure'] and _error(decision['failure'])),
                preflight=_preflight(opened, link), prerequisite=prerequisite,
                retry=retry, budgets=budgets,
                route=route, disposition=disposition, rejection=rejection, disputeBound=bound,
                effects_unknown=unknown, onRoute=_on_route(fields, brief))


def _on_route(fields, brief):
    """Whether the active route still has the round's decision, as dispatch admission asks it (require_on_route)."""
    try:
        require_on_route(fields, brief['routes'][-1])
    except (Failure, IndexError):
        return False
    return True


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

    def unreadable(link, gate, scope, exc):
        return dict(round=link, gate=gate, scope=scope, route=routes.get(link), next=dict(
            action='reconcile', actor='coordinator', canBlock=False, reason=f'Cannot inspect this review: {exc}', command=None))
    for link in reversed(brief['rounds']):
        fields = writer_ledger(link, root, opened['record'])
        rounds = history[fields['gate'], fields['scope']]
        if rounds[-1][0] != link or 'manifest' not in fields:
            continue
        ledgers = rounds
        try:
            current = facts(opened, brief, link, fields, ledgers, routes.get(link), unknown)
        except (Failure, *_INVALID) as exc:
            statuses.append(unreadable(link, fields['gate'], fields['scope'], exc))
            continue
        if current is None:
            continue
        if current.pop('approved') or 'next' in current:
            if 'next' in current:  # Over, but one of its lanes still has an attempt to settle (B6).
                statuses.append(current)
            continue
        statuses.append(review_status(current))
    from . import _last_look
    try:
        look = _last_look.status(opened, brief, unknown)
    except (Failure, *_INVALID) as exc:
        look = unreadable(None, LAST_LOOK, _last_look.SCOPE, exc)
    return statuses + [look] * bool(look)


def recovery(statuses):
    """reviewRecovery: the contextual routes of the pending reviews, a derived subset of their statuses."""
    return [status['route'] for status in statuses if status.get('route')]
