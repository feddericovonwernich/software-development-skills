"""Starting a ticket over: what holds it after its earlier delivery ended elsewhere, and what lets it start (ADR-047)."""
import re

from ....core import Failure

# What may follow each event of a ticket's restart ledger. A second restart needs a newer retired orphan, or replaces one that
# was decided on another history. A second start follows one whose dispatch was lost before its launch.
FOLLOWS = {None: ('left', 'restart'), 'left': ('left', 'restart'), 'restart': ('restored', 'restart'),
           'restored': ('started', 'restart'), 'started': ('started', 'restart')}
STATEMENTS = ('writers_inactive', 'effects_cleared')


def restart_event_valid(event, state, name, digest, number, ticket):
    """Whether an event legally follows the ones before it in a ticket's restart ledger."""
    kind = event['kind']
    return (name == f'{number:06}-{digest}.json' and event['ticket'] == ticket
            and event['previous'] == (state and state['digest'])
            and kind in FOLLOWS[state and state['kind']]
            and (kind not in ('restored', 'started') or event['restart'] == state['restart'])
            and (kind != 'restart' or not state or state['kind'] == 'left' or bool(event['recovery'])
                 or event.get('replaces') == state['restart']))


def next_restart_state(state, event, digest):
    """The state after one more event: its fields, the restart they belong to and every old branch known so far."""
    old = [*(state['old'] if state else ()), *(tuple(item) for item in event.get('branches', ()))]
    decided = state['decided'] if state and event['kind'] != 'restart' else event if event['kind'] == 'restart' else None
    return dict(event, digest=digest, old=sorted(set(old)), decided=decided,
                restart=digest if event['kind'] == 'restart' else event.get('restart'))


def standing_restart(state, run, root, *, contains, dispatched, traces):
    """The state as it counts for a run in the checkout root. contains(commit) says whether that checkout's history has it.

    A start used the restart up only if its dispatch is there: dispatched() says so for this run's own, and traces() lists what
    is left of another's. A restart belongs to the history it was decided on:
    a checkout without it can hold an older Ready version, which the owner did not look at. There the state is `elsewhere`.
    """
    if state and state['kind'] == 'started':
        used = dispatched if (state['run'], state['planning_root']) == (run, root) else traces
        state = state if used() else dict(state, kind='restored')
    if state and state['kind'] in ('restart', 'restored') and not contains(state['decided']['head']):
        state = dict(state, elsewhere=True)
    return state


def require_restart_history(state):
    """Refuse to go on with a restart in a checkout whose branch does not have what it was decided on."""
    if state and state.get('elsewhere'):
        decided = state['decided']
        raise Failure('recovery_hold', f"This ticket was started over on the branch {decided['branch']}, and this checkout lacks its commit "
                                       f"{decided['head'][:12]}. Go on where that commit is, or have the owner repeat `factory ticket restart` here")


def require_restarted(state, run, root, *, recovered, standalone):
    """Refuse to start or go on with a ticket that its restart ledger holds. A cleared ticket gets no authority from it."""
    if not state or recovered and state['kind'] == 'started':
        return
    if state['kind'] == 'left':
        raise Failure('recovery_hold', 'The earlier delivery of this ticket was left behind in another checkout. Once the owner says '
                                       'that it is over, use `factory ticket restart`')
    require_restart_history(state)
    if state['kind'] == 'restart':
        raise Failure('recovery_hold', 'A restart of this ticket was interrupted. Repeat `factory ticket restart`')
    if standalone:
        raise Failure('recovery_hold', 'A restarted ticket starts from a coordinator, whose dispatch names its new branch and base')
    if state['kind'] == 'started' and (state['run'], state['planning_root']) != (run, root):
        raise Failure('recovery_hold', f"This ticket started over in run {state['run']} of {state['planning_root']}; resume that run")


def held_restart(state, run, root, *, recovered):
    """Why scheduling holds the ticket, or None."""
    try:
        require_restarted(state, run, root, recovered=recovered, standalone=False)
    except Failure as exc:
        return str(exc)
    return None


def names_restart(state, run, root):
    """The restart that this run's first dispatch of the ticket names and uses up, if any."""
    if state and (state['kind'] == 'restored' or state['kind'] == 'started' and (state['run'], state['planning_root']) == (run, root)):
        return state['restart']
    return None


def restart_basis(state, recovery, traces, *, successor, authorized, statements):
    """What says that the earlier delivery is over: the recovery decision, the mark of a move or the owner's statements.

    successor says whether this run is the one that adopted the orphan. If the history of its restart is gone before the first
    dispatch, that run decides again and then renews the adoption; nobody else can. traces() lists what this repository still holds of a delivery of the ticket.
    """
    if recovery and not (state and state['kind'] == 'started' and state['decided']['recovery'] == recovery['digest']):
        again = recovery['state'] == 'adopted' and successor and state and state.get('elsewhere')
        if recovery['state'] != 'retired' and not again:
            step = {'adopted': f"resume its run {recovery.get('successor')}"}.get(recovery['state'], 'finish `factory recovery` up to `retire`')
            raise Failure('recovery_hold', f"Recovery holds this ticket as {recovery['state']}; {step}")
        return dict(authorized, recovery=recovery['digest'], left=None)
    if state and state['kind'] == 'started':
        raise Failure('recovery_hold', f"This ticket already started over in run {state['run']}; resume that run")
    found = traces()
    if found:
        raise Failure('delivery_exists', f"This repository still holds a delivery of the ticket: {'; '.join(found)}. Resume its run "
                                         'with `start-software-factory --resume-run`; if its planning checkout is gone, use orphan '
                                         'recovery; otherwise the owner decides')
    if not all(statements.values()):
        raise Failure('authorization_required', 'This command cannot see the place of the earlier delivery. The owner states with '
                                                '--writers-inactive and --effects-cleared that nobody works on it there and that its '
                                                'external effects are reconciled')
    return dict(authorized, **statements, recovery=None, left=state and state['digest'])


def base_problem(old, base):
    """Why a new delivery may not start from a commit: it holds the last commit that only the old delivery has.

    old are the old branches as (name, tip, own commits), own being None when it cannot be known; base are the commits that
    the chosen one has and the shared base branch lacks, or None. Returns (problem, what a person has to judge).
    """
    doubts, shared = [], set()
    for name, tip, own in old:
        if own is None or base is None:
            doubts.append(f'Which commits only {name} ({tip[:12]}) has could not be read here')
        elif tip in own and tip in base:
            return f'it contains {tip[:12]}, the last commit of the earlier delivery on {name}', doubts
        else:
            shared |= own & base
    if not old:
        doubts.append('The branches of the earlier delivery are not known here')
    if shared:
        doubts.append(f"The base holds {len(shared)} commits of the earlier delivery: {', '.join(sorted(one[:12] for one in shared)[:10])}")
    return None, doubts


def kept_start(fields):
    """What every later dispatch of a delivery keeps of how its first one started over."""
    return {key: fields[key] for key in ('base_revision', 'restart') if key in fields}


def require_bound_start(fields, state, root):
    """Refuse a dispatch that does not name the ticket's restart, or whose starting commit is not a full commit ID."""
    restart = names_restart(state, fields['run'], root)
    if fields.get('restart') != restart or restart and 'base_revision' not in fields:
        raise Failure('invalid_recovery', 'Dispatch must name the restart of this ticket and the commit it starts from; prepare it again')
    if 'base_revision' in fields and not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', str(fields['base_revision'])):
        raise Failure('dispatch_identity', 'base_revision must be a full commit ID')
