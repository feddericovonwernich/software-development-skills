"""Observe scoped worktree changes without treating them as approval."""

import hashlib
from io import BytesIO
import os
from pathlib import Path, PurePosixPath
import re
import stat

from ..core import Failure, load_note
from ..integrations.git import git, in_scope, paths


_NOISE = ('.git', '.sdlc', '.software-factory', '.omp', '.agents')
_DISPOSITIONS = ('COMPLETE', 'PARTIAL', 'IMPEDIMENT', 'NO_PROGRESS')
_SAFE_STOPS = ('access', 'authorization', 'uncertain_effects', 'conflicting_requirements')
_CATEGORIES = ('missing_input', 'invalid_input', 'environment', 'dependency',
               *_SAFE_STOPS, 'capability', 'unknown', 'missing_deliverable')
_IMPEDIMENT_FIELDS = ('category', 'operation', 'observation', 'impact', 'resolution')
_HANDOFFS = ('dependency_repair', 'resource_limit', 'authorized_pause')
# A conservative churn check, not a substitute for reviewing the changed behavior.
_C_STYLE = ('.c', '.cc', '.cpp', '.h', '.hpp', '.js', '.jsx', '.mjs', '.ts', '.tsx', '.java', '.go', '.rs')
_C_TRIVIA = re.compile(rb'''("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)'''
                       rb'''|(?<!\S)//.*|/\*.*?\*/|\s+''')
_EMPTY = hashlib.sha256(b'').hexdigest()


def implementation(fields):
    return fields['role'] in ('author', 'fixer') and fields['gate'] in ('code', 'final')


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
    from ..handoffs.handoff import retained_inputs

    protected = {}
    refs = dict(fields.get('approved_inputs') or {})
    if fields.get('approved_tests'):
        tests = fields['approved_tests']
        refs[tests['path']] = tests
    if not refs:
        return protected
    from .._layout import layout
    delivery = Path(layout('open', fields['record'], '--worktree', root)['delivery_root'])
    for link, ref in refs.items():
        path = Path(link)
        if not path.is_relative_to(delivery) or path.resolve() != path:
            raise Failure('invalid_progress', 'Unsafe approved input link')
        decision, _ = load_note(path)
        if ref['binding'] != decision.get('binding'):
            raise Failure('invalid_progress', 'Approved input binding changed')
        verdicts = {item.get('outcome_sha256'): item['outcome'] for item in decision['assignments']}
        for digest in ref['verdicts']:
            if digest not in verdicts:
                raise Failure('invalid_progress', 'Approved input verdict disappeared')
            layout('verify', delivery, verdicts[digest], digest)
        inputs = retained_inputs(decision, delivery)['inputs']
        if not capture:
            continue
        artifacts = {item['path']: item['sha256'] for item in inputs['artifact']}
        if 'snapshot' in inputs:
            for name, entry in inputs['snapshot'].items():
                protected[name] = None if entry is None else {
                    'mode': entry['mode'], 'sha256': artifacts[entry['artifact']],
                }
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
            patch = git(root, 'apply', '--numstat', '-z', '--', str(technical), check=False)
            if patch.returncode == 0:
                for item in paths(patch.stdout):
                    _, _, name = item.split('\t', 2)
                    relative = PurePosixPath(name)
                    if relative.parts and not relative.is_absolute() and '..' not in relative.parts and _product(name):
                        protected[name] = _file(root, name)[0]
    return protected


def baseline(root, metadata, writes):
    """Pin checkout state before dispatch; empty writes means Git-visible paths."""
    from ..handoffs.handoff import _REVIEWERS
    if metadata['role'] in _REVIEWERS:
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
            if name in dirty:
                unchanged = after == dirty[name]
            elif previous:
                unchanged = oid == previous
            else:
                unchanged = after is None
            if unchanged:
                continue
            if not scoped:
                progress['outside_scope'].append(name)
            elif name not in publication_inputs:
                progress['changed_paths'][name] = after
                if fingerprints is not None:
                    before = base['fingerprints'].get(name)
                    if previous and name not in dirty:
                        from ..review.closure import _git
                        blob = _git(root, 'cat-file', 'blob', previous[1])
                        before = (hashlib.sha256(blob).hexdigest() if previous[0] == '120000'
                                  else _fingerprint(name, BytesIO(blob)))
                    progress['fingerprints'][name] = {'before': before, 'after': fingerprints.get(name)}
        inputs['changed_paths'] = [name for name in sorted(protected) if _file(root, name)[0] != protected[name]]
    except (Failure, OSError, UnicodeError):
        progress['error'] = 'observation_failed'
    return progress


def _impediment(fields):
    if 'impediment' not in fields:
        return None
    value = fields['impediment']
    if (not isinstance(value, dict) or value.keys() != set(_IMPEDIMENT_FIELDS)
            or any(not isinstance(text, str) or not text.strip() for text in value.values())
            or value['category'] not in _CATEGORIES):
        raise Failure('invalid_impediment', 'Supply a valid category, operation, observation, impact and resolution')
    return {key: value[key].strip() for key in _IMPEDIMENT_FIELDS}


def _substantiated(impediment, evidence):
    if not impediment:
        return False
    category = impediment['category']
    return category in _SAFE_STOPS or bool(evidence and category not in ('unknown', 'missing_deliverable'))


def _incomplete(progress):
    inputs = progress['protected_inputs']
    return (progress.get('error') or progress['outside_scope'] or inputs['changed_paths']
            or not inputs['retained_intact'])


def _stale_proof(dispatch, evidence):
    excluded = dispatch.get('fresh_after_repair')
    return excluded is not None and not any(e.get('sha256') not in excluded for e in evidence)


def _needs_change(dispatch, evidence):
    if not implementation(dispatch):
        return False
    recheck = dispatch.get('recheck')
    if not recheck:
        return True
    # Old dispatches kept the exclusion set on the recheck itself.
    excluded = recheck.get('exclude', dispatch.get('fresh_after_repair', ()))
    return not any(e.get('sha256') not in excluded for e in evidence)


def _require_eligible(tree, dispatch, fields, disposition, impediment, progress, evidence, sources):
    from ..handoffs._publication import execution_proof

    def reject(reason):
        raise Failure('continuation_required', 'Continue the current assignment. ' + reason)

    if disposition == 'IMPEDIMENT':
        if not _substantiated(impediment, evidence):
            reject('Describe a concrete impediment and retain diagnostics, or report an explicit unsuccessful attempt.')
        if impediment['category'] in _SAFE_STOPS:
            return
    if disposition == 'NO_PROGRESS' and 'disposition' not in fields:
        reject('Report NO_PROGRESS explicitly with diagnostic evidence.')
    if disposition == 'PARTIAL':
        handoff = fields.get('handoff')
        if (not isinstance(handoff, dict) or handoff.keys() != {'category', 'reason'}
                or handoff['category'] not in _HANDOFFS or not isinstance(handoff['reason'], str)
                or len(handoff['reason'].split()) < 2):
            reject('PARTIAL requires a concrete handoff: dependency_repair, resource_limit or authorized_pause.')
    advance = disposition in ('COMPLETE', 'PARTIAL')
    if advance:
        if _incomplete(progress):
            reject('Restore approved inputs and resolve changes outside the checkpoint scope.')
        if disposition == 'PARTIAL' or not dispatch.get('recheck') or progress['changed_paths']:
            excluded = dispatch.get('milestone_exclude', {})
            if not any(pair['before'] != pair['after'] and pair['after'] not in excluded.get(name, ())
                       for name, pair in progress['fingerprints'].items()):
                reject('Make a substantive scoped product change, not a cosmetic edit or reversion.')
    proof = execution_proof(tree, dispatch, evidence, progress, sources, fresh=advance)
    if not proof:
        reject('Retain fresh execution output in scratch_dir, separate from source and outcome text.' if advance
               else 'Retain diagnostic evidence in scratch_dir, separate from source and outcome text.')
    progress['execution_proof'] = proof


def publish_fields(tree, dispatch, fields, sources=()):
    status = fields.get('status')
    impediment = _impediment(fields)
    disposition = fields.get('disposition', 'COMPLETE' if status == 'COMPLETE' else
                             'IMPEDIMENT' if impediment else 'NO_PROGRESS')
    if disposition not in _DISPOSITIONS or status != ('COMPLETE' if disposition == 'COMPLETE' else 'BLOCKED'):
        raise Failure('invalid_outcome', 'Status and assignment disposition conflict')
    if impediment and disposition != 'IMPEDIMENT':
        raise Failure('invalid_impediment', 'Report impediments with the IMPEDIMENT disposition')
    if 'handoff' in fields and disposition != 'PARTIAL':
        raise Failure('invalid_outcome', 'Handoff is only valid for PARTIAL')
    evidence = fields.get('evidence', [])
    if not isinstance(evidence, list):
        raise Failure('invalid_evidence', 'Evidence must be a list of retained references')
    refs = [item for item in evidence if isinstance(item, dict) and isinstance(item.get('path'), str)]
    from ..handoffs._publication import worktree_input
    publication_inputs = {name for ref in refs
                          if (name := worktree_input(ref, authored_only=True))}
    if not dispatch.get('persistence'):
        # Capturing an explicit deliverable alongside a separate result must not
        # hide a measured change. Broad scopes and authored inputs stay excluded.
        writes = dispatch.get('progress_baseline', {}).get('writes', ()) if implementation(dispatch) else ()
        results = {ref['sha256'] for ref in refs if ref.get('sha256') and not worktree_input(ref)}
        for ref in refs:
            name = worktree_input(ref)
            if name and (name not in writes or not results or results == {ref.get('sha256')}):
                publication_inputs.add(name)
    for source in sources:
        path = Path(source).resolve()
        if path.is_relative_to(tree):
            name = path.relative_to(tree).as_posix()
            if _product(name):
                publication_inputs.add(name)
    progress = observe(tree, dispatch, refs, sorted(publication_inputs))
    changed = bool(progress['changed_paths'])
    if disposition == 'COMPLETE' and progress['outside_scope']:
        raise Failure('outside_scope', 'Completion cannot include changes outside the assigned write scope')
    if dispatch.get('persistence'):
        _require_eligible(tree, dispatch, fields, disposition, impediment, progress, evidence, sources)
    else:
        requires_change = _needs_change(dispatch, refs)
        if disposition == 'IMPEDIMENT' and not _substantiated(impediment, evidence):
            disposition = 'NO_PROGRESS'
        elif disposition == 'COMPLETE' and (_stale_proof(dispatch, refs) or requires_change and not changed or
                                           'progress_baseline' in dispatch and _incomplete(progress)):
            disposition = 'PARTIAL' if changed else 'NO_PROGRESS'
        elif disposition == 'PARTIAL' and not (changed or evidence and not requires_change):
            disposition = 'NO_PROGRESS'
    fields.update(disposition=disposition, status='COMPLETE' if disposition == 'COMPLETE' else 'BLOCKED',
                  progress=progress)
    if impediment:
        fields['impediment'] = impediment


def validate(tree, dispatch, outcome, accepted):
    disposition = outcome.get('disposition')
    if disposition is None and 'progress_baseline' not in dispatch:
        return  # Historical originals predate progress capture; retain their existing gates.
    if disposition not in _DISPOSITIONS or outcome['status'] != ('COMPLETE' if disposition == 'COMPLETE' else 'BLOCKED'):
        raise Failure('invalid_outcome', 'Status and assignment disposition conflict')
    if disposition == 'IMPEDIMENT' and not _substantiated(_impediment(outcome), outcome.get('evidence')):
        raise Failure('invalid_impediment', 'Impediment is not substantiated')
    if disposition != 'COMPLETE' and not (dispatch.get('persistence') and disposition == 'PARTIAL'):
        return
    if 'progress_baseline' not in dispatch:
        if implementation(dispatch):
            raise Failure('invalid_progress', 'Implementation has no dispatch baseline')
        return
    progress = outcome.get('progress', {})
    if (_incomplete(progress) or _stale_proof(dispatch, outcome['evidence'])
            or _needs_change(dispatch, outcome['evidence']) and not progress['changed_paths']):
        raise Failure('invalid_progress', 'Completion lacks clean scoped progress')
    if not accepted:
        current = observe(tree, dispatch, outcome['evidence'], progress['publication_inputs'])
        if _incomplete(current) or progress['changed_paths'] != current['changed_paths']:
            raise Failure('progress_mismatch', 'Worktree progress changed since submission')
