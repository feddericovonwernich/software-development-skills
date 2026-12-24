"""Observe scoped worktree changes without treating them as approval."""

import hashlib
from io import BytesIO
import os
from pathlib import Path, PurePosixPath
import re
import stat

from ..core import Failure
from ..delivery.gate import read_round
from ..delivery.assignment import (
    approved_input_refs, approved_verdict, approved_verdicts, disposition_of, path_unchanged, progress_decision,
    publication_inputs, require_unchanged_progress, snapshot_protection, status_of, tracks_progress, validate_progress,
)
from ..delivery.assignment import in_scope
from ..runtime import git, paths


# Factory state and the native skill installs of both harnesses (ADR-027).
_NOISE = ('.git', '.sdlc', '.software-factory', '.omp', '.claude', '.agents')
# A conservative churn check, not a substitute for reviewing the changed behavior.
_C_STYLE = ('.c', '.cc', '.cpp', '.h', '.hpp', '.js', '.jsx', '.mjs', '.ts', '.tsx', '.java', '.go', '.rs')
_C_TRIVIA = re.compile(rb'''("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)'''
                       rb'''|(?<!\S)//.*|/\*.*?\*/|\s+''')
_EMPTY = hashlib.sha256(b'').hexdigest()


def _product(name):
    return not in_scope(name, _NOISE)


def _candidates(root, head, writes):
    args = ('--name-only', '-z', '--no-renames', '--no-ext-diff', '--ignore-submodules=all')
    changed = set(paths(git(root, 'diff', *args, '--').stdout))
    changed.update(paths(git(root, 'diff', '--cached', *args, '--').stdout))
    if head:
        changed.update(paths(git(root, 'diff', *args, head, '--').stdout))
    changed.update(paths(git(root, 'ls-files', '--others', '--exclude-standard', '-z').stdout))
    if writes:
        changed.update(paths(git(root, '--literal-pathspecs', 'ls-files', '--others', '--ignored',
                                 '--exclude-standard', '-z', '--', *writes).stdout))
    return {name for name in changed if _product(name)}


def _fingerprint(name, lines):
    if name.endswith(('.py', '.pyi', '.pyw')):
        import ast
        raw = b''.join(lines)
        try:
            module = ast.parse(raw)
            if not module.body:
                return None
            return hashlib.sha256(ast.dump(module).encode()).hexdigest()
        except (SyntaxError, ValueError, RecursionError):
            # A partial file can be invalid; keep its exact bytes until it parses.
            return hashlib.sha256(raw).hexdigest()
    c_style = name.endswith(_C_STYLE)
    digest = hashlib.sha256()
    for line in lines:
        if c_style:
            line = _C_TRIVIA.sub(lambda match: match[1] or b' ', line).strip()
        if line.strip():
            digest.update(line.rstrip())
            digest.update(b'\n')
    value = digest.hexdigest()
    return value if value != _EMPTY else None


def _file(root, name, git_hash=None, *, fingerprints=None):
    target = root / name
    if target.parent.resolve() != target.parent:
        return None, None  # Never read through a symlinked directory.
    try:
        info = target.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return None, None
    if stat.S_ISLNK(info.st_mode):
        link = os.fsencode(os.readlink(target))
        mode, size = '120000', len(link)
    elif stat.S_ISREG(info.st_mode):
        mode, size = ('100755' if info.st_mode & stat.S_IXUSR else '100644'), info.st_size
    elif stat.S_ISDIR(info.st_mode):
        return None, None
    else:
        raise Failure('invalid_progress', 'Cannot capture a nonregular product path')
    content = hashlib.sha256()
    oid = hashlib.new(git_hash, f'blob {size}\0'.encode()) if git_hash else None

    def update(chunk):
        content.update(chunk)
        if oid:
            oid.update(chunk)
        return chunk

    if mode == '120000':
        update(link)
        if fingerprints is not None:
            fingerprints[name] = content.hexdigest()
    else:
        fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise Failure('invalid_progress', 'Product path changed during capture')
            if fingerprints is not None:
                fingerprints[name] = _fingerprint(name, map(update, source))
            else:
                for chunk in iter(lambda: source.read(128 * 1024), b''):
                    update(chunk)
    return {'mode': mode, 'sha256': content.hexdigest()}, (mode, oid.hexdigest()) if oid else None


def _tree(root, head):
    if not head:
        return
    for entry in paths(git(root, 'ls-tree', '-rz', head).stdout):
        description, name = entry.split('\t', 1)
        mode, kind, oid = description.split()
        if kind == 'blob':
            yield name, (mode, oid)


def _approved(root, fields, *, capture=True):
    from .handoff import retained_inputs

    protected = {}
    refs = approved_input_refs(fields)
    if not refs:
        return protected
    from .._layout import layout
    delivery = Path(layout('open', fields['record'], '--worktree', root)['delivery_root'])
    for link, ref in refs.items():
        path = Path(link)
        if not path.is_relative_to(delivery) or path.resolve() != path:
            raise Failure('invalid_progress', 'Unsafe approved input link')
        decision, _ = read_round(path)
        verdicts = approved_verdicts(ref, decision)
        for digest in ref['verdicts']:
            layout('verify', delivery, approved_verdict(verdicts, digest), digest)
        inputs = retained_inputs(decision, delivery)['inputs']
        if not capture:
            continue
        artifacts = {item['path']: item['sha256'] for item in inputs['artifact']}
        if 'snapshot' in inputs:
            protected.update(snapshot_protection(inputs['snapshot'], artifacts))
        elif fields.get('approved_tests') and inputs.get('technical_artifact'):
            # Older approvals can bind a retained file or a test patch without a checkout map.
            technical = delivery / inputs['technical_artifact']
            _, oid = _file(technical.parent, technical.name, 'sha1')
            for revision in {inputs.get('revision'), inputs.get('baseline_revision')}:
                if not revision or len(revision) != 40:
                    continue
                for name, entry in _tree(root, revision):
                    if entry[1] == oid[1]:
                        protected[name] = {'mode': entry[0], 'sha256': artifacts[inputs['technical_artifact']]}
            for name in patched_paths(root, technical):
                protected[name] = _file(root, name)[0]
    return protected


def patched_paths(root, retained):
    """The product paths a retained file changes as a patch; none when it is not one."""
    patch = git(root, 'apply', '--numstat', '-z', '--', str(retained), check=False)
    names = set()
    for item in paths(patch.stdout) if patch.returncode == 0 else ():
        _, _, name = item.split('\t', 2)
        relative = PurePosixPath(name)
        if relative.parts and not relative.is_absolute() and '..' not in relative.parts and _product(name):
            names.add(name)
    return names


def baseline(root, metadata, writes):
    """Pin checkout state before dispatch; empty writes means Git-visible paths."""
    if not tracks_progress(metadata['role']):
        return
    writes = list(writes)
    for name in writes:
        path = PurePosixPath(name)
        if not path.parts or path.is_absolute() or '..' in path.parts or not _product(path.as_posix()):
            raise Failure('invalid_path', 'Expected a product path relative to the worktree')
    writes = sorted({PurePosixPath(name).as_posix() for name in writes})
    head = git(root, 'rev-parse', '--verify', 'HEAD', check=False)
    head = head.stdout.strip() if head.returncode == 0 else None
    try:
        fingerprints = {} if metadata.get('persistence') else None
        dirty = {name: _file(root, name, fingerprints=fingerprints if not writes or in_scope(name, writes) else None)[0]
                 for name in sorted(_candidates(root, head, writes))}
        metadata['progress_baseline'] = {'head': head, 'writes': writes, 'dirty': dirty,
                                         'protected': _approved(root, metadata)}
        if fingerprints is not None:
            metadata['progress_baseline']['fingerprints'] = fingerprints
    except (OSError, UnicodeError) as exc:
        raise Failure('invalid_progress', 'Cannot capture the dispatch baseline') from exc


def observe(root, dispatch, evidence, publication_inputs=()):
    base = dispatch.get('progress_baseline')
    progress = {'changed_paths': {}, 'outside_scope': [], 'publication_inputs': list(publication_inputs),
                'protected_inputs': {'changed_paths': [], 'retained_intact': True},
                'evidence': [item['path'] for item in evidence]}
    if base is None:
        return {**progress, 'error': 'missing_baseline'}
    protected = base['protected']
    inputs = progress['protected_inputs']
    try:
        _approved(root, dispatch, capture=False)
    except (Failure, OSError, UnicodeError):
        inputs['retained_intact'] = False
    head, writes, dirty = (base[key] for key in ('head', 'writes', 'dirty'))
    try:
        candidates = _candidates(root, head, writes) | dirty.keys()
        original = {name: entry for name, entry in _tree(root, head) if name in candidates}
        fingerprints = {} if dispatch.get('persistence') else None
        if fingerprints is not None:
            progress['fingerprints'] = {}
        for name in sorted(candidates - protected.keys()):
            previous = original.get(name)
            scoped = not writes or in_scope(name, writes)
            after, oid = _file(root, name, ('sha1' if len(head) == 40 else 'sha256') if previous else None,
                               fingerprints=fingerprints if scoped else None)
            if path_unchanged(name, after, oid, dirty, previous):
                continue
            if not scoped:
                progress['outside_scope'].append(name)
            elif name not in publication_inputs:
                progress['changed_paths'][name] = after
                if fingerprints is not None:
                    before = base['fingerprints'].get(name)
                    if previous and name not in dirty:
                        from .closure import _git
                        blob = _git(root, 'cat-file', 'blob', previous[1])
                        before = (hashlib.sha256(blob).hexdigest() if previous[0] == '120000'
                                  else _fingerprint(name, BytesIO(blob)))
                    progress['fingerprints'][name] = {'before': before, 'after': fingerprints.get(name)}
        inputs['changed_paths'] = [name for name in sorted(protected) if _file(root, name)[0] != protected[name]]
    except (Failure, OSError, UnicodeError):
        progress['error'] = 'observation_failed'
    return progress


def publish_fields(tree, dispatch, fields, sources=()):
    requested = disposition_of(fields)
    evidence = fields.get('evidence', [])
    if not isinstance(evidence, list):
        raise Failure('invalid_evidence', 'Evidence must be a list of retained references')
    refs = [item for item in evidence if isinstance(item, dict) and isinstance(item.get('path'), str)]
    from ._publication import worktree_input
    inputs = publication_inputs(dispatch, refs, [worktree_input(ref) for ref in refs],
                                [worktree_input(ref, authored_only=True) for ref in refs])
    for source in sources:
        path = Path(source).resolve()
        if path.is_relative_to(tree):
            name = path.relative_to(tree).as_posix()
            if _product(name):
                inputs.add(name)
    progress = observe(tree, dispatch, refs, sorted(inputs))

    def proof(fresh):
        from ._publication import execution_proof
        return execution_proof(tree, dispatch, evidence, progress, sources, fresh=fresh)

    def receipt():
        from ._observed_check import observation
        return observation(tree, dispatch)

    disposition = progress_decision(dispatch, fields, requested, progress, evidence, refs, proof, receipt)
    impediment = requested[1]
    # The observed check the decision credited travels with the outcome as retained evidence (ADR-023).
    cited = {item.get('path') for item in refs}
    attached = [ref for ref in progress.get('check_receipt', {}).get('evidence', ()) if ref['path'] not in cited]
    if attached:
        fields['evidence'] = evidence + attached
    fields.update(disposition=disposition, status=status_of(disposition), progress=progress)
    if impediment:
        fields['impediment'] = impediment


def validate(tree, dispatch, outcome, accepted):
    if not validate_progress(dispatch, outcome) or accepted:
        return
    progress = outcome['progress']
    current = observe(tree, dispatch, outcome['evidence'], progress['publication_inputs'])
    require_unchanged_progress(progress, current)
