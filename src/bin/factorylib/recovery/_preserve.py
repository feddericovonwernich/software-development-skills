"""Inspect a surviving delivery without reopening or reconstructing its lost pin."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile

from ..core import Failure, component
from ..delivery.ticket import read_brief
from ..integrations.git import git, paths
from . import hold


_RUNS = Path('.sdlc/orchestrations')


@contextmanager
def _checked():
    try:
        yield
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        raise Failure('recovery_unsafe', f'Cannot verify orphaned delivery: {exc}') from exc


def _canonical(value):
    path = Path(value)
    if (not path.is_absolute() or str(path) != str(value) or path.resolve() != path or
            any(ord(c) < 32 or ord(c) == 127 for c in str(path))):
        raise Failure('unsafe_path', f'Expected a canonical absolute path: {value}')
    return path


def _regular(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise Failure('unsafe_path', f'Expected an original regular file: {path}')
    return stat.S_IMODE(info.st_mode)


def _identity(delivery, run, ticket):
    brief = _canonical(delivery / 'ticket-run.md')
    _regular(brief)
    raw = brief.read_bytes()
    modern = raw.startswith(b'---')
    if modern:
        fields, body = read_brief(brief, raw=raw)
        locator = fields.get('record')
        if fields.get('run') != run or fields.get('ticket') != ticket or not isinstance(locator, str):
            raise Failure('recovery_identity', 'Brief does not identify this ticket and run')
    else:
        body = raw.decode()
        locator = body.partition('\nLocator: ')[2].partition('\n')[0]
    record = _canonical(locator)
    if len(record.parents) < 6 or record.parts[-6:] != (*_RUNS.parts, run, 'factory', ticket, 'delivery.json'):
        raise Failure('recovery_identity', 'Brief does not identify a planning-side factory locator')
    planning = record.parents[5]
    factory = record.parents[1] / 'factory-run.md'
    if modern:
        header = (f'# Ticket Run\n\n- Run ID: `{run}`\n- Ticket ID: `{ticket}`\n- Layout: `round-first-v1`\n'
                  f'- Delivery root: `{delivery}`\n- Record: `{record}`\n- Factory index: `{factory}`\n')
    else:
        header = (f'# Ticket Run\n\nRun: {run}; Ticket: {ticket}; layout: round-first-v1.\n'
                  f'Delivery root: {delivery}\nLocator: {record}\nFactory: {factory}\n')
    if not body.startswith(header):
        raise Failure('recovery_identity', 'Brief header conflicts with the delivery or planning identity')
    reservation = delivery / 'factory-record'
    if modern or os.path.lexists(reservation):
        _regular(reservation)
        if reservation.read_bytes() != f'{record}\n'.encode():
            raise Failure('recovery_identity', 'Worktree reservation conflicts with the brief')
    try:
        planning.lstat()
    except FileNotFoundError:
        return str(planning), locator, hashlib.sha256(raw).hexdigest()
    raise Failure('recovery_not_orphaned', 'Historical planning checkout still exists; reconcile its originals')


def _common(root):
    top, common = git(root, 'rev-parse', '--path-format=absolute', '--show-toplevel', '--git-common-dir').stdout.splitlines()
    if top != str(root):
        raise Failure('recovery_identity', 'Expected a Git checkout root')
    return _canonical(common)


def inspect_source(root, worktree, run, ticket):
    with _checked():
        root = _canonical(root)
        if root == _canonical(worktree):
            raise Failure('recovery_identity', 'Delivery must be distinct from the planning checkout')
        return _inspect(_common(root), worktree, run, ticket)


def observed_holds(delivery):
    directory = delivery / 'holds'
    if not os.path.lexists(directory):
        return [], []
    with hold._lock(directory):
        events = hold._events(directory)
        hashes = [hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(directory.iterdir())]
        return hold._projection(events, delivery), hashes


def _inspect(common, worktree, run, ticket):
    worktree = _canonical(worktree)
    delivery = _canonical(worktree / _RUNS / component(run))
    component(ticket)
    _regular(worktree / '.git')
    gitdir = _canonical(git(worktree, 'rev-parse', '--absolute-git-dir').stdout.rstrip('\n'))
    _regular(gitdir / 'gitdir')
    backref = gitdir / (gitdir / 'gitdir').read_text().rstrip('\n')
    if (_common(worktree) != common or gitdir.parent != common / 'worktrees' or
            backref.absolute().resolve() != worktree / '.git'):
        raise Failure('recovery_identity', 'Expected a registered linked delivery worktree of the planning repository')
    planning, record, digest = _identity(delivery, run, ticket)
    try:
        holds, hashes = observed_holds(delivery)
    except (Failure, OSError, ValueError, TypeError) as exc:
        holds, hashes = [{'state': 'unknown', 'error': str(exc)}], []
    status = git(worktree, 'status', '--porcelain=v1', '--no-renames', '-uall', '-z').stdout
    return {'worktree': str(worktree), 'git_common_dir': str(common), 'run': run, 'ticket': ticket,
            'head': git(worktree, 'rev-parse', '--verify', 'HEAD').stdout.strip(),
            'branch': git(worktree, 'symbolic-ref', '-q', 'HEAD', check=False).stdout.strip() or None,
            'planning_root': planning, 'record': record, 'brief_sha256': digest,
            'status': paths(status), 'holds': holds, **({'hold_events': hashes} if hashes else {})}


def _excluded(path):
    for part in path.parts:
        name = part.lower()
        if (name in {'.git', '.sdlc', '.software-factory', '.omp', '.agents', '.aws', '.ssh', '.npmrc', '.netrc', '.pypirc',
                     '.git-credentials', 'id_rsa', 'id_ed25519'} or
                name.startswith(('.env', 'secret', 'credential')) or
                name.endswith(('.env', '.pem', '.key', '.p12', '.pfx'))):
            return True
    return False


def _tree(root):
    # scandir propagates unreadable directories instead of silently omitting evidence.
    with os.scandir(root) as entries:
        for entry in entries:
            path = Path(entry.path)
            directory = entry.is_dir(follow_symlinks=False)
            yield path, directory
            if directory:
                yield from _tree(path)


def _capture(source, output=None):
    tree = Path(source['worktree'])
    observed = _inspect(Path(source['git_common_dir']), tree, source['run'], source['ticket'])
    if 'hold_events' not in source:
        # Earlier snapshots already bind every event via their evidence file hashes.
        observed.pop('hold_events', None)
    if observed != source:
        raise Failure('recovery_drift', 'Orphaned delivery identity, status or holds changed')
    files = {}
    directories = set()

    def mkdir(relative):
        while relative.parts and relative not in directories:
            directories.add(relative)
            if output:
                (output / relative).mkdir(parents=True, exist_ok=True)
            relative = relative.parent

    for name in ('candidate', 'index', 'evidence'):
        mkdir(Path(name))

    def retain(relative, original, mode):
        mkdir(relative.parent)
        if output:
            digest = hashlib.sha256()
            target = output / relative
            with target.open('xb') as dest:
                while chunk := original.read(65536):
                    dest.write(chunk)
                    digest.update(chunk)
            target.chmod(0o500 if mode & 0o111 else 0o400)
        else:
            digest = hashlib.file_digest(original, 'sha256')
        files[str(relative)] = {'sha256': digest.hexdigest(), 'mode': mode}

    def copy(path, relative):
        mode = _regular(_canonical(path))
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as original:
            retain(relative, original, mode)

    delivery = tree / _RUNS / source['run']
    for path, directory in _tree(delivery):
        relative = 'evidence' / path.relative_to(delivery)
        if directory:
            mkdir(relative)
        else:
            copy(path, relative)

    staged = {line[3:] for line in source['status'] if line[0] not in ' ?'}
    index = {}
    for item in paths(git(tree, 'ls-files', '--stage', '-z').stdout):
        entry, name = item.split('\t', 1)
        relative = Path(name)
        if _excluded(relative):
            continue
        mode, oid, stage = entry.split()
        if stage != '0' or mode not in ('100644', '100755'):
            raise Failure('recovery_unsafe', f'Cannot preserve an unmerged or non-regular index entry: {name}')
        index[name] = entry
        if name in staged:
            # The staged blob may differ from both HEAD and the surviving file.
            with subprocess.Popen(['git', '--no-optional-locks', 'cat-file', 'blob', oid], cwd=tree,
                                  stdout=subprocess.PIPE) as proc:
                retain('index' / relative, proc.stdout, int(mode, 8) & 0o777)
                if proc.wait():
                    raise Failure('recovery_unsafe', f'Cannot read staged blob for {name}')
    untracked = paths(git(tree, 'ls-files', '--others', '--exclude-standard', '-z').stdout)
    for name in index:
        relative = Path(name)
        path = tree / relative
        try:
            path.lstat()
        except FileNotFoundError:  # Unstaged deletion; retain the index entry only.
            continue
        copy(path, 'candidate' / relative)
    for name in untracked:
        relative = Path(name)
        if not _excluded(relative):
            copy(tree / relative, 'candidate' / relative)
    return {'version': 1, 'source': source, 'index': index, 'files': files,
            'directories': sorted(map(str, directories))}


def _manifest(data):
    return (json.dumps(data, sort_keys=True) + '\n').encode()


def _check(source, dest, snapshot):
    expected = _capture(source)
    raw = _manifest(expected)
    manifest = dest / 'manifest.json'
    if (_regular(manifest) != 0o400 or manifest.read_bytes() != raw or
            hashlib.sha256(raw).hexdigest() != snapshot):
        raise Failure('recovery_drift', 'Snapshot, source or archive manifest changed')
    files = expected['files']
    directories = set(expected['directories'])
    for path, directory in _tree(dest):
        if path == manifest:
            continue
        relative = str(path.relative_to(dest))
        if directory:
            if relative not in directories:
                raise Failure('recovery_drift', f'Unexpected archive directory: {path}')
            directories.remove(relative)
            continue
        entry = files.pop(relative, None)
        if not entry or _regular(path) != (0o500 if entry['mode'] & 0o111 else 0o400):
            raise Failure('recovery_drift', f'Unexpected archive entry or mode: {path}')
        with path.open('rb') as original:
            if hashlib.file_digest(original, 'sha256').hexdigest() != entry['sha256']:
                raise Failure('recovery_drift', f'Archived bytes changed: {path}')
    if files or directories:
        raise Failure('recovery_drift', 'Archive entries are missing')


def verify(source, dest, snapshot):
    with _checked():
        _check(source, _canonical(dest), snapshot)


def preserve(source, dest):
    from ..delivery.schedule import _publish_lock

    with _checked():
        dest = _canonical(dest)
        if dest.exists():
            # A crash may have published the whole archive but not the state transition.
            manifest = dest / 'manifest.json'
            _regular(manifest)
            snapshot = hashlib.sha256(manifest.read_bytes()).hexdigest()
            _check(source, dest, snapshot)
            return snapshot
        with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
            temporary = Path(folder)
            raw = _manifest(_capture(source, temporary))
            manifest = temporary / 'manifest.json'
            manifest.write_bytes(raw)
            manifest.chmod(0o400)
            snapshot = hashlib.sha256(raw).hexdigest()
            _check(source, temporary, snapshot)
            parent = os.open(dest.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                _publish_lock(parent, temporary.name, os.fsencode(dest.name))
            finally:
                os.close(parent)
            return snapshot
