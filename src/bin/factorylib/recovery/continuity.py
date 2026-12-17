"""Lifecycle observations and bounded stop claims. Neither retires a writer or permits replay."""

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

from ..delivery.assignment import implementation, incomplete, parse_continuation
from ..integrations import _runtime
from ..cli import assignment
from ..delivery import execution, journal
from ..planning import question, read_note
from ..integrations._runtime import SETTLED as _SETTLED
from .._layout import _helper, layout, validation_pass
from ..handoffs._publication import receipt_bytes
from .._records import publish
from ..core import Failure, component
from ..delivery.gate import read_round
from ..delivery.dispatch import _claim
from ..handoffs.handoff import _REVIEWERS, _validate
from ..delivery.run import resume_check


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
            from ..delivery.dispatch import never_launched
            return dict(data, state='settled', publication='retired', never_launched=not claim and never_launched(entry))
        if _original_exists(outcome):
            metadata, digest = _validate(round_path, item['assignment'], item['attempt'])
            accepted = 'outcome_sha256' in entry
            if accepted and state != 'accepted':
                raise Failure('continuity_original', 'Accepted handoff failed original validation')
            status = metadata.get('status', metadata.get('Status'))
            data.update(state='settled', publication='accepted' if accepted else 'ready',
                        outcome_status=status, action=None if accepted else 'validate_handoff')
            if not accepted and data['execution_state'] not in ('legacy', 'released', 'retired'):
                return dict(data, state='waiting', action='await_release')
            if not accepted and status in ('COMPLETE', 'APPROVED', 'REQUEST_CHANGES') and runtime in _SETTLED:
                raw = receipt_bytes(outcome)
                if raw is not None:
                    _wake(data, str(outcome) + '.receipt.json', digest, _sha(raw))
            return data
        if 'outcome_sha256' in entry:
            raise Failure('continuity_original', 'Accepted outcome is missing')
        partial = receipt_bytes(outcome) is not None
        if not claim and (partial or state not in ('not_started', 'unclaimed')):
            raise Failure('continuity_original', 'No matching launch claim for this state')
        state = ('interrupted' if runtime in _SETTLED else runtime)
        if state == 'missing' and not partial and data['execution_state'] == 'active' and session:
            return dict(data, state=state, publication='missing', action='reconcile_absence')
        if state in ('interrupted', 'missing') and not partial and premature_exit(entry):
            return dict(data, state=state, publication='missing', action='reconcile_retirement')
        if state == 'interrupted' and not partial and os.path.lexists(dispatch + '.continuity.continue.json'):
            _stop_marker(Path(dispatch + '.continuity.continue.json'), _exit_binding(dispatch, item['outcome']))
            return dict(data, state=state, publication='missing', action='reconcile_continuation')
        return dict(data, state=state, publication='partial' if partial else 'missing',
                    action='reconcile_publication' if state in ('interrupted', 'missing') else None)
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
        from ..review._review_recovery import observations
        for history in contextual.values():
            observations(opened, snapshot, history, approvals=review_approvals)
    violations = {error['code'] for error in checked['violations']}
    data['violations'] = checked['violations']
    data['pending_retries'] = [r['prerequisite'] for r in checked['data']['retries'] if r['pending']]
    workers = data['workers']
    report = checked['data']['report']
    data['report_status'] = report['status'] if report else None
    if pending or 'effect_unknown' in violations or coordinator == 'blocked' or any(w['state'] == 'blocked' for w in workers):
        state = 'blocked'
    elif violations - {'outcome_missing', 'incomplete_publication'} or any(w['state'] == 'unknown' for w in workers):
        state = 'unknown'
    elif any(w.get('action') for w in workers):
        state = 'attention'
    elif any(w['state'] == 'working' for w in workers):
        state = 'waiting'
    elif coordinator == 'working':
        state = 'working'
    else:
        state = 'idle' if coordinator in _SETTLED else coordinator
    if (state != 'attention' or coordinator not in _SETTLED
            or any(w['state'] in ('interrupted', 'missing') for w in workers)):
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
    return dict(data, state=state)


def _ticket(snapshot, scope, entry, *, review_approvals=None):
    ticket = assignment._inspect_ticket(scope)
    journal._check_pin(ticket, entry)
    record, dispatch, outcome = (ticket[key] for key in ('record', 'dispatch', 'outcome'))
    data = {key: ticket[key] for key in ('ticket', 'attempt', 'assignment', 'record', 'dispatch', 'outcome')}
    claim = Path(dispatch + '.launch.json')
    expected = {key: ticket[key] for key in ('dispatch', 'record', 'outcome', 'assignment', 'attempt', 'feedback')}
    expected.update(name=ticket['orchestrator'], dispatch_sha256=ticket['sha256'])
    claimed, uncertain = assignment._launch(dispatch, expected)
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
        data.update(state=('done' if status == 'COMPLETE' else 'blocked') if accepted else 'handoff_ready',
                    outcome_status=status, action=None if accepted else 'inspect_ticket_handoff')
        if not accepted and data['execution_state'] not in ('legacy', 'released', 'retired'):
            return dict(data, state='waiting', action='await_release')
        if not accepted and status == 'COMPLETE' and coordinator in _SETTLED and not _questions(ticket):
            from .hold import holds_at
            if not any(hold['state'] == 'unknown' for hold in holds_at(Path(opened['delivery_root']))):
                _wake(data, links['report'], links['outcome_sha256'], links['report_sha256'])
        return data
    if 'handoff' in entry:
        raise Failure('continuity_original', 'Accepted ticket outcome is missing')
    if not opened:
        return dict(data, state='working' if coordinator == 'working' else 'unknown', reason='No verified delivery pin yet')
    assignment._current_scope(opened, {'attempt': scope.attempt})
    pending = _questions(ticket)
    delivery = _delivery(opened, snapshot, coordinator, pending, ticket_attempt=scope.attempt, review_approvals=review_approvals)
    data['delivery'] = delivery
    state = delivery['state']
    if state in ('blocked', 'waiting', 'unknown') or coordinator in ('blocked', 'working', 'unknown'):
        return dict(data, state=state if state in ('blocked', 'waiting', 'unknown') else coordinator)
    if coordinator in (*_SETTLED, 'missing'):
        return dict(data, state='interrupted' if coordinator == 'missing' else 'idle', action='reconcile_same_pin')
    return dict(data, state='unknown')


def _factory(args, snapshot):
    run = component(args.run)
    path = args.root / _helper['RUNS'] / run / 'factory/factory-run.md'
    owner = json.loads(_file(path.parent / 'owner.lock/owner.json'))
    if (not isinstance(owner, dict) or owner.get('run') != run or owner.get('factory_run') != str(path)
            or set(owner) - {'pane', 'run', 'factory_run', 'session', 'session_id'}):
        raise Failure('continuity_owner', 'Invalid factory scheduling owner')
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
    if args.resumed is not None and args.stop is None:
        raise Failure('continuity_held', 'Expected the session that resumed the assignment')
    if args.stop is None or prior is not None and args.resumed is None:
        # Observing a claim, even after a restart, does not prove that its turn ran.
        action = 'reconcile_continuation' if prior is not None else 'continue_current_assignment'
        return dict(worker, action=action, continuation=binding)
    session, file = args.stop
    host = worker['session']
    if (worker['execution_state'] != 'active' or host.get('id') != session or host.get('path', file) != file
            or os.path.lexists(worker['outcome']) or receipt_bytes(Path(worker['outcome'])) is not None):
        raise Failure('continuity_held', 'Expected the active unpublished execution in its exact session')
    if args.resumed is not None:
        if prior is None or _sha(prior) != args.resumed:
            raise Failure('continuity_held', 'Cannot identify the resumed continuation')
        marker, action = Path(pin + '.continuity.exit.json'), 'reconcile_retirement'
        text = prior.decode()
    else:
        marker, action = first, 'continue_current_assignment'
        text = json.dumps(binding, ensure_ascii=False, separators=(',', ':'))
    # The CLI holds the execution fence and delivery lock. Never retry an uncertain send.
    publish(marker, text)
    return dict(worker, action=action, continuation=binding, stop_sha256=_sha(text.encode()))


def _continuation(args, snapshot):
    from . import _progress, retry
    from ..delivery import dispatch
    from ..review._review_recovery import require_active
    from ..handoffs._submission import registered
    from ..delivery.round import locked

    fields, paths, root = registered(args)
    pin = fields['dispatch']
    review = fields['role'] in _REVIEWERS
    if not review and not implementation(fields):
        raise Failure('continuity_held', 'Only implementation and review assignments can continue')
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
            if ticket.get('coordinator') not in (*_SETTLED, 'working') or 'delivery' not in ticket:
                raise Failure('continuity_held', 'Reconcile the ticket owner first')
            delivery = ticket['delivery']
        else:
            delivery = _delivery(opened, snapshot, 'unknown')
        ledger, _ = read_round(Path(paths['round']))
        worker = next((w for w in delivery['workers'] if w['dispatch'] == pin), None)
        if (delivery['state'] != 'attention' or not worker or worker['state'] != 'interrupted'
                or worker['publication'] != 'missing'
                or worker['action'] not in ('reconcile_publication', 'reconcile_continuation')
                or {v['code'] for v in delivery['violations']} != {'outcome_missing'}):
            raise Failure('continuity_held', 'Reconcile the original assignment and unresolved work')
        # Independent seats in the same bound round may review concurrently, never
        # another implementation writer, another attempt or an uncertain publication.
        peers = {row['dispatch'] for row in ledger['assignments']
                 if review and row['role'] in _REVIEWERS and row['role'] != fields['role']}
        closed = []
        active_peer = None
        for other in delivery['workers']:
            if other is worker:
                continue
            if other['publication'] in ('accepted', 'retired'):
                closed.append(other)
            elif not (other['dispatch'] in peers and other['publication'] in ('missing', 'ready')
                      and other['state'] in ('unclaimed', 'working', 'interrupted', 'waiting', 'settled')
                      and other.get('pane') != worker['pane']):
                raise Failure('continuity_held', 'Reconcile the original assignment and unresolved work')
            elif fields['role'] == 'fresh-b' and (other['runtime'] == 'working' or
                    other['state'] == 'interrupted' and other['execution_state'] == 'active'):
                if active_peer or other['execution_state'] != 'active':
                    raise Failure('continuity_held', 'Reconcile the active contextual review execution')
                active_peer = other
        if active_peer:
            # A retained session reports its current activity for every old launch.
            # Attribute it only to the exact successor verified by the native chain.
            predecessors = require_active(opened, active_peer['dispatch'], approvals=review_approvals)
            if active_peer['runtime'] == 'working':
                closed = (w for w in closed if not (
                    w['dispatch'] in predecessors and w['publication'] == 'accepted' and w['runtime'] == 'working'
                    and w.get('instance') == 'live' and w['pane'] == active_peer['pane']
                    and w['session']['id'] == active_peer['session'].get('id')))
        brief, _, _ = dispatch._active_brief(opened, ledger, paths['round'], fields['role'], fields['writer'], fields['prerequisite'])
        planning = brief.get('planning')
        if (opened['factory_run'] and not planning or planning and read_note(Path(planning['path']))[0].get('status') != 'In Progress'):
            raise Failure('continuity_held', 'Expected active delivery authority')
        if review:
            dispatch._review_packet(paths, root)
            if fields['role'] == 'contextual-a':
                require_active(opened, pin, approvals=review_approvals)
        else:
            if incomplete(_progress.observe(args.root, fields, [])):
                raise Failure('continuity_held', 'Reconcile the write scope and protected inputs')
            if fields['gate'] == 'code' and fields.get('approved_tests') != dispatch._implementation_inputs(opened, fields, paths['round'], brief):
                raise Failure('continuity_held', 'Reconcile original test approvals')
        from . import _reconcile
        if not _reconcile.closed(opened, closed, review_approvals):
            raise Failure('continuity_held', 'Reconcile other writers before continuing')
        with retry.dispatch_slot(root, fields['prerequisite'], fields['assignment'], fields['attempt'], pin, preparing=False) as model:
            if fields.get('model') != model:
                raise Failure('continuity_held', 'Reconcile the assigned model')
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
                attempts = assignment._dispatches(opened['factory_run'], opened['run'], opened['ticket'])
                attempt = max((row[0] for row in attempts), default=0)
                if not attempt:
                    raise Failure('continuity_original', 'No ticket dispatch for the pinned delivery')
            scope = SimpleNamespace(root=Path(opened['planning_root']), run=opened['run'], ticket=opened['ticket'],
                                    factory_run=opened['factory_run'], attempt=attempt, worktree=opened['worktree'])
            if original is None:
                entry = assignment._inspect_ticket(scope)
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
