"""Read-only lifecycle observations. No observation retires a writer or permits replay."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from types import SimpleNamespace

from . import assignment, execution, journal, question
from ._layout import _helper, layout, validation_pass
from ._publication import receipt_bytes
from .core import Failure, component, load_note
from .dispatch import _claim
from .handoff import _validate
from .run import resume_check


_PANE = re.compile(r'(w[0-9A-Za-z]+):p[0-9A-Za-z]+')
_SETTLED = ('idle', 'done')


def _file(path):
    if path.resolve() != path or not path.is_file():
        raise Failure('continuity_original', f'Expected a canonical original: {path}')
    return path.read_bytes()


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _ref(agent):
    ref = agent.get('agent_session')
    if isinstance(ref, dict) and ref.get('source') == 'herdr:omp' and ref.get('agent') == 'omp':
        kind, value = ref.get('kind'), ref.get('value')
        if kind in ('id', 'path') and isinstance(value, str) and value:
            return kind, value
    return None


def _herdr(*args):
    proc = subprocess.run(['herdr', *args], capture_output=True, timeout=2, check=True)
    response = json.loads(proc.stdout)
    return response['result']


def _snapshot():
    if os.environ.get('HERDR_ENV') != '1':
        return None
    try:
        panes = _herdr('pane', 'list')['panes']
        agents = _herdr('agent', 'list')['agents']
        if not isinstance(panes, list) or not isinstance(agents, list):
            return None
        def index(rows):
            items = {}
            for row in rows:
                pane = row.get('pane_id')
                match = _PANE.fullmatch(pane) if isinstance(pane, str) else None
                if not match or match[1] != row.get('workspace_id') or pane in items:
                    raise ValueError('Invalid Herdr pane identity')
                items[pane] = row
            return items
        panes, agents = index(panes), index(agents)
        return (panes, agents) if agents.keys() <= panes.keys() else None
    except (AttributeError, KeyError, OSError, ValueError, TypeError, subprocess.SubprocessError):
        return None


def _runtime(snapshot, pane, refs=(), *, name=None, cwd=None):
    if snapshot is None:
        return 'unknown'
    panes, agents = snapshot
    agent = agents.get(pane)
    if refs:
        # A moved or duplicated session is not evidence that the old writer stopped.
        if any(other != pane and _ref(row) in refs for other, row in agents.items()):
            return 'unknown'
        if pane not in panes:
            return 'missing'
    if (not agent or not _ref(agent) or (refs and _ref(agent) not in refs)
            or (name is not None and agent.get('name') != name)
            or (cwd is not None and agent.get('cwd') != str(cwd))):
        return 'unknown'
    status = agent.get('agent_status')
    return status if status in (*_SETTLED, 'working', 'blocked') else 'unknown'


def _host(snapshot, dispatch, claim_sha, writer):
    try:
        host = json.loads(_file(Path(dispatch + '.launch.host.json')))
        pane = host['pane']
        match = _PANE.fullmatch(pane)
        if (not match or host['workspace'] != match[1] or host['claim_sha256'] != claim_sha
                or host['dispatch_sha256'] != _sha(_file(Path(dispatch)))):
            return 'unknown', None, None
        refs = []
        for kind in ('id', 'path'):
            if kind in host:
                value = host[kind]
                if not isinstance(value, str) or not value or (kind == 'path' and not Path(value).is_absolute()):
                    return 'unknown', None, None
                refs.append((kind, value))
        if refs:
            fingerprint = _sha(json.dumps([writer, pane], separators=(',', ':')).encode())[:12]
            return _runtime(snapshot, pane, refs, name=f'{writer[:19]}-{fingerprint}'), pane, dict(refs)
    except (Failure, KeyError, OSError, UnicodeError, ValueError, TypeError):
        pass
    return 'unknown', None, None


def _exit_binding(dispatch, outcome):
    return dict(dispatch=dispatch, outcome=outcome, dispatch_sha256=_sha(_file(Path(dispatch))),
                claim_sha256=_sha(_file(Path(dispatch + '.launch.json'))),
                host_sha256=_sha(_file(Path(dispatch + '.launch.host.json'))))


def premature_exit(item):
    """Only a second clean exit without an original counts, never a wake reservation."""
    dispatch = item['dispatch']
    last = Path(dispatch + '.continuity.exit.json')
    if not _original_exists(last) or os.path.lexists(item['outcome']):
        return False
    expected = _exit_binding(dispatch, item['outcome'])
    for marker in (Path(dispatch + '.continuity.continue.json'), last):
        try:
            if json.loads(_file(marker)) == expected:
                continue
        except ValueError:
            pass
        raise Failure('continuity_original', 'Reconcile conflicting worker exit records')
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


def _worker(snapshot, item, entries, round_path):
    dispatch, outcome = item['dispatch'], Path(item['outcome'])
    entry = entries[dispatch]
    data = dict(item, writer=entry['writer'], runtime='unknown')
    try:
        state = item['launchState']
        claim = _claim(entry)
        runtime, pane, session = _host(snapshot, dispatch, claim, entry['writer']) if claim else ('unclaimed', None, None)
        data.update(runtime=runtime, pane=pane, session=session, execution_state=execution.state(dispatch))
        if state == 'settled':
            from .dispatch import never_launched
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
        if state in ('interrupted', 'missing') and not partial and premature_exit(entry):
            return dict(data, state=state, publication='missing', action='reconcile_retirement')
        if state == 'interrupted' and not partial and os.path.lexists(dispatch + '.continuity.continue.json'):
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
        fields, _ = load_note(path)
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


def _delivery(opened, snapshot, coordinator, pending=(), *, ticket_attempt=None):
    data = dict(record=opened['record'], coordinator=coordinator, workers=[], questions=list(pending),
                recovery_command=['objective', 'inspect', opened['record']])
    if pending or coordinator == 'blocked':
        data['state'] = 'blocked'
    if not _original_exists(Path(opened['ticket_run'])):
        return dict(data, state=data.get('state', 'uninitialized'))
    checked = resume_check(SimpleNamespace(record=opened['record'], root=Path(opened['worktree'])))
    if ticket_attempt is not None and checked['data']['ownership'][-1].get('attempt') != ticket_attempt:
        return dict(data, state='unknown', reason='Ticket dispatch and current delivery ownership differ')
    for row in checked['data']['rounds']:
        path = Path(row['path'])
        fields, _ = load_note(path)
        entries = {entry['dispatch']: entry for entry in fields['assignments'] if isinstance(entry, dict) and 'dispatch' in entry}
        for item in row['assignments']:
            if item['dispatch'] not in entries:
                raise Failure('continuity_original', 'Round assignment changed during inspection')
            data['workers'].append(_worker(snapshot, item, entries, path))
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
        if len(pending_workers) == 1 and pending_workers[0].get('action') == 'reconcile_retirement':
            worker = pending_workers[0]
            if worker['state'] == 'interrupted' and not os.path.lexists(worker['dispatch'] + '.continuity.retirement.json'):
                worker['wake'] = _exit_binding(worker['dispatch'], worker['outcome'])
    return dict(data, state=state)


def require_quiescent(opened, entry, snapshot):
    """Called under the reset locks after validation of the accepted ticket handoff."""
    dispatch = entry['dispatch']
    terminal = (*_SETTLED, 'missing')
    try:
        expected = {key: entry[key] for key in ('dispatch', 'record', 'outcome', 'assignment', 'attempt',
                                                'feedback', 'dispatch_sha256')}
        expected['name'] = entry['orchestrator']
        if (snapshot is None or entry.get('handoff', {}).get('outcome_status') != 'BLOCKED'
                or assignment._launch(dispatch, expected) != (True, False)):
            raise Failure('reset_held', 'Expected an accepted BLOCKED ticket and known launch')
        runtime, _, _ = _host(snapshot, dispatch, _sha(_file(Path(dispatch + '.launch.json'))), entry['orchestrator'])
        if runtime not in terminal or _questions(entry):
            raise Failure('reset_held', 'Reconcile the ticket owner and outstanding questions')
        delivery = _delivery(opened, snapshot, runtime, ticket_attempt=entry['attempt'])
        if (delivery.get('report_status') != 'BLOCKED' or delivery['violations'] or delivery['pending_retries']
                or any(w['publication'] not in ('accepted', 'retired') or
                       not w.get('never_launched') and w['runtime'] not in terminal for w in delivery['workers'])):
            raise Failure('reset_held', 'Reconcile all worker originals, writers, retries and effects')
        for agent in snapshot[1].values():
            cwd = agent.get('cwd')
            if (isinstance(cwd, str) and Path(cwd).is_relative_to(opened['worktree'])
                    and agent.get('agent_status') not in _SETTLED):
                raise Failure('reset_held', 'Another agent may be writing to the delivery checkout')
    except (Failure, OSError) as exc:
        raise Failure('reset_held', str(exc)) from exc


def _ticket(snapshot, scope, entry):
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
    coordinator, pane, session = _host(snapshot, dispatch, _sha(_file(claim)), ticket['orchestrator'])
    data.update(coordinator=coordinator, coordinator_pane=pane, coordinator_session=session,
                execution_state=execution.state(dispatch))
    opened = layout('open', record) if _original_exists(Path(record)) else None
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
    delivery = _delivery(opened, snapshot, coordinator, pending, ticket_attempt=scope.attempt)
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
    pane = owner.get('pane') if isinstance(owner, dict) else None
    if not isinstance(pane, str) or not _PANE.fullmatch(pane) or owner != {
            'pane': pane, 'run': run, 'factory_run': str(path)}:
        raise Failure('continuity_owner', 'Invalid factory scheduling owner')
    _file(path)
    _, _, histories = journal._open(path, owner)
    coordinator = _runtime(snapshot, pane, cwd=args.root)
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


def _continuation(args, snapshot):
    from . import _progress, dispatch, retry
    from ._submission import registered
    from .round import locked

    fields, paths, root = registered(args)
    pin = fields['dispatch']
    if fields['gate'] not in ('code', 'final') or fields['role'] not in ('author', 'fixer'):
        raise Failure('continuity_held', 'Only active implementation workers can continue')
    with locked(root):
        opened = layout('open', args.record, '--worktree', args.root)
        if opened['factory_run']:
            history = journal._open(Path(opened['factory_run']), opened)[2].get(opened['ticket'])
            if not history or 'handoff' in history[-1]:
                raise Failure('continuity_held', 'Expected a current unaccepted journal pin')
            scope = SimpleNamespace(root=Path(opened['planning_root']), run=opened['run'], ticket=opened['ticket'],
                                    factory_run=opened['factory_run'], attempt=history[-1]['attempt'], worktree=opened['worktree'])
            ticket = _ticket(snapshot, scope, history[-1])
            if ticket.get('coordinator') not in (*_SETTLED, 'working') or 'delivery' not in ticket:
                raise Failure('continuity_held', 'Reconcile the ticket owner first')
            delivery = ticket['delivery']
        else:
            delivery = _delivery(opened, snapshot, 'unknown')
        candidates = [w for w in delivery['workers'] if w['publication'] not in ('accepted', 'retired')]
        if (delivery['state'] != 'attention' or len(candidates) != 1 or candidates[0]['dispatch'] != pin
                or candidates[0]['state'] != 'interrupted' or candidates[0]['publication'] != 'missing'
                or candidates[0]['action'] not in ('reconcile_publication', 'reconcile_continuation')
                or [v['code'] for v in delivery['violations']] != ['outcome_missing']):
            raise Failure('continuity_held', 'Reconcile the original assignment and unresolved work')
        worker = candidates[0]
        if snapshot[1][worker['pane']].get('cwd') != str(args.root):
            raise Failure('continuity_held', 'Worker is not in its delivery checkout')
        if any(w is not worker and w['runtime'] not in (*_SETTLED, 'missing') and not w.get('never_launched')
               for w in delivery['workers']):
            raise Failure('continuity_held', 'Reconcile other writers before continuing')
        ledger, _ = load_note(Path(paths['round']))
        brief, _, _ = dispatch._active_brief(opened, ledger, paths['round'], fields['role'], fields['writer'], fields['prerequisite'])
        planning = brief.get('planning')
        if (opened['factory_run'] and not planning or planning and load_note(Path(planning['path']))[0].get('status') != 'In Progress'):
            raise Failure('continuity_held', 'Expected active delivery authority')
        if _progress._incomplete(_progress.observe(args.root, fields, [])):
            raise Failure('continuity_held', 'Reconcile the write scope and protected inputs')
        if fields['gate'] == 'code' and fields.get('approved_tests') != dispatch._implementation_inputs(opened, fields, paths['round'], brief):
            raise Failure('continuity_held', 'Reconcile original test approvals')
        with retry.dispatch_slot(root, fields['prerequisite'], fields['assignment'], fields['attempt'], pin, preparing=False) as model:
            if fields.get('model') != model:
                raise Failure('continuity_held', 'Reconcile the assigned model')
        binding = _exit_binding(pin, worker['outcome'])
        marker = Path(pin + '.continuity.continue.json')
        if _original_exists(marker):
            try:
                if json.loads(_file(marker)) == binding:
                    return dict(worker, action='reconcile_continuation', continuation=binding)
            except ValueError:
                pass
            raise Failure('continuity_held', 'Reconcile an uncertain prior continuation')
        return dict(worker, action='continue_current_assignment', continuation=binding)


def inspect(args):
    snapshot = _snapshot()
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
            coordinator = _runtime(snapshot, pane, cwd=args.root)
        return dict(_delivery(opened, snapshot, coordinator), coordinator_pane=pane)


def register(parser):
    commands = parser.add_subparsers(dest='scope', required=True)
    commands.add_parser('factory', help='Inspect latest managed journal pins').add_argument('run')
    commands.add_parser('delivery', help='Inspect assignments in a pinned checkout').add_argument('record', type=Path)
    commands.add_parser('worker', help='Reconcile an interrupted implementation assignment').add_argument('dispatch', type=Path)
    parser.set_defaults(handler=inspect)
