"""The few Git operations with which the factory itself changes a repository. Reads are `_git`'s."""
import os
import subprocess

from ..core import Failure


def _change(root, *args, timeout=300):
    """Run one changing command. Project hooks run with it, so it gets more time than a read."""
    try:
        done = subprocess.run(args, cwd=root, env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'}, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure('command_failed', str(exc)) from exc
    if done.returncode:
        raise Failure('git_error', (done.stderr.strip() or done.stdout.strip() or 'Command failed')[-2000:])
    return done.stdout


def commit_file(root, path, message):
    """Commit this one file as it is on disk, whatever else is staged or changed."""
    _change(root, 'git', 'add', '--', path)
    _change(root, 'git', 'commit', '--quiet', '--only', '-m', message, '--', path)
