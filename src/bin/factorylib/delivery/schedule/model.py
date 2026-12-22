"""Schedule decisions. Pure: the manifest, planning facts and ownership observations in, eligibility out.

The command reads the manifest, planning notes, recovery ledgers and the runtime; this module decides
which tickets may start side by side and whether a caller may own the factory schedule.
"""
from itertools import combinations
import posixpath

from ...core import Failure, component
from ...planning import is_process_improvement, ticket_type
from ..assignment import FACTORY_ORCHESTRATOR

# What the coordinator still has to judge after any inspection.
INSPECTION_JUDGMENT = 'Verify scope, dependency evidence, authorization, external holds and business priority independently.'
RESUME_JUDGMENT = 'Verify the old writer cannot act, the blocker is resolved and replacement is authorized.'


# Ownership

def require_coordinator(component_name, worker, ticket):
    """Whether the caller's identity is the factory coordinator, which alone may own the schedule."""
    if component_name != FACTORY_ORCHESTRATOR or worker or ticket:
        raise Failure('schedule_identity', 'Expected the factory coordinator in its Herdr pane')


# What identifies the owner itself. Its pane and process change when its session is moved or reopened.
_LOCATION = ('pane', 'process')
# What `process` answers for one that can no longer act.
_ENDED = ('gone', 'different_boot')


def owner_record(run, pane, factory_run, env, session_path, harness=None, process=None):
    """The scheduling owner this caller would pin, with its native session when the protocol needs one.

    session_path(value) returns the canonical transcript path or None when it is not a native session file;
    it is asked only when the owner names a session path. `harness` names the agent harness of a session
    named by its id when it is not the default one; an OMP owner keeps the pin it always had (ADR-027).
    `process` is the harness process its launcher recorded; without a session it proves nothing and is left out.
    """
    owner = {'run': run, 'pane': pane, 'factory_run': factory_run}
    if env.get('SOFTWARE_FACTORY_EXECUTION_PROTOCOL') == '1':
        if env.get('SOFTWARE_FACTORY_OWNER_SESSION_ID'):
            owner['session_id'] = env['SOFTWARE_FACTORY_OWNER_SESSION_ID']
            if harness:
                owner['harness'] = harness
        elif env.get('SOFTWARE_FACTORY_OWNER_SESSION'):
            session = session_path(env['SOFTWARE_FACTORY_OWNER_SESSION'])
            if session is None:
                raise Failure('schedule_identity', 'Expected the native scheduling session')
            owner['session'] = session
        elif env.get('SOFTWARE_FACTORY_STARTUP_MODEL'):
            raise Failure('schedule_identity', 'Missing native scheduling session')
    if process is not None and names_session(owner):
        owner['process'] = process
    return owner


def names_session(owner):
    """Whether an owner names its native session, without which nobody can tell it from another."""
    return 'session' in owner or 'session_id' in owner


def own_session(pinned, owner):
    """Whether a pinned owner names this caller's own session, wherever it ran when it was recorded."""
    def itself(value):
        return {key: item for key, item in value.items() if key not in _LOCATION}
    return isinstance(pinned, dict) and names_session(owner) and itself(pinned) == itself(owner)


def may_adopt_owner(pinned, owner, instance):
    """Whether this caller may use the lock of its own session, pending its runtime when `adoption_moves` it.

    `instance` is what `process` answers for the recorded process, or None when the lock records none. Unless it is
    this caller's own, it must have ended: one session open in two processes is two coordinators, and a copy of a
    factory holds the sessions of an original that may still run. A caller without a process cannot adopt a lock that
    records one, since the lock would go on naming the ended process.
    """
    return own_session(pinned, owner) and (
        'process' not in pinned or 'process' in owner and (pinned['process'] == owner['process'] or instance in _ENDED))


def adoption_moves(pinned, owner):
    """Whether the owner's session now runs in another pane or process, so that the runtime must show it there."""
    return (pinned.get('pane') != owner['pane']
            or 'process' in pinned and pinned['process'] != owner.get('process'))


def adopted_owner_live(status, located, pane, settled):
    """Whether the pinned owner's session was rediscovered, live or settled, in this caller's pane."""
    return status in (*settled, 'working') and located == pane


def require_ended_owner(pinned, owner, instance, locate):
    """Whether a fresh coordinator session may take the lock an ended coordinator of its run left (ADR-042).

    `instance` is what `process` answers for the recorded process, or None when the lock records none. `locate()`
    returns the status and pane of its session now, and is asked only once that process ended. Taking the lock gives
    scheduling only: the ended coordinator's tickets and lanes are reconciled by their own rules. Each refusal names
    its cause and who can resolve it.
    """
    def refuse(cause, step):
        raise Failure('schedule_locked', f'Existing owner.lock: {cause}. {step}')
    own = own_session(pinned, owner)
    ask = 'Ask the owner, who checks that no other coordinator works on this run and decides; never move the lock yourself'
    again = 'Acquire again in a moment; if it repeats, ask the owner to check which panes show this session or cannot be identified'
    if not names_session(pinned):
        refuse('it names no session, so its coordinator cannot be recognized', ask)
    if not names_session(owner) or 'process' not in owner:
        refuse('this session records no process of its own', 'Start the coordinator with start-software-factory --resume-run')
    if instance is None:
        refuse('it records no process, so nothing here proves that its coordinator ended', ask)
    if own and pinned['process'] == owner['process']:
        refuse("it is this session's own, and Herdr does not show this session at work in this pane", again)
    if instance == 'live' and own:
        refuse(f"this session is also open in process {pinned['process']['pid']}, which holds it",
               'Continue there, or have the owner end that process, then acquire again')
    if instance == 'live':
        refuse(f"its coordinator's process {pinned['process']['pid']} is still running",
               'Continue in that session, or have the owner end that process, then acquire again')
    if instance not in _ENDED:
        refuse('its process cannot be observed from here: another factory, container or PID namespace recorded it', ask)
    status, pane = locate()
    if own and status != 'missing':
        refuse("it is this session's own, and Herdr does not show this session at work in this pane", again)
    if status == 'unknown' and pinned['pane'] == owner['pane']:
        refuse('its process ended, but this session runs in the pane it names, so Herdr cannot tell whether its session is '
               'still open', 'Have the owner start the coordinator again with start-software-factory --resume-run while this '
               'pane is open, and then close this one')
    if status == 'unknown':
        refuse('its process ended, but Herdr cannot identify every pane, so its session may still be open; it was last in '
               f'pane {pinned["pane"]}', 'Have the owner find the pane it cannot identify and close it if the ended '
               'coordinator left it, then acquire again')
    if status != 'missing':
        refuse(f'its session is still open in pane {pane}',
               'Continue in that session, or have the owner close that pane, then acquire again')


# The manifest

def manifest_header(data):
    """Whether a decoded manifest has a positive limit, tickets and holds; returns them."""
    if (not isinstance(data, dict) or type(data.get('limit')) is not int or data['limit'] < 1
            or not isinstance(data.get('tickets'), list) or not isinstance(data.get('holds'), list)):
        raise Failure('invalid_manifest', 'Manifest requires a positive limit, tickets and holds')
    return data['limit'], data['tickets'], data['holds']


def ticket_identity(item, seen):
    """The ID of a manifest ticket, refusing a non-object or a duplicate of an ID in seen (which it extends)."""
    if not isinstance(item, dict):
        raise Failure('invalid_manifest', 'Ticket must be an object')
    identifier = component(item.get('id'))
    if identifier in seen:
        raise Failure('invalid_manifest', f'Duplicate ticket: {identifier}')
    seen.add(identifier)
    return identifier


def ticket_project(item, identifier, selected):
    """The project whose planning records a manifest ticket is checked against, or None."""
    slug = item.get('project')
    if selected and identifier == selected[0]:
        if slug is not None and slug != selected[1]:
            raise Failure('invalid_manifest', 'Scheduling project differs from the selected ticket')
        slug = selected[1]
    return slug


def require_canonical_ticket(in_tickets_folder, entity):
    """Whether a resolved planning note is a canonical scheduling ticket."""
    if not in_tickets_folder or entity != 'ticket':
        raise Failure('invalid_ticket', 'Expected a canonical scheduling ticket')


def planning_facts(meta, violations, verified):
    """The scheduling fields a ticket's current planning records establish."""
    return dict(status=meta.get('status'), queue=meta.get('queue'),
                confirmed=not violations, planning_verified=verified)


def merge_planning(item, facts):
    """Whether a manifest ticket agrees with its planning facts; adds them to it."""
    if any(key in item and item[key] != value for key, value in facts.items()):
        raise Failure('invalid_manifest', 'Scheduling fields conflict with current planning records')
    item.update(facts)


def require_ticket_fields(item, identifier):
    """Whether a manifest ticket has every scheduling field and well-formed, distinct, non-self dependencies."""
    if (not isinstance(item.get('status'), str) or not item['status'].strip() or
            'queue' not in item or (item['queue'] is not None and not isinstance(item['queue'], str)) or
            any(type(item.get(key)) is not bool for key in ('confirmed', 'planning_verified', 'active', 'pi_authorized')) or
            any(not isinstance(item.get(key), list) for key in ('dependencies', 'writes', 'effects'))):
        raise Failure('invalid_manifest', f'Incomplete ticket: {identifier}')
    deps = set()
    for dep in item['dependencies']:
        if not isinstance(dep, dict) or type(dep.get('verified')) is not bool:
            raise Failure('invalid_manifest', f'Invalid dependency: {identifier}')
        dep_id = component(dep.get('id'))
        if dep_id in deps or dep_id == identifier:
            raise Failure('invalid_manifest', f'Duplicate or self dependency: {identifier}')
        deps.add(dep_id)


def write_scope(values):
    """The declared write paths that name an exact absolute path, and whether any other leaves the scope unknown."""
    candidates = []
    unknown = False
    for value in values:
        if not isinstance(value, str) or not value.strip() or any(c in value for c in '*?[]') or not posixpath.isabs(value):
            unknown = True
        else:
            candidates.append(value)
    return candidates, unknown


def effect_scope(values):
    """The named external effects, and whether an unnamed or wildcard one leaves the scope unknown."""
    effects = set()
    unknown = False
    for value in values:
        if not isinstance(value, str) or not value.strip() or value.strip().lower() in ('unknown', '*'):
            unknown = True
        else:
            effects.add(value.strip())
    return effects, unknown


def held_effects(attempt, values):
    """The hold an unresolved external effect places: its attempt, effects and whether it holds everything."""
    effects, unknown = effect_scope(values)
    return attempt, effects, unknown or not effects


def manifest_hold(item, attempts):
    """The hold a manifest entry places, or None when it is resolved; refuses invalid or duplicate attempts."""
    if not isinstance(item, dict) or not isinstance(item.get('effects'), list) or item.get('state') not in ('unknown', 'resolved'):
        raise Failure('invalid_manifest', 'Invalid external effect hold')
    attempt = component(item.get('attempt'))
    if attempt in attempts:
        raise Failure('invalid_manifest', f'Duplicate hold attempt: {attempt}')
    attempts.add(attempt)
    hold = held_effects(attempt, item['effects'])
    return hold if item['state'] == 'unknown' else None


def effective_limit(limit, override):
    """The concurrency limit after a command-line override, which may only lower it."""
    if override is not None:
        if override < 1:
            raise Failure('invalid_limit', 'Concurrency limit must be positive')
        limit = min(limit, override)
    return limit


# Eligibility

def conflict(left, right):
    """Why two tickets may not run side by side: (item, paths, effects, unknown path, unknown effects) each."""
    _, paths_a, effects_a, unknown_path_a, unknown_effect_a = left
    _, paths_b, effects_b, unknown_path_b, unknown_effect_b = right
    reasons = []
    if unknown_path_a or unknown_path_b:
        reasons.append('unknown write scope')
    elif any(a == b or a in b.parents or b in a.parents for a in paths_a for b in paths_b):
        reasons.append('overlapping write paths')
    if unknown_effect_a or unknown_effect_b:
        reasons.append('unknown effect scope')
    elif effects_a & effects_b:
        reasons.append('overlapping effects: ' + ', '.join(sorted(effects_a & effects_b)))
    return reasons


def require_resumable(opened, root, identifier, selected, resumed, item):
    """Whether a blocked or journaled ticket may resume: selected once, pre-start, Ready or Blocked, in this planning root."""
    if (opened['planning_root'] != root or identifier not in selected or identifier in resumed
            or not item or item['status'] not in ('Ready', 'Blocked')):
        hint = ('; a released owner\'s accepted BLOCKED handoff on an In Progress ticket is reconciled first with '
                'ticket reconcile-blocked SLUG ID --authorize --reason TEXT') if item and item['status'] == 'In Progress' else ''
        raise Failure('invalid_resume', f'Expected one selected pre-start Ready or Blocked ticket per planning pin{hint}')


def require_resume_binding(prior, attempt, dispatch_sha):
    """Whether the resume names the attempt and dispatch of the current ownership."""
    if str(prior['attempt']) != attempt or prior['sha256'] != dispatch_sha:
        raise Failure('invalid_resume', 'Attempt or dispatch digest differs from current ownership')


def eligibility(limit, tickets, holds, resumed, orphaned):
    """Which tickets may start now and why the others are held.

    tickets are (item, paths, effects, unknown path, unknown effects), holds (attempt, effects, unknown),
    resumed the IDs being resumed and orphaned the IDs whose recovery has no authorized successor.
    Returns the active IDs, available slots, eligible IDs, held reasons by ID and pairwise conflicts.
    """
    active = [ticket for ticket in tickets if ticket[0]['active']]
    by_id = {ticket[0]['id']: ticket[0] for ticket in tickets}
    available = max(0, limit - len(active))
    held = {}
    eligible = []
    conflicts = []
    for left, right in combinations(tickets, 2):
        reasons = conflict(left, right)
        if reasons:
            conflicts.append({'tickets': [left[0]['id'], right[0]['id']], 'reasons': reasons})
    for ticket in tickets:
        item, paths, effects, unknown_path, unknown_effects = ticket
        identifier = item['id']
        reasons = []
        if identifier in orphaned:
            reasons.append('orphan recovery requires an authorized successor')
        if item['active']:
            reasons.append('already active')
        elif available == 0:
            reasons.append('no available slots')
        if item['status'] != 'Ready' and identifier not in resumed:
            reasons.append('ticket is not Ready')
        if not item['confirmed']:
            reasons.append('intake is not confirmed')
        if not item['planning_verified']:
            reasons.append('planning is not verified')
        for dep in item['dependencies']:
            if not dep['verified']:
                reasons.append(f"dependency not verified: {dep['id']}")
            dependency = by_id.get(dep['id'])
            if dependency and (dependency['status'] != 'Done' or dependency['active']):
                reasons.append(f"dependency not complete or still active: {dep['id']}")
        if is_process_improvement(ticket_type(identifier), item['queue']) and not item['pi_authorized']:
            reasons.append('process improvement requires explicit authorization')
        if unknown_path:
            reasons.append('unknown write scope')
        if unknown_effects:
            reasons.append('unknown effect scope')
        for attempt, blocked, unknown in holds:
            if unknown or unknown_effects or effects & blocked:
                reasons.append(f'unresolved external effect hold: {attempt}')
        for other in active:
            if other is not ticket:
                for reason in conflict(ticket, other):
                    reasons.append(f"active {other[0]['id']}: {reason}")
        if reasons:
            held[identifier] = reasons
        else:
            eligible.append(identifier)
    return [t[0]['id'] for t in active], available, eligible, held, conflicts


def selection_violations(selected, available, eligible, held, conflicts):
    """Why a selection of tickets may not start together: duplicates, capacity, ineligible tickets and conflicts."""
    violations = []
    if len(selected) != len(set(selected)):
        violations.append({'code': 'duplicate_selection', 'message': 'Ticket IDs must be distinct'})
    if len(selected) > available:
        violations.append({'code': 'capacity_exceeded', 'message': 'Selected tickets exceed available slots'})
    for identifier in dict.fromkeys(selected):
        if identifier not in eligible:
            reasons = held.get(identifier, ['ticket is not in the manifest'])
            violations.append({'code': 'ticket_not_eligible', 'message': f"{identifier}: {'; '.join(reasons)}"})
    chosen = set(selected)
    for pair in conflicts:
        if set(pair['tickets']) <= chosen:
            violations.append({'code': 'ticket_conflict', 'message': f"{', '.join(pair['tickets'])}: {'; '.join(pair['reasons'])}"})
    return violations


def require_owner_shape(owner, run, factory_run):
    """Whether a pinned scheduling owner belongs to this run and carries only owner fields."""
    if (not isinstance(owner, dict) or owner.get('run') != run or owner.get('factory_run') != factory_run
            or set(owner) - {'pane', 'run', 'factory_run', 'session', 'session_id', 'harness', 'process'}):
        raise Failure('continuity_owner', 'Invalid factory scheduling owner')
