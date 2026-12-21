"""Factory launch identity and writer authority, independent of runtime location."""

from contextlib import contextmanager, nullcontext
import fcntl
import hashlib
import json
import os
from pathlib import Path
import threading
from uuid import uuid4

from .._layout import layout, validation_pass
from ._publication import receipt_bytes, verify_receipt
from .._records import publish
from ..core import Failure
from ..delivery.assignment import (
    EXECUTION_TERMINAL, check_closing_event, check_launch_claim, execution_binding, execution_closed, launch_identity,
    legacy_launch, parse_execution_event, parse_launch_claim, read_dispatch, read_outcome, replayed, require_active,
    require_coordinator, require_execution,
    require_execution_environment, require_pinned_launch, require_retirement, require_slot, require_ticket_handoff,
    require_transition, require_worktree, unmanaged_legacy,
)
from ..delivery.gate import read_round
from ..delivery.ticket import parse_pin, read_brief, read_ticket_dispatch, read_ticket_outcome


_ENV = 'SOFTWARE_FACTORY_EXECUTION_'
_TERMINAL = EXECUTION_TERMINAL
_EVENTS = ('reserved', 'active', 'closed', *_TERMINAL)
# The dispatches this thread holds locked. A command fenced on its writer's dispatch (factory `operate`) can
# fence it again, as `assignment run-check` does to publish its receipt: a second flock on a new descriptor of
# the same file would wait forever on the first.
_HELD = threading.local()


def _event(dispatch, name):
    return Path(f'{dispatch}.execution.{name}.json')


def _read(path):
    path = Path(path)
    if path.resolve() != path or not path.is_file():
        raise Failure('execution_invalid', f'Missing or unsafe execution original: {path}')
    return path.read_bytes()


def _digest(raw):
    return hashlib.sha256(raw).hexdigest() if raw is not None else None


def _encode(record):
    return json.dumps(record, sort_keys=True) + '\n'


@contextmanager
def _locked(dispatch):
    # The dispatch is immutable. Lock its inode, not a replaceable event or a
    # directory already locked by the assignment or publication transaction.
    path = Path(dispatch)
    if path.resolve() != path or not path.is_file():
        raise Failure('execution_invalid', 'Expected a canonical dispatch original')
    held = _HELD.__dict__.setdefault('paths', set())
    if path in held:
        yield  # Already exclusive in this thread, under the enclosing lock.
        return
    with path.open('rb') as source:
        fcntl.flock(source, fcntl.LOCK_EX)
        held.add(path)
        try:
            with validation_pass():
                yield
        finally:
            held.discard(path)


def managed():
    return os.environ.get(_ENV + 'PROTOCOL') == '1'


def reserve(claim, digest, worktree):
    """Called only after dispatch, ownership and retry checks under their existing locks."""
    dispatch = claim['dispatch']
    path = Path(dispatch + '.launch.json')
    is_managed = managed()
    require_coordinator(dispatch, os.environ.get(_ENV + 'DISPATCH'), is_managed, os.environ.get('SOFTWARE_FACTORY_COMPONENT'))
    with _locked(dispatch):
        if os.path.lexists(path) or any(os.path.lexists(_event(dispatch, s)) for s in _EVENTS):
            raise Failure('launch_conflict', 'Already reserved; reconcile the original execution')
        if not is_managed:
            publish(path, json.dumps(claim))
            return {}
        raw = _read(dispatch)
        if _digest(raw) != digest:
            raise Failure('dispatch_digest', 'Dispatch changed before execution reservation')
        fields, _ = read_dispatch(Path(dispatch), raw=raw)
        identity = dict(execution_id=str(uuid4()), generation=fields['attempt'])
        claim = {**claim, **identity}
        text = _encode(claim)
        reservation = execution_binding(dispatch, fields, digest, claim, _digest(text.encode()), worktree)
        # Write the independent commitment first. An interrupted launch or lost
        # claim must never become an unclaimed legacy attempt.
        publish(_event(dispatch, 'reserved'), _encode(reservation))
        publish(path, text)
        return identity


def _snapshot(info):
    outcome = Path(info['outcome'])
    raw = _read(outcome) if os.path.lexists(outcome) else None
    receipt = receipt_bytes(outcome) if info['role'] != 'ticket_orchestrator' else None
    return dict(outcome_sha256=_digest(raw), receipt_sha256=_digest(receipt))


def _check_publication(info):
    path = Path(info['outcome'])
    if not os.path.lexists(path):
        raise Failure('execution_held', 'Release requires publication or independently verified shutdown')
    raw = _read(path)
    fields, _ = (read_ticket_outcome if info['role'] == 'ticket_orchestrator' else read_outcome)(path, raw=raw)
    if info['role'] != 'ticket_orchestrator':
        verify_receipt(dict(outcome=str(path), sha256=info['dispatch_sha256']), fields, _digest(raw))
    else:
        require_ticket_handoff(fields, info)


def _commitment(name, raw):
    return _encode(dict(state=name, event_sha256=_digest(raw)))


def _load(dispatch):
    path = Path(dispatch + '.launch.json')
    raw = _read(path) if os.path.lexists(path) else None
    claim, original = {}, None
    if raw is not None:
        # Every claim proves its dispatch identity, legacy included (ADR-013).
        claim, original = parse_launch_claim(raw), _read(dispatch)
        fields, _ = read_dispatch(Path(dispatch), raw=original)
        check_launch_claim(claim, launch_identity(dispatch, fields), ticket='orchestrator' in fields)
    events = {s: path for s in _EVENTS if os.path.lexists(path := _event(dispatch, s))}
    if legacy_launch(events, claim):
        return dict(dispatch=dispatch, state='legacy')
    saved = _read(events['reserved'])
    if original is None:
        original = _read(dispatch)
        fields, _ = read_dispatch(Path(dispatch), raw=original)
    info = execution_binding(dispatch, fields, _digest(original), claim, _digest(raw), parse_execution_event(saved)['worktree'])
    if _encode(info).encode() != saved:
        raise Failure('execution_invalid', 'Reservation no longer matches original claim and dispatch')
    closed = _read(events['closed']) if 'closed' in events else None
    for name in ('active', *_TERMINAL):
        if name not in events:
            continue
        raw = _read(events[name])
        if name in _TERMINAL and closed != _commitment(name, raw).encode():
            raise Failure('execution_invalid', 'Missing or conflicting terminal commitment')
        event = parse_execution_event(raw)
        if not isinstance(event, dict):
            raise Failure('execution_invalid', 'Malformed execution event')
        if name == 'active':
            pin = _read(info['record'])
            worktree = str(Path(parse_pin(pin)['delivery_root']).parents[2])
            if info['worktree'] not in (None, worktree):
                raise Failure('execution_invalid', 'Activation differs from the reserved worktree')
            info.update(worktree=worktree, record_sha256=_digest(pin))
        elif name == 'released':
            check_closing_event(name, info['state'], event)
            info.update(**_snapshot(info))
        else:
            check_closing_event(name, info['state'], event)
            info.update(reason=event['reason'], authorized=True, writer_inactive=True, **_snapshot(info))
        info['state'] = name
        if _encode(info).encode() != raw:
            raise Failure('execution_invalid', f'Conflicting {name} event or changed original')
    if closed is not None and info['state'] not in _TERMINAL:
        # The commitment already revoked authority. Only an exact replay may
        # finish its event, even after the writer or its outcome disappeared.
        return dict(info, pending=info['state'], state='uncertain', reason='Incomplete terminal publication')
    return info


def inspect(dispatch):
    dispatch = str(dispatch)
    try:
        return _load(dispatch)
    except (Failure, OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        return dict(dispatch=dispatch, state='uncertain', reason=f'Cannot verify execution: {exc}')


def state(dispatch):
    return inspect(dispatch)['state']


def require_closed(dispatch):
    """Closed authority is not evidence of physical inactivity or a valid handoff."""
    if not execution_closed(state(dispatch)):
        raise Failure('execution_held', f'Reconcile the original writer before advancing: {dispatch}')


def _authority(info, *, activating=False):
    env = os.environ
    require_execution(info, env.get(_ENV + 'DISPATCH'), env.get(_ENV + 'ID'), env.get(_ENV + 'GENERATION'))
    if activating:
        return  # The launcher still has its own worker/assignment environment.
    if info.get('role') == 'ticket_orchestrator':
        from . import upgrade
        upgrade.guard(info)
    require_execution_environment(info, env)


def _current(info):
    from .round import layout_args

    if info['role'] == 'ticket_orchestrator':
        opened = layout('open', info['record'], '--worktree', info['worktree'])
        brief = Path(opened['ticket_run'])
        if not os.path.lexists(brief):
            return  # First run init happens after activation.
        owner = read_brief(brief, raw=_read(brief))[0].get('ownership')
        entries = owner[-1:] if isinstance(owner, list) else []
        expected = dict(owner=info['writer'])
    else:
        options = layout_args(info['record'], info['gate'], info['round'], info['scope'])
        paths = layout(*options, '--role', info['role'], '--attempt', info['attempt'], '--worktree', info['worktree'])
        ledger, _ = read_round(Path(paths['round']), raw=_read(paths['round']))
        assignments = ledger.get('assignments')
        if paths['dispatch'] != info['dispatch'] or not isinstance(assignments, list):
            raise Failure('execution_stale', 'Invalid worker ledger')
        entries = [row for row in assignments if isinstance(row, dict)
                   and row.get('dispatch') == info['dispatch'] and 'outcome_sha256' not in row]
        expected = {k: info[k] for k in ('assignment', 'role', 'writer', 'outcome')}
    expected.update(dispatch=info['dispatch'], sha256=info['dispatch_sha256'], attempt=info['attempt'])
    require_slot(entries, expected)


def guard(dispatch):
    info = inspect(dispatch)
    if unmanaged_legacy(info, any(os.environ.get(_ENV + key) for key in ('ID', 'GENERATION', 'DISPATCH'))):
        return
    _authority(info)
    require_active(info, os.path.lexists(str(dispatch) + '.settled.md'))
    _current(info)
    return info


@contextmanager
def fenced(dispatch, refused=''):
    """Hold through all consequential writes, including receipt and original publication.

    refused names the caller's next action, added to a refusal of writer authority; it never changes the decision.
    """
    with _locked(dispatch):
        try:
            guard(dispatch)
        except Failure as exc:
            if not refused or exc.code != 'execution_stale':
                raise
            raise Failure(exc.code, f'{exc}. {refused}', exc.details) from exc
        yield


def _change(args):
    dispatch = str(args.dispatch.absolute())
    target = args.target
    parent = os.environ.get(_ENV + 'DISPATCH') if target == 'retired' else None
    if parent == dispatch:
        raise Failure('execution_stale', 'Retirement must come from an independent owner')
    with fenced(parent) if parent else nullcontext(), _locked(dispatch):
        info = inspect(dispatch)
        if target == 'retired':
            require_retirement(info, args.reason, os.environ.get('SOFTWARE_FACTORY_COMPONENT'), args.execution_id,
                               args.generation)
        else:
            _authority(info, activating=target == 'active')
        require_worktree(info, str(args.root))
        current = info['state']
        if 'pending' in info and target in _TERMINAL:
            current = info.pop('pending')
            info.pop('reason')
        if replayed(current, target, info, getattr(args, 'reason', None)):  # only retire takes a reason
            return info
        require_transition(current, target)
        if target == 'active':
            opened = layout('open', info['record'], '--worktree', args.root)
            require_pinned_launch(opened, info, os.path.lexists(dispatch + '.settled.md'))
            if info['role'] == 'ticket_orchestrator':
                from ._ticket_inspection import _repository
                fields, _ = read_ticket_dispatch(Path(dispatch))
                if (fields['factory_run'] != opened['factory_run'] or
                        _repository(opened['worktree'], fields['branch']) != _repository(fields['repository'])):
                    raise Failure('execution_stale', 'Delivery checkout differs from the ticket dispatch')
            info.update(worktree=opened['worktree'], record_sha256=_digest(_read(info['record'])))
            _current(info)
        elif target == 'released':
            _current(info)
            _check_publication(info)
            info.update(**_snapshot(info))
        else:
            from . import _reconcile
            from . import _runtime
            view = _runtime.snapshot()
            runtime, _, session = _runtime.host(view, dispatch, info['claim_sha256'], info['worktree'])
            if view is None or _reconcile.obstructed(runtime, session):
                raise Failure('execution_held', 'Reconcile the current writer before retirement')
            if info['worktree']:
                _runtime.require_inactive(view, info['worktree'], controller=parent)
            info.update(reason=args.reason, authorized=True, writer_inactive=True, **_snapshot(info))
        info['state'] = target
        text = _encode(info)
        if target in _TERMINAL:
            marker = _event(dispatch, 'closed')
            commitment = _commitment(target, text.encode())
            if not os.path.lexists(marker):
                publish(marker, commitment)
            elif _read(marker) != commitment.encode():
                raise Failure('execution_conflict', 'Terminal decision differs from the retained commitment')
        publish(_event(dispatch, target), text)
        return info


def _inspect(args):
    dispatch = args.dispatch.absolute()
    if not args.check:
        return inspect(dispatch)
    info = guard(dispatch)
    if not info or info['worktree'] != str(args.root):
        raise Failure('execution_stale', 'Use the assigned execution and worktree')
    return info


def register(parser):
    actions = parser.add_subparsers(required=True)
    from . import _reconcile
    _reconcile.register(actions)
    for name in ('inspect', 'guard'):
        action = actions.add_parser(name)
        action.add_argument('dispatch', type=Path)
        action.set_defaults(handler=_inspect, check=name == 'guard')
    for name, target in (('activate', 'active'), ('release', 'released'), ('retire', 'retired')):
        action = actions.add_parser(name)
        action.add_argument('dispatch', type=Path)
        action.set_defaults(handler=_change, target=target)
        if name == 'retire':
            action.add_argument('--execution-id', required=True)
            action.add_argument('--generation', type=int, required=True)
            action.add_argument('--authorized', action='store_true', required=True)
            action.add_argument('--writer-inactive', action='store_true', required=True)
            action.add_argument('--reason', required=True)
