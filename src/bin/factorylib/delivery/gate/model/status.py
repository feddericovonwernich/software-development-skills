"""Review status: what one gate decision's review still needs, and who acts next (ADR-016).

GateRound owns the answer. The facts come from its round ledger, the seats' accepted verdicts, the round's
approval (ADR-011), the staged proof preflight (ADR-018), the contextual route (ADR-019) and the retry budget
of the prerequisite its reviewers are dispatched under. A command gathers them; every surface asks this.
"""
from ...assignment import CHECKER, REVIEW_SEATS
from .checked import answer_reason, to_resolve
from .dispositions import DISPUTE_BOUND, rejection_route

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


def _rejected(facts):
    """The seats whose verdict routes the round. In a checked round only a BLOCKED one does, once both seats reported: its
    ruling decides what a REQUEST_CHANGES is worth (ADR-051)."""
    answer = facts.get('answer')
    if answer and answer['answer'] != 'operational':
        return []
    return [role for role, seat in sorted(facts['seats'].items())
            if seat.get('state') == 'accepted' and seat.get('verdict') in (('BLOCKED',) if answer else ('REQUEST_CHANGES', 'BLOCKED'))]


def _role(step, facts):
    """The reviewer a dispatching step would dispatch: the contextual route's and a new round's A, or the step's own."""
    route = facts.get('route')
    if step['action'] == 'open_round' or (route and step['action'] == route['action']):
        return 'contextual-a'
    command = step.get('command') or []
    if command[:2] == ['dispatch', 'prepare'] and len(command) > 3:
        return command[3]
    return None


def lane_stop(retry):
    """Whether a review lane's budget is the owner's (ADR-035): 'exhausted' when its round spent every reservation,
    'unreachable' when it spent its strategy and its capability slot cannot reach the continuing original reviewer,
    else None. The review status escalates by it, and an owner-approved reset renews only such a lane (#185)."""
    if retry.get('resolvedProgress'):
        return None  # Its next dispatch follows the round's resolution as verified progress (#187).
    if retry['exhausted']:
        return 'exhausted'
    if (retry['haltEquivalent'] and not retry['held'] and retry.get('reservable') is False
            and retry.get('strategiesUsed') and not retry.get('staleAttempt') and not retry.get('seriesHeld')):
        return 'unreachable'
    return None


def _owner(reason, facts, role, prerequisite, stop):
    """The owner's step for a lane whose budget stops (lane_stop): block with the decision; the owner may then renew the
    lane's budget, as for an exhausted implementation objective (#185). Not a lane whose decision the active route
    no longer has (onRoute): it is never dispatched again; nor one its budget's renewable says a reset cannot renew
    alone (RetryBudget's reset_scope). Another seat's attempt still to settle comes first: it is the coordinator's
    reconciliation, and a reset waits on it."""
    for peer, budget in sorted((facts.get('budgets') or {}).items()):
        stale = (budget.get('retry') or {}).get('staleAttempt')
        if peer != role and stale:
            return _settle(peer, budget.get('prerequisite'), stale, facts)
    command = ['retry', 'inspect', facts['record'], prerequisite]
    if facts.get('onRoute') is False:
        return _next('exhausted', 'owner', f'{reason}; block with the specific owner decision.', command, can_block=True)
    if ((facts.get('budgets') or {}).get(role) or {}).get('renewable') is False:
        return _next('exhausted', 'owner', f'{reason}; block with the specific owner decision. Its prerequisite also '
                     'governs another lane, shared before ADR-035, so no reset renews it.', command, can_block=True)
    return dict(_next('exhausted', 'owner', f'{reason}; block with the specific owner decision. The owner may then renew '
                      "the lane's budget (retry reset-request).", command, can_block=True),
                resetAction='request_reset', lane=dict(role=role, prerequisite=prerequisite, stop=stop))


def _settle(role, prerequisite, stale, facts):
    """The coordinator's step for a seat's attempt prepared in an earlier round, or already settled or accepted."""
    return _next('reconcile', 'coordinator', f"The review prerequisite {prerequisite} of {role} holds attempt "
                 f"{stale['attempt']} of {stale['assignment']}, prepared in an earlier round, or already settled or accepted: "
                 "reconcile its round and settle the dispatch where it is eligible (dispatch settle); a "
                 "preparation the round never registered never launched. Then record the attempt's outcome "
                 "(retry record) before another dispatch of the lane.",
                 ['assignment', 'reconcile', stale['round']] if stale['round'] else ['retry', 'inspect', facts['record'],
                                                                                     prerequisite])


def _budget(candidate, facts, role=None):
    """A dispatching action under its reviewer's exhausted or halted budget becomes its escalation. role: the reviewer, where
    the step does not say it.

    Each review seat has its own budget (ADR-035): the one its latest reviewer was dispatched under. A seat whose
    budget has spent its strategy and whose capability slot no lane can take (a continuing original reviewer takes
    no retry model) is the owner's, as an exhausted one is.
    """
    if candidate['action'] not in _DISPATCHING:
        return candidate
    role = role or _role(candidate, facts)
    budget = (facts.get('budgets') or {}).get(role) or {}
    retry, prerequisite = budget.get('retry'), budget.get('prerequisite')
    if not retry:
        return candidate
    stop = lane_stop(retry)
    if stop == 'exhausted':
        return _owner(f'The review prerequisite {prerequisite} of {role} is exhausted', facts, role, prerequisite, stop)
    if retry.get('staleAttempt'):
        return _settle(role, prerequisite, retry['staleAttempt'], facts)
    if retry.get('seriesHeld'):
        return _next('reconcile', 'coordinator', f"The contextual series of {role} is held ({retry['seriesHeld']}): "
                     'reconcile it before reserving or preparing another dispatch.', ['retry', 'inspect', facts['record'], prerequisite])
    if retry['haltEquivalent'] and not retry['held'] and 'reservable' in retry and retry['reservable'] is None:
        return _next('reconcile', 'coordinator', f'The review prerequisite {prerequisite} of {role} is halted, and its '
                     'contextual series is held: reconcile the series before another dispatch.',
                     ['retry', 'inspect', facts['record'], prerequisite])
    if stop == 'unreachable':
        return _owner(f'The review prerequisite {prerequisite} of {role} has spent its strategy, and its capability '
                      'slot cannot reach the continuing original reviewer', facts, role, prerequisite, stop)
    if retry.get('resolvedProgress'):
        return candidate
    if retry['haltEquivalent'] and not retry['held']:
        return _next('retry', 'coordinator', f'The review prerequisite {prerequisite} of {role} is halted; reserve one '
                     f"of {', '.join(retry['actions'])} with retry record before another {role} dispatch.",
                     ['retry', 'inspect', facts['record'], prerequisite])
    return candidate


def unsettled_review(facts, unfinished=()):
    """The status of a checked round that is over but whose lanes still hold an attempt to settle, or None (B6): the next
    decision's admission refuses while one does, so the review stays in sight until it is recorded. A round is over once it
    is approved, or once the active route no longer has its decision; unfinished then names its assignments that are
    neither accepted nor settled."""
    for role, budget in sorted(facts['budgets'].items()):
        stale = (budget['retry'] or {}).get('staleAttempt')
        if stale:
            return dict(facts, rejected=[], next=_settle(role, budget['prerequisite'], stale, facts))
    if unfinished:
        return dict(facts, rejected=[], next=_next(
            'reconcile', 'coordinator', f"The active route no longer has this decision: accept what {', '.join(unfinished)} "
            'submitted, or settle the dispatch (dispatch settle). Nothing else is asked here.', None))
    return None


def _outdated(facts):
    """The step of a round that ended because a decision before it changed: a lane that was prepared on it can no longer
    launch, so it is settled first; then the work goes on in a new round."""
    lost = next((seat for _, seat in sorted(facts['seats'].items()) if seat.get('state') == 'prepared'), None)
    if lost:
        return _next('settle', 'coordinator', f"{answer_reason(facts['answer'])}. {lost['assignment']} can no longer launch: settle "
                     'its dispatch.', ['dispatch', 'settle', lost['dispatch'], '--authorized', '--never-launched', '--reason', 'REASON'])
    blocks, gaps = to_resolve(facts['answer'])
    who = 'a fixer' if gaps else 'the author or a fixer'
    more = f", resolve {', '.join([*blocks, *gaps])} of its ruling," if blocks or gaps else ''
    return _next('new_round', 'coordinator', f"{answer_reason(facts['answer'])}. Get those approved, let {who} check the work "
                 f'against them{more} and review it in a new round.',
                 ['round', 'create', facts['record'], facts['gate'], str(facts['number'] + 1), '--scope', facts['scope']])


def _stopped(facts, budgets):
    """The step of a review that no lane can work on: an unknown effect holds it, or a budget with an ambiguous attempt."""
    if facts.get('effects_unknown'):
        return _next('hold', 'coordinator', 'An unknown external effect holds every review launch: reconcile it. '
                     'The ticket may stop meanwhile.', ['hold', 'inspect', facts['record']], can_block=True)
    unknown = [budget for _, budget in sorted(budgets.items()) if budget['retry'] and budget['retry']['unknown']]
    if not unknown:
        return None
    prerequisite = unknown[0]['prerequisite']
    return _next('reconcile', 'coordinator', f'The review prerequisite {prerequisite} has an ambiguous attempt.',
                 ['retry', 'inspect', facts['record'], prerequisite])


def _pending(role, seat, link):
    """The step of a lane that is prepared, at work or done, and not accepted yet."""
    result = 'ruling' if role == CHECKER else 'verdict'
    if seat['state'] == 'prepared':
        return _next('launch', 'coordinator', f'Launch the prepared {role} dispatch.', ['dispatch', 'inspect', seat['dispatch']])
    if seat['state'] == 'submitted':
        return _next('accept', 'coordinator', f'Verify and accept the submitted {role} {result}.',
                     ['handoff', 'accept', link, seat['assignment'], str(seat['attempt'])])
    return _next('await', 'reviewer', f'Wait for the {role} {result}.')


def _checker_step(link, budgets, reason):
    return _next('prepare', 'coordinator', reason,
                 ['dispatch', 'prepare', link, CHECKER, '--prerequisite', budgets.get(CHECKER, {}).get('prerequisite') or 'PREREQUISITE',
                  '--assignment', 'ASSIGNMENT', '--attempt', 'ATTEMPT', '--body', 'BODY'])


def look_status(facts):
    """The status of the last look at what the reviews left open, once every gate is approved, or None where nothing waits
    for it (ADR-052). It is no review: only what stops closure is asked here.

    facts: as review_status reads them, with current, whether round looks at the product and the items as they are now;
    asked, the ids of its items whose answer the owner owes before closure; fix, those the owner wants fixed now.
    """
    record, link, budgets = facts['record'], facts['round'], facts['budgets']
    state = (facts['seats'].get(CHECKER) or {}).get('state', 'absent')
    step, ruled = _stopped(facts, budgets), False
    if step is None and not facts['current']:
        step = _next('open_round', 'coordinator', 'Every gate is approved, and the reviews left items open: open the last look at them.',
                     ['leftover', 'look', record])
    elif step is None and state in ('absent', 'settled'):
        step = _checker_step(link, budgets, 'Prepare the checker of the last look.')
    elif step is None and state != 'accepted':
        step = _pending(CHECKER, facts['seats'][CHECKER], link)
    elif step is None and facts['fix']:
        step, ruled = _next('correct', 'coordinator', f"The owner wants {', '.join(facts['fix'])} fixed now: open a round on the "
                            'decision that owns the work, and renew its gates. A new last look follows.'), True
    elif step is None and facts['asked']:
        step, ruled = _next('ask', 'owner', f"{', '.join(facts['asked'])} is serious on the finished product: the owner says whether it is "
                            'fixed now, becomes an issue or goes to a place of their own. Ask, or block with the question.',
                            ['review', 'answer-request', record, '--leftover', facts['asked'][0], '--goes', 'fix|issue|PLACE|URL'],
                            can_block=True), True
    if step is None:
        return None
    step = _budget(step, facts, CHECKER)
    if step['action'] == 'exhausted':
        step['reason'] += (' Or the owner lets the ticket close without the last look, item by item (review answer-request '
                           '--without-last-look).')
    return dict(facts, rejected=[], rejection=dict(ruled=True) if ruled else None, next=step)


def review_status(facts):
    """The review status of one gate decision whose latest round is not approved, and its next action.

    facts: record, round (its path), number, gate, scope, mode, binding; seats, each required role's latest
    assignment with its state and accepted verdict; approval (approved, failure); preflight (ready,
    findings, or error); prerequisite and retry, the latest reviewer's budget, and budgets, each required review
    seat's own {prerequisite, retry} (ADR-035);
    route, the contextual recommendation for this round; rejection, rejection_route's answer for its
    current rejection (ADR-017) or ruling_route's for a checked round, whose round_answer is answer (ADR-051);
    effects_unknown; onRoute, whether the active route still has the decision. Returns
    the facts with next = {action, actor, canBlock, reason, command}.
    """
    record, link = facts['record'], facts['round']
    budgets = facts.get('budgets') or {}
    stopped = _stopped(facts, budgets)
    pending = [role for role, seat in sorted(facts['seats'].items()) if seat.get('state') in ('prepared', 'active', 'submitted')]
    if stopped:
        step = stopped
    elif facts.get('rejection') or _rejected(facts):
        # ADR-017: the route of the current rejection; without its facts, an untriaged one.
        step = facts.get('rejection') or rejection_route(None, dict(record=record, round=link, roles=_rejected(facts),
                                                                    disputes=0))
    elif (facts.get('answer') or {}).get('answer') == 'outdated' and not {'active', 'submitted'} & {
            facts['seats'][role]['state'] for role in pending}:
        step = _outdated(facts)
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
    elif facts.get('route'):
        route = facts['route']
        actor = 'owner' if route['action'] == 'request_decision' else 'coordinator'
        command = ['review', 'resolve', route['dispatch']] if route.get('dispatch') else None
        step = _next(route['action'], actor, route['reason'], command, can_block=route['canBlock'])
    elif _missing(facts):
        roles = _missing(facts)
        held = {role: reason for role in roles
                if (reason := (budgets.get(role, {}).get('retry') or {}).get('seriesHeld'))}
        if len(held) < len(roles):  # Another seat does not wait for the held one (ADR-043).
            roles = [role for role in roles if role not in held]
        waits = ''.join(f' {role} waits: {reason}.' for role, reason in held.items() if role not in roles)
        step = _next('prepare', 'coordinator', f"Prepare {', '.join(roles)} on this round.{waits}",
                     ['dispatch', 'prepare', link, roles[0], '--prerequisite',
                      budgets.get(roles[0], {}).get('prerequisite') or 'PREREQUISITE',
                      '--assignment', 'ASSIGNMENT', '--attempt', 'ATTEMPT', '--body', 'BODY'])
    elif pending:
        step = _pending(pending[0], facts['seats'][pending[0]], link)
    elif (facts.get('answer') or {}).get('answer') == 'check':
        step = _checker_step(link, budgets, 'Both verdicts are in: prepare the checker on this round.')
    else:
        failure = facts['approval'].get('failure') or {}
        step = _next('reconcile', 'coordinator', f"The round is not approved: {failure.get('message', 'unknown')}",
                     ['review', 'check', link, '--binding', facts['binding']])
    held = step['action'] == 'hold' and (facts.get('route') or {}).get('cause') == 'dispute_bound'
    if facts.get('disputeBound') and (step['action'] in _DISPATCHING + ('launch',) or held):
        # ADR-017: no reviewer is admitted on a binding whose disputes reached the bound (admit_review), whichever seat
        # rejects now and on any round of it, and no prepared one launches (dispatch reserve): the owner adjudicates;
        # a corrected binding is another key.
        step = rejection_route(None, dict(record=record, round=link, roles=[], disputes=DISPUTE_BOUND))
    return dict(facts, rejected=_rejected(facts), next=_budget(step, facts))
