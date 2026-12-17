"""Herdr observations: panes, agents and their sessions. Location and display names are not execution authority."""

import json
import os
from pathlib import Path
import re
import subprocess

from ..core import Failure
from ._harness import adapter, harness, only, qualified, reference, session_matches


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


def process(instance):
    """Observe only the recorded Linux process, never the next occupant of its PID."""
    pid, start, scope = (instance.get(key) for key in ('pid', 'start', 'scope'))
    if (type(pid) is not int or not 0 < pid <= 2**31 - 1 or not re.fullmatch(r'[0-9]+', start)
            or not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}/pid:\[[0-9]+\]', scope)):
        raise Failure('runtime_identity', 'Malformed process identity')
    boot, namespace = scope.split('/')
    if boot != Path('/proc/sys/kernel/random/boot_id').read_text().strip():
        return 'different_boot'  # A scope mismatch alone says nothing about inactivity.
    if namespace != os.readlink('/proc/self/ns/pid'):
        return 'unknown'
    try:
        raw = Path(f'/proc/{pid}/stat').read_bytes()
    except FileNotFoundError:
        return 'gone'
    # The comm field is parenthesized and can itself contain spaces and parentheses.
    ticks = raw.rsplit(b') ', 1)[1].split()[19]
    if not ticks.isdigit():
        return 'unknown'
    return 'live' if ticks == start.encode() else 'gone'
