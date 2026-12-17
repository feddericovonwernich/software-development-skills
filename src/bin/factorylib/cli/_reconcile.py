"""Project verified dispatch, publication and runtime facts into one transfer decision."""
from pathlib import Path
from types import SimpleNamespace

from . import _runtime
from . import assignment
from . import execution, journal
from . import continuity
from .._layout import layout
from ..core import Failure
from ..delivery.ticket import (
    classify_writer, handoff_entry, obstructed, owner_entry, read_brief, require_blocked_handoff,
    require_transferable_delivery, transfer_action, writers_closed,
)


def _history(opened):
    index = journal._open(Path(opened['factory_run']), opened, allow_legacy=True)
    if index is None:
        return None
    entries = index[2].get(opened['ticket'])
    if not entries:
        raise Failure('execution_held', 'Expected a journal pin for this delivery')
    return entries


def classify(state, runtime, session, *, never_launched=False, instance=None):
    return classify_writer(state, runtime, session, _runtime.SETTLED, never_launched=never_launched, instance=instance)


def _classifications(opened, workers, writers, current=None):
    for row in workers:
        writers[row['dispatch']] = classify(row.get('execution_state'), row['runtime'], row.get('session'),
                                             never_launched=row.get('never_launched', False),
                                             instance=row.get('instance'))
    if opened['factory_run'] and 'legacy_unknown' in writers.values():
        from . import _legacy
        for entry in _history(opened) or []:
            if 'handoff' not in entry:
                continue
            for path in _legacy.approved(opened, entry, writers if entry == current else None):
                if writers.get(path) == 'legacy_unknown':
                    writers[path] = 'attested'
    return writers


def closed(opened, workers, review_approvals):
    return writers_closed(_classifications(opened, workers, {}), review_approvals)


def project(opened, entry, view):
    require_blocked_handoff(entry, lambda: continuity._questions(entry))
    dispatch = entry['dispatch']
    expected = {key: entry[key] for key in ('dispatch', 'record', 'outcome', 'assignment', 'attempt', 'feedback', 'dispatch_sha256')}
    expected['name'] = entry['orchestrator']
    if assignment._launch(dispatch, expected) != (True, False):
        raise Failure('execution_held', 'Expected the original ticket launch')
    _runtime.require_inactive(view, opened['worktree'])
    runtime, _, session = _runtime.host(view, dispatch, entry['handoff']['claim_sha256'], opened['worktree'])
    writers = {dispatch: classify(execution.state(dispatch), runtime, session)}
    delivery = continuity._delivery(opened, view, runtime, ticket_attempt=entry['attempt'])
    require_transferable_delivery(delivery)
    _classifications(opened, delivery['workers'], writers, entry)
    return dict(action=transfer_action(writers), writers=writers, record=opened['record'])


def require(opened, entry, view):
    decision = project(opened, entry, view)
    if decision['action'] != 'proceed':
        raise Failure('execution_held', f"Reconcile writers before transfer: {decision['action']}")


def transfer(opened, attempt):
    history = _history(opened)
    if history is None:  # Original standalone layout, without a managed factory journal.
        return
    require(opened, handoff_entry(history, attempt), _runtime.snapshot())


def current(opened):
    history = _history(opened) if opened['factory_run'] else None
    brief, _ = read_brief(Path(opened['ticket_run']))
    owner = assignment.ownership(opened, brief)[-1]
    return owner_entry(history, owner.get('attempt'))


def validate(opened, entry):
    scope = SimpleNamespace(root=Path(opened['planning_root']), run=opened['run'], ticket=opened['ticket'],
                            factory_run=opened['factory_run'], attempt=entry['attempt'], worktree=opened['worktree'])
    if entry.get('handoff', {}).get('outcome_status') != 'BLOCKED':
        raise Failure('execution_held', 'Accept the current BLOCKED handoff first')
    replacement = None
    following = scope.attempt + 1
    paths = layout('factory', scope.run, scope.ticket, scope.factory_run, '--attempt', str(following))
    if Path(paths['dispatch']).exists():
        replacement = assignment._inspect_ticket(SimpleNamespace(**{**vars(scope), 'attempt': following}))
        history = _history(opened)
        if len(history) == following:
            journal._check_pin(replacement, history[-1])
        if assignment._launch(replacement['dispatch'])[0]:
            raise Failure('execution_held', 'Replacement already claimed; reconcile its original launch')
    journal._handoff(scope, entry, opened, entry['handoff']['outcome_sha256'], replacement=replacement)


def inspect(args):
    opened = layout('open', str(args.record), '--worktree', args.root)
    try:
        entry = current(opened)
        if 'handoff' not in entry and not Path(entry['outcome']).exists():
            from .objective import review_actions
            brief, _ = read_brief(Path(opened['ticket_run']))
            owner = assignment.ownership(opened, brief)[-1]
            ticket = assignment.active_ticket(opened, owner)
            journal._check_pin(ticket, entry)
            if execution.state(entry['dispatch']) not in ('active', 'legacy'):
                raise Failure('execution_held', 'Reconcile the assigned ticket execution before continuing')
            return dict(action='active_delivery', record=opened['record'], reviewRecovery=list(review_actions(opened, brief)),
                        reason='No ticket transfer is pending. Inspect objective actions on the current attempt. '
                               'Do not require a BLOCKED handoff to recover a reviewer.')
        validate(opened, entry)
        return project(opened, entry, _runtime.snapshot())
    except (Failure, OSError) as exc:
        return dict(action='hold', record=opened['record'], reason=str(exc))


def register(actions):
    from . import _legacy
    _legacy.register(actions)
    action = actions.add_parser('reconcile')
    action.add_argument('record', type=Path)
    action.set_defaults(handler=inspect)
