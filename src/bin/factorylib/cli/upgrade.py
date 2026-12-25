"""Restart the original native ticket session, on its harness, without transferring its execution."""

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

from . import _approval, _durable, execution, journal, schedule
from . import _runtime
from .. import runtime
from . import continuity
from .._records import producer
from ..core import Failure
from ..delivery.assignment import parse_upgrade_record
from ..delivery.ticket import (
    check_upgrade_prompt, check_upgrade_receipt, check_upgrade_reservation, require_attachable, require_current_build,
    require_native_owner, require_original_host, require_prompt_target, require_startup_pane, require_upgradable_delivery,
    require_upgrade_host, require_upgrade_pin, require_upgraded_session, upgrade_action, upgrade_hold, upgrade_reservation,
    upgrade_receipt,
)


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
    # Only a vanished, never-prompted startup can be superseded, or a prompted one by a later
    # build. Retain every reservation so late startup acknowledgments cannot acquire the next slot.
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
        check_upgrade_reservation(reservation, previous, binding, runtime.PANE.fullmatch,
                                  prompted=current.reservation['build'] if current and current.sent else None)
        started = Path(prefix + '.started.json')
        receipt = receipt_sha = None
        if started in files:
            files.remove(started)
            receipt, receipt_sha = _load(started)
            check_upgrade_receipt(receipt, digest, reservation)
        prompt = Path(prefix + '.prompt.json')
        sent = prompt in files
        if sent:
            files.remove(prompt)
            check_upgrade_prompt(receipt, receipt_sha, lambda: _load(prompt)[0])
        current = SimpleNamespace(reservation=reservation, digest=digest, started=started, receipt=receipt,
                                  receipt_sha=receipt_sha, prompt=prompt, sent=sent, index=index)
        previous = digest
        index += 1
    return current


def _current_build(current):
    require_current_build(current.reservation, producer()['factoryBuild'])


def guard(info):
    """Called by execution authority for both writes and release, never for workers."""
    token = os.environ.get('SOFTWARE_FACTORY_UPGRADE')
    if not token and not any(_base(info).parent.glob(_base(info).name + '*.json')):
        return
    current = _history(info)
    require_upgrade_host(current, token, os.environ.get('SOFTWARE_FACTORY_UPGRADE_INSTANCE'))
    _current_build(current)
    pane = runtime.caller()
    status, located = runtime.locate(runtime.snapshot(), current.receipt['pane'], current.receipt['session'], info['worktree'])
    require_upgraded_session(pane, located, status, runtime.SETTLED)


def _active(dispatch):
    info = execution.inspect(dispatch)
    _require(info['state'] == 'active' and info.get('role') == 'ticket_orchestrator'
             and not os.path.lexists(info['outcome']) and not os.path.lexists(dispatch + '.settled.md'),
             'Expected the unfinished active ticket execution without an original outcome')
    execution._current(info)
    return info


def _attached(current, session, root):
    # The reserved session's harness, and its transcript naming the session it attaches.
    return (runtime.harness(current.reservation['session']) == runtime.harness(session)
            and runtime.session_matches(runtime.qualified(session, 'path'),
                                        {'id': session['id'], 'harness': runtime.harness(session)}, cwd=root))


def _attach(args):
    # A startup receipt alone is not writer authority: the scheduler must still
    # rediscover this host and commit the single prompt before any tool may run.
    with execution._locked(args.dispatch):
        info = _active(args.dispatch)
        execution._authority(info, activating=True)
        current = _history(info)
        instance = os.environ.get('SOFTWARE_FACTORY_UPGRADE_INSTANCE')
        session = dict(id=args.id, path=args.path, **({'harness': args.harness} if args.harness else {}))
        require_attachable(current, os.environ.get('SOFTWARE_FACTORY_COMPONENT'), os.environ.get('SOFTWARE_FACTORY_UPGRADE'),
                           instance, str(args.root), info['worktree'], session, caller=runtime.caller,
                           matches=lambda: _attached(current, session, args.root))
        _current_build(current)
        receipt = upgrade_receipt(current, session, instance)
        _save(current.started, receipt)
        return receipt


def _plan(args, owner, view):
    info = _active(args.dispatch)
    require_native_owner(owner)
    _approval.session(view, owner, args.root)
    history = journal._open(Path(owner['factory_run']), owner)[2].get(info['ticket'])
    require_upgrade_pin(history, args.dispatch)
    entry = history[-1]
    scope = SimpleNamespace(root=args.root, run=owner['run'], factory_run=owner['factory_run'],
                            worktree=info['worktree'], ticket=info['ticket'], attempt=info['attempt'])
    ticket = continuity._ticket(view, scope, entry)
    session = ticket.get('coordinator_session')
    require_original_host(session, lambda: producer()['factoryBuild'], lambda: runtime.session_matches(
        runtime.qualified(session, 'path'), {'id': session['id'], 'harness': runtime.harness(session)}, cwd=info['worktree']))
    current = _history(info)
    status, pane = ticket['coordinator'], ticket['coordinator_pane']
    data = dict(dispatch=args.dispatch, session=session, pane=pane, worktree=info['worktree'],
                writer=info['writer'], attempt=info['attempt'], record=info['record'])
    build = producer()['factoryBuild']
    hold = upgrade_hold(current, status, build)
    if hold:
        return dict(data, action=hold[0], reason=hold[1])
    require_upgradable_delivery(ticket.get('delivery', {}))
    if args.action != 'inspect':
        # Re-observe after the potentially long original and delivery checks.
        view = runtime.snapshot()
        _approval.session(view, owner, args.root)
        _require(_runtime.host(view, args.dispatch, info['claim_sha256'], info['worktree']) == (status, pane, session),
                 'Ticket session changed during reconciliation')
    _runtime.require_inactive(view, info['worktree'])
    action, reason = upgrade_action(current, status, runtime.SETTLED, view[0], build)
    if action == 'stop_required':
        return dict(data, action=action, reason=reason)
    if action == 'prompt':
        _current_build(current)
        target = current.receipt['session']
        require_prompt_target(current, pane, status, lambda: runtime.locate(view, pane, target, info['worktree']))
        if args.action == 'prompt':
            _save(current.prompt, dict(started_sha256=current.receipt_sha))
        return dict(data, action='prompt', session=target)
    if args.action == 'resume':
        require_startup_pane(args.pane, view[0], view[1], lambda: runtime.shell_only(args.pane, view[0][args.pane]))
        suffix, reservation = upgrade_reservation(_binding(info), build, session, args.pane, current)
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
            action.add_argument('--harness', choices=runtime.HARNESSES,
                                help='the agent harness of a session not on OMP (ADR-027)')
