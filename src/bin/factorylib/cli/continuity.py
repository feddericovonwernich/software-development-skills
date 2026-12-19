"""Lifecycle observations and bounded stop claims. Neither retires a writer or permits replay."""

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

from ..delivery.assignment import (
    continuation_peers, continuation_stop, incomplete, lane_seat, parse_continuation, published_worker, require_assigned_model,
    require_continuable, require_delivery_authority, require_interrupted, require_original_approvals,
    require_reconciled_owner, unattributed, unpublished_worker,
)
from . import _runtime
from . import _ticket_dispatches, _ticket_inspection
from . import execution, journal
from . import question
from ..planning import read_note
from ._runtime import SETTLED as _SETTLED
from .._layout import RUNS, layout, validation_pass
from ._publication import receipt_bytes
from .._records import publish
from ..core import Failure, component
from ..delivery.schedule import parse_owner, require_owner_shape
from ..delivery.ticket import (
    delivery_next, delivery_state, effects_unknown, offers_wakes, read_brief, ticket_claim, ticket_handoff_state,
    ticket_state,
)
from ..delivery.gate import read_round
from .dispatch import _claim
from .handoff import _REVIEWERS, _validate
from .run import resume_check


def _file(path):
    if path.resolve() != path or not path.is_file():
        raise Failure('continuity_original', f'Expected a canonical original: {path}')
    return path.read_bytes()


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _exit_binding(dispatch, outcome):
    return dict(dispatch=dispatch, outcome=outcome, dispatch_sha256=_sha(_file(Path(dispatch))),
                claim_sha256=_sha(_file(Path(dispatch + '.launch.json'))),
                host_sha256=_sha(_file(Path(dispatch + '.launch.host.json'))))


def _stop_marker(path, binding):
    raw = _file(path)
    try:
        if parse_continuation(raw.decode()) == binding:
            return raw
    except ValueError:
        pass
    raise Failure('continuity_original', 'Reconcile conflicting assignment stop records')


def premature_exit(item):
    """Only a second clean exit without an original counts, never a wake reservation."""
    dispatch = item['dispatch']
    last = Path(dispatch + '.continuity.exit.json')
    if not _original_exists(last) or os.path.lexists(item['outcome']):
        return False
    expected = _exit_binding(dispatch, item['outcome'])
    for marker in (Path(dispatch + '.continuity.continue.json'), last):
        _stop_marker(marker, expected)
    return True


def _original_exists(path):
    if not os.path.lexists(path):
        return False
    if path.is_symlink() or path.resolve() != path or not path.is_file():
        raise Failure('continuity_original', f'Unsafe original: {path}')
    return True


def _wake(data, receipt, outcome_sha, receipt_sha):
    dispatch = data['dispatch']
    if not os.path.lexists(dispatch + '.continuity.wake.json'):
        data['wake'] = {'dispatch': dispatch, 'outcome': data['outcome'], 'outcome_sha256': outcome_sha,
                        'receipt': receipt, 'receipt_sha256': receipt_sha}


def _worker(snapshot, item, entries, round_path, worktree):
    dispatch, outcome = item['dispatch'], Path(item['outcome'])
    entry = entries[dispatch]
    data = dict(item, writer=entry['writer'], runtime='unknown')
    try:
        state = item['launchState']
        claim = _claim(entry)
        runtime, pane, session = _runtime.host(snapshot, dispatch, claim, worktree) if claim else ('unclaimed', None, None)
        data.update(runtime=runtime, pane=pane, session=session, execution_state=execution.state(dispatch))
        if state == 'settled':
            from .dispatch import never_launched
            return dict(data, state='settled', publication='retired', never_launched=not claim and never_launched(entry))
        if _original_exists(outcome):
            metadata, digest = _validate(round_path, item['assignment'], item['attempt'])
            status = metadata.get('status', metadata.get('Status'))
            state, publication, action, wake = published_worker(
                state, 'outcome_sha256' in entry, status, data['execution_state'], runtime, _SETTLED)
            data.update(state=state, publication=publication, outcome_status=status, action=action)
            if wake:
                raw = receipt_bytes(outcome)
                if raw is not None:
                    _wake(data, str(outcome) + '.receipt.json', digest, _sha(raw))
            return data

        def continued():
            marker = Path(dispatch + '.continuity.continue.json')
            if not os.path.lexists(marker):
                return False
            _stop_marker(marker, _exit_binding(dispatch, item['outcome']))
            return True

        state, publication, action = unpublished_worker(
            'outcome_sha256' in entry, bool(claim), state, runtime, data['execution_state'], session, _SETTLED,
            partial=lambda: receipt_bytes(outcome) is not None, premature_exit=lambda: premature_exit(entry),
            continued=continued)
        return dict(data, state=state, publication=publication, action=action)
    except (Failure, OSError) as exc:
        return dict(data, state='unknown', publication='invalid', reason=str(exc), action='inspect_ambiguous_publication')


def _questions(ticket):
    directory = question._questions(ticket)
    questions, answers = question._sequence_files(directory)
    pending = []
    for sequence in sorted(questions):
        path = directory / f'question-{sequence:02d}.md'
        identity = {key: ticket[key] for key in ('run', 'ticket', 'assignment', 'attempt')}
        fields, _ = read_note(path)
        if fields.get('attempt') != ticket['attempt']:
            continue
        _, digest = question._original(path, 'question', {
            **identity, 'sequence': sequence, 'writer': ticket['orchestrator'], 'status': 'QUESTION'})
        if sequence not in answers:
            pending.append(sequence)
        else:
            question._original(directory / f'answer-{sequence:02d}.md', 'answer', {
                **identity, 'sequence': sequence, 'writer': ticket['writer'],
                'question': str(path), 'question_sha256': digest})
    return pending


def _delivery(opened, snapshot, coordinator, pending=(), *, ticket_attempt=None, review_approvals=None):
    data = dict(record=opened['record'], coordinator=coordinator, workers=[], questions=list(pending),
                recovery_command=['objective', 'inspect', opened['record']])
    if pending or coordinator == 'blocked':
        data['state'] = 'blocked'
    if not _original_exists(Path(opened['ticket_run'])):
        return dict(data, state=data.get('state', 'uninitialized'))
    checked = resume_check(SimpleNamespace(record=opened['record'], root=Path(opened['worktree'])))
    if ticket_attempt is not None and checked['data']['ownership'][-1].get('attempt') != ticket_attempt:
        return dict(data, state='unknown', reason='Ticket dispatch and current delivery ownership differ')
    contextual = {}
    for row in checked['data']['rounds']:
        path = Path(row['path'])
        fields, _ = read_round(path)
        entries = {entry['dispatch']: entry for entry in fields['assignments'] if isinstance(entry, dict) and 'dispatch' in entry}
        for item in row['assignments']:
            if item['dispatch'] not in entries:
                raise Failure('continuity_original', 'Round assignment changed during inspection')
            worker = _worker(snapshot, item, entries, path, opened['worktree'])
            data['workers'].append(worker)
            entry = entries[item['dispatch']]
            if (entry['role'] == 'contextual-a' and worker['publication'] in ('accepted', 'retired')
                    and not worker.get('never_launched')):
                contextual.setdefault((fields['gate'], fields['scope']), []).append((path, fields, entry, worker))
    if contextual:
        from ._review_recovery import observations
        for history in contextual.values():
            observations(opened, snapshot, history, approvals=review_approvals)
    violations = {error['code'] for error in checked['violations']}
    data['violations'] = checked['violations']
    data['pending_retries'] = [r['prerequisite'] for r in checked['data']['retries'] if r['pending']]
    workers = data['workers']
    report = checked['data']['report']
    data['report_status'] = report['status'] if report else None
    state = delivery_state(pending, violations, coordinator, workers, _SETTLED)
    if not offers_wakes(state, coordinator, workers, _SETTLED):
        for worker in workers:
            worker.pop('wake', None)
    if state == 'attention' and coordinator in _SETTLED and ticket_attempt is not None:
        pending_workers = [w for w in workers if w['publication'] not in ('accepted', 'retired')]
        if len(pending_workers) == 1 and pending_workers[0].get('action') == 'reconcile_absence':
            worker = pending_workers[0]
            if not os.path.lexists(worker['dispatch'] + '.continuity.absence.json'):
                worker['wake'] = dict(_exit_binding(worker['dispatch'], worker['outcome']), missing=True)
        if len(pending_workers) == 1 and pending_workers[0].get('action') == 'reconcile_retirement':
            worker = pending_workers[0]
            if worker['state'] == 'interrupted' and not os.path.lexists(worker['dispatch'] + '.continuity.retirement.json'):
                worker['wake'] = _exit_binding(worker['dispatch'], worker['outcome'])
    if state in ('idle', 'attention'):
        data['next'] = _next(opened, workers, state)
    return dict(data, state=state)


def _next(opened, workers, state):
    """The next action of an idle delivery, or of one that needs attention: what objective inspect projects."""
    worker = next((w for w in workers if w.get('action')), None) if state == 'attention' else None
    if worker:
        return dict(action=worker['action'], actor='coordinator', canBlock=False,
                    reason=worker.get('reason') or f"Reconcile assignment {worker['dispatch']}", command=None)
    from . import objective
    from ._review_status import reviews
    try:
        brief, _ = read_brief(Path(opened['ticket_run']))
        return delivery_next(objective.project(opened, brief), reviews(opened, brief))
    except (Failure, OSError, ValueError, KeyError, TypeError) as exc:
        return dict(action='inspect', actor='coordinator', canBlock=False, reason=str(exc),
                    command=['objective', 'inspect', opened['record']])


def _ticket(snapshot, scope, entry, *, review_approvals=None):
    ticket = _ticket_inspection._inspect_ticket(scope)
    journal._check_pin(ticket, entry)
    record, dispatch, outcome = (ticket[key] for key in ('record', 'dispatch', 'outcome'))
    data = {key: ticket[key] for key in ('ticket', 'attempt', 'assignment', 'record', 'dispatch', 'outcome')}
    claim = Path(dispatch + '.launch.json')
    claimed, uncertain = _ticket_dispatches._launch(dispatch, ticket_claim(ticket, ticket['orchestrator'], ticket['sha256']))
    if uncertain:
        return dict(data, state='unknown', reason='Ambiguous ticket launch claim')
    if not claimed:
        if (scope.attempt == 1 and os.path.lexists(record)) or _original_exists(Path(outcome)) or 'handoff' in entry:
            return dict(data, state='unknown', reason='Pin or outcome exists without its launch claim')
        return dict(data, state='prepared')
    opened = layout('open', record) if _original_exists(Path(record)) else None
    coordinator, pane, session = _runtime.host(snapshot, dispatch, _sha(_file(claim)), opened and opened['worktree'])
    data.update(coordinator=coordinator, coordinator_pane=pane, coordinator_session=session,
                execution_state=execution.state(dispatch))
    if _original_exists(Path(outcome)):
        if not opened:
            raise Failure('continuity_original', 'Outcome exists without the pinned delivery')
        accepted = entry.get('handoff')
        _, links, _ = journal._handoff(scope, entry, opened, accepted['outcome_sha256'] if accepted else None)
        status = links['outcome_status']
        state, action = ticket_handoff_state(accepted, status)
        data.update(state=state, outcome_status=status, action=action)
        if not accepted and data['execution_state'] not in ('legacy', 'released', 'retired'):
            return dict(data, state='waiting', action='await_release')
        if not accepted and status == 'COMPLETE' and coordinator in _SETTLED and not _questions(ticket):
            from .hold import holds_at
            if not effects_unknown(holds_at(Path(opened['delivery_root']))):
                _wake(data, links['report'], links['outcome_sha256'], links['report_sha256'])
        return data
    if 'handoff' in entry:
        raise Failure('continuity_original', 'Accepted ticket outcome is missing')
    if not opened:
        return dict(data, state='working' if coordinator == 'working' else 'unknown', reason='No verified delivery pin yet')
    _ticket_inspection._current_scope(opened, {'attempt': scope.attempt})
    pending = _questions(ticket)
    delivery = _delivery(opened, snapshot, coordinator, pending, ticket_attempt=scope.attempt, review_approvals=review_approvals)
    data['delivery'] = delivery
    state, action = ticket_state(delivery['state'], coordinator, _SETTLED)
    return dict(data, state=state) if action is None else dict(data, state=state, action=action)


def _factory(args, snapshot):
    run = component(args.run)
    path = args.root / RUNS / run / 'factory/factory-run.md'
    owner = parse_owner(_file(path.parent / 'owner.lock/owner.json'))
    require_owner_shape(owner, run, str(path))
    _file(path)
    _, _, histories = journal._open(path, owner)
    coordinator, pane = _runtime.owner(snapshot, owner, args.root)
    tickets = []
    for ticket, history in sorted(histories.items()):
        entry = history[-1]
        scope = SimpleNamespace(root=args.root, run=run, ticket=ticket, factory_run=str(path),
                                attempt=entry['attempt'], worktree=None)
        try:
            tickets.append(_ticket(snapshot, scope, entry))
        except (Failure, OSError) as exc:
            tickets.append(dict(ticket=ticket, attempt=scope.attempt, state='unknown', reason=str(exc)))
    return dict(record=str(path), coordinator=coordinator, coordinator_pane=pane, tickets=tickets)


def _stop(args, worker):
    pin = worker['dispatch']
    binding = _exit_binding(pin, worker['outcome'])
    first = Path(pin + '.continuity.continue.json')
    prior = _stop_marker(first, binding) if _original_exists(first) else None
    marker, action = continuation_stop(
        args.stop, args.resumed, None if prior is None else _sha(prior), worker,
        lambda: os.path.lexists(worker['outcome']) or receipt_bytes(Path(worker['outcome'])) is not None)
    if marker is None:
        return dict(worker, action=action, continuation=binding)
    if marker == 'exit':
        marker, text = Path(pin + '.continuity.exit.json'), prior.decode()
    else:
        marker, text = first, json.dumps(binding, ensure_ascii=False, separators=(',', ':'))
    # The CLI holds the execution fence and delivery lock. Never retry an uncertain send.
    publish(marker, text)
    return dict(worker, action=action, continuation=binding, stop_sha256=_sha(text.encode()))


def _continuation(args, snapshot):
    from . import _progress, retry
    from . import dispatch
    from ._review_recovery import require_active
    from ._submission import registered
    from .round import locked

    fields, paths, root = registered(args)
    pin = fields['dispatch']
    review = fields['role'] in _REVIEWERS
    require_continuable(fields, review)
    with locked(root):
        opened = layout('open', args.record, '--worktree', args.root)
        review_approvals = set()
        if opened['factory_run']:
            history = journal._open(Path(opened['factory_run']), opened)[2].get(opened['ticket'])
            if not history or 'handoff' in history[-1]:
                raise Failure('continuity_held', 'Expected a current unaccepted journal pin')
            scope = SimpleNamespace(root=Path(opened['planning_root']), run=opened['run'], ticket=opened['ticket'],
                                    factory_run=opened['factory_run'], attempt=history[-1]['attempt'], worktree=opened['worktree'])
            ticket = _ticket(snapshot, scope, history[-1], review_approvals=review_approvals)
            require_reconciled_owner(ticket, _SETTLED)
            delivery = ticket['delivery']
        else:
            delivery = _delivery(opened, snapshot, 'unknown')
        ledger, _ = read_round(Path(paths['round']))
        worker = next((w for w in delivery['workers'] if w['dispatch'] == pin), None)
        require_interrupted(delivery, worker)
        closed, active_peer = continuation_peers(worker, delivery['workers'], ledger['assignments'], fields['role'], review)
        if active_peer:
            predecessors = require_active(opened, active_peer['dispatch'], approvals=review_approvals)
            closed = unattributed(closed, active_peer, predecessors)
        brief, _, _ = dispatch._active_brief(opened, ledger, paths['round'], fields['role'], fields['writer'], fields['prerequisite'])
        planning = brief.get('planning')
        require_delivery_authority(opened['factory_run'], planning,
                                   lambda: read_note(Path(planning['path']))[0].get('status'))
        if review:
            dispatch._review_packet(paths, root)
            if fields['role'] == 'contextual-a':
                require_active(opened, pin, approvals=review_approvals)
        else:
            if incomplete(_progress.observe(args.root, fields, [])):
                raise Failure('continuity_held', 'Reconcile the write scope and protected inputs')
            require_original_approvals(
                fields, lambda: dispatch._implementation_inputs(opened, fields, paths['round'], brief))
        from . import _reconcile
        if not _reconcile.closed(opened, closed, review_approvals):
            raise Failure('continuity_held', 'Reconcile other writers before continuing')
        continuing = False
        if fields['role'] == 'contextual-a':
            from ._review_continuation import continues
            continuing = continues(opened, brief, dict(fields, dispatch=pin), active=True)
        with retry.dispatch_slot(root, fields['prerequisite'], fields['assignment'], fields['attempt'], pin,
                                 lane_seat(fields['gate'], fields['role']), preparing=False,
                                 continuation=continuing, stalled=retry.seats_stalled(opened, fields['prerequisite']),
                                 bind=True) as model:
            require_assigned_model(fields, model)
        return _stop(args, worker)


def inspect(args):
    snapshot = _runtime.snapshot()
    with validation_pass():
        if args.scope == 'worker':
            return _continuation(args, snapshot)
        if args.scope == 'factory':
            try:
                return _factory(args, snapshot)
            except (ValueError, TypeError) as exc:
                raise Failure('continuity_owner', 'Invalid factory scheduling owner or journal') from exc
        opened = layout('open', args.record, '--worktree', args.root)
        coordinator = 'unknown'
        if opened['factory_run']:
            original = journal._open(Path(opened['factory_run']), opened, allow_legacy=True)
            if original is not None:
                history = original[2].get(opened['ticket'])
                if not history:
                    raise Failure('continuity_original', 'No journal pin for this delivery')
                entry = history[-1]
                attempt = entry['attempt']
            else:
                attempts = _ticket_dispatches._dispatches(opened['factory_run'], opened['run'], opened['ticket'])
                attempt = max((row[0] for row in attempts), default=0)
                if not attempt:
                    raise Failure('continuity_original', 'No ticket dispatch for the pinned delivery')
            scope = SimpleNamespace(root=Path(opened['planning_root']), run=opened['run'], ticket=opened['ticket'],
                                    factory_run=opened['factory_run'], attempt=attempt, worktree=opened['worktree'])
            if original is None:
                entry = _ticket_inspection._inspect_ticket(scope)
                entry['dispatch_sha256'] = entry.pop('sha256')
            observation = _ticket(snapshot, scope, entry)
            coordinator = observation.get('coordinator', 'unknown')
            delivery = observation.get('delivery')
            if delivery is None:
                # An already published ticket must not receive another worker-handoff turn.
                delivery = _delivery(opened, snapshot, coordinator, ticket_attempt=attempt)
                for worker in delivery['workers']:
                    worker.pop('wake', None)
            return dict(delivery, ticket_attempt=attempt, ticket_state=observation['state'],
                        coordinator_pane=observation.get('coordinator_pane'),
                        coordinator_session=observation.get('coordinator_session'))
        pane = os.environ.get('HERDR_PANE_ID')
        if os.environ.get('SOFTWARE_FACTORY_DELIVERY_RECORD') == opened['record']:
            coordinator, pane = _runtime.locate(snapshot, pane, cwd=args.root)
        return dict(_delivery(opened, snapshot, coordinator), coordinator_pane=pane)


def register(parser):
    commands = parser.add_subparsers(dest='scope', required=True)
    commands.add_parser('factory', help='Inspect latest managed journal pins').add_argument('run')
    commands.add_parser('delivery', help='Inspect assignments in a pinned checkout').add_argument('record', type=Path)
    worker = commands.add_parser('worker', help='Reconcile an interrupted assignment')
    worker.add_argument('dispatch', type=Path)
    worker.add_argument('--stop', nargs=2, metavar=('SESSION', 'FILE'), help='Claim a clean native stop')
    worker.add_argument('--resumed', help='Original claim digest observed by the resumed native turn')
    parser.set_defaults(handler=inspect)
