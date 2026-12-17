"""Run: the pin, its brief and who may write to them."""
import re

from ....core import Failure
from ...assignment import orchestrated
from .ownership import require_owner_process


PLANNING_OPERATIONS = ('project inspect', 'intake validate', 'ticket validate', 'ticket transition')
DELIVERY_OPERATIONS = ('run', 'round', 'dispatch', 'artifact', 'binding', 'evidence', 'handoff', 'review', 'gate',
                       'retry', 'objective', 'continuity', 'hold', 'closure', 'assignment reconcile')


def assigned_attempt(role, assigned, attempt):
    """The ticket attempt a caller acts for: a ticket orchestrator always acts for its assigned attempt."""
    if role == 'ticket_orchestrator':
        if attempt and attempt != assigned:
            raise Failure('dispatch_identity', 'Attempt differs from the ticket dispatch')
        return assigned
    return attempt


def delivery_access(data, planning, paths=None):
    """The roots, operations and writes a delivery permits; paths are a factory assignment's own records."""
    writes = {'ticket': planning['path'] if planning else None}
    access = {
        'planning': {'root': data['planning_root'], 'operations': list(PLANNING_OPERATIONS), 'writes': writes},
        'delivery': {'root': data['worktree'], 'operations': list(DELIVERY_OPERATIONS)},
    }
    if paths is not None:
        access['planning']['operations'] += ['assignment inspect-ticket', 'question create']
        access['delivery']['operations'].append('assignment block-ticket')
        access['dispatch'] = paths['dispatch']
        access['feedback_root'] = paths['feedback']
        writes.update(outcome=paths['outcome'], question='question create', feedback=None)
    return access


def require_assigned_record(role, assigned, record):
    """Refuse to initialize a run other than the delivery record a ticket orchestrator was assigned."""
    if (role == 'ticket_orchestrator' or assigned) and (not record or record != assigned):
        raise Failure('dispatch_identity', 'Use run init --record with the assigned delivery record')


def require_pinned_run(data, run, ticket, factory_run):
    """Refuse a pin whose run, ticket or factory run differs from the request."""
    if data['run'] != run or data['ticket'] != ticket:
        raise Failure('invalid_layout', 'Pinned run and ticket must match')
    if factory_run and data['factory_run'] != factory_run:
        raise Failure('invalid_layout', 'Pinned factory run must match')


def require_assigned_owner(assigned, owner):
    """Refuse an owner other than the assigned ticket orchestrator."""
    if assigned != owner:
        raise Failure('dispatch_identity', 'Use the assigned ticket orchestrator as owner')


def initial_ownership(latest):
    """The (attempt, historical) owner records a factory run starts from: the original and, if replaced, the latest."""
    owners = [(1, latest > 1)]
    if latest > 1:
        owners.append((latest, False))
    return owners


def require_successor_pin(adoption, history):
    """Refuse to start an adopted successor without a pinned factory assignment."""
    if adoption and not history:
        raise Failure('invalid_recovery', 'Successor requires a pinned factory assignment')


def require_latest_assignment(attempt, latest):
    """Refuse a handover to any but the latest ticket assignment."""
    if attempt != latest:
        raise Failure('dispatch_identity', 'Use the latest ticket assignment')


def require_advancing(attempt, history):
    """Refuse a handover that does not advance current ownership."""
    if attempt <= history[-1]['attempt']:
        raise Failure('dispatch_identity', 'Replacement attempt must advance current ownership')


def require_replacement_owner(entry, owner, digest):
    """Refuse a handover whose owner or dispatch digest differs from the replacement assignment."""
    if entry['owner'] != owner or entry['sha256'] != digest:
        raise Failure('dispatch_identity', 'Replacement identity, digest or attempt mismatch')


def require_independent(writer, owner, never_launched):
    """Refuse a ticket owner that wrote a launched handoff of its own delivery."""
    if writer == owner and not never_launched():
        raise Failure('review_independence', 'Replacement conflicts with an existing assignment')


def require_brief_writer(opened, name, owner, env, ticket=None):
    """Refuse a brief writer other than the run's owner: the active ticket owner, or the standalone owner.

    ticket is the active ticket on a factory run, whose owner process `require_owner_process` decides.
    """
    role = env.get('SOFTWARE_FACTORY_COMPONENT')
    if opened['factory_run']:
        require_owner_process(env, dict(owner, owner=name), ticket)
    elif (role not in (None, 'factory_orchestrator')
          or env.get('SOFTWARE_FACTORY_WORKER_NAME') not in (None, '', name)
          or any(env.get('SOFTWARE_FACTORY_' + key) not in (None, '', opened[field])
                 for key, field in (('DELIVERY_RECORD', 'record'), ('RUN_ID', 'run'), ('TICKET_ID', 'ticket')))):
        raise Failure('dispatch_identity', 'Expected the standalone run owner')


def require_pinned_brief(brief, opened, body=None):
    """Refuse a brief that does not match the delivery pin, or, when given, has an empty body."""
    if (body is not None and not body.strip()) or any(brief.get(k) != opened[k] for k in ('record', 'run', 'ticket')):
        raise Failure('invalid_brief', 'Brief does not match the delivery pin')


def correction_scope(test_correction, scope, staged):
    """The scope a test correction renews: the named one, or the whole ticket on an unstaged route."""
    if scope is not None and not test_correction:
        raise Failure('invalid_route', 'Use --correction-scope only with --test-correction')
    if test_correction and scope is None and not staged:
        return 'ticket'
    return scope


def require_resumable_brief(fields, record, opened):
    """Refuse a ticket brief that does not match the pinned run."""
    if (fields.get('record') != record or fields.get('run') != opened['run'] or
            fields.get('ticket') != opened['ticket'] or not isinstance(fields.get('rounds'), list)):
        raise Failure('brief_invalid', 'Ticket brief does not match the pinned run')


def assignment_identity(item, dispatch, outcome):
    """Whether a round assignment names its pinned paths, identity and a dispatch digest."""
    assignment, attempt, writer, digest = (item.get(key) for key in ('assignment', 'attempt', 'writer', 'sha256'))
    return not (not isinstance(assignment, str) or not isinstance(writer, str) or type(attempt) is not int or
                item.get('dispatch') != dispatch or item.get('outcome') != outcome or
                not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest))


def owner_assigned(writer, history, never_launched):
    """Refuse a launched handoff assigned to one of the ticket's orchestrators."""
    if orchestrated(history, writer) and not never_launched():
        raise Failure('review_independence', 'Ticket orchestrator assigned to a handoff')


RECOGNIZED_OUTCOMES = ('COMPLETE', 'BLOCKED', 'APPROVED', 'REQUEST_CHANGES')


def accepts_outcome(expected, actual, status, role):
    """Whether a bound original is an accepted producer that later reviews may reference."""
    return expected == actual and status == 'COMPLETE' and role in ('author', 'fixer', 'verifier')


def retry_findings(prerequisite, state):
    """The violation and judgment a resumed run owes a prerequisite's retry budget."""
    violation = judgment = None
    if state['unknown']:
        violation = {'code': 'retry_unknown', 'message': f'Unresolved unknown retry state: {prerequisite}'}
    if state['haltEquivalent']:
        judgment = f'Confirm a materially different action or resolution for {prerequisite}'
    return violation, judgment
