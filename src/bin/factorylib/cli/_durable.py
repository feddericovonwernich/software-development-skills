"""Private, append-only observations. Never a replacement for a live delivery pin."""

import hashlib
import json
import os
from pathlib import Path
import stat

from ..core import Failure, component
from ..delivery.ticket import (
    COORDINATION_SCHEMA as _SCHEMA, check_coordination_event, check_coordination_names, parse_coordination_event,
)
from ..runtime import git
from .round import locked


NO_CHECKOUT = {'store': 'missing'}  # No factory keeps records there, unlike a store that is there and unsafe.


def _private(path, create):
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    try:
        info = path.lstat()
    except FileNotFoundError:
        if not create:
            return path
        raise
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise Failure('unsafe_store', f'Expected a private factory directory: {path}')
    return path


def store(root, *, create=True):
    """The planning repository owns the archive, not a particular linked checkout."""
    root = Path(root)
    if any(os.environ.get(key) for key in ('GIT_DIR', 'GIT_COMMON_DIR', 'GIT_WORK_TREE')):
        raise Failure('unsafe_store', 'Resolve factory storage without Git directory overrides', NO_CHECKOUT)
    repo = git(root, 'rev-parse', '--path-format=absolute', '--show-toplevel', '--git-common-dir', check=False)
    if repo.returncode and not create and not os.path.lexists(root / '.git'):
        return None
    paths = repo.stdout.splitlines()
    if (repo.returncode or len(paths) != 2 or paths[0] != str(root) or root.resolve() != root
            or (root / '.git').is_symlink()):
        raise Failure('unsafe_store', 'Expected the planning Git checkout root', NO_CHECKOUT)
    common = Path(paths[1])
    if not common.is_dir() or common.resolve() != common:
        raise Failure('unsafe_store', 'Unsafe Git common directory')
    return _private(_private(common / 'software-factory', create) / 'v1', create)


def _directory(root, run, create):
    if len(component(run)) > 96:
        raise Failure('invalid_component', 'Invalid run ID')
    base = store(root, create=create)
    if base is None:
        raise Failure('archive_missing', 'Expected a planning Git checkout')
    directory = _private(_private(base / 'archive', create) / run, create)
    _private(directory / 'objects', create)
    return directory


def _read(path, *, private=False):
    if path.is_symlink() or path.resolve() != path:
        raise Failure('unsafe_archive', f'Noncanonical coordination path: {path}')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as source:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or private and (info.st_uid != os.geteuid() or info.st_mode & 0o077)):
            raise Failure('unsafe_archive', f'Unsafe coordination record: {path}')
        raw = source.read()
        if os.fstat(fd).st_ctime_ns != info.st_ctime_ns or not os.path.samestat(info, path.lstat()):
            raise Failure('archive_conflict', f'Coordination record changed during capture: {path}')
        return raw


def _publish(path, raw):
    # Like journal init, an interrupted write can never leave a partial named record.
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open('.', os.O_TMPFILE | os.O_WRONLY, 0o400, dir_fd=directory)
        with os.fdopen(fd, 'wb') as output:
            output.write(raw)
            output.flush()
            os.fsync(fd)
            os.link(f'/proc/self/fd/{fd}', path.name, dst_dir_fd=directory, follow_symlinks=True)
            os.fsync(directory)
    finally:
        os.close(directory)


def _events(directory):
    return check_coordination_names(sorted(name for name in os.listdir(directory) if name != 'objects'))


def _event(directory, name):
    raw = _read(directory / name, private=True)
    if hashlib.sha256(raw).hexdigest() != name[9:-5]:
        raise Failure('invalid_archive', 'Coordination event digest mismatch')
    try:
        event = parse_coordination_event(raw)
    except (ValueError, RecursionError):
        raise Failure('invalid_archive', 'Invalid coordination history') from None
    return check_coordination_event(event, directory.name)


def history(root, run):
    directory = _directory(root, run, False)
    if not directory.is_dir():
        raise Failure('archive_missing', 'No retained coordination history for this run')
    records = []
    verified = set()
    with locked(directory):
        for name in _events(directory):
            event = _event(directory, name)
            if records and records[0]['planning_root'] != event['planning_root']:
                raise Failure('invalid_archive', 'Conflicting planning checkouts in coordination history')
            for item in event['files']:
                digest = item['sha256']
                saved = directory / 'objects' / digest
                if digest not in verified and hashlib.sha256(_read(saved, private=True)).hexdigest() != digest:
                    raise Failure('invalid_archive', 'Retained coordination bytes changed')
                verified.add(digest)
                item['saved'] = str(saved)
            # Authorization text and original contents stay in private files, not CLI logs.
            records.append(dict(action=event['action'], planning_root=event['planning_root'],
                                manifest=str(directory / name), files=event['files']))
        if verified != set(os.listdir(directory / 'objects')):
            raise Failure('invalid_archive', 'Unlinked coordination bytes; reconcile an interrupted capture')
    if not records:
        raise Failure('archive_missing', 'No complete coordination events; reconcile the originals')
    return dict(schema=_SCHEMA, run=run, archive=str(directory), records=records, historical_only=True)


def transitioned_ticket(root, run, ticket, path, to='In Progress'):
    """The ticket bytes this run's latest archived start of the ticket (a transition to In Progress) retained.

    None when the run has no history or no such event; the history's own integrity failures propagate.
    """
    try:
        directory = _directory(root, run, False)
    except Failure as exc:
        if exc.code in ('archive_missing', 'invalid_component'):
            return None
        raise
    if not directory.is_dir():
        return None
    with locked(directory):
        for name in reversed(_events(directory)):
            event = _event(directory, name)
            moved = event.get('transition')
            if (event['action'] != 'ticket transition' or not isinstance(moved, dict)
                    or moved.get('id') != ticket or moved.get('to') != to):
                continue
            for item in event['files']:
                if item['path'] == str(path):
                    raw = _read(directory / 'objects' / item['sha256'], private=True)
                    if hashlib.sha256(raw).hexdigest() != item['sha256']:
                        raise Failure('invalid_archive', 'Retained coordination bytes changed')
                    return raw
    return None


def _tail(directory, root):
    names = _events(directory)
    prior = _event(directory, names[-1]) if names else None
    if prior and prior['planning_root'] != str(root):
        raise Failure('archive_conflict', 'Run ID already belongs to another planning checkout')
    return len(names), prior


def check_schedule(args):
    from . import schedule
    run = os.environ.get('SOFTWARE_FACTORY_RUN_ID')
    if run and args.handler in (schedule.acquire, schedule.release):
        # Do not consume or release ownership if its durable location is already unsafe.
        directory = _directory(args.root, run, False)
        if directory.exists():
            with locked(directory):
                _tail(directory, args.root)


def _append(root, run, action, files, **details):
    directory = _directory(root, run, True)
    with locked(directory):
        count, prior = _tail(directory, root)
        items = []
        for original, expected in files.items():
            path = Path(original).absolute()
            raw = _read(path)
            digest = hashlib.sha256(raw).hexdigest()
            if expected and digest != expected:
                raise Failure('archive_conflict', f'Coordination original changed: {path}')
            saved = directory / 'objects' / digest
            if not os.path.lexists(saved):
                _publish(saved, raw)
            elif _read(saved, private=True) != raw:
                raise Failure('invalid_archive', 'Retained coordination bytes changed')
            items.append(dict(path=str(path), sha256=digest))
        event = dict(schema=_SCHEMA, run=run, planning_root=str(root), action=action, files=items, **details)
        if event != prior:
            raw = json.dumps(event, sort_keys=True).encode()
            _publish(directory / f'{count+1:08}-{hashlib.sha256(raw).hexdigest()}.json', raw)


def _managed(index, run, ticket=None):
    from .journal import _open
    if index.resolve() != index:
        raise Failure('unsafe_archive', 'Unsafe planning journal')
    journal = _open(index, {'run': run}, allow_legacy=True)
    return journal is not None and (ticket is None or ticket in journal[2])


def capture_pin(links):
    index = Path(links['factory_run'])
    if _managed(index, links['run']):
        _append(index.parents[4], links['run'], 'layout pin', {links['record']: None})


def capture(args, data):
    """Capture published coordination originals only; never walk scratch or delivery trees."""
    if args.domain not in ('schedule', 'journal', 'assignment', 'question', 'ticket', 'run', 'hold'):
        return
    from . import assignment, _ticket_dispatches, _ticket_inspection, _ticket_submission
    from . import _intake_pin, run, schedule
    from . import hold
    from . import question, ticket
    from ._blocked import block_ticket
    from ._blocked_status import reconcile_blocked
    from .._layout import RUNS, layout

    handler = args.handler
    files = {}
    details = {}
    action = handler.__name__.strip('_').replace('_', '-')
    if handler in (schedule.acquire, schedule.release):
        index = Path(data['factory_run'])
        if handler is schedule.acquire:
            files[index.parent / 'owner.lock/owner.json'] = None
        details['pane'] = data['pane']
    elif args.domain == 'journal' and args.action in ('init', 'pin', 'accept'):
        action = args.action
        index = Path(data['factory_run']) if 'factory_run' in data else Path(data['delivery_record']).parents[1] / 'factory-run.md'
        files[index] = None
        if action != 'init':
            files[data['dispatch']] = data['dispatch_sha256']
        if action == 'accept':
            files[data['outcome']] = data['outcome_sha256']
            files[data['dispatch'] + '.launch.json'] = None
    elif handler in (assignment.prepare_ticket, assignment._prepare_replacement):
        index = Path(data['factory_run'])
        files[data['dispatch']] = data['sha256']
        files[args.manifest] = None
    elif handler in (_ticket_inspection.inspect_ticket, assignment.reserve_ticket) and args.launch:
        index = Path(data['factory_run'])
        claim = data['dispatch'] + '.launch.json'
        if not os.path.lexists(claim):
            return
        expected = {key: data[key] for key in ('dispatch', 'record', 'outcome', 'attempt', 'assignment')}
        expected.update(name=data['orchestrator'], dispatch_sha256=data['sha256'])
        if _ticket_dispatches._launch(data['dispatch'], expected) != (True, False):
            raise Failure('launch_claim_invalid', 'Reconcile the original ticket launch claim')
        action = 'launch-claim'
        files[claim] = None
    elif handler in (question.create, question.answer, question.bind_answer):
        index = Path(args.record).absolute().parents[1] / 'factory-run.md' if handler is question.bind_answer else Path(args.factory_run).absolute()
        key = {question.create: 'question', question.answer: 'answer', question.bind_answer: 'dispatch'}[handler]
        files[data[key]] = data['file_sha256']
    elif handler is ticket.transition:
        run_id = os.environ.get('SOFTWARE_FACTORY_RUN_ID')
        record = os.environ.get('SOFTWARE_FACTORY_DELIVERY_RECORD')
        if (not run_id or record and Path(record).name != 'delivery.json'
                or os.environ.get('SOFTWARE_FACTORY_COMPONENT') not in ('factory_orchestrator', 'ticket_orchestrator')):
            return
        index = args.root / RUNS / component(run_id) / 'factory/factory-run.md'
        if not index.exists():
            return
        files[data['path']] = None
        details['transition'] = dict(data, authorized=args.authorize, preflight=args.preflight)
    elif handler is reconcile_blocked:
        # The coordinator's repair keeps the originals it reconciled beside the ticket it changed (ADR-036).
        index = Path(data['record']).parent.parent / 'factory-run.md'
        files[data['path']] = None
        files[data['outcome']] = data['outcome_sha256']
        files[data['report']] = data['report_sha256']
        details['transition'] = dict(data, authorized=args.authorize)
    elif handler in (run.init, run.handover, run.append_brief, run.set_route, _intake_pin.pin, block_ticket,
                     _ticket_submission._submit_ticket, hold.record, hold.resolve):
        if handler is not run.init and Path(args.record).name == 'layout.json':
            return
        opened = data if handler is run.init else layout('open', Path(args.record).absolute())
        if not opened['factory_run']:
            return
        index = Path(opened['factory_run'])
        if handler in (hold.record, hold.resolve):
            directory = Path(opened['delivery_root']) / 'holds'
            with hold._lock(directory):
                events = hold._events(directory)
                event = next((e for e in reversed(events)
                              if e['attempt'] == args.attempt and e['action'] == action), None)
                if event is None:
                    raise Failure('archive_conflict', 'Effect hold event disappeared')
                files[directory / f"event-{event['sequence']:06}.md"] = None
        elif handler in (block_ticket, _ticket_submission._submit_ticket):
            files[data['outcome']] = data['outcome_sha256']
            files[data['dispatch'] + '.launch.json'] = data['claim_sha256']
        else:
            files[opened['ticket_run']] = None
            if handler is run.init and (ticket_path := opened['access']['planning']['writes']['ticket']):
                files[ticket_path] = None
            if handler in (run.init, run.handover):
                dispatch = opened['access']['dispatch'] if handler is run.init else data['dispatch']
                if os.path.lexists(dispatch + '.launch.json'):
                    files[dispatch + '.launch.json'] = None
    else:
        return
    run_id = index.parent.parent.name
    if args.domain not in ('journal', 'schedule') and not _managed(index, run_id, getattr(args, 'id', None)):
        return
    _append(index.parents[4], run_id, f'{args.domain} {action}', files, **details)
