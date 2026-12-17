"""Restart the original OMP ticket session without transferring its execution."""

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

from . import _approval, _durable, execution, journal, schedule
from . import _runtime
from .. import runtime
from . import continuity
from .._records import producer
from ..core import Failure
from ..delivery.assignment import parse_upgrade_record


def _require(condition, reason):
    if not condition:
        raise Failure('upgrade_held', reason)


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _save(path, data):
    raw = execution._encode(data).encode()
    _durable._publish(path, raw)
    return _digest(raw)


def _load(path):
    raw = _durable._read(path, private=True)
    try:
        data = parse_upgrade_record(raw)
        if isinstance(data, dict):
            return data, _digest(raw)
    except ValueError:
        pass
    raise Failure('upgrade_held', f'Invalid upgrade original: {path}')


def _base(info):
    return Path(info['dispatch'] + '.upgrade')


def _binding(info):
    host = _durable._read(Path(info['dispatch'] + '.launch.host.json'))
    return dict({key: info[key] for key in ('dispatch', 'dispatch_sha256', 'execution_id', 'generation',
                                            'claim_sha256', 'worktree', 'record_sha256')},
                host_sha256=_digest(host))


def _history(info):
    # Only a vanished, never-prompted startup can be superseded. Retain every
    # reservation so late startup acknowledgments cannot acquire the next slot.
    base = _base(info)
    files = set(base.parent.glob(base.name + '*.json'))
    binding = _binding(info) if files else None
    current = None
    previous = None
    index = 1
    while files:
        prefix = str(base) if index == 1 else f'{base}.{index}'
        path = Path(prefix + '.json')
        _require(path in files, 'Missing or conflicting upgrade history')
        files.remove(path)
        reservation, digest = _load(path)
        _require(reservation.get('previous') == previous and binding.items() <= reservation.items()
                 and isinstance(reservation.get('build'), str) and reservation['build'].startswith('sha256:')
                 and isinstance(reservation.get('session'), dict) and reservation['session'].get('id')
                 and isinstance(reservation.get('pane'), str) and runtime.PANE.fullmatch(reservation['pane']),
                 'Conflicting startup reservation')
        started = Path(prefix + '.started.json')
        receipt = receipt_sha = None
        if started in files:
            files.remove(started)
            receipt, receipt_sha = _load(started)
            _require(receipt.get('upgrade_sha256') == digest and receipt.get('pane') == reservation['pane']
                     and receipt.get('build') == reservation.get('build') and receipt.get('instance')
                     and isinstance(receipt.get('session'), dict) and isinstance(receipt['session'].get('path'), str)
                     and reservation['session'].items() <= receipt['session'].items(), 'Conflicting startup receipt')
        prompt = Path(prefix + '.prompt.json')
        sent = prompt in files
        if sent:
            files.remove(prompt)
            _require(not files and receipt and _load(prompt)[0] == {'started_sha256': receipt_sha},
                     'Conflicting or uncertain upgrade prompt')
        current = SimpleNamespace(reservation=reservation, digest=digest, started=started, receipt=receipt,
                                  receipt_sha=receipt_sha, prompt=prompt, sent=sent, index=index)
        previous = digest
        index += 1
    return current


def _current_build(current):
    _require(current.reservation['build'] == producer()['factoryBuild'], 'Upgrade host belongs to another factory build')


def guard(info):
    """Called by execution authority for both writes and release, never for workers."""
    token = os.environ.get('SOFTWARE_FACTORY_UPGRADE')
    if not token and not any(_base(info).parent.glob(_base(info).name + '*.json')):
        return
    current = _history(info)
    if (not current or not current.sent or current.digest != token
            or current.receipt.get('instance') != os.environ.get('SOFTWARE_FACTORY_UPGRADE_INSTANCE')):
        raise Failure('execution_stale', 'Only the acknowledged upgraded ticket host may continue')
    _current_build(current)
    pane = runtime.caller()
    status, located = runtime.locate(runtime.snapshot(), current.receipt['pane'], current.receipt['session'], info['worktree'])
    if pane != located or status not in (*runtime.SETTLED, 'working'):
        raise Failure('execution_stale', 'Reconcile the unique upgraded ticket session before continuing')


def _active(dispatch):
    info = execution.inspect(dispatch)
    _require(info['state'] == 'active' and info.get('role') == 'ticket_orchestrator'
             and not os.path.lexists(info['outcome']) and not os.path.lexists(dispatch + '.settled.md'),
             'Expected the unfinished active ticket execution without an original outcome')
    execution._current(info)
    return info


def _attach(args):
    # A startup receipt alone is not writer authority: the scheduler must still
    # rediscover this host and commit the single prompt before any tool may run.
    with execution._locked(args.dispatch):
        info = _active(args.dispatch)
        execution._authority(info, activating=True)
        current = _history(info)
        instance = os.environ.get('SOFTWARE_FACTORY_UPGRADE_INSTANCE')
        session = dict(id=args.id, path=args.path)
        _require(current and not current.receipt and os.environ.get('SOFTWARE_FACTORY_COMPONENT') == 'ticket_orchestrator'
                 and current.digest == os.environ.get('SOFTWARE_FACTORY_UPGRADE') and instance
                 and current.reservation['pane'] == runtime.caller() and str(args.root) == info['worktree']
                 and current.reservation['session'].items() <= session.items()
                 and runtime.session_matches(('path', args.path), {'id': args.id}, cwd=args.root), 'Wrong or duplicate upgraded native host')
        _current_build(current)
        receipt = dict(upgrade_sha256=current.digest, pane=current.reservation['pane'], session=session,
                       instance=instance, build=current.reservation['build'])
        _save(current.started, receipt)
        return receipt


def _plan(args, owner, view):
    info = _active(args.dispatch)
    _require(owner.get('session_id') or owner.get('session'), 'Expected the native scheduling session, not a pane-only owner')
    _approval.session(view, owner, args.root)
    history = journal._open(Path(owner['factory_run']), owner)[2].get(info['ticket'])
    _require(history and history[-1].get('dispatch') == args.dispatch and 'handoff' not in history[-1],
             'Expected the latest unaccepted scheduling pin')
    entry = history[-1]
    scope = SimpleNamespace(root=args.root, run=owner['run'], factory_run=owner['factory_run'],
                            worktree=info['worktree'], ticket=info['ticket'], attempt=info['attempt'])
    ticket = continuity._ticket(view, scope, entry)
    session = ticket.get('coordinator_session')
    _require(session and 'id' in session and producer()['factoryBuild'] != 'unknown',
             'Expected the original launch host and an identified factory build')
    try:
        valid = str(UUID(session['id'])) == session['id']
    except ValueError:
        valid = False
    _require(valid and ('path' not in session or runtime.session_matches(
        ('path', session['path']), {'id': session['id']}, cwd=info['worktree'])),
             'Missing or conflicting original OMP transcript')
    current = _history(info)
    status, pane = ticket['coordinator'], ticket['coordinator_pane']
    data = dict(dispatch=args.dispatch, session=session, pane=pane, worktree=info['worktree'],
                writer=info['writer'], attempt=info['attempt'], record=info['record'])
    if current and current.sent:
        return dict(data, action='reconcile_prompt', reason='Prompt committed, delivery uncertain; inspect the original session, never repeat it')
    if status in ('working', 'blocked'):
        return dict(data, action='wait', reason='Original session is still active')
    delivery = ticket.get('delivery', {})
    _require(not delivery.get('questions') and 'violations' in delivery and not any(
        v['code'] != 'outcome_missing' for v in delivery['violations']), 'Reconcile the delivery originals, questions and effects')
    if args.action != 'inspect':
        # Re-observe after the potentially long original and delivery checks.
        view = runtime.snapshot()
        _approval.session(view, owner, args.root)
        _require(_runtime.host(view, args.dispatch, info['claim_sha256'], info['worktree']) == (status, pane, session),
                 'Ticket session changed during reconciliation')
    _runtime.require_inactive(view, info['worktree'])
    if not current and status in runtime.SETTLED:
        return dict(data, action='stop_required', reason='Have the operator stop only this verified idle session, then recheck')
    if current and current.receipt and status in runtime.SETTLED:
        _current_build(current)
        target = current.receipt['session']
        _require(pane == current.receipt['pane'] and runtime.locate(view, pane, target, info['worktree']) == (status, pane),
                 'Reconcile the changed upgraded session before prompting')
        if args.action == 'prompt':
            _save(current.prompt, dict(started_sha256=current.receipt_sha))
        return dict(data, action='prompt', session=target)
    _require(status == 'missing' and (not current or current.reservation['pane'] not in view[0]),
             'Cannot prove the previous session and any pending startup are gone')
    if args.action == 'resume':
        _require(args.pane in view[0] and args.pane not in view[1] and runtime.shell_only(args.pane, view[0][args.pane]),
                 'Expected an unused startup pane')
        reservation = dict(_binding(info), build=producer()['factoryBuild'], session=session, pane=args.pane,
                           previous=current.digest if current else None)
        suffix = f'.{current.index + 1}' if current else ''
        digest = _save(Path(f'{_base(info)}{suffix}.json'), reservation)
        data.update(pane=args.pane, upgrade_sha256=digest, run=info['run'], ticket=info['ticket'],
                    assignment=info['assignment'], feedback=entry['feedback'])
    return dict(data, action='resume')


def _schedule(args):
    try:
        with schedule._ownership(args.root) as (owner, _, _), execution._locked(args.dispatch):
            data = _plan(args, owner, runtime.snapshot())
            _require(args.action in ('inspect', data['action']), data.get('reason', f"Expected {data['action']} instead"))
            return data
    except Failure as exc:
        if args.action != 'inspect':
            raise
        return dict(action='hold', reason=str(exc))


def register(parser):
    commands = parser.add_subparsers(dest='action', required=True)
    for name in ('inspect', 'resume', 'attach', 'prompt'):
        action = commands.add_parser(name)
        action.add_argument('dispatch')
        action.set_defaults(handler=_attach if name == 'attach' else _schedule)
        if name == 'resume':
            action.add_argument('--pane', required=True)
        if name == 'attach':
            action.add_argument('--id', required=True)
            action.add_argument('--path', required=True)
