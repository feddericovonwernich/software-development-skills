"""Publish a factory ticket's blocked report and then its original outcome."""

import hashlib
from pathlib import Path
from types import SimpleNamespace

from . import execution
from .._layout import layout
from .._records import publish, render
from .artifact import (
    _publish_report, _read_body, _read_evidence, _report_name, current_report, owner_identity, require_linked_report,
)
from ._ticket_dispatches import _launch
from ._ticket_inspection import _current_scope, _inspect_ticket
from ._ticket_ownership import ownership
from ..core import Failure, result
from ..delivery.gate import read_round
from ..delivery.ticket import (
    PREFLIGHT, blocked_fields, blocked_pairing, check_blocked_link, linked_handoff, preflight_copy, read_brief, read_report,
    read_ticket_outcome, recorded_pairing, replay_pairing, require_current_blocked, require_markdown,
    require_owner_attempt, require_owner_ticket, ticket_claim,
)
from ..planning import read_note
from .evidence import _reject_symlinks
from .round import locked, publish_or_recover, validate_history


def _fields(ticket, evidence):
    claim = Path(ticket['dispatch'] + '.launch.json')
    return blocked_fields(ticket, evidence, hashlib.sha256(claim.read_bytes()).hexdigest())


def inputs_only(brief):
    """Whether every round linked in the brief is an inputs round, read only when a pairing asks."""
    return lambda: all(read_round(Path(p))[0]['gate'] == 'inputs' for p in brief['rounds'])


def planning_status(brief):
    """The pinned planning ticket's (status, bytes), or (None, None) for a delivery without one."""
    if not brief.get('planning'):
        return None, None
    path = Path(brief['planning']['path'])
    if path.is_symlink() or not path.is_file():
        raise Failure('invalid_ticket', 'Expected the regular pinned planning ticket')
    raw = path.read_bytes()
    return read_note(path, raw=raw)[0].get('status'), raw


def planning_pairing(brief):
    """How a BLOCKED handoff pairs with the pinned planning ticket now (ADR-036): (pairing, ticket bytes).

    (None, None) for a delivery without a planning ticket. Failure('blocked_status') names the transition the
    still-active owner makes first, before anything is published.
    """
    status, raw = planning_status(brief)
    return (None, None) if raw is None else (blocked_pairing(status, inputs_only(brief)), raw)


def _linked(opened, brief, identity):
    """This owner's linked handoff an interrupted run left, as (number, boundary, report), or None.

    It is the report bound to the owner's handoff_identity, the one identity every guard asks too.
    """
    if not brief.get('reports'):
        return None
    observations = []
    current_report(opened, brief, publishing=True, observations=observations)
    for number, (boundary, report) in enumerate(observations, 1):
        if linked_handoff([report], identity):
            return number, boundary, report
    return None


def _unlinked(opened, brief, identity):
    """The handoff an interrupted block-ticket published as the next revision but did not link, or None.

    Only block-ticket writes a report with the owner's handoff_identity, and recovery must reproduce it byte for
    byte, so the report was admitted when it was written.
    """
    path = Path(opened['delivery_root']) / _report_name(len(brief.get('reports', [])) + 1)
    if path.is_symlink() or not path.is_file():
        return None
    report = read_report(path)[0]
    return report if linked_handoff([report], identity) else None


def _paired(brief, report, fields):
    """Finish an interrupted handoff only while the ticket pairs as its report recorded (ADR-036)."""
    status, raw = planning_status(brief)
    if raw is not None:
        replay_pairing(report, status, hashlib.sha256(raw).hexdigest(), inputs_only(brief))
    if recorded_pairing(report) == PREFLIGHT:
        fields['preflight_ticket_sha256'] = report['preflight_ticket_sha256']


def _report(opened, brief, fields, body, linked, unlinked):
    root = Path(opened['delivery_root'])
    links = brief.get('reports', [])
    if linked is not None:
        number, boundary, report = linked
        # A crash after linking must not allocate a second report for this attempt.
        require_linked_report(root, brief)
        require_current_blocked(number, links, boundary, brief['rounds'])
        _paired(brief, report, fields)  # Or the outcome would strand the ticket.
        publish_or_recover(root / links[-1]['path'], render(fields, body))
        return links[-1]
    if Path(fields['outcome']).exists():
        raise Failure('original_mismatch', 'Ticket outcome already exists without a linked blocked report')
    if unlinked is not None:
        _paired(brief, unlinked, fields)
        return _publish_report(opened, _report_name(len(links) + 1), fields, body, handoff=True, admitted=True)
    pairing, raw = planning_pairing(brief)
    if pairing == PREFLIGHT:
        fields['preflight_ticket_sha256'] = hashlib.sha256(raw).hexdigest()
        _retain(root / preflight_copy(fields['preflight_ticket_sha256']), raw)
    return _publish_report(opened, _report_name(len(links) + 1), fields, body, handoff=True)


def _retain(path, raw):
    """Keep the bound Ready ticket bytes before the report binds them, so an interruption can restore them."""
    try:
        publish(path, raw.decode('utf-8'))
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.read_bytes() != raw:
            raise Failure('original_mismatch', 'The retained preflight ticket differs from the bound bytes') from None


def block_ticket(args):
    opened = layout('open', args.record, '--worktree', args.root)
    if not opened['factory_run']:
        raise Failure('dispatch_identity', 'Blocking a ticket requires a factory delivery pin')
    root = Path(opened['delivery_root'])
    brief_path = Path(opened['ticket_run'])
    _reject_symlinks(brief_path, 'Unsafe ticket brief')
    body = _read_body(args.body)
    require_markdown(body, 'Describe why the ticket is blocked, without frontmatter', 'invalid_report')
    evidence = _read_evidence(args.evidence)
    # Serialize with replacement dispatch publication, ownership transfer and report revisions.
    with locked(Path(opened['record']).parent), locked(root):
        brief, _ = read_brief(brief_path)
        validate_history(brief)
        owner = ownership(opened, brief)[-1]
        require_owner_attempt(owner, args.attempt)
        scope = _current_scope(opened, owner)
        ticket = _inspect_ticket(SimpleNamespace(**scope, root=Path(opened['planning_root']),
                                                attempt=args.attempt, worktree=opened['worktree']))
        require_owner_ticket(ticket, owner)
        if _launch(ticket['dispatch'], ticket_claim(ticket, owner['owner'], owner['sha256'])) != (True, False):
            raise Failure('launch_claim_invalid', 'Expected the original matching ticket launch claim')
        execution.guard(ticket['dispatch'])
        fields = _fields(ticket, evidence)
        identity = owner_identity(opened, owner)
        linked = _linked(opened, brief, identity)
        unlinked = None if linked is not None else _unlinked(opened, brief, identity)
        if linked is None and unlinked is None:
            # Admission asks only before a handoff is published. Finishing a published one keeps the writer,
            # integrity and pairing checks, but a hold resolved since must not make its immutable report unfinishable.
            from .objective import require_blockable
            require_blockable(opened, brief, args.decision)
        if args.decision:
            fields['decision'] = args.decision
        link = _report(opened, brief, fields, body, linked, unlinked)
        fields.update(report=str(root / link['path']), report_sha256=link['sha256'])
        digest = publish_or_recover(Path(ticket['outcome']), render(fields, body))
    return result({**fields, 'outcome_sha256': digest}, judgment_required=(
        'Verify the blocker, reconcile unresolved work and effects, and obtain separate authorization for any transition or replacement.',))


def validate_blocked_link(opened, ticket, link, report):
    outcome, body = read_ticket_outcome(Path(ticket['outcome']))
    path = Path(opened['delivery_root']) / link['path']
    check_blocked_link(report, outcome, body, expected=lambda: _fields(ticket, report.get('evidence')),
                       path=str(path), link_sha256=link['sha256'], report_body=lambda: read_report(path)[1])
