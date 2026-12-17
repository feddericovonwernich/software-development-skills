"""Factory scheduling ownership and read-only eligibility inspection."""

from contextlib import ExitStack, contextmanager
import fcntl
from itertools import combinations
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess

from .._layout import _helper, layout, validation_pass
from ..cli.assignment import blocked_resume
from ..core import Failure, component, result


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


@contextmanager
def _ownership(root, *, acquire=False):
    env = os.environ
    from ..integrations import _runtime
    pane = _runtime.caller()
    if (env.get('SOFTWARE_FACTORY_COMPONENT') != 'factory_orchestrator'
            or env.get('SOFTWARE_FACTORY_WORKER_NAME') or env.get('SOFTWARE_FACTORY_TICKET_ID')):
        raise Failure('schedule_identity', 'Expected the factory coordinator in its Herdr pane')
    run = component(env.get('SOFTWARE_FACTORY_RUN_ID'))
    root = Path(root)
    directory = root / _helper['RUNS'] / run / 'factory'
    brief = directory / 'factory-run.md'
    try:
        _helper['component'](run)
        _helper['ignored'](root, directory.parent)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError):
        raise Failure('invalid_layout', 'Expected a canonical ignored factory run') from None

    with ExitStack() as stack:
        def open_dir(name, parent=None):
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, fd)
            return fd

        parent = open_dir(root)
        for part in directory.relative_to(root).parts:
            if acquire:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=parent)
                except FileExistsError:
                    pass
            parent = open_dir(part, parent)

        # Serialize publication and compare-and-remove, including concurrent same-pane calls.
        fcntl.flock(parent, fcntl.LOCK_EX)
        stack.enter_context(validation_pass())  # Re-take Git observations after the wait.
        entries = os.listdir(parent)
        if 'run.md' in entries or (brief.name in entries and not stat.S_ISREG(
                os.stat(brief.name, dir_fd=parent, follow_symlinks=False).st_mode)):
            raise Failure('invalid_layout', 'Unsafe or ambiguous factory brief')
        owner = {'run': run, 'pane': pane, 'factory_run': str(brief)}
        if env.get('SOFTWARE_FACTORY_EXECUTION_PROTOCOL') == '1':
            if env.get('SOFTWARE_FACTORY_OWNER_SESSION_ID'):
                owner['session_id'] = env['SOFTWARE_FACTORY_OWNER_SESSION_ID']
            elif env.get('SOFTWARE_FACTORY_OWNER_SESSION'):
                session = Path(env['SOFTWARE_FACTORY_OWNER_SESSION'])
                if not session.is_absolute() or session.resolve() != session or not session.is_file():
                    raise Failure('schedule_identity', 'Expected the native scheduling session')
                owner['session'] = str(session)
            elif env.get('SOFTWARE_FACTORY_STARTUP_MODEL'):
                raise Failure('schedule_identity', 'Missing native scheduling session')
        content = (json.dumps(owner, sort_keys=True) + '\n').encode()
        if acquire:
            staging = '.owner-' + secrets.token_hex(12)
            os.mkdir(staging, mode=0o700, dir_fd=parent)
            lock = open_dir(staging, parent)
            with ExitStack() as cleanup:
                cleanup.callback(os.rmdir, staging, dir_fd=parent)
                fd = os.open('owner.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=lock)
                cleanup.callback(os.unlink, 'owner.json', dir_fd=lock)
                with os.fdopen(fd, 'wb') as output:
                    output.write(content)
                _publish_lock(parent, staging)
                cleanup.pop_all()
        else:
            if 'owner.lock' not in entries:
                raise Failure('schedule_owner', 'Acquire scheduling ownership first')
            lock = open_dir('owner.lock', parent)
            if os.listdir(lock) != ['owner.json']:
                raise Failure('schedule_owner', 'Unexpected owner.lock contents')
            fd = os.open('owner.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=lock)
            stack.callback(os.close, fd)
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 16384:
                raise Failure('schedule_owner', 'Unsafe scheduling owner')
            original = os.read(fd, info.st_size + 1)
            if original != content:
                try:
                    pinned = json.loads(original)
                    if not isinstance(pinned, dict) or not ('session' in owner or 'session_id' in owner):
                        raise ValueError
                    if dict(pinned, pane=pane) != owner or pinned.get('pane') == pane:
                        raise ValueError
                    status, located = _runtime.owner(_runtime.snapshot(), pinned, root)
                    if status not in (*_runtime.SETTLED, 'working') or located != pane:
                        raise ValueError
                    owner = pinned
                except (ValueError, TypeError):
                    raise Failure('schedule_owner', 'Scheduling owner does not match this session') from None
        yield owner, parent, lock


def require_owner(root):
    with _ownership(root) as (owner, _, _):
        return Path(owner['factory_run'])


def acquire(args):
    with _ownership(args.root, acquire=True) as (owner, _, _):
        return owner


def release(args):
    with _ownership(args.root) as (owner, parent, lock):
        os.unlink('owner.json', dir_fd=lock)
        os.rmdir('owner.lock', dir_fd=parent)
        return owner


def _planning(root, item, slug):
    from ..integrations.git import git, revision
    from ..planning.intake import resolve, validate_source
    from ..planning.project import project_dir

    folder = project_dir(root, slug)
    path, meta, body = resolve(folder, item['id'], 'Ticket ID')
    if path.parent != folder / 'tickets' or meta.get('entity') != 'ticket':
        raise Failure('invalid_ticket', 'Expected a canonical scheduling ticket')
    source, violations = validate_source(folder, body, require_demo=meta.get('status') == 'Ready')
    head = revision(root, 'HEAD')
    notes = [str(note.relative_to(root)) for note in (path, source, folder / 'project.md')]
    committed = git(root, 'rev-parse', '--revs-only', *(f'{head}:{note}' for note in notes), check=False)
    checked = committed.returncode == 0 and committed.stdout == git(root, 'hash-object', '--no-filters', '--', *notes).stdout
    return dict(status=meta.get('status'), queue=meta.get('queue'),
                confirmed=not violations, planning_verified=checked)


def _manifest(path, root, selected=None):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError) as exc:
        raise Failure('invalid_manifest', 'Cannot read scheduling manifest') from exc
    if not isinstance(data, dict) or type(data.get('limit')) is not int or data['limit'] < 1 or not isinstance(data.get('tickets'), list) or not isinstance(data.get('holds'), list):
        raise Failure('invalid_manifest', 'Manifest requires a positive limit, tickets and holds')
    seen = set()
    tickets = []
    for item in data['tickets']:
        if not isinstance(item, dict):
            raise Failure('invalid_manifest', 'Ticket must be an object')
        identifier = component(item.get('id'))
        if identifier in seen:
            raise Failure('invalid_manifest', f'Duplicate ticket: {identifier}')
        seen.add(identifier)
        slug = item.get('project')
        if selected and identifier == selected[0]:
            if slug is not None and slug != selected[1]:
                raise Failure('invalid_manifest', 'Scheduling project differs from the selected ticket')
            slug = selected[1]
        if slug is not None:
            facts = _planning(root, item, component(slug))
            if any(key in item and item[key] != value for key, value in facts.items()):
                raise Failure('invalid_manifest', 'Scheduling fields conflict with current planning records')
            item.update(facts)
        if (not isinstance(item.get('status'), str) or not item['status'].strip() or
                'queue' not in item or (item['queue'] is not None and not isinstance(item['queue'], str)) or
                any(type(item.get(key)) is not bool for key in ('confirmed', 'planning_verified', 'active', 'pi_authorized')) or
                any(not isinstance(item.get(key), list) for key in ('dependencies', 'writes', 'effects'))):
            raise Failure('invalid_manifest', f'Incomplete ticket: {identifier}')
        deps = set()
        for dep in item['dependencies']:
            if not isinstance(dep, dict) or type(dep.get('verified')) is not bool:
                raise Failure('invalid_manifest', f'Invalid dependency: {identifier}')
            dep_id = component(dep.get('id'))
            if dep_id in deps or dep_id == identifier:
                raise Failure('invalid_manifest', f'Duplicate or self dependency: {identifier}')
            deps.add(dep_id)
        writes = []
        unknown_path = False
        for value in item['writes']:
            if not isinstance(value, str) or not value.strip() or any(c in value for c in '*?[]') or not Path(value).is_absolute():
                unknown_path = True
                continue
            try:
                writes.append(Path(value).resolve())
            except (OSError, RuntimeError, ValueError):
                unknown_path = True
        effects, unknown_effects = _effects(item['effects'])
        tickets.append((item, writes, effects, unknown_path, unknown_effects))
    holds = []
    attempts = set()
    for item in data['holds']:
        if not isinstance(item, dict) or not isinstance(item.get('effects'), list) or item.get('state') not in ('unknown', 'resolved'):
            raise Failure('invalid_manifest', 'Invalid external effect hold')
        attempt = component(item.get('attempt'))
        if attempt in attempts:
            raise Failure('invalid_manifest', f'Duplicate hold attempt: {attempt}')
        attempts.add(attempt)
        effects, unknown = _effects(item['effects'])
        if item['state'] == 'unknown':
            holds.append((attempt, effects, unknown or not effects))
    return data['limit'], tickets, holds


def _effects(values):
    effects = set()
    unknown = False
    for value in values:
        if not isinstance(value, str) or not value.strip() or value.strip().lower() in ('unknown', '*'):
            unknown = True
        else:
            effects.add(value.strip())
    return effects, unknown


def _conflict(left, right):
    _, paths_a, effects_a, unknown_path_a, unknown_effect_a = left
    _, paths_b, effects_b, unknown_path_b, unknown_effect_b = right
    reasons = []
    if unknown_path_a or unknown_path_b:
        reasons.append('unknown write scope')
    elif any(a == b or a in b.parents or b in a.parents for a in paths_a for b in paths_b):
        reasons.append('overlapping write paths')
    if unknown_effect_a or unknown_effect_b:
        reasons.append('unknown effect scope')
    elif effects_a & effects_b:
        reasons.append('overlapping effects: ' + ', '.join(sorted(effects_a & effects_b)))
    return reasons


def inspect(args):
    limit, tickets, holds = _manifest(args.manifest, args.root, getattr(args, 'planning_ticket', None))
    if getattr(args, 'limit', None) is not None:
        if args.limit < 1:
            raise Failure('invalid_limit', 'Concurrency limit must be positive')
        limit = min(limit, args.limit)
    active = [ticket for ticket in tickets if ticket[0]['active']]
    by_id = {ticket[0]['id']: ticket[0] for ticket in tickets}
    available = max(0, limit - len(active))
    resumed = {}
    judgments = ['Verify scope, dependency evidence, authorization, external holds and business priority independently.']
    resumes = list(getattr(args, 'resume_blocked', ()))
    for ticket in getattr(args, 'resume_journal', ()):
        from .journal import _accepted
        prior = _accepted(args.root, ticket)
        resumes.append((prior['delivery_record'], str(prior['attempt']), prior['dispatch_sha256'], prior['outcome_sha256']))
    for record, attempt, dispatch_sha, outcome_sha in resumes:
        opened = layout('open', record)
        identifier = opened['ticket']
        item = by_id.get(identifier)
        if (opened['planning_root'] != str(args.root) or identifier not in args.ticket or identifier in resumed
                or not item or item['status'] not in ('Ready', 'Blocked')):
            raise Failure('invalid_resume', 'Expected one selected pre-start Ready or Blocked ticket per planning pin')
        prior, pending = blocked_resume(opened, outcome_sha, allow_pi=item['pi_authorized'], expected_status=item['status'],
                                        replacement=getattr(args, 'replacement', None),
                                        reconciliation=getattr(args, 'reconciliation', None))
        if item['pi_authorized']:
            prior['pi_authorized'] = True
        if str(prior['attempt']) != attempt or prior['sha256'] != dispatch_sha:
            raise Failure('invalid_resume', 'Attempt or dispatch digest differs from current ownership')
        from ..recovery import _reconcile
        _reconcile.transfer(opened, prior['attempt'])
        resumed[identifier] = prior
        judgments.extend(pending)
    if resumed:
        judgments.append('Verify the old writer cannot act, the blocker is resolved and replacement is authorized.')
    from ..recovery.recovery import _read, eligible as adopted, store, surviving_holds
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
                        effects, unknown = _effects(event.get('effects', []))
                        holds.append((event.get('attempt', path.name), effects, unknown or not effects))
    held = {}
    eligible = []
    conflicts = []
    for left, right in combinations(tickets, 2):
        reasons = _conflict(left, right)
        if reasons:
            conflicts.append({'tickets': [left[0]['id'], right[0]['id']], 'reasons': reasons})
    for ticket in tickets:
        item, paths, effects, unknown_path, unknown_effects = ticket
        identifier = item['id']
        reasons = []
        recovery = recoveries.get(identifier)
        if recovery and not adopted(recovery, args.root, os.environ.get('SOFTWARE_FACTORY_RUN_ID')):
            reasons.append('orphan recovery requires an authorized successor')
        if item['active']:
            reasons.append('already active')
        elif available == 0:
            reasons.append('no available slots')
        if item['status'] != 'Ready' and identifier not in resumed:
            reasons.append('ticket is not Ready')
        if not item['confirmed']:
            reasons.append('intake is not confirmed')
        if not item['planning_verified']:
            reasons.append('planning is not verified')
        for dep in item['dependencies']:
            if not dep['verified']:
                reasons.append(f"dependency not verified: {dep['id']}")
            dependency = by_id.get(dep['id'])
            if dependency and (dependency['status'] != 'Done' or dependency['active']):
                reasons.append(f"dependency not complete or still active: {dep['id']}")
        if ('-PI-' in identifier or item['queue'] in ('PI', 'process-improvement')) and not item['pi_authorized']:
            reasons.append('process improvement requires explicit authorization')
        if unknown_path:
            reasons.append('unknown write scope')
        if unknown_effects:
            reasons.append('unknown effect scope')
        for attempt, held_effects, unknown in holds:
            if unknown or unknown_effects or effects & held_effects:
                reasons.append(f'unresolved external effect hold: {attempt}')
        for other in active:
            if other is not ticket:
                for reason in _conflict(ticket, other):
                    reasons.append(f"active {other[0]['id']}: {reason}")
        if reasons:
            held[identifier] = reasons
        else:
            eligible.append(identifier)
    return result({'limit': limit, 'active': [t[0]['id'] for t in active], 'available_slots': available,
                   'eligible': eligible, 'held': held, 'conflicts': conflicts,
                   **({'resumed': resumed} if resumed else {})}, judgment_required=judgments)


def check(args):
    report = inspect(args)
    data = report['data']
    selected = args.ticket
    violations = []
    if len(selected) != len(set(selected)):
        violations.append({'code': 'duplicate_selection', 'message': 'Ticket IDs must be distinct'})
    if len(selected) > data['available_slots']:
        violations.append({'code': 'capacity_exceeded', 'message': 'Selected tickets exceed available slots'})
    for identifier in dict.fromkeys(selected):
        if identifier not in data['eligible']:
            reasons = data['held'].get(identifier, ['ticket is not in the manifest'])
            violations.append({'code': 'ticket_not_eligible', 'message': f"{identifier}: {'; '.join(reasons)}"})
    chosen = set(selected)
    for conflict in data['conflicts']:
        if set(conflict['tickets']) <= chosen:
            violations.append({'code': 'ticket_conflict', 'message': f"{', '.join(conflict['tickets'])}: {'; '.join(conflict['reasons'])}"})
    data['selected'] = selected
    return result(data, judgment_required=report['judgment_required'], violations=violations)


def register(parser):
    actions = parser.add_subparsers(required=True)
    actions.add_parser('acquire').set_defaults(handler=acquire)
    actions.add_parser('release').set_defaults(handler=release)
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
