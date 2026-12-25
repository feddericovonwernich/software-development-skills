"""The few operations with which the factory itself changes a repository, here or on GitHub. Reads are `_git`'s and `_github`'s."""
import os
import re
import subprocess

from ..core import Failure
from ._git import git
from ._github import created_issue


def _change(root, *args, timeout=300, env=None):
    """Run one changing command. Project hooks run with it, so it gets more time than a read."""
    try:
        done = subprocess.run(args, cwd=root, env={**os.environ, 'GIT_TERMINAL_PROMPT': '0', **(env or {})}, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure('command_failed', str(exc)) from exc
    if done.returncode:
        said = (done.stderr.strip() or done.stdout.strip() or 'Command failed')[-2000:]
        raise Failure('git_error', re.sub(r'://[^/@\s]+@', '://', said))  # A remote can hold a credential.
    return done.stdout


def commit_file(root, path, message):
    """Commit this one file as it is on disk, whatever else is staged or changed."""
    _change(root, 'git', 'add', '--', path)
    _change(root, 'git', 'commit', '--quiet', '--only', '-m', message, '--', path)


def fetch_branch(root, branch):
    """Bring `origin`'s branch up to date in this clone and return its commit. No branch of the checkout moves."""
    _change(root, 'git', 'fetch', '--quiet', '--no-tags', 'origin', f'+refs/heads/{branch}:refs/remotes/origin/{branch}')
    return git(root, 'rev-parse', '--verify', f'refs/remotes/origin/{branch}^{{commit}}').stdout.strip()


def fetch_pull(root, number, commit):
    """Make sure this clone has the commit a pull request had, whose branch may be gone."""
    if git(root, 'cat-file', '-e', f'{commit}^{{commit}}', check=False).returncode:
        _change(root, 'git', 'fetch', '--quiet', '--no-tags', 'origin', f'refs/pull/{number}/head')
        git(root, 'cat-file', '-e', f'{commit}^{{commit}}')


def export_commit(root, commit, folder):
    """Write a commit's files into a new folder, through an index of their own: the checkout does not change."""
    index = {'GIT_INDEX_FILE': f'{folder}.index'}
    _change(root, 'git', 'read-tree', commit, env=index)
    _change(root, 'git', '-c', 'filter.lfs.smudge=', '-c', 'filter.lfs.process=', '-c', 'filter.lfs.required=false',
            'checkout-index', '--all', f'--prefix={folder}/', env=index)


def push_commit(root, commit, branch, *, new):
    """Push exactly this commit to `origin`'s branch, never over anything: a new branch only while the remote has none of that name."""
    absent = [f'--force-with-lease=refs/heads/{branch}:'] if new else []  # Empty: the remote refuses if the branch exists by then.
    _change(root, 'git', 'push', '--porcelain', '--no-follow-tags', *absent, 'origin', f'{commit}:refs/heads/{branch}')


def open_pull_request(root, where, *, branch, base, title, body):
    _change(root, 'gh', 'api', '--hostname', where['host'], '--method', 'POST', f"repos/{where['name']}/pulls",
            '-f', f'title={title}', '-f', f'head={branch}', '-f', f'base={base}', '-f', f'body={body}')


def edit_pull_request(root, where, number, body):
    _change(root, 'gh', 'api', '--hostname', where['host'], '--method', 'PATCH', f"repos/{where['name']}/pulls/{number}",
            '-f', f'body={body}')


def _ask(root, where, method, path, *fields):
    """One request that may not be repeated blindly. Only GitHub's own answer that it will not do it is a `request_refused`. A
    lost connection or a server error proves nothing."""
    try:
        return _change(root, 'gh', 'api', '--hostname', where['host'], '--method', method, f"repos/{where['name']}/{path}",
                       *(part for field in fields for part in ('-f', field)))
    except Failure as exc:
        if re.search(r'\(HTTP 4(?!08|29)\d\d\)', str(exc)):
            raise Failure('request_refused', str(exc)) from exc
        raise


def merge_pull_request(root, where, number, commit, method):
    """Ask GitHub to merge this commit now. It neither waits, queues nor overrides a rule; GitHub refuses another head."""
    _ask(root, where, 'PUT', f'pulls/{number}/merge', f'sha={commit}', f'merge_method={method}')


def create_issue(root, where, title, body):
    """The number of the issue GitHub made of this text."""
    return created_issue(_ask(root, where, 'POST', 'issues', f'title={title}', f'body={body}'))
