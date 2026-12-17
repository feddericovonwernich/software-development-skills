"""Project verified dispatch, publication and runtime facts into one transfer decision."""
from pathlib import Path
from types import SimpleNamespace

from ..integrations import _runtime
from ..cli import assignment
from ..delivery import execution, journal
from . import continuity
from .._layout import layout
from ..core import Failure
from ..delivery.ticket import read_brief


def _history(opened):
    index = journal._open(Path(opened['factory_run']), opened, allow_legacy=True)
    if index is None:
        return None
    entries = index[2].get(opened['ticket'])
    if not entries:
        raise Failure('execution_held', 'Expected a journal pin for this delivery')
    return entries


def obstructed(runtime, session):
    return runtime in ('working', 'blocked') or (runtime == 'unknown' and bool(session))


def classify(state, runtime, session, *, never_launched=False, instance=None):
    if never_launched and state == 'legacy':
        return 'not_launched'
    if obstructed(runtime, session):
        return 'held'
    if instance is not None:
        if not (instance == 'live' and runtime in _runtime.SETTLED
                or instance in ('gone', 'different_boot') and runtime == 'missing'):
            return 'held'
    if state in ('released', 'retired'):
        return state
    if state != 'legacy':
        return 'held'
    if runtime in _runtime.SETTLED or instance == 'gone':
        return 'observed_inactive'
    if runtime == 'missing' or runtime == 'unknown' and not session:
        return 'legacy_unknown'
    return 'held'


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
    # A review restart can resolve only its predecessor, never ticket transfer.
    return all(state != 'held' and (state != 'legacy_unknown' or dispatch in review_approvals)
               for dispatch, state in _classifications(opened, workers, {}).items())


def project(opened, entry, view):
    if entry.get('handoff', {}).get('outcome_status') != 'BLOCKED' or continuity._questions(entry):
        raise Failure('execution_held', 'Expected accepted BLOCKED handoff and no unresolved questions')
    dispatch = entry['dispatch']
    expected = {key: entry[key] for key in ('dispatch', 'record', 'outcome', 'assignment', 'attempt', 'feedback', 'dispatch_sha256')}
    expected['name'] = entry['orchestrator']
    if assignment._launch(dispatch, expected) != (True, False):
        raise Failure('execution_held', 'Expected the original ticket launch')
    _runtime.require_inactive(view, opened['worktree'])
    runtime, _, session = _runtime.host(view, dispatch, entry['handoff']['claim_sha256'], opened['worktree'])
    writers = {dispatch: classify(execution.state(dispatch), runtime, session)}
    delivery = continuity._delivery(opened, view, runtime, ticket_attempt=entry['attempt'])
    if (delivery.get('report_status') != 'BLOCKED' or delivery['violations'] or delivery['pending_retries']):
        raise Failure('execution_held', 'Reconcile all originals, pending retries and external effects')
    for row in delivery['workers']:
        if row['publication'] not in ('accepted', 'retired'):
            raise Failure('execution_held', 'Unresolved worker publication')
    _classifications(opened, delivery['workers'], writers, entry)
    action = 'hold' if 'held' in writers.values() else 'proceed'
    if action == 'proceed' and 'legacy_unknown' in writers.values():
        action = 'request_legacy'
    return dict(action=action, writers=writers, record=opened['record'])


def require(opened, entry, view):
    decision = project(opened, entry, view)
    if decision['action'] != 'proceed':
        raise Failure('execution_held', f"Reconcile writers before transfer: {decision['action']}")


def transfer(opened, attempt):
    history = _history(opened)
    if history is None:  # Original standalone layout, without a managed factory journal.
        return
    if not 1 <= attempt <= len(history):
        raise Failure('execution_held', 'No current handoff for this attempt')
    require(opened, history[attempt - 1], _runtime.snapshot())


def current(opened):
    history = _history(opened) if opened['factory_run'] else None
    brief, _ = read_brief(Path(opened['ticket_run']))
    owner = assignment.ownership(opened, brief)[-1]
    attempt = owner.get('attempt')
    if not history or not attempt or len(history) not in (attempt, attempt + 1):
        raise Failure('execution_held', 'No matching managed delivery owner')
    return history[attempt - 1]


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
