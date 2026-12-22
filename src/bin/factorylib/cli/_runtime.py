"""Herdr observations of factory writers: the scheduling owner, launch hosts and active checkouts."""

import hashlib
import os
from pathlib import Path

from ..core import Failure
from ..delivery.assignment import parse_launch_host
from ..runtime import (
    PANE as _PANE, SETTLED, HARNESSES, caller, harness, instance, launched, locate, qualified, session_matches as _matches,
    process, reference, same_factory, shell_only as _shell_only, snapshot,
)


def owner(view, pin, cwd):
    pane = pin.get('pane')
    session = pin.get('session')
    if not isinstance(pane, str) or not _PANE.fullmatch(pane) or session is not None and (
            not isinstance(session, str) or not Path(session).is_absolute()):
        raise Failure('continuity_owner', 'Invalid scheduling owner')
    named = {'harness': pin['harness']} if 'harness' in pin else {}
    if named and (harness(named) is None or 'session_id' not in pin):
        raise Failure('continuity_owner', 'Invalid scheduling harness')
    if 'session_id' in pin:
        if session or not isinstance(pin['session_id'], str) or not pin['session_id']:
            raise Failure('continuity_owner', 'Invalid scheduling session')
        return locate(view, pane, {'id': pin['session_id'], **named}, cwd)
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
        if 'harness' in binding:
            # A launch on another harness than OMP names it; a launch record without one is OMP's (ADR-027).
            refs['harness'] = binding['harness']
            if harness(refs) is None:
                raise ValueError('Unknown host harness')
        if ('path' in refs and 'id' in refs and Path(refs['path']).exists()
                and not _matches(qualified(refs, 'path'), {'id': refs['id'], 'harness': harness(refs)})):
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
        from . import execution
        info = execution.inspect(controller)
        if info.get('role') == 'ticket_orchestrator' and info['state'] == 'active':
            status, pane, _ = host(view, controller, info['claim_sha256'], worktree)
            if status == 'working':
                exempt = pane
    elif (os.environ.get('SOFTWARE_FACTORY_COMPONENT') == 'factory_orchestrator'
          and os.environ.get('SOFTWARE_FACTORY_OWNER_SESSION_ID')):
        named = launched(os.environ)
        status, pane = locate(view, caller(), {'id': os.environ['SOFTWARE_FACTORY_OWNER_SESSION_ID'],
                                               **({'harness': named} if named else {})}, worktree)
        if status == 'working':
            exempt = pane
    for pane, row in view[1].items():
        if pane == exempt or row.get('agent_status') in SETTLED:
            continue
        locations = [row.get(k) for k in ('cwd', 'foreground_cwd') if row.get(k)]
        if not locations or any(not isinstance(p, str) or not Path(p).is_absolute()
                                or Path(p).resolve().is_relative_to(worktree) for p in locations):
            raise Failure('execution_held', 'A writer may still be active in this checkout')
