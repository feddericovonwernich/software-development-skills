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
    """The root of the repository of a checkout, the main one for a linked worktree."""
    found = git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir', '--show-toplevel')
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


def blob(root, oid):
    """The bytes of one blob."""
    try:
        done = subprocess.run(['git', '--no-optional-locks', 'cat-file', 'blob', oid], cwd=root, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure('command_failed', str(exc)) from exc
    if done.returncode:
        raise Failure('git_error', f'Cannot read the object {oid}')
    return done.stdout


def versions(root, path):
    """The bytes of every version of a file that a branch or tag of this repository reaches, newest first."""
    revisions = git(root, 'log', '--all', '--full-history', '--format=%H', '--', path).stdout.split()
    objects = [git(root, 'rev-parse', '--verify', '--quiet', f'{revision}:{path}', check=False).stdout.strip() for revision in revisions]
    return [blob(root, oid) for oid in dict.fromkeys(objects) if oid]


def tree(root, revision):
    """Every path of a commit with its Git mode and object."""
    entries = {}
    for entry in paths(git(root, 'ls-tree', '-rz', '--full-tree', revision).stdout):
        description, name = entry.split('\t', 1)
        mode, _, oid = description.split()
        entries[name] = mode, oid
    return entries


def changed(root, before, after):
    """The paths that differ between two commits, a rename as both of its paths."""
    return paths(git(root, 'diff', '--name-only', '-z', '--no-renames', before, after, '--').stdout)


def commit_changes(root, commit):
    """What one commit changes, each path with its new mode and object (None when removed) and those of its parents.

    A merge counts for what differs from every parent: what it adds itself, not what it brings together.
    """
    fields = paths(git(root, 'diff-tree', '-r', '-c', '-z', '--raw', '--root', '--no-commit-id', '--no-abbrev', '--no-renames',
                       commit).stdout)
    found = []
    for description, name in zip(fields[::2], fields[1::2]):
        parents = len(description) - len(description.lstrip(':'))
        parts = description.lstrip(':').split(' ')
        modes, oids = parts[:parents + 1], parts[parents + 1:2 * parents + 2]
        gone = set(oids[-1]) == {'0'}
        found.append(dict(commit=commit, path=name, mode=None if gone else modes[-1], oid=None if gone else oids[-1],
                          parents=[oid for oid in oids[:-1] if set(oid) != {'0'}]))
    return found
