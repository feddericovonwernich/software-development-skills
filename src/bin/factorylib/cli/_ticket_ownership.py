"""A factory ticket's ownership: the owner record of an attempt and the retained ownership history."""

import hashlib
from pathlib import Path
from types import SimpleNamespace

from .._layout import layout
from ..core import Failure
from ..delivery.ticket import (
    ownership_step, read_ticket_dispatch, recorded_ownership, require_original_owner, require_owner_dispatch,
)
from ._ticket_inspection import inspect_ticket


def owner_record(opened, attempt, after_reports, *, historical=False):
    """Bind the assignment only after checking the actual delivery checkout."""
    if not opened['factory_run']:
        raise Failure('dispatch_identity', 'A factory locator is required for ownership transfer')
    ticket = inspect_ticket(SimpleNamespace(root=Path(opened['planning_root']), worktree=opened['worktree'],
                                          attempt=attempt, **{k: opened[k] for k in ('factory_run', 'run', 'ticket')}))
    if ticket['record'] != opened['record']:
        raise Failure('dispatch_identity', 'Assignment does not own this delivery locator')
    if not historical:
        from .journal import _check_launch
        _check_launch(ticket)
    return {'attempt': attempt, 'owner': ticket['orchestrator'], 'after_reports': after_reports,
            'dispatch': ticket['dispatch'], 'sha256': ticket['sha256']}


def ownership(opened, brief):
    """Validate retained ownership without requiring historical branches to be checked out."""
    history, standalone = recorded_ownership(brief)
    if standalone:
        return history
    attempt = boundary = 0
    for entry in history:
        attempt, boundary = ownership_step(entry, attempt, boundary, brief.get('reports', []), opened['factory_run'])
        paths = layout('factory', opened['run'], opened['ticket'], opened['factory_run'], '--attempt', attempt)
        path = Path(paths['dispatch'])
        if paths['record'] != opened['record'] or entry.get('dispatch') != str(path) or not path.is_file():
            raise Failure('dispatch_digest', 'Missing ticket ownership dispatch')
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry.get('sha256'):
            raise Failure('dispatch_digest', 'Changed ticket ownership dispatch')
        fields, _ = read_ticket_dispatch(path, raw=raw)
        require_owner_dispatch(entry, fields, attempt, opened, paths['outcome'])
        if 'answer_binding' in fields:
            from .question import validate_answer_binding
            validate_answer_binding(fields, opened)
    require_original_owner(history, brief)
    return history
