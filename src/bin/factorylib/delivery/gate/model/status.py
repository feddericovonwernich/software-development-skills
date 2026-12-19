"""Review status: what one gate decision's review still needs, and who acts next (ADR-016).

GateRound owns the answer. The facts come from its round ledger, the seats' accepted verdicts, the round's
approval (ADR-011), the staged proof preflight (ADR-018), the contextual route (ADR-019) and the retry budget
of the prerequisite its reviewers are dispatched under. A command gathers them; every surface asks this.
"""
from ...assignment import REVIEW_SEATS, lane_seat
from .dispositions import rejection_route

# What a reviewer decides now, and what belongs to a later decision, by gate.
_NOW = {
    'architecture': ['The design satisfies the requirements within the lifecycle stage and operating boundaries.'],
    'plan': ['The staged plan: its slices, their order and that together they cover the requirements.'],
    'tests': ['The tests express the requirements in scope and would fail on the original behavior.',
              'The baseline proof (RED, existing or not applicable) observed at the exact starting revision bound here.'],
    'code': ['The implementation satisfies the approved tests within its write scope.',
             'Candidate GREEN: setup and behavior observed on the bound candidate revision.'],
    'documentation': ['The documentation matches the approved behavior and its operating boundaries.'],
    'final': ['The whole ticket: acceptance, closure evidence and the bound candidate snapshot.'],
}
_LATER = {
    'architecture': ['Tests and implementation: their own gates decide them.'],
    'plan': ["Each slice's tests and implementation, and candidate GREEN."],
    'tests': ['Candidate GREEN and integration: the code gate decides them, after this one. Do not request them here.'],
    'code': ['Whole-ticket acceptance and closure: the final decision.'],
    'documentation': ['Whole-ticket acceptance and closure: the final decision.'],
    'final': [],
}
_ARTIFACT = ('Identify the designated technical artifact by its role and digest, never by the path or round that '
             'captured it.')
_CHECKLIST = 'This round verifies a checklist; it authorizes no implementation.'

# A seat's state, as the ledger and its originals show it.
SEAT_STATES = ('absent', 'prepared', 'active', 'submitted', 'accepted', 'settled')
# The actions that dispatch another reviewer, and so spend the review prerequisite's budget.
_DISPATCHING = ('prepare', 'rereview', 'open_round')
# What a preflight remedy asks the coordinator to do.
_REMEDY = {'rebind': 'rebind', 'new_proof': 'new_proof', 'fix': 'correct', 'order': 'order'}


def review_obligations(gate, scope, staged, checklist):
    """What reviewers of this gate decision decide now, and what they must leave to a later decision.

    Returns dict(gate, scope, decision, now, later). staged says the route stages slices; checklist that
    the round verifies a checklist.
    """
    kind = 'plan' if gate == 'tests' and scope == 'plan' else gate
    now = list(_NOW.get(kind, ()))
    later = list(_LATER.get(kind, ()))
    if staged and scope.startswith('slice-'):
        now.append(f'Only slice {scope}: its write scope and its own proof; other slices are not this decision.')
        if gate == 'tests':
            now[1] = ("The baseline proof observed at this slice's exact predecessor revision (`revision`), "
                      'not the whole-ticket baseline.')
    if checklist:
        now.append(_CHECKLIST)
    now.append(_ARTIFACT)
    decision = f'{gate} for {scope}'
    return dict(gate=gate, scope=scope, decision=decision, now=now, later=later)


def obligations_footer(obligations):
    """The reviewer packet section that states the obligations of this gate decision."""
    lines = ['## Review obligations', '', f"Decide {obligations['decision']}. Decide now:"]
    lines += [f'- {item}' for item in obligations['now']]
    if obligations['later']:
        lines += ['', 'Not this decision:']
        lines += [f'- {item}' for item in obligations['later']]
    return '\n'.join(lines)


def _next(action, actor, reason, command=None, *, can_block=False):
    return dict(action=action, actor=actor, canBlock=can_block, reason=reason, command=command)


def _missing(facts):
    """The required seats with no live or accepted assignment."""
    return [role for role in sorted(REVIEW_SEATS[facts['mode']])
            if facts['seats'].get(role, {}).get('state', 'absent') in ('absent', 'settled')]


def _reserved(facts):
    """The step a pending retry reservation needs first, or None (ADR-034).

    A reservation binds its seat. It selects the dispatch, never authorizes it: when it is for the contextual
    seat, the resolver's route decides. For another seat, prepare that seat's missing role with the reserved
    assignment and attempt, then follow its dispatch through launch, verdict and acceptance to the retry's
    settlement, before any other seat, whose dispatch the budget would hold.
    """
    retry = facts.get('retry') or {}
    pending = retry.get('pending')
    if not pending or retry.get('unknown') or not pending.get('seat'):
        return None
    roles = [role for role in sorted(REVIEW_SEATS[facts['mode']]) if lane_seat(facts['gate'], role) == pending['seat']]
    if not roles or (facts.get('route') and 'contextual-a' in roles):
        return None
    if 'dispatch' not in pending:
        role = next((role for role in _missing(facts) if role in roles), None)
        if role is None:
            return None
        return _next('prepare', 'coordinator', f"Prepare {role} on this round: the reserved retry is for its seat "
                     f"{pending['seat']}.", ['dispatch', 'prepare', facts['round'], role,
                                             '--prerequisite', facts['prerequisite'], '--assignment',
                                             pending['assignment'], '--attempt', str(pending['attempt']),
                                             '--writer', 'WRITER', '--body', 'BODY'])
    role = next((role for role in roles if facts['seats'].get(role, {}).get('dispatch') == pending['dispatch']), None)
    if role is None:
        return None
    seat = facts['seats'][role]
    if seat['state'] == 'prepared':
        return _next('launch', 'coordinator', f'Launch the prepared {role} dispatch the reserved retry is bound to.',
                     ['dispatch', 'inspect', pending['dispatch']])
    if seat['state'] == 'active':
        return _next('await', 'reviewer', f'Wait for the {role} verdict of the reserved retry.')
    if seat['state'] == 'submitted':
        return _next('accept', 'coordinator', f'Verify and accept the submitted {role} verdict.',
                     ['handoff', 'accept', facts['round'], seat['assignment'], str(seat['attempt'])])
    # Accepted or settled: the retry stays pending until its settlement is recorded.
    return _next('settle_retry', 'coordinator', f'Record the settlement of the reserved {role} retry before another '
                 'reviewer dispatch.', ['retry', 'record', facts['record'], facts['prerequisite'], '--assignment',
                                       pending['assignment'], '--attempt', str(pending['attempt']),
                                       '--disposition', 'DISPOSITION'])


def _rejected(facts):
    return [role for role, seat in sorted(facts['seats'].items())
            if seat.get('state') == 'accepted' and seat.get('verdict') in ('REQUEST_CHANGES', 'BLOCKED')]


def _budget(candidate, facts):
    """A dispatching action under an exhausted or halted review prerequisite becomes its escalation."""
    retry = facts.get('retry')
    if candidate['action'] not in _DISPATCHING or not retry:
        return candidate
    prerequisite = facts['prerequisite']
    if retry['exhausted']:
        return _next('exhausted', 'owner', f'The review prerequisite {prerequisite} is exhausted; '
                     'block with the specific owner decision.', ['retry', 'inspect', facts['record'], prerequisite],
                     can_block=True)
    if retry['haltEquivalent'] and not retry['held']:
        return _next('retry', 'coordinator', f'The review prerequisite {prerequisite} is halted; reserve one of '
                     f"{', '.join(retry['actions'])} with retry record before another reviewer dispatch.",
                     ['retry', 'inspect', facts['record'], prerequisite])
    return candidate


def review_status(facts):
    """The review status of one gate decision whose latest round is not approved, and its next action.

    facts: record, round (its path), number, gate, scope, mode, binding; seats, each required role's latest
    assignment with its state and accepted verdict; approval (approved, failure); preflight (ready,
    findings, or error); prerequisite, the review prerequisite of its reviewers, and retry, its budget;
    route, the contextual recommendation for this round; rejection, rejection_route's answer for its
    current rejection (ADR-017); effects_unknown. Returns the facts with next = {action, actor, canBlock, reason, command}.
    """
    record, link = facts['record'], facts['round']
    retry = facts.get('retry')
    prerequisite = facts.get('prerequisite')
    pending = [role for role, seat in sorted(facts['seats'].items()) if seat.get('state') in ('prepared', 'active', 'submitted')]
    if facts.get('effects_unknown'):
        step = _next('hold', 'coordinator', 'An unknown external effect holds every review launch: reconcile it. '
                     'The ticket may stop meanwhile.', ['hold', 'inspect', record], can_block=True)
    elif retry and retry['unknown']:
        step = _next('reconcile', 'coordinator', f'The review prerequisite {prerequisite} has an ambiguous attempt.',
                     ['retry', 'inspect', record, prerequisite])
    elif _rejected(facts):
        # ADR-017: the route of the current rejection; without its facts, an untriaged one.
        step = facts.get('rejection') or rejection_route(None, dict(record=record, round=link, roles=_rejected(facts),
                                                                    disputes=0))
    elif facts['preflight'].get('ready') is None:
        error = facts['preflight'].get('error', {})
        step = _next('reconcile', 'coordinator', f"Cannot check the staged proof: {error.get('message', 'unknown')}",
                     ['gate', 'check', link, '--binding', facts['binding']])
    elif not facts['preflight']['ready']:
        finding = facts['preflight']['findings'][0]
        fields = ', '.join(f['field'] for f in facts['preflight']['findings'])
        step = _next(_REMEDY[finding['remedy']], 'coordinator',
                     f'The staged proof is incomplete ({fields}); no review can approve this binding.',
                     ['round', 'create', record, facts['gate'], str(facts['number'] + 1), '--scope', facts['scope']]
                     if finding['remedy'] == 'rebind' else None)
    elif _reserved(facts):
        step = _reserved(facts)
    elif facts.get('route'):
        route = facts['route']
        actor = 'owner' if route['action'] == 'request_decision' else 'coordinator'
        command = ['review', 'resolve', route['dispatch']] if route.get('dispatch') else None
        step = _next(route['action'], actor, route['reason'], command, can_block=route['canBlock'])
    elif _missing(facts):
        roles = _missing(facts)
        step = _next('prepare', 'coordinator', f"Prepare {', '.join(roles)} on this round.",
                     ['dispatch', 'prepare', link, roles[0], '--prerequisite', prerequisite or 'PREREQUISITE',
                      '--assignment', 'ASSIGNMENT', '--attempt', 'ATTEMPT', '--writer', 'WRITER', '--body', 'BODY'])
    elif pending:
        seats = facts['seats']
        role = pending[0]
        state = seats[role]['state']
        if state == 'prepared':
            step = _next('launch', 'coordinator', f'Launch the prepared {role} dispatch.',
                         ['dispatch', 'inspect', seats[role]['dispatch']])
        elif state == 'submitted':
            step = _next('accept', 'coordinator', f'Verify and accept the submitted {role} verdict.',
                         ['handoff', 'accept', link, seats[role]['assignment'], str(seats[role]['attempt'])])
        else:
            step = _next('await', 'reviewer', f'Wait for the {role} verdict.')
    else:
        failure = facts['approval'].get('failure') or {}
        step = _next('reconcile', 'coordinator', f"The round is not approved: {failure.get('message', 'unknown')}",
                     ['review', 'check', link, '--binding', facts['binding']])
    return dict(facts, rejected=_rejected(facts), next=_budget(step, facts))
