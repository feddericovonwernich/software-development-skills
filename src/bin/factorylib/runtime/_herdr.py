"""Herdr observations: panes, agents and their sessions. Location and display names are not execution authority."""

import json
import os
from pathlib import Path
import re
import subprocess

from ..core import Failure
from ._harness import adapter, harness, only, qualified, reference, session_matches

# Written by each start of a factory's container, on a tmpfs: the factory's id and this start's own (ADR-042).
IDENTITY = Path('/run/software-factory/identity')
_UUID = r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}'
_CONTAINER = rf'(?P<factory>{_UUID})/(?P<container_start>{_UUID})'
_SCOPE = re.compile(rf'(?P<boot>{_UUID})/(?P<namespace>pid:\[[0-9]+\])(?:/{_CONTAINER})?')

PANE = re.compile(r'(w[0-9A-Za-z]+):p[0-9A-Za-z]+')
SETTLED = ('idle', 'done')


def caller():
    pane = os.environ.get('HERDR_PANE_ID', '')
    match = PANE.fullmatch(pane)
    if (os.environ.get('HERDR_ENV') != '1' or not match
            or os.environ.get('HERDR_WORKSPACE_ID', match[1]) != match[1]):
        raise Failure('schedule_identity', 'Expected a verified coordinator runtime')
    return pane


def _list(kind):
    proc = subprocess.run(['herdr', kind, 'list'], capture_output=True, timeout=2, check=True)
    rows = json.loads(proc.stdout)['result'][kind + 's']
    if not isinstance(rows, list):
        raise ValueError('Invalid runtime snapshot')
    result = {}
    for row in rows:
        pane = row['pane_id']
        match = PANE.fullmatch(pane)
        if not match or match[1] != row['workspace_id'] or pane in result:
            raise ValueError('Inconsistent runtime location')
        result[pane] = row
    return result


def snapshot():
    if os.environ.get('HERDR_ENV') != '1':
        return None
    try:
        panes, agents = _list('pane'), _list('agent')
        return (panes, agents) if agents.keys() <= panes.keys() else None
    except (KeyError, OSError, ValueError, TypeError, subprocess.SubprocessError):
        return None


def _process_info(pane):
    proc = subprocess.run(['herdr', 'pane', 'process-info', '--pane', pane], capture_output=True,
                          timeout=2, check=True)
    return json.loads(proc.stdout)['result']['process_info']


def _live_session(pane, row, refs):
    """Whether a pane runs the session `refs` names: True, False, or None when that is uncertain."""
    name = harness(refs)
    if name is None:
        return None
    ref = reference(row)
    if session_matches(ref, refs):
        return True
    own = ref if ref and ref.harness == name else None
    return adapter(name).corroborate(pane, row, own, refs, lambda: _process_info(pane))


def shell_only(pane, row):
    if row.get('agent') or row.get('agent_session'):
        return False
    try:
        info = _process_info(pane)
        pid = info['shell_pid']
        foreground, = info['foreground_processes']
        return (info['pane_id'] == pane and type(pid) is int and pid > 0
                and info['foreground_process_group_id'] == foreground['pid'] == pid)
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
        return False


def locate(view, original, refs=None, cwd=None):
    """Rediscover a unique session on its harness. Never follow the next occupant of a location.

    Without references, the pane's own session counts only on the default harness, as before the port.
    """
    if view is None:
        return 'unknown', original
    panes, agents = view
    pane = original
    name = harness(refs)
    if name is None:
        return 'unknown', original
    if refs:
        identity = refs
        pinned = refs.get('path')
        if pinned and 'id' in refs:
            identity = only(refs, 'id')
            if os.path.lexists(pinned) and not session_matches(qualified(refs, 'path'), identity):
                return 'unknown', original
        matches = []
        for key, row in agents.items():
            match = _live_session(key, row, identity)
            ref = reference(row)
            if match is None or (pinned and match and ref and ref.kind == 'path' and ref.value != pinned):
                return 'unknown', original
            if match:
                matches.append(key)
        if not matches and (original not in panes or original not in agents and shell_only(original, panes[original])):
            return 'missing', original
        if len(matches) != 1:
            return 'unknown', original
        pane, = matches
    row = agents.get(pane)
    if not row or not adapter(name).identified(row, reference(row)) or cwd is not None and row.get('cwd') != str(cwd):
        return 'unknown', pane
    status = row.get('agent_status')
    return (status if status in (*SETTLED, 'working', 'blocked') else 'unknown'), pane


def _scope():
    """Where a process of this caller runs: its boot and PID namespace and, in a factory's container, which start of it."""
    scope = (Path('/proc/sys/kernel/random/boot_id').read_text().strip() + '/' + os.readlink('/proc/self/ns/pid'))
    try:
        identity = IDENTITY.read_text().strip()
    except FileNotFoundError:
        return scope  # Not a factory's container.
    except (OSError, UnicodeError) as exc:
        raise Failure('runtime_identity', 'Unreadable container identity') from exc
    if not re.fullmatch(_CONTAINER, identity):
        raise Failure('runtime_identity', 'Malformed container identity')
    return f'{scope}/{identity}'


def _ticks(pid):
    """The start time of a process of this PID namespace, or None when it has none."""
    try:
        raw = Path(f'/proc/{pid}/stat').read_bytes()
    except (FileNotFoundError, ProcessLookupError):
        return None
    # The comm field is parenthesized and can itself contain spaces and parentheses.
    return raw.rsplit(b') ', 1)[1].split()[19].decode('ascii', 'replace')


def instance(pid):
    """The identity of a running process of this PID namespace, as `process` recognizes it later."""
    start = _ticks(pid)
    if start is None or not start.isdigit():
        raise Failure('runtime_identity', f'No process {pid} here')
    return dict(pid=pid, start=start, scope=_scope())


def _recorded(instance):
    """A recorded process identity's PID, start time and matched scope."""
    if not isinstance(instance, dict):
        raise Failure('runtime_identity', 'Malformed process identity')
    pid, start, scope = (instance.get(key) for key in ('pid', 'start', 'scope'))
    match = _SCOPE.fullmatch(scope) if isinstance(scope, str) else None
    if (type(pid) is not int or not 0 < pid <= 2**31 - 1 or not isinstance(start, str)
            or not re.fullmatch(r'[0-9]+', start) or not match):
        raise Failure('runtime_identity', 'Malformed process identity')
    return pid, start, match


def same_factory(instance):
    """Whether the recorded process belongs to this caller's factory: one container's, or no container's."""
    return _recorded(instance)[2]['factory'] == _SCOPE.fullmatch(_scope())['factory']


def process(instance):
    """Whether the recorded Linux process may still run; never the next occupant of its PID.

    The first difference decides (ADR-042), so a namespace number, PID or start time that a later start of a
    container reused is never compared. `different_boot` also names an earlier start of this factory's container:
    each start comes after every process of the earlier ones has ended. Nothing here observes another factory.
    """
    pid, start, recorded = _recorded(instance)
    here = _SCOPE.fullmatch(_scope())
    if recorded['factory'] and here['factory'] and recorded['factory'] != here['factory']:
        return 'unknown'
    if recorded['boot'] != here['boot']:
        return 'different_boot'  # A scope mismatch alone says nothing about inactivity.
    if recorded['factory'] != here['factory']:
        return 'unknown'  # One of the two was recorded outside a container.
    if recorded['container_start'] != here['container_start']:
        return 'different_boot'
    if recorded['namespace'] != here['namespace']:
        return 'unknown'
    ticks = _ticks(pid)
    if ticks is None:
        return 'gone'
    if not ticks.isdigit():
        return 'unknown'
    return 'live' if ticks == start else 'gone'
