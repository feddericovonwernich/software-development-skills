"""Herdr observations. Location and display names are not execution authority."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from ..core import Failure
from ..delivery.assignment import parse_launch_host


_PANE = re.compile(r'(w[0-9A-Za-z]+):p[0-9A-Za-z]+')
SETTLED = ('idle', 'done')


def caller():
    pane = os.environ.get('HERDR_PANE_ID', '')
    match = _PANE.fullmatch(pane)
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
        match = _PANE.fullmatch(pane)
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


def reference(agent):
    ref = agent.get('agent_session')
    if isinstance(ref, dict) and ref.get('source') == 'herdr:omp' and ref.get('agent') == 'omp':
        kind, value = ref.get('kind'), ref.get('value')
        if kind in ('id', 'path') and isinstance(value, str) and value:
            return kind, value
    return None


def _matches(ref, expected, *, cwd=None):
    if not ref:
        return False
    kind, value = ref
    if kind in expected:
        return expected[kind] == value
    # OMP reports a session ID at start and its absolute transcript path later.
    path, session = (value, expected['id']) if kind == 'path' else (expected['path'], value)
    file = Path(path)
    if not file.is_absolute() or file.resolve() != file or file.suffix != '.jsonl' or not file.is_file():
        return False
    try:
        with file.open('rb') as stream:
            header = json.loads(stream.readline(65536))
            if header.get('type') == 'title':
                header = json.loads(stream.readline(65536))
        return (header.get('type') == 'session' and header.get('id') == session
                and (cwd is None or header.get('cwd') == str(cwd)))
    except (ValueError, AttributeError, OSError):
        return False


def _live_session(pane, row, refs):
    ref = reference(row)
    if _matches(ref, refs):
        return True
    # An empty OMP session advertises its future transcript before the first prompt.
    # Only the foreground launch argument can corroborate that pending identity.
    if not ref or ref[0] != 'path' or 'path' in refs or 'id' not in refs:
        return False
    path = Path(ref[1])
    if not path.name.endswith('_' + refs['id'] + '.jsonl'):
        return False
    if path.resolve() != path or os.path.lexists(path):
        return None
    try:
        proc = subprocess.run(['herdr', 'pane', 'process-info', '--pane', pane], capture_output=True,
                              timeout=2, check=True)
        info = json.loads(proc.stdout)['result']['process_info']
        foreground, = info['foreground_processes']
        if (info['pane_id'] == pane and foreground['name'] == 'omp' and foreground['cwd'] == row['cwd']
                and [arg for arg in foreground['argv'] if arg.startswith('--session-id')]
                == ['--session-id=' + refs['id']]):
            return True
    except (KeyError, TypeError, ValueError, AttributeError, OSError, subprocess.SubprocessError):
        return None
    return None


def _shell_only(pane, row):
    if row.get('agent') or row.get('agent_session'):
        return False
    try:
        proc = subprocess.run(['herdr', 'pane', 'process-info', '--pane', pane], capture_output=True,
                              timeout=2, check=True)
        info = json.loads(proc.stdout)['result']['process_info']
        pid = info['shell_pid']
        foreground, = info['foreground_processes']
        return (info['pane_id'] == pane and type(pid) is int and pid > 0
                and info['foreground_process_group_id'] == foreground['pid'] == pid)
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
        return False


def locate(view, original, refs=None, cwd=None):
    """Rediscover a unique session. Never follow the next occupant of a location."""
    if view is None:
        return 'unknown', original
    panes, agents = view
    pane = original
    if refs:
        identity = refs
        pinned = refs.get('path')
        if pinned and 'id' in refs:
            identity = {'id': refs['id']}
            if os.path.lexists(pinned) and not _matches(('path', pinned), identity):
                return 'unknown', original
        matches = []
        for key, row in agents.items():
            match = _live_session(key, row, identity)
            ref = reference(row)
            if match is None or (pinned and match and ref[0] == 'path' and ref[1] != pinned):
                return 'unknown', original
            if match:
                matches.append(key)
        if not matches and (original not in panes or original not in agents and _shell_only(original, panes[original])):
            return 'missing', original
        if len(matches) != 1:
            return 'unknown', original
        pane, = matches
    row = agents.get(pane)
    if not row or not reference(row) or cwd is not None and row.get('cwd') != str(cwd):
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


def owner(view, pin, cwd):
    pane = pin.get('pane')
    session = pin.get('session')
    if not isinstance(pane, str) or not _PANE.fullmatch(pane) or session is not None and (
            not isinstance(session, str) or not Path(session).is_absolute()):
        raise Failure('continuity_owner', 'Invalid scheduling owner')
    if 'session_id' in pin:
        if session or not isinstance(pin['session_id'], str) or not pin['session_id']:
            raise Failure('continuity_owner', 'Invalid scheduling session')
        return locate(view, pane, {'id': pin['session_id']}, cwd)
    return locate(view, pane, {'path': session} if session else None, cwd)


def host(view, dispatch, claim_sha, cwd):
    path = Path(dispatch + '.launch.host.json')
    if not os.path.lexists(path):
        return 'unknown', None, None
    try:
        if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError('Noncanonical launch observation')
        binding = parse_launch_host(path.read_bytes())
        pane = binding['pane']
        match = _PANE.fullmatch(pane)
        if (not match or binding['workspace'] != match[1] or binding['claim_sha256'] != claim_sha
                or binding['dispatch_sha256'] != hashlib.sha256(Path(dispatch).read_bytes()).hexdigest()):
            raise ValueError('Host conflicts with launch')
        refs = {k: binding[k] for k in ('id', 'path') if k in binding}
        if (not refs or not all(isinstance(v, str) and v for v in refs.values())
                or 'path' in refs and not Path(refs['path']).is_absolute()):
            raise ValueError('Invalid host reference')
        if 'path' in refs and 'id' in refs and Path(refs['path']).exists() and not _matches(('path', refs['path']), {'id': refs['id']}):
            raise ValueError('Conflicting session identifiers')
        status, current = locate(view, pane, refs, cwd)
        return status, current, refs
    except (ValueError, KeyError, OSError, TypeError) as exc:
        raise Failure('continuity_original', 'Conflicting launch-host evidence') from exc


def require_inactive(view, worktree, *, controller=None):
    if view is None:
        raise Failure('execution_held', 'Runtime inventory unavailable')
    exempt = None
    if controller:
        from ..delivery import execution
        info = execution.inspect(controller)
        if info.get('role') == 'ticket_orchestrator' and info['state'] == 'active':
            status, pane, _ = host(view, controller, info['claim_sha256'], worktree)
            if status == 'working':
                exempt = pane
    elif (os.environ.get('SOFTWARE_FACTORY_COMPONENT') == 'factory_orchestrator'
          and os.environ.get('SOFTWARE_FACTORY_OWNER_SESSION_ID')):
        status, pane = locate(view, caller(), {'id': os.environ['SOFTWARE_FACTORY_OWNER_SESSION_ID']}, worktree)
        if status == 'working':
            exempt = pane
    for pane, row in view[1].items():
        if pane == exempt or row.get('agent_status') in SETTLED:
            continue
        locations = [row.get(k) for k in ('cwd', 'foreground_cwd') if row.get(k)]
        if not locations or any(not isinstance(p, str) or not Path(p).is_absolute()
                                or Path(p).resolve().is_relative_to(worktree) for p in locations):
            raise Failure('execution_held', 'A writer may still be active in this checkout')
