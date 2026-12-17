"""Ticket transitions."""
from ...core import Failure

STATUSES = ('Draft', 'Ready', 'In Progress', 'Blocked', 'Done', 'Cancelled')
TRANSITIONS = {('Ready', 'In Progress'), ('Blocked', 'In Progress'),
               ('In Progress', 'Blocked'), ('In Progress', 'Done')}


def require_authorization(authorize, reason):
    """Whether a ticket transition is authorized with a reason; Failure('authorization_required') otherwise."""
    if not authorize or not reason or not reason.strip():
        raise Failure('authorization_required', 'Explicit authorization and a reason are required')


def require_recovery_branch(recovery, branch):
    """Whether a recovered ticket transitions from its authorized successor planning branch; Failure('invalid_recovery') otherwise."""
    if recovery['planning'].get('branch') != branch:
        raise Failure('invalid_recovery', 'Return to the authorized successor planning branch')


def admit_transition(old, to, reason, body):
    """Whether a ticket may move from status old to to; Failure naming why not."""
    if not isinstance(old, str) or old not in STATUSES:
        raise Failure('invalid_ticket', 'Expected a canonical ticket status')
    if (old, to) not in TRANSITIONS:
        raise Failure('invalid_transition', 'Requested ticket transition is not permitted')
    if to == 'Blocked' and reason not in body:
        raise Failure('blocker_missing', 'Record the blocker reason in the ticket body before blocking')


def require_brief_pin(brief, opened):
    """Whether the delivery brief belongs to the planning pin; Failure('dispatch_identity') otherwise."""
    if brief.get('record') != opened['record']:
        raise Failure('dispatch_identity', 'Delivery brief differs from the planning pin')


def require_preflight(to, preflight):
    """Whether starting a ticket carries its capability preflight attestation; Failure('preflight_required') otherwise."""
    if to == 'In Progress' and not preflight:
        raise Failure('preflight_required', 'Explicit capability preflight attestation is required')


def require_closure(to, manifest):
    """Whether finishing a ticket names its verified closure manifest; Failure('closure_required') otherwise."""
    if to == 'Done' and not manifest:
        raise Failure('closure_required', 'A verified closure manifest is required')


def journal_pin(history, record):
    """Whether the journal's latest delivery of a ticket, which must be record, is complete; Failure('dispatch_identity') otherwise."""
    if not history or history[-1].get('record') != record:
        raise Failure('dispatch_identity', 'Delivery record differs from the planning journal')
    return history[-1].get('handoff', {}).get('outcome_status') == 'COMPLETE'


def single_pin(record, candidate):
    """The one open planning pin of a ticket: candidate, or Failure('dispatch_identity') when one was already found."""
    if record:
        raise Failure('dispatch_identity', 'Reconcile multiple planning pins for this ticket')
    return candidate


def blocking_record(record, assigned):
    """The delivery record a block applies to: the planning pin or the assigned record, which must agree."""
    if record and assigned and assigned != record:
        raise Failure('dispatch_identity', 'Use the pinned planning delivery record')
    return record or assigned


def require_pin_identity(opened, ticket, root):
    """Whether an opened delivery record pins this ticket and planning checkout; Failure('dispatch_identity') otherwise."""
    if opened['ticket'] != ticket or opened['planning_root'] != str(root):
        raise Failure('dispatch_identity', 'Use the pinned ticket and planning checkout')
