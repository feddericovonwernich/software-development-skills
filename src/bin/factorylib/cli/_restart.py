"""The private ledger behind starting a ticket over, and the two commands that write it (ADR-047)."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path

from . import _durable, schedule
from .. import runtime
from .._layout import RUNS
from .._records import producer, unpublished
from ..core import Failure, component, result
from ..delivery.ticket import (
    STATEMENTS, delivered, legacy_journal, names_restart, next_restart_state, parse_pin, parse_recovery_event,
    recovery_authorization, require_restarted, restart_basis, restart_event_valid, run_tickets, standing_restart,
    successor_eligible,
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


def standing(root, ticket):
    """The state as it counts here, which can differ from the last event: see standing_restart."""
    state = current(root, ticket)
    return standing_restart(
        state, used=lambda: _used(root, ticket, state),
        contains=lambda commit: not runtime.git(root, 'merge-base', '--is-ancestor', commit, 'HEAD', check=False).returncode)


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


def require_recording(factory_run, run):
    """Refuse a run whose coordinator journal cannot take this ticket's launch, before the ticket is bound to that run.

    One of an older release records no reservation or claim, so nothing could say later that the delivery started.
    """
    from .journal import _open
    path = Path(factory_run)
    if not os.path.lexists(path):
        raise Failure('invalid_journal', 'This run has no coordinator journal yet. Use `factory journal init` first, then repeat')
    if path.is_file() and legacy_journal(path.read_bytes()):
        raise Failure('recovery_hold', 'The journal of this run is from an older release and records no launch. Start this ticket over from a new run')
    _open(path, dict(run=run))


@contextmanager
def starting(root, ticket, run, restart):
    """Note that this run's first dispatch uses the restart up, and hold the ledger while the block publishes that dispatch.

    Nobody else can then take a start whose dispatch is about to exist for one that left none. A repeat changes nothing.
    """
    base = _durable.store(root)
    with locked(base):
        state = standing(root, ticket)
        require_restarted(state, run, str(root), recovered=False, standalone=False)
        if names_restart(state, run, str(root)) != restart:
            raise Failure('recovery_hold', 'This ticket was started over again meanwhile; prepare it again')
        if state and state['kind'] == 'restored' and (state['run'], state.get('planning_root')) != (run, str(root)):
            _append(base, state, ticket, 'started', restart=state['restart'], run=run, planning_root=str(root))
        yield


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
        if found := traces(args.root, ticket):
            raise Failure('delivery_exists', f"This repository holds a delivery of the ticket itself: {'; '.join(found)}")
        if state and set(branches) <= set(state['old']):
            return state
        return _append(base, state, ticket, 'left', branches=branches, found=args.found)


# What this repository still holds of a delivery

def _worktrees(root):
    listed = runtime.git(root, 'worktree', 'list', '--porcelain', '-z').stdout.split('\0')
    return [Path(line[9:]) for line in listed if line.startswith('worktree ')]


def _archived(root, ticket, run, *, prepared):
    """Whether the coordination history of a run names the ticket; without prepared, by more than its preparation."""
    return any(Path(item['path']).parent.name == ticket for event in _durable.history(root, run)['records']
               if prepared or event['action'] not in ('assignment prepare-ticket', 'journal pin') for item in event['files'])


def _used(root, ticket, state):
    """Whether a start used its restart up: its dispatch is there, was once claimed for a launch, or has a delivery in some worktree."""
    folder = Path(state['planning_root']) / RUNS / state['run'] / 'factory' / ticket
    try:
        if folder.is_dir() and any(not unpublished(entry) for entry in folder.iterdir()):
            return True
        if (_durable.store(root) / 'archive' / state['run']).is_dir() and _archived(root, ticket, state['run'], prepared=False):
            return True
        runs = [worktree / RUNS / state['run'] for worktree in _worktrees(root)]
        return any(run.is_dir() and ticket in delivered(run, parse_pin) for run in runs)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Failure('recovery_unsafe', f'Cannot tell whether the restarted delivery is left here: {exc}') from exc


def waits(root, ticket):
    """Whether the ledger still holds a ticket for a start: it was left behind, or no first dispatch used its restart up."""
    state = current(root, ticket)
    return bool(state) and (state['kind'] != 'started' or not _used(root, ticket, state))


def traces(root, ticket, state=None):
    """Every run of this repository with a dispatch, claim, pin, reservation, brief or archived record of the ticket.

    state is that of a restart. If its start did not use it up, what is left of that preparation is no delivery: without a
    launch claim nobody ever worked on it.
    """
    found, lost = [], state['run'] if state and state['kind'] == 'started' and not _used(root, ticket, state) else None
    try:
        for worktree in _worktrees(root):
            runs = worktree / RUNS
            for run in sorted(runs.iterdir()) if runs.is_dir() else ():
                if run.name == lost and str(worktree) == state['planning_root']:
                    continue
                if run.is_dir() and ticket in run_tickets(run, parse_pin):
                    found.append(f'run {run.name} in {worktree}')
        archive = _durable.store(root) / 'archive'
        for run in sorted(os.listdir(archive)) if archive.is_dir() else ():
            if _archived(root, ticket, run, prepared=run != lost):
                found.append(f'the coordination history of run {run}')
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
    replaces = state['restart'] if state and state.get('elsewhere') else None
    orphan = recovery.current(args.root, args.id)
    basis = restart_basis(state, orphan, lambda: traces(args.root, args.id, current(args.root, args.id)),
                          successor=bool(orphan) and successor_eligible(orphan, str(args.root), run),
                          authorized=recovery_authorization(args.authorized_by, args.reason),
                          statements={name: getattr(args, name) for name in STATEMENTS})
    original, relative = path.read_bytes(), path.relative_to(args.root).as_posix()
    held = runtime.git(args.root, 'rev-parse', '--verify', '--quiet', f'HEAD:{relative}', check=False).stdout.strip()
    if not held or runtime.blob(args.root, held) != original:
        raise Failure('ticket_uncommitted', f'Commit {relative} as it is first, so that the version this replaces stays in Git')
    require_restartable(read_note(path, raw=original)[0].get('status'), left=bool(basis['left'] or replaces))
    commit, blob = ready_version(args.id, _versions(args.root, relative))
    return _append(base, state, args.id, 'restart', **basis, **({'replaces': replaces} if replaces else {}), planning_root=str(args.root),
                   branch=branch, head=runtime.revision(args.root, 'HEAD'), run=run, note=relative, commit=commit, blob=blob, replaced=held)


def restart(args):
    """Put a ticket's note back to its last Ready version, once its earlier delivery is over. It does not commit."""
    from . import recovery
    from .ticket import replace_note
    component(args.id)
    folder = project_dir(args.root, args.slug)
    path, _, _ = resolve(folder, args.id, 'Ticket ID')
    if path.absolute() != path.resolve():
        raise Failure('unsafe_path', 'Ticket path must not contain symlinks')
    with schedule._ownership(args.root) as (owner, _, _):
        require_recording(owner['factory_run'], owner['run'])
        branch, base = recovery.planning_branch(args.root), _durable.store(args.root)
        with locked(base), locked(folder):
            state = standing(args.root, args.id)
            if not state or state['kind'] in ('left', 'started') or state.get('elsewhere'):
                state = _decide(args, base, state, path, owner['run'], branch)
            decided, original = state['decided'], path.read_bytes()
            wanted, replaced = (runtime.blob(args.root, decided[key]) for key in ('blob', 'replaced'))
            # The note can lose the restored version before it is committed; any other text is the owner's.
            if state['kind'] == 'restart' or original == replaced:
                if original not in (wanted, replaced):
                    raise Failure('stale_ticket', 'The note changed since the restart began. Put back the committed version, then repeat')
                if original != wanted:
                    replace_note(path, original, wanted)
            if state['kind'] == 'restart':
                state = _append(base, state, args.id, 'restored', restart=state['restart'], run=owner['run'])
    changed = blocker_note_drift(*(read_note(path, raw=runtime.blob(args.root, decided[key])) for key in ('blob', 'replaced')))
    adopted = decided['recovery'] and recovery.current(args.root, args.id)['state'] == 'adopted'
    following = ('commit the note, then ' + ('prepare the ticket' if not decided['recovery'] else '`factory recovery reauthorize`' if adopted
                                              else '`factory recovery adopt`'))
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
