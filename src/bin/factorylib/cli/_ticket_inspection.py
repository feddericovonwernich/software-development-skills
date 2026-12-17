"""Inspect a factory ticket dispatch: its identity, checkouts, current scope and blocked resume."""

import hashlib
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

from . import _lanes, execution
from .._layout import layout
from ..core import Failure, component
from ..delivery.assignment import TICKET_ORCHESTRATOR, process_seat
from ..delivery.gate import read_round
from ..delivery.ticket import (
    check_dispatch_refs, orchestrator, read_brief, read_ticket_dispatch, require_active_ticket, require_blocked_run,
    require_current_scope, require_dispatch_identity, require_matched_blocked, require_no_answer_binding,
    require_preserved_refs, require_resumable_status,
)
from ..planning import read_note
from .run import resume_check
from ._ticket_dispatches import _dispatches
from ._ticket_reconciliation import reconcile_ticket


def _repository(path, branch=None):
    if not isinstance(path, str) or not Path(path).is_absolute() or str(Path(path).resolve()) != path:
        raise Failure('dispatch_identity', 'A canonical absolute implementation checkout is required')
    try:
        def git(*args):
            return subprocess.check_output(['git', '-C', path, *args], text=True, timeout=10,
                                           stderr=subprocess.DEVNULL).rstrip('\n')
        if git('rev-parse', '--show-toplevel') != path or (
                branch and git('symbolic-ref', 'HEAD') != f'refs/heads/{branch}'):
            raise Failure('dispatch_identity', 'Implementation checkout or branch differs from dispatch')
        return git('rev-parse', '--path-format=absolute', '--git-common-dir')
    except (OSError, subprocess.SubprocessError):
        raise Failure('dispatch_identity', 'Cannot verify implementation repository') from None


def inspect_ticket(args, *, draft_fields=None):
    ticket = _inspect_ticket(args, draft_fields=draft_fields)
    if getattr(args, 'launch', False):
        from .journal import _check_launch
        _check_launch(ticket)
    if args.attempt > 1:
        from .ticket import planning_requirements
        opened = layout('open', ticket['record'])
        fields = draft_fields if draft_fields is not None else read_ticket_dispatch(Path(ticket['dispatch']))[0]
        planning = planning_requirements(opened)
        brief = Path(opened['ticket_run'])
        if brief.is_file():
            state, _ = read_brief(brief)
            if state.get('planning') != planning:
                raise Failure('invalid_resume', 'Planning ticket differs from the pinned brief')
            if state.get('reports') and 'resume_outcome_sha256' not in fields:
                from .artifact import current_report
                report = current_report(opened, state)
                if report and 'preflight_ticket_sha256' in report:
                    raise Failure('invalid_resume', 'Preflight replacement requires the original blocked outcome digest')
        if ('resume_outcome_sha256' in fields or
                planning and read_note(Path(planning['path']))[0].get('status') == 'Blocked'):
            blocked_resume(opened, fields.get('resume_outcome_sha256'),
                           replacement=ticket if draft_fields is None else None,
                           allow_pi=fields.get('pi_authorized') is True)
    return ticket


def _inspect_ticket(args, *, draft_fields=None, locked_owner=None):
    component(args.run)
    component(args.ticket)
    factory_run = str(Path(args.factory_run).absolute())
    planning = Path(factory_run).parent.parent.parent.parent.parent
    if planning != args.root:
        if not getattr(args, 'launch', False):
            raise Failure('invalid_factory_run', 'Factory run must belong to the requested planning checkout')
        if _repository(str(args.root)) != _repository(str(planning)):
            raise Failure('dispatch_identity', 'Launch only from the planning checkout or a linked worktree')
    if getattr(args, 'launch', False):
        from .schedule import require_owner
        owned = locked_owner['factory_run'] if locked_owner else str(require_owner(planning))
        if owned != factory_run:
            raise Failure('schedule_owner', 'Launch requires ownership of this factory run')
    options = ['factory', args.run, args.ticket, factory_run, '--attempt', str(args.attempt)]
    paths = layout(*options)
    dispatch = Path(paths['dispatch'])
    if draft_fields is None:
        if dispatch.resolve() != dispatch or not dispatch.is_file():
            raise Failure('dispatch_missing', 'Ticket dispatch is missing or unsafe')
        raw = dispatch.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        fields, _ = read_ticket_dispatch(dispatch, raw=raw)
    else:
        fields, digest = draft_fields, None
    owner = orchestrator(fields)
    assignment = component(fields.get('assignment'))
    check_dispatch_refs(fields)
    identity = {'run': args.run, 'ticket': args.ticket, 'attempt': args.attempt,
                'factory_run': factory_run, 'record': paths['record'], 'outcome': paths['outcome']}
    require_dispatch_identity(fields, identity, paths['dispatch'])
    repository = fields.get('repository')
    common = _repository(repository)
    if args.attempt > 1:
        original, _ = read_ticket_dispatch(Path(layout('factory', args.run, args.ticket, factory_run)['dispatch']))
        require_preserved_refs(fields, original)
        opened = layout('open', paths['record'])
        worktree = opened['worktree']
        if 'answer_binding' in fields:
            from .question import validate_answer_binding
            validate_answer_binding(fields, opened)
    else:
        require_no_answer_binding(fields)
        worktree = args.worktree
    from .recovery import check_dispatch
    check_dispatch(planning, fields, launch=getattr(args, 'launch', False), worktree=worktree)
    if worktree and _repository(worktree, fields['branch']) != common:
        raise Failure('dispatch_identity', 'Delivery checkout belongs to another repository')
    return {**identity, 'dispatch': str(dispatch), 'planning_root': str(planning), 'feedback': paths['feedback'],
            'assignment': assignment, 'sha256': digest,
            'writer': fields['writer'], 'orchestrator': owner,
            'repository': repository, 'branch': fields['branch'], 'base': fields['base'],
            # The harness the ticket orchestrator's lane runs on; the launcher pins it (ADR-030).
            'harness': _lanes.lane(process_seat(TICKET_ORCHESTRATOR, ''))['harness']}


def _current_scope(opened, owner, replacement=None):
    scope = {k: opened[k] for k in ('factory_run', 'run', 'ticket')}
    attempts = _dispatches(**scope)
    directory = Path(opened['record']).parent
    require_current_scope(attempts, owner, replacement,
                          [p.name for p in directory.glob('ticket-dispatch*.md.launch.json')],
                          [p.name for p in directory.glob('outcome-*.md')])
    return scope


def active_ticket(opened, owner):
    """Check the current, unpublished ticket independently of the caller's role."""
    if not owner.get('attempt'):
        raise Failure('dispatch_identity', 'Expected the assigned ticket orchestrator')
    scope = _current_scope(opened, owner)
    ticket = _inspect_ticket(SimpleNamespace(**scope, root=Path(opened['planning_root']),
                                             worktree=opened['worktree'], attempt=owner['attempt']))
    require_active_ticket(ticket, owner, os.path.lexists(ticket['outcome']))
    return ticket


def blocked_resume(opened, outcome_sha256, *, replacement=None, allow_pi=False, reconciliation=None, expected_status=None):
    """Check the current owner before scheduling and again before transferring the pin."""
    from .ticket import validate
    if not opened['factory_run'] or not outcome_sha256:
        raise Failure('invalid_resume', 'Expected a factory pin and retained blocked outcome digest')
    root = Path(opened['planning_root'])
    checked = resume_check(SimpleNamespace(record=opened['record'], root=Path(opened['worktree'])))
    data = checked['data']
    brief, _ = read_brief(Path(opened['ticket_run']))
    owner, report = require_blocked_run(checked['ok'], data, brief)
    path = Path(data['planning']['path'])
    raw = path.read_bytes()
    meta, _ = read_note(path, raw=raw)
    require_resumable_status(meta.get('status'), expected_status, report, hashlib.sha256(raw).hexdigest(),
                             lambda: not any(read_round(Path(p))[0]['gate'] != 'inputs' for p in brief['rounds']))
    validation = validate(SimpleNamespace(root=root, slug=path.parent.parent.name, id=opened['ticket'],
                                          resume=True, allow_pi=allow_pi))
    if not validation['ok'] or validation['data']['path'] != str(path):
        raise Failure('invalid_resume', 'Pinned planning ticket failed resume validation')

    scope = _current_scope(opened, owner, replacement)
    args = SimpleNamespace(**scope, root=root, attempt=owner['attempt'], worktree=opened['worktree'],
                           dispatch_sha256=owner['sha256'], outcome_sha256=outcome_sha256, require_claim=True)
    prior = _inspect_ticket(args)
    execution.require_closed(prior['dispatch'])
    matched = reconcile_ticket(args)
    require_matched_blocked(matched, reconciliation, report)
    from ._blocked import validate_blocked_link
    validate_blocked_link(opened, prior, brief['reports'][-1], report)
    return prior, checked['judgment_required'] + validation['judgment_required'] + matched['judgment_required']
