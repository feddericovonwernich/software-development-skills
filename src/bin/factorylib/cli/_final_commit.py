"""Git observations of the final commit a closure binds: approved test bytes and HEAD's committed state.

Closure asks TicketDelivery's `final_commit` (ADR-026); this module only observes. A file state is
`(mode, sha256)`, or None for an absent path.
"""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

from ..delivery.ticket import approved_test_decisions, approved_tests, closure_failure, final_commit


def git(root, *args, env=None, check=True):
    """Git's output bytes, or the exit status when not checked; a failed checked call refuses the closure."""
    try:
        proc = subprocess.run(['git', '--no-optional-locks', '--literal-pathspecs', *args], cwd=root,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
                              env=None if env is None else {**os.environ, **env})
    except (OSError, subprocess.SubprocessError):
        raise closure_failure('Cannot verify delivery checkout revision or scoped content') from None
    if not check:
        return proc.returncode
    if proc.returncode:
        raise closure_failure('Cannot verify delivery checkout revision or scoped content')
    return proc.stdout


def _blob(root, mode, kind, oid):
    if kind != 'blob':
        raise closure_failure('Checkpoint path is not a blob')
    return mode, hashlib.sha256(git(root, 'cat-file', 'blob', oid)).hexdigest()


def committed(root, revision, name):
    """The state of one path in a commit."""
    tree = git(root, 'ls-tree', '-z', revision, '--', name)
    if not tree:
        return None
    mode, kind, oid = tree.split(b'\t', 1)[0].decode().split()
    return _blob(root, mode, kind, oid)


def _names(output):
    return [item.decode() for item in output.split(b'\0') if item]


def _patched(root, patch, base):
    """The state of each path the approved test patch changes, applied to the revision it was approved on."""
    with tempfile.TemporaryDirectory() as folder:
        env = {'GIT_INDEX_FILE': str(Path(folder) / 'index')}
        git(root, 'read-tree', base, env=env)
        if git(root, 'apply', '--cached', '--', str(patch), env=env, check=False):
            raise closure_failure(f'Cannot apply the approved tests {patch.name} to {base}')
        states = {}
        for name in _names(git(root, 'diff-index', '--cached', '-z', '--name-only', '--no-renames', base, env=env)):
            entry = git(root, 'ls-files', '-s', '-z', '--', name, env=env)
            if entry:
                mode, oid, _ = entry.split(b'\t', 1)[0].decode().split()
                states[name] = _blob(root, mode, 'blob', oid)
            else:
                states[name] = None
    return states


def _retained(root, path, sha256, revisions):
    """The paths whose committed blob is a retained approved test file, in the revisions it was approved on."""
    oid = git(root, 'hash-object', '--no-filters', '--', str(path)).decode().strip()
    states = {}
    for revision in revisions:
        for entry in _names(git(root, 'ls-tree', '-rz', revision)):
            description, name = entry.split('\t', 1)
            mode, kind, found = description.split()
            if kind == 'blob' and found == oid:
                states[name] = mode, sha256
    return states


def approved_state(root, delivery, inputs):
    """The state of each path one approved test decision approves.

    A snapshot maps its paths; a test patch is applied to the revision the tests were approved on; an
    older retained test file names the paths that hold its bytes there, as dispatch protection does.
    """
    artifacts = {item['path']: item['sha256'] for item in inputs['artifact']}
    if 'snapshot' in inputs:
        return {name: None if entry is None else (entry['mode'], artifacts[entry['artifact']])
                for name, entry in inputs['snapshot'].items()}
    technical = inputs.get('technical_artifact')
    if not technical:
        return {}
    path = Path(delivery) / technical
    base = inputs.get('revision') or inputs.get('baseline_revision')
    revisions = sorted({r for r in (inputs.get('revision'), inputs.get('baseline_revision')) if r and len(r) == 40})
    if not base or git(root, 'apply', '--numstat', '--', str(path), check=False):
        return _retained(root, path, artifacts[technical], revisions)
    return _patched(root, path, base)


def require_final_commit(root, delivery, current, reviewed, revision, head):
    """Refuse a final commit that is neither the reviewed revision nor a test checkpoint over it (ADR-026)."""
    approved = approved_tests(approved_state(root, delivery, inputs) for _, inputs in approved_test_decisions(current))
    return final_commit(
        reviewed=reviewed, revision=revision, head=head, approved=approved,
        clean=lambda: git(root, 'diff', '--quiet', 'HEAD', '--', check=False) == 0,
        descends=lambda: git(root, 'merge-base', '--is-ancestor', reviewed, head, check=False) == 0,
        changed=lambda: {name: committed(root, head, name) for name in
                         _names(git(root, 'diff-tree', '-r', '-z', '--name-only', '--no-renames', reviewed, head))},
        committed=lambda names: {name: committed(root, head, name) for name in names})
