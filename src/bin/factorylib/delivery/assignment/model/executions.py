"""Writer executions."""
from uuid import UUID

from ....core import Failure
from .vocabulary import FACTORY_ORCHESTRATOR, TICKET_ORCHESTRATOR

EXECUTION_TERMINAL = ('released', 'retired')
EXECUTION_CLOSED = ('legacy', *EXECUTION_TERMINAL)
# The worker environment an execution must agree with, as SOFTWARE_FACTORY_<name>: field.
EXECUTION_ENVIRONMENT = (('RUN_ID', 'run'), ('TICKET_ID', 'ticket'), ('ASSIGNMENT_ID', 'assignment'),
                         ('WORKER_NAME', 'writer'), ('ATTEMPT', 'attempt'), ('DELIVERY_RECORD', 'record'))


def require_coordinator(dispatch, executing, managed, component_name):
    """Refuse a reservation from the dispatch's own execution, or from a managed process that is no coordinator."""
    if executing == dispatch or managed and component_name not in (FACTORY_ORCHESTRATOR, TICKET_ORCHESTRATOR):
        raise Failure('execution_stale', 'Only a coordinator may reserve a new execution')


def execution_binding(dispatch, fields, digest, claim, claim_sha, worktree):
    """The reserved execution of a dispatch and claim, refusing a claim that differs from its dispatch."""
    identity = {key: fields[key] for key in ('record', 'run', 'ticket', 'assignment', 'attempt', 'outcome')}
    if 'orchestrator' in fields:
        identity.update(role='ticket_orchestrator', scope='ticket', writer=fields['orchestrator'])
    else:
        identity.update({key: fields[key] for key in ('writer', 'role', 'scope', 'gate', 'round', 'binding', 'prerequisite')})
    expected = dict(dispatch=dispatch, assignment=identity['assignment'], name=identity['writer'], outcome=identity['outcome'])
    if (any(claim.get(k) != v for k, v in expected.items()) or type(claim['generation']) is not int
            or claim['generation'] != identity['attempt'] or claim['generation'] < 1
            or not isinstance(claim['execution_id'], str) or str(UUID(claim['execution_id'])) != claim['execution_id']):
        raise Failure('execution_invalid', 'Execution differs from its original dispatch')
    return dict(identity, dispatch=dispatch, dispatch_sha256=digest, claim_sha256=claim_sha,
                execution_id=claim['execution_id'], generation=claim['generation'], worktree=worktree, state='reserved')


def legacy_launch(events, claim):
    """Whether a launch predates the execution protocol, refusing a managed one missing its reservation or identity.

    `events` are the execution events present, by state; `claim` has passed `check_launch_claim`, or is
    empty when no claim exists.
    """
    if not events and not {'execution_id', 'generation'}.intersection(claim):
        return True
    if 'reserved' not in events or not {'execution_id', 'generation'} <= claim.keys():
        raise Failure('execution_invalid', 'Incomplete launch: reconcile the original reservation and claim')
    return False


def check_closing_event(name, state, event):
    """Refuse a release without an active, published execution, or a retirement after release or without a reason."""
    if name == 'released':
        if state != 'active' or not event.get('outcome_sha256'):
            raise Failure('execution_invalid', 'Release without an active execution and publication')
    elif state == 'released' or not isinstance(event['reason'], str) or not event['reason'].strip():
        raise Failure('execution_invalid', 'Invalid retirement history')


def execution_closed(state):
    """Whether an execution state no longer holds writer authority: legacy, released or retired."""
    return state in EXECUTION_CLOSED


def require_execution(info, dispatch, execution_id, generation):
    """Refuse a process that is not the assigned execution, dispatch and generation."""
    if (not info.get('execution_id') or dispatch != info['dispatch']
            or execution_id != info['execution_id'] or generation != str(info['generation'])):
        raise Failure('execution_stale', 'Expected the assigned execution, dispatch and generation')


def require_execution_environment(info, environ):
    """Refuse a worker environment whose run, ticket, assignment, writer, attempt or record differs from the execution."""
    for key, field in EXECUTION_ENVIRONMENT:
        if environ.get('SOFTWARE_FACTORY_' + key) not in (None, '', str(info[field])):
            raise Failure('execution_stale', f'Execution {field} differs from the reserved launch')


def require_slot(entries, expected):
    """Refuse an execution that no longer owns exactly one matching delivery or worker slot."""
    if len(entries) != 1 or not isinstance(entries[0], dict) or any(entries[0].get(k) != v for k, v in expected.items()):
        raise Failure('execution_stale', 'Execution no longer owns its assigned delivery or worker slot')


def unmanaged_legacy(info, managed):
    """Whether a legacy execution runs outside the execution protocol, so no authority applies."""
    return info['state'] == 'legacy' and not managed


def require_active(info, settled):
    """Refuse writer authority to an execution that is not active, or whose dispatch is settled."""
    if info['state'] != 'active' or settled:
        raise Failure('execution_stale', f"Execution {info['execution_id']} is {info['state']}; writer authority denied")


def require_retirement(info, reason, component_name, execution_id, generation):
    """Refuse a retirement without a reason, from a worker, or of another execution or generation."""
    if (not reason.strip() or component_name == 'worker'
            or info.get('execution_id') != execution_id or info.get('generation') != generation):
        raise Failure('execution_stale', 'Retirement requires the exact execution and an independent decision')


def require_worktree(info, worktree):
    """Refuse a transition from another worktree than the authorized one."""
    if info['worktree'] is not None and info['worktree'] != worktree:
        raise Failure('execution_stale', 'Use the original authorized worktree')


def replayed(current, target, info, reason):
    """Whether the transition already happened, refusing a retirement replay with another reason."""
    if current != target:
        return False
    if target == 'retired' and reason != info['reason']:
        raise Failure('execution_conflict', 'Conflicting replay of an immutable writer decision')
    return True


def require_transition(current, target):
    """Refuse a transition out of a closed state, or a release of an execution that is not active."""
    if current not in ('reserved', 'active') or target == 'released' and current != 'active':
        raise Failure('execution_stale', f'Cannot transition {current} execution to {target}')


def require_pinned_launch(opened, info, settled):
    """Refuse an activation for another run or ticket than the pin, or of a settled dispatch."""
    if any(opened[k] != info[k] for k in ('run', 'ticket')) or settled:
        raise Failure('execution_stale', 'Launch does not match the pinned delivery')


def require_ticket_handoff(fields, info):
    """Refuse a ticket handoff without a final status, or that differs from its execution."""
    if (fields.get('status') not in ('COMPLETE', 'BLOCKED') or
            any(fields.get(k) != info[k] for k in ('dispatch', 'dispatch_sha256', 'claim_sha256', 'writer', 'assignment', 'attempt'))):
        raise Failure('execution_held', 'Ticket handoff differs from the original execution')
