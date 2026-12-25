"""Factory scheduling ownership and read-only eligibility inspection."""

from contextlib import ExitStack, contextmanager
import fcntl
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess

from . import _runtime
from .._layout import RUNS, ignored, layout, layout_component, validation_pass
from ._ticket_inspection import blocked_resume
from ..core import Failure, component, parse_input, result
from ..delivery import schedule as model
from ..delivery.ticket import held_restart


# What the lock itself keeps in the factory's folder: the lock, those of ended coordinators and unfinished writes.
LOCK_NAMES = ('owner.lock', 'ended-owners')
STAGING = '.owner-'


def _publish_lock(parent, staging, name=b'owner.lock'):
    # Plain rename can silently replace an empty directory created outside our flock.
    import ctypes
    import errno

    rename = getattr(ctypes.CDLL(None, use_errno=True), 'renameat2', None)
    if rename is None:
        raise Failure('unsupported_platform', 'Atomic scheduling ownership requires Linux renameat2')
    rename_noreplace = 1
    if rename(parent, os.fsencode(staging), parent, name, rename_noreplace):
        error = ctypes.get_errno()
        if error == errno.EEXIST and name == b'owner.lock':
            raise Failure('schedule_locked', 'Existing owner.lock; reconcile ownership before scheduling')
        raise OSError(error, os.strerror(error))


def _persist(output, content):
    """Write the owner through to the disk: an empty one after a power loss would need the human owner."""
    output.write(content)
    output.flush()
    os.fsync(output.fileno())


def _own_process(env):
    """The harness process the lane launcher recorded for this coordinator, or None without one (ADR-042)."""
    recorded = env.get('SOFTWARE_FACTORY_OWNER_PROCESS')
    if not recorded:
        return None
    try:
        process = model.parse_process(recorded)
        if _runtime.process(process) == 'live':
            return process
    except (Failure, ValueError):
        pass
    raise Failure('schedule_identity', "The coordinator's recorded process is not running here; start it through its launcher")


def _read_lock(lock, stack, refuse):
    """The bytes of the published owner, refusing any other contents."""
    if os.listdir(lock) != ['owner.json']:
        raise refuse('Unexpected owner.lock contents')
    fd = os.open('owner.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=lock)
    stack.callback(os.close, fd)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 16384:
        raise refuse('Unsafe scheduling owner')
    return os.read(fd, info.st_size + 1)


def _adopts(pinned, owner, root):
    """Whether the lock is this caller's own session, still running in this pane if it moved."""
    try:
        if not model.own_session(pinned, owner) or not model.may_adopt_owner(pinned, owner, _recorded_process(pinned)):
            return False
        if not model.adoption_moves(pinned, owner):
            return True
        status, located = _runtime.owner(_runtime.snapshot(), pinned, root)
        return model.adopted_owner_live(status, located, owner['pane'], _runtime.SETTLED)
    except (Failure, ValueError, TypeError):
        return False


def _recorded_process(pinned):
    """Whether the process a lock records may still run, or None when it records none."""
    return _runtime.process(pinned['process']) if 'process' in pinned else None


def _require_ended(pinned, owner, root):
    """Refuse to take the lock unless its coordinator of this run is proven ended."""
    model.require_owner_shape(pinned, owner['run'], owner['factory_run'])
    model.require_ended_owner(pinned, owner, _recorded_process(pinned), lambda: _runtime.owner(_runtime.snapshot(), pinned, root))


@contextmanager
def _ownership(root, *, acquire=False):
    env = os.environ
    pane = _runtime.caller()
    model.require_coordinator(env.get('SOFTWARE_FACTORY_COMPONENT'), env.get('SOFTWARE_FACTORY_WORKER_NAME'),
                              env.get('SOFTWARE_FACTORY_TICKET_ID'))
    run = component(env.get('SOFTWARE_FACTORY_RUN_ID'))
    root = Path(root)
    directory = root / RUNS / run / 'factory'
    brief = directory / 'factory-run.md'
    try:
        layout_component(run)
        ignored(root, directory.parent)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError):
        raise Failure('invalid_layout', 'Expected a canonical ignored factory run') from None

    def refuse(message):
        if acquire:
            return Failure('schedule_locked', f'Existing owner.lock: {message}. Ask the owner; never edit or move it yourself')
        return Failure('schedule_owner', message)

    with ExitStack() as stack:
        def open_dir(name, parent=None):
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, fd)
            return fd

        def publish():
            staging = STAGING + secrets.token_hex(12)
            os.mkdir(staging, mode=0o700, dir_fd=parent)
            lock = open_dir(staging, parent)
            with ExitStack() as cleanup:
                cleanup.callback(os.rmdir, staging, dir_fd=parent)
                fd = os.open('owner.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=lock)
                cleanup.callback(os.unlink, 'owner.json', dir_fd=lock)
                with os.fdopen(fd, 'wb') as output:
                    _persist(output, content)
                _publish_lock(parent, staging)
                cleanup.pop_all()
            return lock

        parent = open_dir(root)
        for part in directory.relative_to(root).parts:
            if acquire:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=parent)
                except FileExistsError:
                    pass
            parent = open_dir(part, parent)

        # Serialize publication, adoption, takeover and compare-and-remove, including concurrent same-pane calls.
        fcntl.flock(parent, fcntl.LOCK_EX)
        stack.enter_context(validation_pass())  # Re-take Git observations after the wait.
        entries = os.listdir(parent)
        if 'run.md' in entries or (brief.name in entries and not stat.S_ISREG(
                os.stat(brief.name, dir_fd=parent, follow_symlinks=False).st_mode)):
            raise Failure('invalid_layout', 'Unsafe or ambiguous factory brief')
        owner = model.owner_record(run, pane, str(brief), env, _native_session, _runtime.launched(env), _own_process(env))
        content = (json.dumps(owner, sort_keys=True) + '\n').encode()
        if 'owner.lock' not in entries:
            if not acquire:
                raise Failure('schedule_owner', 'Acquire scheduling ownership first')
            lock = publish()
        else:
            try:
                lock = open_dir('owner.lock', parent)
                original = _read_lock(lock, stack, refuse)
            except OSError:
                raise refuse('Unsafe scheduling owner') from None
            # Without a session, the same content is no proof of the same coordinator: a second acquisition is refused.
            if original != content or acquire and not model.names_session(owner):
                try:
                    pinned = model.parse_owner(original)
                except ValueError:
                    raise refuse('Malformed scheduling owner') from None
                if _adopts(pinned, owner, root):
                    _rewrite(parent, lock, content)
                elif not acquire:
                    raise Failure('schedule_owner', 'Scheduling owner does not match this session')
                else:
                    try:
                        _require_ended(pinned, owner, root)
                    except Failure as exc:
                        raise exc if exc.code == 'schedule_locked' else refuse(str(exc)) from None
                    _keep_ended(parent, open_dir)
                    lock = publish()
        yield owner, parent, lock


def _rewrite(parent, lock, content):
    """Record this session's pane and process in its own lock, whole or not at all."""
    staging = STAGING + secrets.token_hex(12)
    fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent)
    try:
        with os.fdopen(fd, 'wb') as output:
            _persist(output, content)
        os.replace(staging, 'owner.json', src_dir_fd=parent, dst_dir_fd=lock)
    except BaseException:
        os.unlink(staging, dir_fd=parent)
        raise


def _keep_ended(parent, open_dir):
    """Move an ended coordinator's lock aside, unchanged. An interruption after this leaves no lock to take."""
    try:
        os.mkdir('ended-owners', mode=0o700, dir_fd=parent)
    except FileExistsError:
        pass
    os.rename('owner.lock', secrets.token_hex(12), src_dir_fd=parent, dst_dir_fd=open_dir('ended-owners', parent))


def _native_session(value):
    session = Path(value)
    if not session.is_absolute() or session.resolve() != session or not session.is_file():
        return None
    return str(session)


def require_owner(root):
    with _ownership(root) as (owner, _, _):
        return Path(owner['factory_run'])


def acquire(args):
    from ._permissions import projects
    with _ownership(args.root, acquire=True) as (owner, _, _):
        found = projects(args.root)
        return dict(owner, permissions=found) if found else owner


def release(args):
    from .leftover import require_run_finished
    with _ownership(args.root) as (owner, parent, lock):
        if not getattr(args, 'unfinished', False):
            require_run_finished(owner['factory_run'])
        # Out of its place first and whole: an interruption must not leave a lock that names nobody.
        released = STAGING + secrets.token_hex(12)
        os.rename('owner.lock', released, src_dir_fd=parent, dst_dir_fd=parent)
        os.unlink('owner.json', dir_fd=lock)
        os.rmdir(released, dir_fd=parent)
        return owner


def _planning(root, item, slug):
    from ..runtime import git, revision
    from .intake import resolve, validate_source
    from .project import project_dir

    folder = project_dir(root, slug)
    path, meta, body = resolve(folder, item['id'], 'Ticket ID')
    model.require_canonical_ticket(path.parent == folder / 'tickets', meta.get('entity'))
    source, violations = validate_source(folder, body, require_demo=meta.get('status') == 'Ready')
    head = revision(root, 'HEAD')
    notes = [str(note.relative_to(root)) for note in (path, source, folder / 'project.md')]
    committed = git(root, 'rev-parse', '--revs-only', *(f'{head}:{note}' for note in notes), check=False)
    checked = committed.returncode == 0 and committed.stdout == git(root, 'hash-object', '--no-filters', '--', *notes).stdout
    return model.planning_facts(meta, violations, checked)


def _manifest(path, root, selected=None):
    try:
        data = parse_input(Path(path).read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError) as exc:
        raise Failure('invalid_manifest', 'Cannot read scheduling manifest') from exc
    limit, items, hold_items = model.manifest_header(data)
    seen = set()
    tickets = []
    for item in items:
        identifier = model.ticket_identity(item, seen)
        slug = model.ticket_project(item, identifier, selected)
        if slug is not None:
            model.merge_planning(item, _planning(root, item, component(slug)))
        model.require_ticket_fields(item, identifier)
        candidates, unknown_path = model.write_scope(item['writes'])
        writes = []
        for value in candidates:
            try:
                writes.append(Path(value).resolve())
            except (OSError, RuntimeError, ValueError):
                unknown_path = True
        effects, unknown_effects = model.effect_scope(item['effects'])
        tickets.append((item, writes, effects, unknown_path, unknown_effects))
    holds = []
    attempts = set()
    for item in hold_items:
        hold = model.manifest_hold(item, attempts)
        if hold:
            holds.append(hold)
    return limit, tickets, holds


def dependencies(root, manifest, ticket, slug):
    """The tickets this one waits on, as the manifest that selected it names them."""
    _, tickets, _ = _manifest(manifest, root, (ticket, slug) if slug else None)
    return [dependency['id'] for item, *_ in tickets if item['id'] == ticket for dependency in item['dependencies']]


def inspect(args):
    limit, tickets, holds = _manifest(args.manifest, args.root, getattr(args, 'planning_ticket', None))
    limit = model.effective_limit(limit, getattr(args, 'limit', None))
    by_id = {ticket[0]['id']: ticket[0] for ticket in tickets}
    resumed = {}
    judgments = [model.INSPECTION_JUDGMENT]
    resumes = list(getattr(args, 'resume_blocked', ()))
    for ticket in getattr(args, 'resume_journal', ()):
        from .journal import _accepted
        prior = _accepted(args.root, ticket)
        resumes.append((prior['delivery_record'], str(prior['attempt']), prior['dispatch_sha256'], prior['outcome_sha256']))
    for record, attempt, dispatch_sha, outcome_sha in resumes:
        opened = layout('open', record)
        identifier = opened['ticket']
        item = by_id.get(identifier)
        model.require_resumable(opened, str(args.root), identifier, args.ticket, resumed, item)
        prior, pending = blocked_resume(opened, outcome_sha, allow_pi=item['pi_authorized'], expected_status=item['status'],
                                        replacement=getattr(args, 'replacement', None),
                                        reconciliation=getattr(args, 'reconciliation', None))
        if item['pi_authorized']:
            prior['pi_authorized'] = True
        model.require_resume_binding(prior, attempt, dispatch_sha)
        from . import _reconcile
        _reconcile.transfer(opened, prior['attempt'])
        resumed[identifier] = prior
        judgments.extend(pending)
    if resumed:
        judgments.append(model.RESUME_JUDGMENT)
    from ._restart import standing as restarted
    from .recovery import _read, eligible as adopted, store, surviving_holds
    base = store(args.root, create=False)
    recoveries = {}
    if base and os.path.lexists(base / 'recovery'):
        folder = base / 'recovery'
        if folder.is_symlink():
            raise Failure('invalid_recovery', 'Unsafe recovery ledger')
        for path in folder.iterdir():
            sources = {}
            recoveries[path.name] = _read(path, sources)
            for source in sources.values():
                for event in surviving_holds(source):
                    if event['state'] != 'resolved':
                        holds.append(model.held_effects(event.get('attempt', path.name), event.get('effects', [])))
    run = os.environ.get('SOFTWARE_FACTORY_RUN_ID')
    stopped = {}
    for identifier in by_id:
        recovery = recoveries.get(identifier)
        if recovery and not adopted(recovery, args.root, run):
            stopped[identifier] = 'orphan recovery requires an authorized successor'
        elif reason := held_restart(restarted(args.root, identifier), run, str(args.root), recovered=bool(recovery)):
            stopped[identifier] = reason
    active, available, eligible, held, conflicts = model.eligibility(limit, tickets, holds, resumed, stopped)
    return result({'limit': limit, 'active': active, 'available_slots': available,
                   'eligible': eligible, 'held': held, 'conflicts': conflicts,
                   **({'resumed': resumed} if resumed else {})}, judgment_required=judgments)


def check(args):
    report = inspect(args)
    data = report['data']
    selected = args.ticket
    violations = model.selection_violations(selected, data['available_slots'], data['eligible'],
                                            data['held'], data['conflicts'])
    data['selected'] = selected
    return result(data, judgment_required=report['judgment_required'], violations=violations)


def register(parser):
    actions = parser.add_subparsers(required=True)
    actions.add_parser('acquire').set_defaults(handler=acquire)
    action = actions.add_parser('release')
    action.add_argument('--unfinished', action='store_true', help='stop now and go on later in this run')
    action.set_defaults(handler=release)
    for name in ('inspect', 'candidates', 'conflicts'):
        action = actions.add_parser(name)
        action.add_argument('manifest')
        if name in ('inspect', 'candidates'):
            action.add_argument('--limit', type=int)
        action.set_defaults(handler=inspect)
    action = actions.add_parser('check')
    action.add_argument('manifest')
    action.add_argument('--ticket', action='append', required=True)
    action.add_argument('--resume-journal', action='append', default=[], metavar='TICKET')
    action.add_argument('--resume-blocked', action='append', nargs=4, default=[],
                        metavar=('RECORD', 'ATTEMPT', 'DISPATCH_SHA', 'OUTCOME_SHA'))
    action.set_defaults(handler=check)
