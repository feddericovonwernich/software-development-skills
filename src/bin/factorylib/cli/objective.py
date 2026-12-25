"""Project delivery objectives from registered dispatches and retained originals."""

from pathlib import Path

from ..delivery.assignment import incomplete, read_dispatch
from ..delivery.gate import contextual_recommendation, is_checked, latest_seats
from ..delivery.retry import check_objective_settlement, reset_scope
from ..delivery.ticket import (
    admit_recovery, check_blockable, check_continuation, check_plan_request, checkpoint_fields, close_objectives, closed,
    current_children, decomposition_reserved, effects_unknown, evidenced, implementation_objective, launched_history,
    milestone_plans, next_milestone, next_step, objective_decision, read_brief, recheck_after, registered_plan,
    require_integration, require_same_prerequisite, require_unplanned, select_checkpoint, validate_steps,
    waiting_objectives,
)
from . import _progress, retry
from .._layout import layout
from ..core import Failure, component, parse_input, result
from ..delivery.assignment import in_scope
from .handoff import _validate, retained_inputs, writer_ledger
from .hold import holds_at
from .round import locked, validate_history


def _history(opened, brief, *, target=None, include_plans=False):
    from .dispatch import launch_status, never_launched
    root = Path(opened['delivery_root'])
    for link in brief['rounds']:
        fields = writer_ledger(link, root, opened['record'])
        key = fields['gate'], fields['scope']
        if target and key != target:
            continue
        for item in fields['assignments']:
            if item['role'] not in ('author', 'fixer'):
                continue
            try:
                state = launch_status(item)
            except Failure as exc:
                if exc.code != 'outcome_missing':
                    raise
                state = 'claimed'
            if state == 'settled' and never_launched(item):
                if not include_plans:
                    continue
                state = 'never_launched'
            attempt = {name: item[name] for name in ('assignment', 'attempt', 'writer', 'prerequisite', 'dispatch', 'role')}
            attempt.update(gate=key[0], scope=key[1], disposition='PENDING', launch=state)
            if state in ('settled', 'accepted') or include_plans:
                if state in ('unclaimed', 'not_started', 'claimed'):
                    layout('verify', root, item['dispatch'], item['sha256'])
                dispatch, _ = read_dispatch(Path(item['dispatch']))
                for name in ('step', 'steps', 'milestone', 'milestones', 'restart_step', 'model',
                             'approved_tests', 'progress_from', 'rejected_by', 'verify_retained', 'check'):
                    if name in dispatch:
                        attempt[name] = dispatch[name]
            if state == 'settled':
                from .continuity import premature_exit
                attempt['disposition'] = 'NO_PROGRESS' if premature_exit(item) else 'INTERRUPTED'
            elif state == 'accepted':
                outcome, digest = _validate(link, item['assignment'], item['attempt'])
                attempt.update(disposition=outcome.get('disposition', outcome['status']),
                               outcome_sha256=digest, evidence=outcome.get('evidence', []))
                for name in ('impediment', 'progress'):
                    if name in outcome:
                        attempt[name] = outcome[name]
            yield attempt


def _writable(path):
    return (Path(path).parts and not Path(path).is_absolute() and '..' not in Path(path).parts
            and str(Path(path)) == path and _progress._product(path))


def _steps(path, *, parent=None, reserved=()):
    try:
        steps = parse_input(path.read_text())
    except ValueError as exc:
        raise Failure('invalid_steps', 'Use an ordered JSON list of implementation checkpoints') from exc
    return validate_steps(steps, parent=parent, reserved=reserved, writable=_writable, within=in_scope)


def _digest(tree):
    return lambda name: _progress._file(tree, name)[0]


def check_settlement(opened, fields, records):
    """Reject an irreversible ledger entry that would strand an accepted attempt."""
    check_objective_settlement(
        fields, lambda: _history(opened, read_brief(Path(opened['ticket_run']))[0]),
        lambda: retry._state(records)['haltEquivalent'],
        lambda: effects_unknown(holds_at(Path(opened['delivery_root']))))


def prepare(opened, brief, metadata, args):
    if not implementation_objective(metadata, steps=args.steps, milestones=args.milestones,
                                    write_scope=args.write_scope, restart_step=args.restart_step):
        if getattr(args, 'verify_retained', False):
            from ._verification import request
            request(metadata, args, planned=False)  # Refuses: only implementation verifies (ADR-022).
        return []
    registered = list(_history(opened, brief, target=(metadata['gate'], metadata['scope']), include_plans=True))
    history = launched_history(registered, args.steps)
    writes = args.write_scope
    if history:
        latest = history[-1]
        require_same_prerequisite(latest, args.prerequisite)
        root = Path(opened['delivery_root'])
        attempts = [a for a in history if a['prerequisite'] == args.prerequisite]
        if attempts:
            state = retry.project(root, args.prerequisite)
            decision = _decision(attempts, state, opened, brief)
            metadata.update(admit_recovery(latest, attempts, state, decision, metadata,
                                           restart_step=args.restart_step, role=args.role))
    plan = registered_plan(registered, args.prerequisite)
    if getattr(args, 'verify_retained', False):
        from ._verification import request
        request(metadata, args, planned=bool(plan))  # ADR-022: a verification writes nothing.
        return []
    steps = plan['steps'] if plan else None
    if args.steps:
        require_unplanned(steps)
        steps = _steps(args.steps)
    check_plan_request(steps, new_steps=args.steps, milestones=args.milestones,
                       restart_step=args.restart_step, role=args.role)
    if args.restart_step:
        metadata['restart_step'] = args.restart_step
    if steps:
        pending_step = next_step(history, steps, metadata.get('approved_tests'))
        step = select_checkpoint(steps, pending_step, args.restart_step, writes)
        metadata.update(checkpoint_fields(steps, step, history))
        plans = milestone_plans(registered)
        milestones = plans.get(step['id'])
        if args.milestones:
            reserved = decomposition_reserved(steps, milestones, pending_step, plans)
            milestones = _steps(args.milestones, parent=step, reserved=reserved)
        if milestones:
            metadata['milestones'] = milestones
            if pending_step and not args.restart_step:
                tests = metadata.get('approved_tests')
                child, _ = next_milestone(history, step['id'], milestones, tests)
                if child:
                    metadata['milestone'] = child
        writes = metadata.get('milestone', step)['writes']
        if pending_step and not args.restart_step:
            after = _recheck_after(history, metadata, Path(args.root))
            if after:
                metadata['recheck'] = {'after': after}
    return writes


def _recheck_after(history, metadata, tree):
    """Reuse surviving product bytes, never the earlier proof or completed position."""
    return recheck_after(history, metadata, _digest(tree), lambda item: _current_partial(item, tree))


def _current_partial(item, tree):
    if not item.get('step') or not evidenced(item):
        return False
    dispatch, _ = read_dispatch(Path(item['dispatch']))
    progress = item['progress']
    current = _progress.observe(tree, dispatch, item['evidence'], progress['publication_inputs'])
    return not incomplete(current) and current['changed_paths'] == progress['changed_paths']


def _current_children(attempts, latest, tree):
    return current_children(attempts, latest, _digest(tree))


def check_launch(opened, brief, fields):
    tree = Path(opened['worktree'])
    check_continuation(
        fields, holds_at(Path(opened['delivery_root'])),
        lambda: [a for a in _history(opened, brief, target=(fields['gate'], fields['scope']))
                 if a['dispatch'] != fields['dispatch'] and a['launch'] not in ('not_started', 'unclaimed')],
        recheck_after=lambda attempts: _recheck_after(attempts, fields, tree),
        current_children=lambda attempts, previous: _current_children(attempts, previous, tree),
        rejections=lambda previous: _rejections(opened, brief, previous),
        current_partial=lambda previous: _current_partial(previous, tree))


def _rejections(opened, brief, latest):
    """Only the current review of this exact integrated original can fund a repair, and only where it asks for one."""
    from ._review_status import requested_changes
    from ._rework import _rounds
    return requested_changes(opened, brief, _rounds(opened, brief, latest['gate'], latest['scope']),
                             latest['outcome_sha256'])[1]


def _decision(attempts, state, opened, brief):
    from . import _rework
    tree = Path(opened['worktree'])
    latest = attempts[-1]
    return objective_decision(
        attempts, state, holds=lambda: holds_at(Path(opened['delivery_root'])),
        current_children=lambda: _current_children(attempts, latest, tree),
        current_partial=lambda: _current_partial(latest, tree),
        rejection=lambda: next(iter(_rejections(opened, brief, latest)), None),
        renewable=lambda: reset_scope(retry.lanes(opened, latest['prerequisite'])),
        earned=lambda: _rework.required_again(opened, brief, latest['gate'], latest['scope'], latest['prerequisite']),
        reopened=lambda: _rework.reopened(opened, brief, latest),
        retired=lambda: _retired(opened, brief, latest['prerequisite'], state))


def _retired(opened, brief, prerequisite, state):
    """The attempts of a budget verified as never launched: settled so, or prepared and registered by no round."""
    settled = {(a['assignment'], a['attempt']) for a in _history(opened, brief, include_plans=True)
               if a['prerequisite'] == prerequisite and a['launch'] == 'never_launched'}
    registered = {row['dispatch'] for row in retry.registrations(opened, prerequisite=prerequisite)}
    return settled | {(r['assignment'], r['attempt']) for r in state['records']
                      if r['disposition'] == 'prepared' and r['dispatch'] not in registered}


def is_closed(opened, brief):
    from .artifact import current_report
    return closed(current_report(opened, brief, publishing=True), brief.get('reports', []), brief.get('rounds', []))


def project(opened, brief):
    """Each objective's attempts, retry budget and decision, and whether it may verify a retained candidate."""
    from ._verification import route
    root = Path(opened['delivery_root'])
    grouped = {}
    for item in _history(opened, brief):
        grouped.setdefault((item['gate'], item['scope'], item['prerequisite']), []).append(item)
    objectives = []
    for (gate, scope, key), attempts in grouped.items():
        state = retry.project(root, key)
        objective = dict(gate=gate, scope=scope, prerequisite=key, attempts=attempts,
                         retry=state, **_decision(attempts, state, opened, brief))
        # #71 EP-048: the same admission preparation asks, with the budget's route to it.
        objective['verifyRetained'] = route(opened, brief, objective, attempts, objective, state)
        objectives.append(objective)
    return objectives


def review_actions(opened, brief):
    """An unclaimed contextual seat can depend on an earlier host, even across objectives."""
    return [row for _, row in review_routes(opened, brief)]


def review_routes(opened, brief):
    """Each latest round's contextual route, as (round, route)."""
    from ._review_recovery import next_route, resolve
    from .dispatch import launch_status
    seen = set()
    root = Path(opened['delivery_root'])
    for link in reversed(brief['rounds']):
        fields = writer_ledger(link, root, opened['record'])
        key = fields['gate'], fields['scope']
        if key in seen:
            continue
        seen.add(key)
        seats = latest_seats(fields['assignments'])
        seat = seats.get('contextual-a')
        if seat and seat.get('outcome_sha256'):
            continue
        try:
            state = launch_status(seat) if seat else 'absent'
        except Failure as exc:
            if exc.code != 'outcome_missing':
                raise
            # A submitted assignment must reconcile its own publication, never its predecessor.
            yield link, dict(dispatch=seat['dispatch'], action='reconcile', reason=str(exc), canBlock=False)
            continue
        checked = is_checked(fields)
        if checked:
            from . import _checked
            if _checked.answer(opened, brief, link, fields)['answer'] != 'staff':
                continue  # At its limit, or outdated, no seat is staffed; its status says who acts (ADR-051).
        if state in ('absent', 'settled'):
            fresh = seats.get('fresh-b')
            # A checked round staffs both seats whatever the first one says (O2).
            if (fresh and fresh.get('outcome_sha256') and fields['mode'] == 'full'
                    and (checked or _validate(link, fresh['assignment'], fresh['attempt'])[0].get('verdict') == 'APPROVED')):
                yield link, contextual_recommendation(link, fields, seat, next_route(opened, brief, fields))
        elif state in ('not_started', 'unclaimed'):
            decision = resolve(opened, seat['dispatch'])
            yield link, dict(decision, dispatch=seat['dispatch'], canBlock=decision['action'] == 'request_decision')


def require_blockable(opened, brief, decision=None, *, closure=False):
    """May the ticket be blocked? A closure report never requires a rejection's disposition (ADR-017)."""
    from ._review_status import reviews
    from .gate import delivery_route
    check_blockable(project(opened, brief), holds_at(Path(opened['delivery_root'])),
                    lambda: reviews(opened, brief), decision, closure=closure,
                    route=lambda listed: delivery_route(opened, brief, listed))


def inspect(args):
    opened = layout('open', args.record, '--worktree', args.root)
    with locked(Path(opened['delivery_root'])):
        brief, _ = read_brief(Path(opened['ticket_run']))
        validate_history(brief)
        objectives = project(opened, brief)
        if args.prerequisite:
            objectives = [o for o in objectives if o['prerequisite'] == component(args.prerequisite)]
        done = is_closed(opened, brief)
        if done:
            # ADR-008: the coordinator has nothing left to do here until a new round reopens the ticket.
            # A later BLOCKED report still supersedes the closure; require_blockable is unchanged.
            objectives = close_objectives(objectives)
        from ._review_status import recovery, reviews
        from .gate import delivery_route
        statuses = reviews(opened, brief)
        # #185: an objective that waits on an earlier decision's review names it, as block-ticket decides by it.
        route = None if done else delivery_route(opened, brief, statuses)
        objectives = waiting_objectives(objectives, statuses, route)
        return result({'closed': done, 'objectives': objectives, 'reviews': statuses,
                       'reviewRecovery': recovery(statuses)}, judgment_required=(
            'Verify actual progress, diagnose impediments, choose a safe distinct strategy or ask for a decision.',))


def register(parser):
    action = parser.add_subparsers(required=True).add_parser('inspect')
    action.add_argument('record', type=Path)
    action.add_argument('prerequisite', nargs='?')
    action.set_defaults(handler=inspect)
