"""Recovery: retiring an orphaned attempt and adopting its successor."""
from ....core import Failure


RECOVERY_STEPS = {'hold': 'held', 'refresh': 'held', 'preserve': 'preserved', 'retire': 'retired',
                  'adopt': 'adopted', 'reauthorize': 'adopted'}
NEXT_RECOVERY = {None: 'held', 'held': 'preserved', 'preserved': 'retired', 'retired': 'adopted', 'adopted': 'held'}


def recovery_event_valid(event, state, previous, name, digest, number, ticket):
    """Whether a recovery event legally follows the state before it in the immutable ledger."""
    stage = event['state']
    refresh = event.get('refresh_of')
    renewed = event.get('reauthorizes')
    return not (name != f'{number:06}-{digest}.json' or event['previous'] != previous
                or event['source']['ticket'] != ticket
                or refresh and (stage != 'held' or refresh != previous or state['state'] == 'adopted'
                                or event['source']['run'] != state['source']['run'])
                or renewed and (stage != 'adopted' or renewed != previous or state['state'] != 'adopted'
                                or event['successor'] != state['successor'])
                or not refresh and not renewed and stage != NEXT_RECOVERY[state and state['state']]
                or not refresh and stage == 'held' and state and event['source']['run'] != state['successor']
                or stage != 'held' and event['source'] != state['source']
                or stage in ('retired', 'adopted') and event['snapshot'] != state['snapshot'])


def successor_eligible(state, root, run):
    """Whether a run is the adopted successor of an orphan in this planning checkout."""
    return (state['state'] == 'adopted' and state['successor'] == run
            and state['planning_root'] == root)


def require_successor(state, root, run, *, standalone, reuses_worktree):
    """Refuse delivery of a recovered ticket to anyone but its authorized successor in a new worktree.

    reuses_worktree() says whether the delivery checkout is the orphan's own.
    """
    if standalone or not successor_eligible(state, root, run) or reuses_worktree():
        raise Failure('recovery_hold', 'Only the authorized successor may deliver in a new worktree')


def recovery_authorization(authorized_by, reason):
    """The authorizer and basis a recovery decision records."""
    if not authorized_by.strip() or not reason.strip():
        raise Failure('authorization_required', 'Identify the authorizer and the basis for this decision')
    return dict(authorized_by=authorized_by, reason=reason)


def same_planning(pinned, now):
    """Whether the planning an adoption was authorized for is still there.

    It names its intake by ID only: which text of it counts is Intake's answer (ADR-046). An adoption from before pinned the
    note's bytes as `source`; while its ticket's note is unchanged so is the link to the intake, and those bytes no longer count.
    """
    if 'source' in pinned:
        now = {key: value for key, value in now.items() if key != 'intake'}
        pinned = {key: value for key, value in pinned.items() if key != 'source'}
    return pinned == now


def require_ready_successor(facts):
    """Refuse a successor without a committed Ready ticket and a confirmed intake."""
    if facts['status'] != 'Ready' or not facts['confirmed'] or not facts['planning_verified']:
        raise Failure('invalid_recovery', 'Successor needs a committed Ready ticket and confirmed intake')


def require_initial_successor(fields, run, ticket):
    """Refuse a successor start without its initial assignment."""
    if (fields.get('run'), fields.get('ticket'), fields.get('attempt')) != (run, ticket, 1):
        raise Failure('invalid_recovery', 'Missing initial successor assignment')


def holds_extend(prior, live, hashes, holds):
    """Whether the live hold ledger extends the recorded one and keeps every recorded attempt's effects."""
    if hashes[:len(prior)] != prior:
        return False
    effects = {item.get('attempt'): item.get('effects') for item in live}
    return all(old.get('attempt') and effects.get(old['attempt']) == old.get('effects')
               for old in holds)


def require_resolved_holds(source):
    """Refuse to retire an orphan with unresolved external effects."""
    if any(item['state'] != 'resolved' for item in source['holds']):
        raise Failure('recovery_hold', 'Unresolved external effects cannot be cleared by retirement')


def require_orphan_pin(pin, delivery, source):
    """Refuse an archived delivery locator that conflicts with the orphan's worktree."""
    if (pin.get('delivery_root') != delivery or pin.get('run') != source['run']
            or pin.get('ticket') != source['ticket']):
        raise Failure('invalid_recovery', 'Archived delivery locator conflicts with this worktree')


def require_bound_adoption(fields, state):
    """Refuse a dispatch that does not bind the ticket's current adoption decision."""
    if fields.get('recovery') != (state and state.get('adoption', state['digest'])):
        raise Failure('invalid_recovery', 'Dispatch must bind the original adoption decision')


def require_new_run(successor, orphan):
    """Refuse a successor that reuses the orphan's run ID."""
    if successor == orphan:
        raise Failure('invalid_recovery', 'Do not reuse the orphan run ID')


def recovery_step(action, state, source, *, orphan, successor, root, previous=None, authorized_by=None, reason=None,
                  snapshot=None, writers_inactive=False, effects_cleared=False, extends):
    """The next recovery decision's fields and whether it retries the recorded one, or why it is refused.

    extends() says whether the source's hold ledger extends the recorded one.
    """
    target = RECOVERY_STEPS[action]
    if not source or source['run'] != orphan:
        raise Failure('invalid_recovery', 'Expected this ticket’s current orphan run')
    retry = state and state['state'] == target
    fields = dict(state=target, source=source)
    if action == 'refresh':
        fields.update(recovery_authorization(authorized_by, reason), refresh_of=previous)
        retry = retry and state.get('refresh_of') == previous
        if not retry and (not state or state['digest'] != previous or state['state'] == 'adopted'
                          or any(source[k] != state['source'][k] for k in ('run', 'record', 'worktree'))
                          or not extends()):
            raise Failure('invalid_recovery', 'Refresh must retain the current orphan identity and effect history')
    elif action == 'reauthorize':
        if state['state'] != 'adopted' or not successor_eligible(state, root, successor):
            raise Failure('invalid_recovery', 'Only the same successor can renew planning authority')
        retry = state.get('reauthorizes') == previous
        if not retry and state['digest'] != previous:
            raise Failure('invalid_recovery', 'Renew the current planning decision only')
        fields.update(reauthorizes=previous, adoption=state.get('adoption', state['digest']))
    elif target == 'held' and not retry:
        if state and (state['state'] != 'adopted' or state['successor'] != orphan):
            raise Failure('recovery_hold', 'Resolve the previously recorded orphan first')
    elif (not state or state['source'] != source or not retry and NEXT_RECOVERY[state['state']] != target):
        raise Failure('invalid_recovery', 'Unexpected recovery step or changed source; inspect the retained state')
    if target in ('retired', 'adopted'):
        if snapshot != state['snapshot']:
            raise Failure('invalid_recovery', 'Decision must name the exact preserved snapshot')
        fields.update(recovery_authorization(authorized_by, reason), archive=state['archive'], snapshot=snapshot)
        if target == 'retired':
            if not writers_inactive or not effects_cleared:
                raise Failure('authorization_required', 'Confirm writer inactivity and independently reconciled effects')
            fields.update(writers_inactive=True, effects_cleared=True)
        else:
            fields.update(successor=successor, planning_root=root)
    return fields, retry


def require_same_retry(state, fields):
    """Refuse a retried recovery decision that conflicts with the recorded one."""
    if any(state.get(k) != value for k, value in fields.items()):
        raise Failure('invalid_recovery', 'Conflicting retry of a recorded decision')


# `.omp` and `.claude` hold each harness's skill links and its local settings, never the product (ADR-030).
SECRET_NAMES = frozenset({'.git', '.sdlc', '.software-factory', '.omp', '.claude', '.agents', '.aws', '.ssh', '.npmrc',
                          '.netrc', '.pypirc', '.git-credentials', 'id_rsa', 'id_ed25519'})


def excluded(parts):
    """Whether a path, by its parts, is factory state or a likely secret that preservation never copies."""
    for part in parts:
        name = part.lower()
        if (name in SECRET_NAMES or
                name.startswith(('.env', 'secret', 'credential')) or
                name.endswith(('.env', '.pem', '.key', '.p12', '.pfx'))):
            return True
    return False
