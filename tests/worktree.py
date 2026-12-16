"""The source checkout as a commit, including uncommitted and untracked work.

Fixtures that install the factory take an immutable revision, as the installer
and updater require. Installing `HEAD` would silently test the last commit
instead of the files being changed. `revision()` records the working tree (minus
ignored files) as a commit object whose parent is HEAD, without touching the
index, the branch or any ref. The object is unreferenced, so `git gc` prunes it.
"""
import functools
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
# A fixed identity and date make the same working tree produce the same commit.
_IDENTITY = {
    'GIT_AUTHOR_NAME': 'factory tests', 'GIT_AUTHOR_EMAIL': 'tests@localhost.invalid',
    'GIT_COMMITTER_NAME': 'factory tests', 'GIT_COMMITTER_EMAIL': 'tests@localhost.invalid',
    'GIT_AUTHOR_DATE': '@0 +0000', 'GIT_COMMITTER_DATE': '@0 +0000',
}


def _git(root, *args, **env):
    return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True, text=True,
                          env={**os.environ, **env}).stdout.strip()


@functools.cache
def revision(root=ROOT):
    """A commit of the working tree, or HEAD itself when nothing differs."""
    with tempfile.TemporaryDirectory() as directory:
        index = str(Path(directory) / 'index')
        _git(root, 'read-tree', 'HEAD', GIT_INDEX_FILE=index)
        _git(root, 'add', '--all', GIT_INDEX_FILE=index)
        tree = _git(root, 'write-tree', GIT_INDEX_FILE=index)
    if tree == _git(root, 'rev-parse', 'HEAD^{tree}'):
        return _git(root, 'rev-parse', 'HEAD')
    return _git(root, 'commit-tree', tree, '-p', 'HEAD', '-m', 'Test snapshot of the working tree', **_IDENTITY)
