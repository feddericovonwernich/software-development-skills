"""Git, run read-only: no optional locks, a timeout, and failures as factory Failures."""

import json
import os
from pathlib import Path
import subprocess

from ..core import Failure


def command(root, *args, check=True):
    env = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0'}
    try:
        proc = subprocess.run(args, cwd=root, env=env, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure('command_failed', str(exc)) from exc
    if check and proc.returncode:
        raise Failure('git_error', proc.stderr.strip() or 'Command failed')
    return proc


def git(root, *args, check=True):
    return command(root, 'git', '--no-optional-locks', *args, check=check)


def revision(root, ref):
    if ref.startswith('-'):
        raise Failure('invalid_revision', 'Revision cannot begin with a dash')
    return git(root, 'rev-parse', '--verify', '--end-of-options', ref + '^{commit}').stdout.strip()


def repository(root):
    """The root of the repository of a checkout, the main one for a linked worktree; the folder itself outside Git."""
    found = git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir', '--show-toplevel', check=False)
    if found.returncode:
        return Path(root).resolve()
    common, top = map(Path, found.stdout.splitlines())
    return (common.parent if common.name == '.git' else top).resolve()


def paths(output):
    return [item for item in output.split('\0') if item]


def pull_request(root, pr, fields):
    """`gh pr view PR --json FIELDS`, decoded."""
    raw = command(root, 'gh', 'pr', 'view', pr, '--json', fields).stdout
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise Failure('invalid_pr_response', 'Cannot parse PR evidence') from exc
