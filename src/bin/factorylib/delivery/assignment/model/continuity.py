"""Continuity of interrupted workers.

`settled` is the runtime adapter's settled agent states. Observations a command makes only on
the branch that needs them are callables, so it reads no more than before.
"""
from ....core import Failure
from .vocabulary import REVIEW_LANES
from .progress import implementation

# The outcome statuses whose receipt a settled worker's coordinator may be woken for.
WAKE_STATUSES = ('COMPLETE', 'APPROVED', 'REQUEST_CHANGES')


def published_worker(launch_state, accepted, status, execution_state, runtime, settled):
    """A worker's continuity once its outcome exists: (state, publication, action, wake).

    Refuses an accepted handoff whose launch state is not accepted. An unaccepted outcome waits for
    its execution's release; `wake` says whether its coordinator may be woken for the receipt.
    """
    if accepted and launch_state != 'accepted':
        raise Failure('continuity_original', 'Accepted handoff failed original validation')
    if accepted:
        return 'settled', 'accepted', None, False
    if execution_state not in ('legacy', 'released', 'retired'):
        return 'waiting', 'ready', 'await_release', False
    return 'settled', 'ready', 'validate_handoff', status in WAKE_STATUSES and runtime in settled


def unpublished_worker(accepted, claimed, launch_state, runtime, execution_state, session, settled, *,
                       partial, premature_exit, continued):
    """A worker's continuity while its outcome is missing: (state, publication, action).

    `partial()` says whether a receipt was published without its outcome; `premature_exit()` whether
    a second clean exit was recorded; `continued()` whether a continuation was claimed.
    """
    if accepted:
        raise Failure('continuity_original', 'Accepted outcome is missing')
    partial = partial()
    if not claimed and (partial or launch_state not in ('not_started', 'unclaimed')):
        raise Failure('continuity_original', 'No matching launch claim for this state')
    state = 'interrupted' if runtime in settled else runtime
    if state == 'missing' and not partial and execution_state == 'active' and session:
        return state, 'missing', 'reconcile_absence'
    if state in ('interrupted', 'missing') and not partial and premature_exit():
        return state, 'missing', 'reconcile_retirement'
    if state == 'interrupted' and not partial and continued():
        return state, 'missing', 'reconcile_continuation'
    return (state, 'partial' if partial else 'missing',
            'reconcile_publication' if state in ('interrupted', 'missing') else None)


def continuation_stop(stop, resumed, prior_sha256, worker, published):
    """What a worker continuation does with a native stop: (marker, action).

    `marker` is None to only report, 'continue' to claim the first clean stop, or 'exit' to record the
    resumed turn's exit. `prior_sha256` is the digest of the claimed continuation, None when unclaimed;
    `published()` whether the outcome or its receipt exists.
    """
    if resumed is not None and stop is None:
        raise Failure('continuity_held', 'Expected the session that resumed the assignment')
    if stop is None or prior_sha256 is not None and resumed is None:
        # Observing a claim, even after a restart, does not prove that its turn ran.
        return None, 'reconcile_continuation' if prior_sha256 is not None else 'continue_current_assignment'
    session, file = stop
    host = worker['session']
    if (worker['execution_state'] != 'active' or host.get('id') != session or host.get('path', file) != file
            or published()):
        raise Failure('continuity_held', 'Expected the active unpublished execution in its exact session')
    if resumed is not None:
        if prior_sha256 is None or prior_sha256 != resumed:
            raise Failure('continuity_held', 'Cannot identify the resumed continuation')
        return 'exit', 'reconcile_retirement'
    return 'continue', 'continue_current_assignment'


def require_continuable(fields, review):
    """Refuse continuing an assignment that is neither implementation nor review."""
    if not review and not implementation(fields):
        raise Failure('continuity_held', 'Only implementation and review assignments can continue')


def require_reconciled_owner(ticket, settled):
    """Refuse continuing a worker while its ticket owner is not settled or working with a delivery."""
    if ticket.get('coordinator') not in (*settled, 'working') or 'delivery' not in ticket:
        raise Failure('continuity_held', 'Reconcile the ticket owner first')


def require_interrupted(delivery, worker):
    """Refuse continuing a worker that is not the interrupted, unpublished cause of its delivery's attention."""
    if (delivery['state'] != 'attention' or not worker or worker['state'] != 'interrupted'
            or worker['publication'] != 'missing'
            or worker['action'] not in ('reconcile_publication', 'reconcile_continuation')
            or {v['code'] for v in delivery['violations']} != {'outcome_missing'}):
        raise Failure('continuity_held', 'Reconcile the original assignment and unresolved work')


def continuation_peers(worker, workers, assignments, role, review):
    """The closed writers beside a continuing worker, and the active contextual peer a fresh seat runs beside.

    Independent seats in the same bound round may review concurrently, never another implementation
    writer, another attempt or an uncertain publication. Returns (closed, active_peer).
    """
    peers = {row['dispatch'] for row in assignments
             if review and row['role'] in REVIEW_LANES and row['role'] != role}
    closed = []
    active_peer = None
    for other in workers:
        if other is worker:
            continue
        if other['publication'] in ('accepted', 'retired'):
            closed.append(other)
        elif not (other['dispatch'] in peers and other['publication'] in ('missing', 'ready')
                  and other['state'] in ('unclaimed', 'working', 'interrupted', 'waiting', 'settled')
                  and other.get('pane') != worker['pane']):
            raise Failure('continuity_held', 'Reconcile the original assignment and unresolved work')
        elif role == 'fresh-b' and (other['runtime'] == 'working' or
                other['state'] == 'interrupted' and other['execution_state'] == 'active'):
            if active_peer or other['execution_state'] != 'active':
                raise Failure('continuity_held', 'Reconcile the active contextual review execution')
            active_peer = other
    return closed, active_peer


def unattributed(closed, active_peer, predecessors):
    """The closed writers still to reconcile beside a working contextual peer.

    A retained session reports its current activity for every old launch. Attribute it only to the
    exact successor verified by the native chain: drop its accepted predecessors in the same live session.
    """
    if active_peer['runtime'] != 'working':
        return closed
    return (w for w in closed if not (
        w['dispatch'] in predecessors and w['publication'] == 'accepted' and w['runtime'] == 'working'
        and w.get('instance') == 'live' and w['pane'] == active_peer['pane']
        and w['session']['id'] == active_peer['session'].get('id')))


def require_delivery_authority(factory_run, planning, status):
    """Refuse continuing without active delivery authority: a factory run needs its planning ticket In Progress.

    `status()` reads the planning ticket's status.
    """
    if factory_run and not planning or planning and status() != 'In Progress':
        raise Failure('continuity_held', 'Expected active delivery authority')


def require_original_approvals(fields, approved_tests):
    """Refuse continuing code production whose test approvals changed; `approved_tests()` reads the current ones."""
    if fields['gate'] == 'code' and fields.get('approved_tests') != approved_tests():
        raise Failure('continuity_held', 'Reconcile original test approvals')


def require_assigned_model(fields, model):
    """Refuse continuing on another model than the one assigned."""
    if fields.get('model') != model:
        raise Failure('continuity_held', 'Reconcile the assigned model')
