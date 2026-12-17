"""Submit a factory ticket's outcome from its completed report."""

import hashlib
from pathlib import Path
from types import SimpleNamespace

from . import execution
from .._layout import layout
from ..core import Failure, result
from ..delivery.ticket import (
    read_brief, require_assigned_closure, require_completed_report, require_done_ticket, require_markdown,
    require_report_fields, require_ticket_owner, ticket_claim,
)
from ..planning import read_note
from .run import resume_check
from ._ticket_dispatches import _launch
from ._ticket_inspection import _current_scope, _inspect_ticket


def _handoff_body(path):
    from .artifact import _read_body
    return require_markdown(_read_body(path), 'Supply a nonempty Markdown handoff without frontmatter')


def _completed_report(opened, data, owner):
    from .closure import inspect_manifest

    brief, _ = read_brief(Path(opened['ticket_run']))
    report = data['report']
    links = brief.get('reports', [])
    require_completed_report(report, owner, links, data['rounds'])
    ticket = read_note(Path(data['planning']['path']))[0] if data['planning'] else {}
    require_done_ticket(ticket, links[-1])
    manifest = Path(opened['delivery_root']) / f"closure-{report['closure_sha256']}.json"
    verified = inspect_manifest(manifest, Path(opened['worktree']))
    require_assigned_closure(verified, opened['record'], links[-1])
    return links[-1]


def _submit_ticket(args):
    import os
    from ._blocked import _fields
    from .._records import publish, render
    from .round import locked

    env = os.environ
    if env.get('SOFTWARE_FACTORY_COMPONENT') != 'ticket_orchestrator':
        raise Failure('dispatch_identity', 'Expected the dispatched ticket owner on the assigned delivery pin')
    opened = layout('open', args.record, '--worktree', args.root)
    body = _handoff_body(args.body)
    root = Path(opened['delivery_root'])
    with locked(Path(opened['record']).parent), locked(root):
        checked = resume_check(args)
        if not checked['ok']:
            return checked
        data = checked['data']
        owner = data['ownership'][-1]
        if 'attempt' not in owner:
            raise Failure('dispatch_identity', 'Expected a registered factory assignment')
        scope = _current_scope(opened, owner)
        ticket = _inspect_ticket(SimpleNamespace(**scope, root=Path(opened['planning_root']),
                                                worktree=opened['worktree'], attempt=owner['attempt']))
        require_ticket_owner(ticket, owner, env)
        if _launch(ticket['dispatch'], ticket_claim(ticket, owner['owner'], owner['sha256'])) != (True, False):
            raise Failure('launch_claim_invalid', 'Expected the original matching ticket launch claim')
        execution.guard(ticket['dispatch'])
        link = _completed_report(opened, data, owner)
        fields = _fields(ticket, data['report'].get('evidence', []))
        fields.update(status=data['report']['status'], report=str(root / link['path']), report_sha256=link['sha256'])
        require_report_fields(data['report'], fields)
        outcome = Path(ticket['outcome'])
        text = render(fields, body)
        try:
            publish(outcome, text)
        except FileExistsError:
            if outcome.is_symlink() or not outcome.is_file() or outcome.read_bytes() != text.encode():
                raise Failure('original_mismatch', 'Conflicting or unsafe ticket outcome') from None
    return result({**fields, 'outcome_sha256': hashlib.sha256(text.encode()).hexdigest()},
                  judgment_required=checked['judgment_required'] + [
                      'Independently reconcile the original outcome, writer and delivery evidence before acceptance.'])
