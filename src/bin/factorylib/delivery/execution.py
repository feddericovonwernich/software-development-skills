"""Factory launch identity and writer authority, independent of runtime location."""

from contextlib import contextmanager, nullcontext
import fcntl
import hashlib
import json
import os
from pathlib import Path
from uuid import UUID, uuid4

from .._layout import layout, validation_pass
from ..handoffs._publication import receipt_bytes, verify_receipt
from .._records import publish
from ..core import Failure
from .assignment import parse_execution_event, parse_launch_claim, read_dispatch, read_outcome
from .gate import read_round
from .ticket import parse_pin, read_brief, read_ticket_dispatch, read_ticket_outcome


_ENV = 'SOFTWARE_FACTORY_EXECUTION_'
_TERMINAL = ('released', 'retired')
_EVENTS = ('reserved', 'active', 'closed', *_TERMINAL)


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
    with path.open('rb') as source:
        fcntl.flock(source, fcntl.LOCK_EX)
        with validation_pass():
            yield


def _binding(dispatch, fields, digest, claim, claim_sha, worktree):
    identity = {key: fields[key] for key in ('record', 'run', 'ticket', 'assignment', 'attempt', 'outcome')}
    if 'orchestrator' in fields:
        identity.update(role='ticket_orchestrator', scope='ticket', writer=fields['orchestrator'])
    else:
        identity.update({key: fields[key] for key in ('writer', 'role', 'scope', 'gate', 'round', 'binding', 'prerequisite')})
    expected = dict(dispatch=dispatch, assignment=identity['assignment'], name=identity['writer'], outcome=identity['outcome'])
    if (any(claim.get(k) != v for k, v in expected.items()) or type(claim['generation']) is not int
            or claim['generation'] != identity['attempt'] or claim['generation'] < 1
            or not isinstance(claim['execution_id'], str) or str(UUID(claim['execution_id'])) != claim['execution_id']):
        raise Failure('execution_invalid', 'Execution differs from its original dispatch')
    return dict(identity, dispatch=dispatch, dispatch_sha256=digest, claim_sha256=claim_sha,
                execution_id=claim['execution_id'], generation=claim['generation'], worktree=worktree, state='reserved')


def managed():
    return os.environ.get(_ENV + 'PROTOCOL') == '1'


def reserve(claim, digest, worktree):
    """Called only after dispatch, ownership and retry checks under their existing locks."""
    dispatch = claim['dispatch']
    path = Path(dispatch + '.launch.json')
    is_managed = managed()
    if (os.environ.get(_ENV + 'DISPATCH') == dispatch or
            is_managed and os.environ.get('SOFTWARE_FACTORY_COMPONENT') not in ('factory_orchestrator', 'ticket_orchestrator')):
        raise Failure('execution_stale', 'Only a coordinator may reserve a new execution')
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
        reservation = _binding(dispatch, fields, digest, claim, _digest(text.encode()), worktree)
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
    elif (fields.get('status') not in ('COMPLETE', 'BLOCKED') or
          any(fields.get(k) != info[k] for k in ('dispatch', 'dispatch_sha256', 'claim_sha256', 'writer', 'assignment', 'attempt'))):
        raise Failure('execution_held', 'Ticket handoff differs from the original execution')


def _commitment(name, raw):
    return _encode(dict(state=name, event_sha256=_digest(raw)))


def _load(dispatch):
    path = Path(dispatch + '.launch.json')
    raw = _read(path) if os.path.lexists(path) else None
    claim = parse_launch_claim(raw) if raw is not None else {}
    if not isinstance(claim, dict) or claim.get('state') == 'unknown' or claim.get('status') == 'unknown':
        raise Failure('launch_claim_invalid', 'Malformed or unknown launch claim')
    events = {s: path for s in _EVENTS if os.path.lexists(path := _event(dispatch, s))}
    if not events and not {'execution_id', 'generation'}.intersection(claim):
        return dict(dispatch=dispatch, state='legacy')
    if 'reserved' not in events or not {'execution_id', 'generation'} <= claim.keys():
        raise Failure('execution_invalid', 'Incomplete launch: reconcile the original reservation and claim')
    saved = _read(events['reserved'])
    original = _read(dispatch)
    fields, _ = read_dispatch(Path(dispatch), raw=original)
    info = _binding(dispatch, fields, _digest(original), claim, _digest(raw), parse_execution_event(saved)['worktree'])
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
            if info['state'] != 'active' or not event.get('outcome_sha256'):
                raise Failure('execution_invalid', 'Release without an active execution and publication')
            info.update(**_snapshot(info))
        else:
            if info['state'] == 'released' or not isinstance(event['reason'], str) or not event['reason'].strip():
                raise Failure('execution_invalid', 'Invalid retirement history')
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
    if state(dispatch) not in ('legacy', 'released', 'retired'):
        raise Failure('execution_held', f'Reconcile the original writer before advancing: {dispatch}')


def _authority(info, *, activating=False):
    env = os.environ
    if (not info.get('execution_id') or env.get(_ENV + 'DISPATCH') != info['dispatch']
            or env.get(_ENV + 'ID') != info['execution_id']
            or env.get(_ENV + 'GENERATION') != str(info['generation'])):
        raise Failure('execution_stale', 'Expected the assigned execution, dispatch and generation')
    if activating:
        return  # The launcher still has its own worker/assignment environment.
    if info.get('role') == 'ticket_orchestrator':
        from ..integrations import upgrade
        upgrade.guard(info)
    for key, field in (('RUN_ID', 'run'), ('TICKET_ID', 'ticket'), ('ASSIGNMENT_ID', 'assignment'),
                       ('WORKER_NAME', 'writer'), ('ATTEMPT', 'attempt'), ('DELIVERY_RECORD', 'record')):
        if env.get('SOFTWARE_FACTORY_' + key) not in (None, '', str(info[field])):
            raise Failure('execution_stale', f'Execution {field} differs from the reserved launch')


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
    if len(entries) != 1 or not isinstance(entries[0], dict) or any(entries[0].get(k) != v for k, v in expected.items()):
        raise Failure('execution_stale', 'Execution no longer owns its assigned delivery or worker slot')


def guard(dispatch):
    info = inspect(dispatch)
    if info['state'] == 'legacy' and not any(os.environ.get(_ENV + key) for key in ('ID', 'GENERATION', 'DISPATCH')):
        return
    _authority(info)
    if info['state'] != 'active' or os.path.lexists(str(dispatch) + '.settled.md'):
        raise Failure('execution_stale', f"Execution {info['execution_id']} is {info['state']}; writer authority denied")
    _current(info)
    return info


@contextmanager
def fenced(dispatch):
    """Hold through all consequential writes, including receipt and original publication."""
    with _locked(dispatch):
        guard(dispatch)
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
            if (not args.reason.strip() or os.environ.get('SOFTWARE_FACTORY_COMPONENT') == 'worker'
                    or info.get('execution_id') != args.execution_id or info.get('generation') != args.generation):
                raise Failure('execution_stale', 'Retirement requires the exact execution and an independent decision')
        else:
            _authority(info, activating=target == 'active')
        if info['worktree'] is not None and info['worktree'] != str(args.root):
            raise Failure('execution_stale', 'Use the original authorized worktree')
        current = info['state']
        if 'pending' in info and target in _TERMINAL:
            current = info.pop('pending')
            info.pop('reason')
        if current == target:
            if target == 'retired' and args.reason != info['reason']:
                raise Failure('execution_conflict', 'Conflicting replay of an immutable writer decision')
            return info
        if current not in ('reserved', 'active') or target == 'released' and current != 'active':
            raise Failure('execution_stale', f'Cannot transition {current} execution to {target}')
        if target == 'active':
            opened = layout('open', info['record'], '--worktree', args.root)
            if any(opened[k] != info[k] for k in ('run', 'ticket')) or os.path.lexists(dispatch + '.settled.md'):
                raise Failure('execution_stale', 'Launch does not match the pinned delivery')
            if info['role'] == 'ticket_orchestrator':
                from ..cli.assignment import _repository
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
            from ..recovery import _reconcile
            from ..integrations import _runtime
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
    from ..recovery import _reconcile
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
