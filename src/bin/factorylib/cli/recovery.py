"""Retire an orphaned attempt without reconstructing its missing planning records."""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path

from . import _confirmations
from . import _preserve
from . import _restart
from . import schedule
from ._durable import _publish, history, store
from .._records import producer, unpublished
from ..core import Failure, component, result
from ..delivery.ticket import (
    RECOVERY_STEPS as _STEPS, holds_extend, parse_archive_manifest, parse_pin, parse_recovery_event,
    read_ticket_dispatch, read_ticket_outcome, recovery_event_valid, recovery_step, require_bound_adoption,
    require_initial_successor, require_new_run, require_orphan_pin, require_ready_successor, require_resolved_holds,
    require_bound_start, require_restart_history, require_restarted, require_same_retry, require_successor,
    same_planning, successor_eligible,
)
from .round import locked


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
            if not recovery_event_valid(event, state, previous, path.name, digest, n, directory.name):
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
    return successor_eligible(state, str(root), run)


def require_access(root, ticket, run, worktree=None, *, standalone=False):
    state = current(root, ticket)
    require_restarted(_restart.standing(root, ticket), run, str(root), recovered=bool(state), standalone=standalone)
    if not state:
        return None
    require_successor(state, str(root), run, standalone=standalone,
                      reuses_worktree=lambda: worktree and Path(worktree).resolve() == Path(state['source']['worktree']))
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


def planning_branch(root):
    from ..runtime import git
    head = git(root, 'symbolic-ref', '--quiet', 'HEAD', check=False).stdout.strip()
    ref = head.removeprefix('refs/heads/') if head.startswith('refs/heads/') else ''
    defaults = git(root, 'for-each-ref', '--format=%(symref)', 'refs/remotes/*/HEAD').stdout.splitlines()
    if not ref or ref in ('main', 'master') or any(name.partition('refs/remotes/')[2].partition('/')[2] == ref
                                                    for name in defaults):
        raise Failure('base_branch', 'Use a dedicated planning branch in this checkout before adopting work')
    return ref


def _planning_pin(root, ticket):
    from .ticket import planning_requirements
    planning = planning_requirements(dict(planning_root=str(root), ticket=ticket))
    if not planning:
        raise Failure('invalid_ticket', 'Identify the canonical successor planning ticket first')
    slug = Path(planning['path']).parent.parent.name
    facts = schedule._planning(root, {'id': ticket}, slug)
    require_ready_successor(facts)
    planning['project'] = Path(planning['path']).parents[1] / 'project.md'
    pins = {key: hashlib.sha256(Path(planning[key]).read_bytes()).hexdigest() for key in ('path', 'project')}
    pins['intake'] = _confirmations.source(root, slug, ticket)['id']
    restarted = _restart.current(root, ticket)
    return dict(pins, branch=planning_branch(root), **({'restart': restarted['restart']} if restarted else {}))


def check_start(root, ticket, run, worktree, index):
    state = require_access(root, ticket, run, worktree, standalone=not index)
    restarted = _restart.current(root, ticket)
    if state or restarted:
        from .._layout import layout
        from ..runtime import revision
        path = Path(layout('factory', run, ticket, index)['dispatch'])
        if restarted:
            _restart.require_recording(index, run)
            if not os.path.lexists(f'{path}.launch.json'):  # Only the reservation asks for the permission and the new branch.
                raise Failure('recovery_hold', 'A restarted ticket starts from the launch that its coordinator reserved; reserve it first')
        fields, _ = read_ticket_dispatch(path)
        if state:
            require_initial_successor(fields, run, ticket)
        check_dispatch(root, fields, launch=True, worktree=worktree)
        head = revision(worktree, 'HEAD')
        if fields.get('base_revision', head) != head:
            raise Failure('dispatch_identity', f"This delivery must start from {fields['base_revision'][:12]}, and its checkout is at {head[:12]}. "
                                               'Do not move it; ask who made it')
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
    return holds_extend(prior, live, hashes, source['holds'])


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
    require_resolved_holds(source)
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
                require_orphan_pin(parse_pin(Path(item['saved']).read_bytes()), str(delivery), source)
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
    require_bound_adoption(fields, state)
    require_bound_start(fields, _restart.standing(root, fields['ticket']), str(root))
    if state:
        from ._ticket_inspection import _repository
        if _repository(fields['repository']) != state['source']['git_common_dir']:
            raise Failure('invalid_recovery', 'Successor must use the same implementation repository')
    if state and launch and fields['attempt'] == 1:
        if not same_planning(state['planning'], _planning_pin(root, fields['ticket'])):
            raise Failure('invalid_recovery', 'Planning changed after successor authorization')
        _verify_orphan(root, state)


def _apply(args, directory, state, brief):
    target = _STEPS[args.action]
    run = brief.parent.parent.name
    require_new_run(run, args.run)
    if args.action in ('hold', 'refresh', 'preserve'):
        source = _preserve.inspect_source(args.root, args.worktree, args.run, args.ticket)
    else:
        source = state and state['source']
    fields, retry = recovery_step(
        args.action, state, source, orphan=args.run, successor=run, root=str(args.root),
        previous=getattr(args, 'previous', None), authorized_by=getattr(args, 'authorized_by', None),
        reason=getattr(args, 'reason', None), snapshot=getattr(args, 'snapshot', None),
        writers_inactive=getattr(args, 'writers_inactive', False), effects_cleared=getattr(args, 'effects_cleared', False),
        extends=lambda: _extends_holds(state, source['holds'], source.get('hold_events', [])))
    if target == 'preserved':
        name = args.run if not state.get('refresh_of') else f"{args.run}-{state['digest']}"
        path = Path(state['archive']) if retry else directory.parent.parent / 'snapshots' / args.ticket / name
        if path.resolve() != path:
            raise Failure('invalid_recovery', 'Unsafe snapshot path')
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fields.update(archive=str(path), snapshot=_preserve.preserve(source, path))
    if target in ('retired', 'adopted'):
        if not retry:
            _verify_orphan(args.root, state)
            if target == 'adopted':
                assignment = brief.parent / args.ticket
                if os.path.lexists(assignment) and (args.action != 'reauthorize' or assignment.is_symlink()
                        or any(p.name != 'ticket-dispatch.md' and not unpublished(p) for p in assignment.iterdir())):
                    raise Failure('launch_conflict', 'No recovery decision may override a reserved launch')
                # Otherwise the ticket would have a successor here that its restart does not let start.
                if restarted := _restart.standing(args.root, args.ticket):
                    _restart.require_recording(brief, run)
                    require_restart_history(restarted)
                fields['planning'] = _planning_pin(args.root, args.ticket)
    if retry:
        require_same_retry(state, fields)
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
        restarted = _restart.current(args.root, args.ticket)
        return {**(current(args.root, args.ticket) or {'state': 'unregistered'}), **({'restart': restarted} if restarted else {})}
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
    action = commands.add_parser('leave', help='note that a ticket has an earlier delivery in the checkout this project came from')
    action.add_argument('ticket')
    action.add_argument('--branch', action='append', default=[], metavar='NAME=COMMIT')
    action.add_argument('--found', required=True, help='what the other checkout holds of it')
    action.set_defaults(handler=_restart.leave)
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
