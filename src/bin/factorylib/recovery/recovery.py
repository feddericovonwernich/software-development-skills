"""Retire an orphaned attempt without reconstructing its missing planning records."""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path

from . import _preserve
from ..delivery import schedule
from ..delivery._durable import _publish, history, store
from .._records import producer
from ..core import Failure, component, result
from ..delivery.ticket import parse_archive_manifest, parse_pin, parse_recovery_event, read_ticket_dispatch, read_ticket_outcome
from ..delivery.round import locked


_STEPS = {'hold': 'held', 'refresh': 'held', 'preserve': 'preserved', 'retire': 'retired',
          'adopt': 'adopted', 'reauthorize': 'adopted'}
_NEXT = {None: 'held', 'held': 'preserved', 'preserved': 'retired', 'retired': 'adopted', 'adopted': 'held'}


def _read(directory, sources=None):
    """Validate the entire immutable sequence, including earlier lost successors."""
    if directory.resolve() != directory:
        raise Failure('invalid_recovery', 'Recovery history cannot contain symlinks')
    state = None
    previous = None
    if not directory.exists():
        return None
    for n, path in enumerate(sorted(directory.iterdir())):
        if path.is_symlink() or not path.is_file():
            raise Failure('invalid_recovery', 'Unexpected recovery ledger entry')
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        try:
            event = parse_recovery_event(raw)
            stage = event['state']
            refresh = event.get('refresh_of')
            renewed = event.get('reauthorizes')
            if (path.name != f'{n:06}-{digest}.json' or event['previous'] != previous
                    or event['source']['ticket'] != directory.name
                    or refresh and (stage != 'held' or refresh != previous or state['state'] == 'adopted'
                                    or event['source']['run'] != state['source']['run'])
                    or renewed and (stage != 'adopted' or renewed != previous or state['state'] != 'adopted'
                                    or event['successor'] != state['successor'])
                    or not refresh and not renewed and stage != _NEXT[state and state['state']]
                    or not refresh and stage == 'held' and state and event['source']['run'] != state['successor']
                    or stage != 'held' and event['source'] != state['source']
                    or stage in ('retired', 'adopted') and event['snapshot'] != state['snapshot']):
                raise ValueError
        except (ValueError, TypeError, KeyError):
            raise Failure('invalid_recovery', 'Recovery history is corrupt or out of sequence') from None
        previous = digest
        state = dict(event, digest=digest, sequence=n)
        if sources is not None:
            sources[state['source']['run']] = state
    if not state:
        raise Failure('invalid_recovery', 'Incomplete recovery ledger; reconcile before scheduling')
    return state


def _directory(base, ticket):
    return base / 'recovery' / component(ticket)


def current(root, ticket):
    base = store(root, create=False)
    return _read(_directory(base, ticket)) if base else None


def eligible(state, root, run):
    return (state['state'] == 'adopted' and state['successor'] == run
            and state['planning_root'] == str(root))


def require_access(root, ticket, run, worktree=None, *, standalone=False):
    state = current(root, ticket)
    if not state:
        return None
    if (standalone or not eligible(state, root, run)
            or worktree and Path(worktree).resolve() == Path(state['source']['worktree'])):
        raise Failure('recovery_hold', 'Only the authorized successor may deliver in a new worktree')
    return state


def _in_use(worktree):
    # A positive observation vetoes retirement; absence is not proof of inactivity.
    for entry in Path('/proc').glob('[0-9]*/cwd'):
        try:
            if Path(os.readlink(entry)).is_relative_to(worktree):
                return True
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
    return False


def _authorize(args):
    if not args.authorized_by.strip() or not args.reason.strip():
        raise Failure('authorization_required', 'Identify the authorizer and the basis for this decision')
    return dict(authorized_by=args.authorized_by, reason=args.reason)


def planning_branch(root):
    from ..integrations.git import git
    head = git(root, 'symbolic-ref', '--quiet', 'HEAD', check=False).stdout.strip()
    ref = head.removeprefix('refs/heads/') if head.startswith('refs/heads/') else ''
    defaults = git(root, 'for-each-ref', '--format=%(symref)', 'refs/remotes/*/HEAD').stdout.splitlines()
    if not ref or ref in ('main', 'master') or any(name.partition('refs/remotes/')[2].partition('/')[2] == ref
                                                    for name in defaults):
        raise Failure('base_branch', 'Use a dedicated planning branch in this checkout before adopting work')
    return ref


def _planning_pin(root, ticket):
    from ..planning.ticket import planning_requirements
    planning = planning_requirements(dict(planning_root=str(root), ticket=ticket))
    if not planning:
        raise Failure('invalid_ticket', 'Identify the canonical successor planning ticket first')
    slug = Path(planning['path']).parent.parent.name
    facts = schedule._planning(root, {'id': ticket}, slug)
    if facts['status'] != 'Ready' or not facts['confirmed'] or not facts['planning_verified']:
        raise Failure('invalid_recovery', 'Successor needs a committed Ready ticket and confirmed intake')
    planning['project'] = Path(planning['path']).parents[1] / 'project.md'
    pins = {key: hashlib.sha256(Path(planning[key]).read_bytes()).hexdigest() for key in ('source', 'path', 'project')}
    return dict(pins, branch=planning_branch(root))


def check_start(root, ticket, run, worktree, index):
    state = require_access(root, ticket, run, worktree, standalone=not index)
    if state:
        from .._layout import layout
        path = Path(layout('factory', run, ticket, index)['dispatch'])
        fields, _ = read_ticket_dispatch(path)
        if (fields.get('run'), fields.get('ticket'), fields.get('attempt')) != (run, ticket, 1):
            raise Failure('invalid_recovery', 'Missing initial successor assignment')
        check_dispatch(root, fields, launch=True, worktree=worktree)
    return state


def _extends_holds(state, live, hashes):
    source = state['source']
    prior = source.get('hold_events', [])
    if source['holds'] and not prior:
        if not state.get('archive'):
            return False
        path = Path(state['archive']) / 'manifest.json'
        if path.resolve() != path or not path.is_file():
            return False
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != state['snapshot']:
            return False
        files = parse_archive_manifest(raw)['files']
        prior = [files[name]['sha256'] for name in sorted(files) if name.startswith('evidence/holds/event-')]
        if not prior:
            return False
    if hashes[:len(prior)] != prior:
        return False
    effects = {item.get('attempt'): item.get('effects') for item in live}
    return all(old.get('attempt') and effects.get(old['attempt']) == old.get('effects')
               for old in source['holds'])


def surviving_holds(state):
    source = state['source']
    directory = Path(source['worktree']) / '.sdlc/orchestrations' / source['run']
    try:
        if not directory.is_dir() or directory.resolve() != directory:
            raise Failure('recovery_hold', 'Orphan evidence unavailable')
        live, hashes = _preserve.observed_holds(directory)
    except (Failure, OSError, RuntimeError, ValueError, TypeError):
        return [{'state': 'unknown'}]
    if not _extends_holds(state, live, hashes):
        return [{'state': 'unknown'}]
    return live


def _verify_orphan(root, state):
    source = state['source']
    _preserve.verify(source, Path(state['archive']), state['snapshot'])
    if any(item['state'] != 'resolved' for item in source['holds']):
        raise Failure('recovery_hold', 'Unresolved external effects cannot be cleared by retirement')
    if _in_use(source['worktree']):
        raise Failure('recovery_hold', 'A process still occupies the orphan worktree')
    # Pre-archive installations can have no history. A present archive must agree.
    base = store(root, create=False)
    if not os.path.lexists(base / 'archive' / source['run']):
        return
    record = Path(source['record'])
    delivery = Path(source['worktree']) / '.sdlc/orchestrations' / source['run']
    pin_seen = False
    for event in history(root, source['run'])['records']:
        if event['planning_root'] != source['planning_root']:
            raise Failure('invalid_recovery', 'Historical planning identity differs')
        for item in event['files']:
            path = Path(item['path'])
            if path == record:
                pin = parse_pin(Path(item['saved']).read_bytes())
                if (pin.get('delivery_root') != str(delivery) or pin.get('run') != source['run']
                        or pin.get('ticket') != source['ticket']):
                    raise Failure('invalid_recovery', 'Archived delivery locator conflicts with this worktree')
                pin_seen = True
            elif path.parent == delivery / 'holds':
                if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != item['sha256']:
                    raise Failure('recovery_hold', 'A recorded effect hold disappeared or changed')
            elif path.parent == record.parent and path.match('outcome-*.md'):
                if read_ticket_outcome(Path(item['saved']))[0].get('status') != 'BLOCKED':
                    raise Failure('recovery_hold', 'Reconcile the archived outcome before any new delivery')
    if not pin_seen:
        raise Failure('invalid_recovery', 'Existing history lacks the original delivery locator')


def check_dispatch(root, fields, *, launch=False, worktree=None):
    state = require_access(root, fields['ticket'], fields['run'], worktree)
    if fields.get('recovery') != (state and state.get('adoption', state['digest'])):
        raise Failure('invalid_recovery', 'Dispatch must bind the original adoption decision')
    if state:
        from ..cli.assignment import _repository
        if _repository(fields['repository']) != state['source']['git_common_dir']:
            raise Failure('invalid_recovery', 'Successor must use the same implementation repository')
    if state and launch and fields['attempt'] == 1:
        if _planning_pin(root, fields['ticket']) != state['planning']:
            raise Failure('invalid_recovery', 'Planning changed after successor authorization')
        _verify_orphan(root, state)


def _apply(args, directory, state, brief):
    target = _STEPS[args.action]
    run = brief.parent.parent.name
    if run == args.run:
        raise Failure('invalid_recovery', 'Do not reuse the orphan run ID')
    if args.action in ('hold', 'refresh', 'preserve'):
        source = _preserve.inspect_source(args.root, args.worktree, args.run, args.ticket)
    else:
        source = state and state['source']
    if not source or source['run'] != args.run:
        raise Failure('invalid_recovery', 'Expected this ticket’s current orphan run')
    retry = state and state['state'] == target
    fields = dict(state=target, source=source)
    if args.action == 'refresh':
        fields.update(_authorize(args), refresh_of=args.previous)
        retry = retry and state.get('refresh_of') == args.previous
        if not retry and (not state or state['digest'] != args.previous or state['state'] == 'adopted'
                          or any(source[k] != state['source'][k] for k in ('run', 'record', 'worktree'))
                          or not _extends_holds(state, source['holds'], source.get('hold_events', []))):
            raise Failure('invalid_recovery', 'Refresh must retain the current orphan identity and effect history')
    elif args.action == 'reauthorize':
        if state['state'] != 'adopted' or not eligible(state, args.root, run):
            raise Failure('invalid_recovery', 'Only the same successor can renew planning authority')
        retry = state.get('reauthorizes') == args.previous
        if not retry and state['digest'] != args.previous:
            raise Failure('invalid_recovery', 'Renew the current planning decision only')
        fields.update(reauthorizes=args.previous, adoption=state.get('adoption', state['digest']))
    elif target == 'held' and not retry:
        if state and (state['state'] != 'adopted' or state['successor'] != args.run):
            raise Failure('recovery_hold', 'Resolve the previously recorded orphan first')
    elif (not state or state['source'] != source or not retry and _NEXT[state['state']] != target):
        raise Failure('invalid_recovery', 'Unexpected recovery step or changed source; inspect the retained state')
    if target == 'preserved':
        name = args.run if not state.get('refresh_of') else f"{args.run}-{state['digest']}"
        path = Path(state['archive']) if retry else directory.parent.parent / 'snapshots' / args.ticket / name
        if path.resolve() != path:
            raise Failure('invalid_recovery', 'Unsafe snapshot path')
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fields.update(archive=str(path), snapshot=_preserve.preserve(source, path))
    if target in ('retired', 'adopted'):
        if args.snapshot != state['snapshot']:
            raise Failure('invalid_recovery', 'Decision must name the exact preserved snapshot')
        fields.update(_authorize(args), archive=state['archive'], snapshot=args.snapshot)
        if target == 'retired':
            if not args.writers_inactive or not args.effects_cleared:
                raise Failure('authorization_required', 'Confirm writer inactivity and independently reconciled effects')
            fields.update(writers_inactive=True, effects_cleared=True)
        else:
            fields.update(successor=run, planning_root=str(args.root))
        if not retry:
            _verify_orphan(args.root, state)
            if target == 'adopted':
                assignment = brief.parent / args.ticket
                if os.path.lexists(assignment) and (args.action != 'reauthorize' or assignment.is_symlink()
                        or any(p.name != 'ticket-dispatch.md' for p in assignment.iterdir())):
                    raise Failure('launch_conflict', 'No recovery decision may override a reserved launch')
                fields['planning'] = _planning_pin(args.root, args.ticket)
    if retry:
        if any(state.get(k) != value for k, value in fields.items()):
            raise Failure('invalid_recovery', 'Conflicting retry of a recorded decision')
        return state
    fields.update(previous=state['digest'] if state else None, coordinator=run,
                  pane=os.environ['HERDR_PANE_ID'], time=datetime.now(timezone.utc).isoformat(), **producer())
    number = state['sequence'] + 1 if state else 0
    raw = json.dumps(fields, sort_keys=True, allow_nan=False) + '\n'
    digest = hashlib.sha256(raw.encode()).hexdigest()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    _publish(directory / f'{number:06}-{digest}.json', raw.encode())
    return dict(fields, digest=digest, sequence=number)


def _recover(args):
    component(args.ticket)
    if args.action == 'status':
        return current(args.root, args.ticket) or {'state': 'unregistered'}
    component(args.run)
    if args.action == 'inspect':
        source = _preserve.inspect_source(args.root, args.worktree, args.run, args.ticket)
        return result({'source': source, 'recovery': current(args.root, args.ticket)}, judgment_required=[
            'Verify owner inactivity, unresolved effects and authority independently. Inspection does not reserve work.'])
    with schedule._ownership(args.root) as (owner, _, _):
        base = store(args.root)
        directory = _directory(base, args.ticket)
        with locked(base):
            return _apply(args, directory, _read(directory), Path(owner['factory_run']))


def register(parser):
    commands = parser.add_subparsers(dest='action', required=True)
    for name in ('status', 'inspect', *_STEPS):
        action = commands.add_parser(name)
        action.set_defaults(handler=_recover)
        action.add_argument('ticket')
        if name != 'status':
            action.add_argument('--run', required=True, help='Lost planning run, not the successor')
        if name in ('inspect', 'hold', 'refresh', 'preserve'):
            action.add_argument('--worktree', type=Path, required=True)
        if name in ('refresh', 'reauthorize'):
            action.add_argument('--previous', required=True, help='Current recovery decision digest')
        if name in ('retire', 'adopt', 'reauthorize'):
            action.add_argument('--snapshot', required=True)
        if name in ('refresh', 'retire', 'adopt', 'reauthorize'):
            action.add_argument('--authorized-by', required=True)
            action.add_argument('--reason', required=True)
        if name == 'retire':
            action.add_argument('--writers-inactive', action='store_true')
            action.add_argument('--effects-cleared', action='store_true')
