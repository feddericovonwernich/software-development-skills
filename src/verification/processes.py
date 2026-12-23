"""Commands the verifier runs on the host: Git, Herdr and other programs, with bounded time."""
import json
import os
from pathlib import Path
import subprocess

# Only a factory's container has it (ADR-042).
IDENTITY = Path('/run/software-factory/identity')


def command(args, *, timeout=10, **kwargs):
    try:
        return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              errors='replace', timeout=timeout, **kwargs)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f'{args[0]}: command unavailable or timed out') from exc


def herdr(*args, timeout=10):
    if os.environ.get('HERDR_ENV') != '1':
        raise ValueError('Live verification must run inside Herdr')
    result = command(['herdr', *args], timeout=timeout)
    if result.returncode == 0:
        # pane run acknowledges with exit status only. Launch still verifies the live session.
        if args[:2] == ('pane', 'run') and not result.stdout.strip():
            return {}
        try:
            data = json.loads(result.stdout)['result']
            if isinstance(data, dict):
                return data
        except (ValueError, KeyError, TypeError):
            pass
    raise ValueError(f'Herdr {args[0]} {args[1]} did not return a successful result')


def scope():
    """The scope the factory records with a process of this host: boot, PID namespace and, in a factory's container,
    the factory's id and this start's (ADR-042)."""
    parts = [Path('/proc/sys/kernel/random/boot_id').read_text().strip(), os.readlink('/proc/self/ns/pid')]
    if IDENTITY.exists():
        parts.append(IDENTITY.read_text().strip())
    return '/'.join(parts)


def git(checkout, *args):
    result = command(['git', '--no-optional-locks', '-C', str(checkout), *args],
                      env={key: value for key, value in os.environ.items() if not key.startswith('GIT_')})
    if result.returncode:
        raise ValueError('Could not verify the assigned Git worktrees')
    return result.stdout


def git_output(checkout, *args):
    return subprocess.check_output(['git', '--no-optional-locks', '-C', checkout, *args], timeout=10,
                                   env={k: v for k, v in os.environ.items() if not k.startswith('GIT_')})
