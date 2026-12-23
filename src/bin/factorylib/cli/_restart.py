"""The private ledger behind starting a ticket over, and the two commands that write it (ADR-047)."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path

from . import _durable, schedule
from .. import runtime
from .._layout import RUNS
from .._records import producer
from ..core import Failure, component, result
from ..delivery.ticket import (
    STATEMENTS, next_restart_state, parse_pin, parse_recovery_event, read_brief, recovery_authorization, require_restarted,
    restart_basis, restart_event_valid,
)
from ..planning import blocker_note_drift, read_note, ready_version, require_restartable
from .intake import resolve
from .project import project_dir
from .round import locked


def _folder(base, ticket):
    return base / 'restarts' / component(ticket)


def current(root, ticket):
    """The state of the ticket's restart ledger, every event checked; None without one."""
    base = _durable.store(root, create=False)
    folder = base and _folder(base, ticket)
    if not folder or not os.path.lexists(folder):
        return None
    if folder.resolve() != folder:
        raise Failure('invalid_recovery', 'Restart history cannot contain symlinks')
    state = None
    for number, name in enumerate(sorted(os.listdir(folder))):
        raw = _durable._read(folder / name, private=True)
        digest = hashlib.sha256(raw).hexdigest()
        try:
            event = parse_recovery_event(raw)
            if not restart_event_valid(event, state, name, digest, number, ticket):
                raise ValueError
            state = dict(next_restart_state(state, event, digest), sequence=number)
        except (ValueError, TypeError, KeyError):
            raise Failure('invalid_recovery', 'Restart history is corrupt or out of sequence') from None
    return state


def tickets(root):
    """Every ticket with a restart ledger in this repository."""
    base = _durable.store(root, create=False)
    folder = base and base / 'restarts'
    return sorted(os.listdir(folder)) if folder and folder.is_dir() else []


def _append(base, state, ticket, kind, **fields):
    event = dict(fields, kind=kind, ticket=ticket, previous=state and state['digest'],
                 time=datetime.now(timezone.utc).isoformat(), **producer())
    raw = (json.dumps(event, sort_keys=True, allow_nan=False) + '\n').encode()
    digest, number = hashlib.sha256(raw).hexdigest(), state['sequence'] + 1 if state else 0
    folder = _durable._private(_durable._private(base / 'restarts', True) / component(ticket), True)
    _durable._publish(folder / f'{number:06}-{digest}.json', raw)
    return dict(next_restart_state(state, parse_recovery_event(raw), digest), sequence=number)


def start(root, ticket, run):
    """Note that this run's first dispatch uses the restart up. A repeat of the same preparation changes nothing."""
    base = _durable.store(root)
    with locked(base):
        state = current(root, ticket)
        require_restarted(state, run, str(root), recovered=False, standalone=False)
        if state and state['kind'] == 'restored':
            _append(base, state, ticket, 'started', restart=state['restart'], run=run, planning_root=str(root))


def leave(args):
    """Note a ticket whose earlier delivery stays in the checkout this project came from. It holds the ticket and grants nothing."""
    ticket, base = component(args.ticket), _durable.store(args.root)
    branches = [value.rpartition('=')[::2] for value in args.branch]
    if any(not name or len(tip) not in (40, 64) for name, tip in branches):
        raise Failure('invalid_recovery', 'Give each old branch as NAME=COMMIT, with the full commit ID')
    with locked(base):
        state = current(args.root, ticket)
        if state and state['kind'] != 'left':
            raise Failure('invalid_recovery', 'This ticket already started over here')
        if state and set(branches) <= set(state['old']):
            return state
        return _append(base, state, ticket, 'left', branches=branches, found=args.found)


# What this repository still holds of a delivery

def _worktrees(root):
    listed = runtime.git(root, 'worktree', 'list', '--porcelain', '-z').stdout.split('\0')
    return [Path(line[9:]) for line in listed if line.startswith('worktree ')]


def _of_ticket(run, ticket):
    """Whether a run's folder holds anything of a delivery of the ticket, in either layout (factory-run-layout)."""
    if os.path.lexists(run / 'factory' / ticket):
        return True
    index = run / 'factory/factory-run.md'
    if os.path.lexists(index):
        from .journal import _open
        journal = _open(index, dict(run=run.name), allow_legacy=True)
        if journal is None and ticket in index.read_text() or journal and ticket in journal[2]:
            return True
    reservation, pin, brief = (run / name for name in ('factory-record', 'layout.json', 'ticket-run.md'))
    if os.path.lexists(reservation) and Path(reservation.read_text().strip()).parent.name == ticket:
        return True
    if os.path.lexists(pin) and parse_pin(pin.read_bytes())['ticket'] == ticket:
        return True
    if not os.path.lexists(brief):
        return False
    raw = brief.read_bytes()
    return read_brief(brief, raw=raw)[0].get('ticket') == ticket if raw.startswith(b'---') else ticket.encode() in raw


def traces(root, ticket):
    """Every run of this repository with a dispatch, claim, pin, reservation, brief or archived record of the ticket."""
    found = []
    try:
        for worktree in _worktrees(root):
            runs = worktree / RUNS
            for run in sorted(runs.iterdir()) if runs.is_dir() else ():
                if run.is_dir() and _of_ticket(run, ticket):
                    found.append(f'run {run.name} in {worktree}')
        archive = _durable.store(root) / 'archive'
        for run in sorted(os.listdir(archive)) if archive.is_dir() else ():
            for event in _durable.history(root, run)['records']:
                if any(Path(item['path']).parent.name == ticket for item in event['files']):
                    found.append(f'the coordination history of run {run}')
                    break
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Failure('recovery_unsafe', f'Cannot tell whether an earlier delivery is left here: {exc}') from exc
    return found


# The command

def _versions(root, relative):
    """The note at each commit that changed it, newest first, by the first parents of this branch: (commit, blob, note)."""
    for commit in runtime.git(root, 'log', '--first-parent', '--format=%H', 'HEAD', '--', relative).stdout.split():
        blob = runtime.git(root, 'rev-parse', '--verify', '--quiet', f'{commit}:{relative}', check=False).stdout.strip()
        if blob:
            try:
                yield commit, blob, read_note(None, raw=runtime.blob(root, blob))
            except Failure:
                continue  # Not a note in this version.


def _decide(args, base, state, path, run, branch):
    from . import recovery
    basis = restart_basis(state, recovery.current(args.root, args.id), lambda: traces(args.root, args.id),
                          authorized=recovery_authorization(args.authorized_by, args.reason),
                          statements={name: getattr(args, name) for name in STATEMENTS})
    original, relative = path.read_bytes(), path.relative_to(args.root).as_posix()
    held = runtime.git(args.root, 'rev-parse', '--verify', '--quiet', f'HEAD:{relative}', check=False).stdout.strip()
    if not held or runtime.blob(args.root, held) != original:
        raise Failure('ticket_uncommitted', f'Commit {relative} as it is first, so that the version this replaces stays in Git')
    require_restartable(read_note(path, raw=original)[0].get('status'), left=bool(basis['left']))
    commit, blob = ready_version(args.id, _versions(args.root, relative))
    return _append(base, state, args.id, 'restart', **basis, planning_root=str(args.root), branch=branch, run=run,
                   note=relative, commit=commit, blob=blob, replaced=held)


def restart(args):
    """Put a ticket's note back to its last Ready version, once its earlier delivery is over. It does not commit."""
    from .recovery import planning_branch
    from .ticket import replace_note
    component(args.id)
    folder = project_dir(args.root, args.slug)
    path, _, _ = resolve(folder, args.id, 'Ticket ID')
    if path.absolute() != path.resolve():
        raise Failure('unsafe_path', 'Ticket path must not contain symlinks')
    with schedule._ownership(args.root) as (owner, _, _):
        branch, base = planning_branch(args.root), _durable.store(args.root)
        with locked(base), locked(folder):
            state = current(args.root, args.id)
            if not state or state['kind'] in ('left', 'started'):
                state = _decide(args, base, state, path, owner['run'], branch)
            decided = state['decided']
            if state['kind'] == 'restart':
                if (decided['planning_root'], decided['branch'], decided['note']) != (
                        str(args.root), branch, path.relative_to(args.root).as_posix()):
                    raise Failure('recovery_hold', f"Finish this restart where it began: {decided['note']} in "
                                                   f"{decided['planning_root']}, on the branch {decided['branch']}")
                original, wanted = path.read_bytes(), runtime.blob(args.root, decided['blob'])
                if original not in (wanted, runtime.blob(args.root, decided['replaced'])):
                    raise Failure('stale_ticket', 'The note changed since the restart began. Put back the committed version, then repeat')
                if original != wanted:
                    replace_note(path, original, wanted)
                state = _append(base, state, args.id, 'restored', restart=state['restart'], run=owner['run'])
    changed = blocker_note_drift(*(read_note(path, raw=runtime.blob(args.root, decided[key])) for key in ('blob', 'replaced')))
    following = 'commit the note, then `factory recovery adopt`' if decided['recovery'] else 'commit the note, then prepare the ticket'
    return result(dict(id=args.id, path=str(path), restored=decided['commit'], restart=state['restart'], replaced=changed),
                  judgment_required=('Decide when to restart instead of resuming; judge whether a replaced section was a change of '
                                     f'scope that has to come back. Then {following}.',))


def register(actions):
    action = actions.add_parser('restart', help="put a ticket back to its last Ready version, once its earlier delivery is over")
    action.add_argument('slug')
    action.add_argument('id')
    action.add_argument('--authorized-by', required=True)
    action.add_argument('--reason', required=True)
    action.add_argument('--writers-inactive', action='store_true')
    action.add_argument('--effects-cleared', action='store_true')
    action.set_defaults(handler=restart)
