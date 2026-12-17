"""Publish a factory ticket's blocked report and then its original outcome."""

import hashlib
from pathlib import Path
from types import SimpleNamespace

from ..delivery import execution
from .._layout import layout
from .._records import render
from .artifact import _publish_report, _read_body, _read_evidence, _report_name, current_report, require_linked_report
from ..cli.assignment import _current_scope, _inspect_ticket, _launch, ownership
from ..core import Failure, result
from ..delivery.gate import read_round
from ..delivery.ticket import read_brief, read_report, read_ticket_outcome
from ..planning import read_note
from .evidence import _reject_symlinks
from ..delivery.round import locked, publish_or_recover, validate_history


def _fields(ticket, evidence):
    claim = Path(ticket['dispatch'] + '.launch.json')
    fields = {key: ticket[key] for key in ('record', 'run', 'ticket', 'dispatch', 'assignment', 'attempt', 'outcome')}
    fields.update(writer=ticket['orchestrator'], dispatch_sha256=ticket['sha256'],
                  claim_sha256=hashlib.sha256(claim.read_bytes()).hexdigest(), status='BLOCKED', evidence=evidence)
    return fields


def _report(opened, brief, fields, body):
    root = Path(opened['delivery_root'])
    links = brief.get('reports', [])
    if links:
        observations = []
        current_report(opened, brief, publishing=True, observations=observations)
        for number, (boundary, report) in enumerate(observations, 1):
            if report.get('outcome') != fields['outcome']:
                continue
            # A crash after linking must not allocate a second report for this attempt.
            require_linked_report(root, brief)
            if number != len(links) or boundary != len(brief['rounds']):
                raise Failure('invalid_report', 'The blocked report is no longer current')
            if 'preflight_ticket_sha256' in report:
                fields['preflight_ticket_sha256'] = report['preflight_ticket_sha256']
            publish_or_recover(root / links[-1]['path'], render(fields, body))
            return links[-1]
    if Path(fields['outcome']).exists():
        raise Failure('original_mismatch', 'Ticket outcome already exists without a linked blocked report')
    if brief.get('planning') and all(read_round(Path(p))[0]['gate'] == 'inputs' for p in brief['rounds']):
        path = Path(brief['planning']['path'])
        if path.is_file() and not path.is_symlink():
            raw = path.read_bytes()
            if read_note(path, raw=raw)[0].get('status') == 'Ready':
                fields['preflight_ticket_sha256'] = hashlib.sha256(raw).hexdigest()
    return _publish_report(opened, _report_name(len(links) + 1), fields, body)


def block_ticket(args):
    opened = layout('open', args.record, '--worktree', args.root)
    if not opened['factory_run']:
        raise Failure('dispatch_identity', 'Blocking a ticket requires a factory delivery pin')
    root = Path(opened['delivery_root'])
    brief_path = Path(opened['ticket_run'])
    _reject_symlinks(brief_path, 'Unsafe ticket brief')
    body = _read_body(args.body)
    if not body.strip():
        raise Failure('invalid_report', 'Describe why the ticket is blocked')
    evidence = _read_evidence(args.evidence)
    # Serialize with replacement dispatch publication, ownership transfer and report revisions.
    with locked(Path(opened['record']).parent), locked(root):
        brief, _ = read_brief(brief_path)
        validate_history(brief)
        owner = ownership(opened, brief)[-1]
        if owner.get('attempt') != args.attempt:
            raise Failure('dispatch_identity', 'Expected the current registered ticket attempt')
        scope = _current_scope(opened, owner)
        ticket = _inspect_ticket(SimpleNamespace(**scope, root=Path(opened['planning_root']),
                                                attempt=args.attempt, worktree=opened['worktree']))
        if ticket['sha256'] != owner['sha256'] or ticket['orchestrator'] != owner['owner']:
            raise Failure('dispatch_digest', 'Ticket dispatch differs from the active owner record')
        expected = {key: ticket[key] for key in ('dispatch', 'record', 'outcome', 'attempt', 'assignment')}
        expected.update(name=owner['owner'], dispatch_sha256=owner['sha256'])
        if _launch(ticket['dispatch'], expected) != (True, False):
            raise Failure('launch_claim_invalid', 'Expected the original matching ticket launch claim')
        execution.guard(ticket['dispatch'])
        fields = _fields(ticket, evidence)
        from ..recovery.objective import require_blockable
        require_blockable(opened, brief, args.decision)
        if args.decision:
            fields['decision'] = args.decision
        link = _report(opened, brief, fields, body)
        fields.update(report=str(root / link['path']), report_sha256=link['sha256'])
        digest = publish_or_recover(Path(ticket['outcome']), render(fields, body))
    return result({**fields, 'outcome_sha256': digest}, judgment_required=(
        'Verify the blocker, reconcile unresolved work and effects, and obtain separate authorization for any transition or replacement.',))


def validate_blocked_link(opened, ticket, link, report):
    outcome, body = read_ticket_outcome(Path(ticket['outcome']))
    if 'outcome' not in report and 'report_sha256' not in outcome:
        return
    path = Path(opened['delivery_root']) / link['path']
    expected = _fields(ticket, report.get('evidence'))
    if (any(report.get(k) != v or outcome.get(k) != v for k, v in expected.items())
            or report.get('preflight_ticket_sha256') != outcome.get('preflight_ticket_sha256')
            or report.get('decision') != outcome.get('decision')
            or outcome.get('report') != str(path) or outcome.get('report_sha256') != link['sha256']
            or body != read_report(path)[1]):
        raise Failure('invalid_resume', 'Ticket outcome does not match the current blocked report and launch')
