"""Checked rounds: may this round advance, and if not, who acts next? (ADR-051)

GateRound owns the answer, and check_round asks it here; every other surface takes it and keeps no rule of its own.
Two reviewers report, a checker gives every finding a state, and that ruling alone routes the round. The rule is
pinned in a round when it is created: a round without the pin is judged by its two verdicts, as before.
"""
from ....core import Failure
from ...assignment import OPEN_STATES, finding_ref

RULING_RULE = 2  # New rounds. In one of rule 1 every gap holds again after an approval or a renewal (gaps_that_hold).
RULING_RULES = 1, RULING_RULE
NO_GAP, RISKY_GAPS, ANY_GAP = 'none', 'data-risk', 'any'  # Which gaps hold a round.
ANSWERS = ('approve', 'staff', 'check', 'outdated', 'operational', 'correct', 'ask', 'limit')
# How many review rounds a decision may end without approval before the owner is asked.
ROUND_LIMIT = 5


def checked_decision(gate, scope):
    """Whether a checker decides what blocks this decision: the staged plan, tests and code of a slice or the ticket."""
    if gate == 'tests':
        return True
    return gate == 'code' and scope != 'cumulative'


def pins_ruling(fields, factory_run):
    """Whether a new review round is judged by a ruling: a checked decision of a factory run, on the full path. A
    standalone delivery has no verified way to answer for the owner (B5)."""
    return bool(factory_run and 'manifest' in fields and fields.get('mode') == 'full' and not fields.get('checklist')
                and checked_decision(fields['gate'], fields['scope']))


def is_checked(fields):
    """Whether this round is judged by a ruling. The pin decides, never the date or the gate."""
    rule = fields.get('ruling_rule')
    if rule is None:
        return False
    if type(rule) is not int or rule not in RULING_RULES:
        raise Failure('unsupported_rule', f'This factory does not know ruling rule {rule!r}')
    return True


def item_prefix(gate, scope):
    """How the ids of a decision's own items begin. Each decision has its own, so ids are unique in the ticket."""
    if scope == 'plan':
        return 'P'
    letter = {'tests': 'T', 'code': 'C'}[gate]
    return letter if scope == 'ticket' else f"{letter}{scope.removeprefix('slice-')}-"  # slice-01 is not slice-001.


# A decision's history. Each row is one review round, in order: round (its path), gate, scope, checked, rule (its
# pin), verdicts (every accepted verdict: {role, sha256, verdict, findings, latest}), rulings (every accepted ruling, in order: {sha256, items,
# carried}), renewed (whether the decision was renewed after the row before) and approved(), asked only when it matters.

def _mine(history, gate, scope):
    return [row for row in history if (row['gate'], row['scope']) == (gate, scope)]


def may_approve(row):
    """Whether the verdicts or the ruling of a round could have approved it: approved() is asked only then."""
    latest = [item for item in row['verdicts'] if item['latest']]
    if not row['checked']:
        return bool(latest) and all(item['verdict'] == 'APPROVED' for item in latest)
    return (bool(row['rulings']) and all(item['verdict'] != 'BLOCKED' for item in latest)
            and not any(item['state'] in ('BLOCK', 'OWNER') for item in row['rulings'][-1]['items']))


def _approved(row):
    return may_approve(row) and row['approved']()


def series(rows):
    """The rounds of rows since the decision's last approval or renewal: those the limit counts."""
    start = 0
    for index in reversed(range(len(rows))):
        if _approved(rows[index]):
            start = index + 1
            break
        if rows[index]['renewed']:
            start = index
            break
    return rows[start:]


def gaps_that_hold(row, earlier):
    """Which gaps hold a round of tests: ANY_GAP in the first ruling its decision ever gets. In the first one after an approval
    or a renewal RISKY_GAPS, those about private data, security or lost data; under rule 1 any. In every other NO_GAP.
    earlier: the decision's rounds before it."""
    if not any(other['rulings'] for other in earlier):
        return ANY_GAP
    if not row['renewed'] and any(other['rulings'] for other in series(earlier)):
        return NO_GAP
    return ANY_GAP if row['rule'] == 1 else RISKY_GAPS


def standing(earlier, renewed, answers):
    """Where a decision stands before its next round: count, the rounds that ended without approval; allowed, five and
    what the owner granted; ruled, the last of these rounds that has a ruling. batch: the last ruled round, where gaps held it,
    and holds, which ones. A renewal does not end what they ask of a fixer (fixer_gaps), except in a round of rule 1.

    earlier: the decision's rounds, in order. renewed: whether it was renewed after them. answers: the owner's.
    """
    rows = [] if renewed else series(earlier)
    paths = {row['round'] for row in rows}
    granted = sum(item['rounds'] for item in answers if item['kind'] == 'rounds' and item['round'] in paths)
    last = next((index for index in reversed(range(len(earlier))) if earlier[index]['rulings']), None)
    batch, holds = None, NO_GAP
    if last is not None and (earlier[last]['rule'] != 1 or earlier[last]['round'] in paths):
        holds = gaps_that_hold(earlier[last], earlier[:last])
        batch = earlier[last] if holds != NO_GAP else None
    return dict(count=sum(1 for row in rows if row['verdicts']), allowed=ROUND_LIMIT + granted, batch=batch, holds=holds,
                ruled=next((row for row in reversed(rows) if row['rulings']), None))


def blocking(gate, scope, items, holds):
    """The ids of a ruling's items that block its round: (blocks, gaps). holds: which gaps do (gaps_that_hold), so that all
    are fixed in one batch (O5); never in a plan, nor when no test could show it (N6)."""
    blocks = [item['id'] for item in items if item['state'] == 'BLOCK']
    if gate != 'tests' or scope == 'plan' or holds == NO_GAP:
        return blocks, []
    return blocks, [item['id'] for item in items if item['state'] == 'GAP' and not item['untestable']
                    and (holds == ANY_GAP or item['data_risk'])]


def unanswered(ruling, answers):
    """The OWNER items of a ruling, and those of them nobody has answered. An answer names the ruling it answers."""
    owner = [item['id'] for item in ruling['items'] if item['state'] == 'OWNER']
    known = {item['item'] for item in answers if item['kind'] == 'item' and item['ruling'] == ruling['sha256']}
    return owner, [identity for identity in owner if identity not in known]


def round_answer(row, earlier, required, answers):
    """The one answer for a checked round, and the facts it rests on.

    row: the round, with bound(), whether it still binds the current approvals of the decisions before it. Where it does
    not, no lane can be prepared on it: a round that waits for one has ended without approval, `outdated` or at the limit.
    earlier: its decision's rounds before it; required: the roles its review mode seats; answers: the
    owner's recorded answers. An approving ruling approves although a reviewer asks for changes: the owner decided
    so. A BLOCKED verdict keeps its own route, since it says the review could not be done.
    """
    gate, scope = row['gate'], row['scope']
    before, holds = standing(earlier, row['renewed'], answers), gaps_that_hold(row, earlier)
    granted = sum(item['rounds'] for item in answers if item['kind'] == 'rounds' and item['round'] == row['round'])
    allowed = before['allowed'] + granted
    ended = before['count'] + 1  # This round, if it ends without approval.
    latest = {item['role']: item for item in row['verdicts'] if item['latest']}
    missing = sorted(set(required) - latest.keys())
    ruling = row['rulings'][-1] if row['rulings'] else None
    facts = dict(answer=None, count=before['count'], ended=before['count'], allowed=allowed, holds=holds, missing=missing,
                 ruling=ruling and ruling['sha256'], blocks=[], gaps=[], owner=[], unanswered=[])

    def answer(name, **found):
        return dict(facts, answer=name, **found)

    def lane(name, **found):
        if before['count'] >= allowed:
            return answer('limit', **found)
        if row['bound']():
            return answer(name, **found)
        over = before['count'] + bool(row['verdicts'])  # As standing() counts it.
        return answer('limit' if over >= allowed else 'outdated', **dict(found, ended=over))

    if missing:
        return lane('staff')
    if any(item['verdict'] == 'BLOCKED' for item in latest.values()):
        return answer('limit' if ended >= allowed else 'operational', ended=ended)
    if ruling is None:
        return lane('check')
    owner, waiting = unanswered(ruling, answers)
    blocks, gaps = blocking(gate, scope, ruling['items'], holds)
    found = dict(blocks=blocks, gaps=gaps, owner=owner, unanswered=waiting, ended=ended)
    if waiting:
        return answer('ask', **found)
    if owner:
        return lane('check', **found)  # Every question is answered: one more ruling on the same snapshot (P1).
    if not blocks and not gaps:
        return answer('approve', **found)
    return answer('limit' if ended >= allowed else 'correct', **found)


def unpinned_limit(row, earlier, answers):
    """The answer `limit` for a round from before the rule that ends its decision's last allowed round, or None. Everything
    else about such a round is its two verdicts' to say, but five rounds are five rounds, whoever judged them. One without a
    rejection can still be approved while it binds the current approvals (round_answer's bound())."""
    found = standing([*earlier, row], False, answers)
    if found['count'] < found['allowed']:
        return None
    if not any(item['latest'] and item['verdict'] != 'APPROVED' for item in row['verdicts']) and row['bound']():
        return None
    return dict(answer='limit', count=found['count'] - bool(row['verdicts']), ended=found['count'], allowed=found['allowed'],
                holds=gaps_that_hold(row, earlier), missing=[], ruling=None, blocks=[], gaps=[], owner=[], unanswered=[])


_REFUSALS = {
    'outdated': 'The round no longer binds the current approvals of the decisions before it, so it ended without approval',
    'staff': 'The round still needs the verdict of {missing}',
    'check': 'The round waits for the checker\'s ruling on its two verdicts',
    'operational': 'A reviewer reported BLOCKED: its disposition routes the round',
    'correct': 'The ruling asks for changes: {items}',
    'ask': 'The ruling waits for the owner\'s answer on {unanswered}',
    'limit': '{ended} of {allowed} review rounds ended without approval: the owner decides how this goes on',
}


def answer_reason(answer):
    """The answer in one sentence."""
    return _REFUSALS[answer['answer']].format(
        missing=' and '.join(answer['missing']), items=', '.join([*answer['blocks'], *answer['gaps']]),
        unanswered=', '.join(answer['unanswered']), allowed=answer['allowed'], ended=answer['ended'])


def check_answer(answer):
    """Refuse a round whose answer is not approve."""
    if answer['answer'] != 'approve':
        raise Failure('review_seats' if answer['answer'] == 'staff' else 'review_not_approved', answer_reason(answer))


def check_within_limit(before):
    """Refuse more work on a decision at its limit. before: standing()."""
    if before['count'] >= before['allowed']:
        raise Failure('round_limit', f"{before['count']} review rounds of this decision ended without approval, and "
                                     f"{before['allowed']} are allowed: ask the owner (review answer-request --rounds), "
                                     'or block the ticket with that decision')


def check_ruling_finished(found, unfinished):
    """Refuse a new round and producer work of a decision whose ruling is still to come, also at its limit: a ruling that
    lands on a superseded round would decide nothing, and its gaps would never block.

    found: the answer for the latest round, or None. unfinished: the decision's checker assignments that are neither
    accepted nor settled.
    """
    if unfinished:
        raise Failure('ruling_unfinished', f"The checker {', '.join(unfinished)} has not finished: accept its ruling, or settle "
                                           'it (dispatch settle), before the decision goes on')
    if found and found['answer'] == 'check' and found['owner']:
        raise Failure('ruling_due', f"There is an answer to {', '.join(found['owner'])}: prepare the checker on the same round first, "
                                    'which judges the work against the answer')


def to_resolve(answer):
    """What the latest round's ruling asks the next producer to resolve: the ids of its (blocks, gaps). A round that ended as
    outdated keeps them, since no other ruling comes on it. answer: the round's, or None."""
    if not answer or answer['answer'] not in ('correct', 'outdated'):
        return [], []
    return answer['blocks'], answer['gaps']


def asked(found, claim, role):
    """The round whose ruling the next producer answers, and the ids of its (blocks, gaps), or (None, [], []). Where the latest
    round asks for nothing, the claim that the next review round waits for is offered, so that a fixer can always meet it.
    found: the answer for the latest round, or None once that is over; claim: fixer_gaps()."""
    blocks, gaps = to_resolve(found)
    if blocks or gaps:
        return found['row'], blocks, gaps
    if claim is None or not claim['open'] or role == 'author' and claim['answered']:
        return None, [], []
    return claim['row'], [], claim['open']


def check_correction_role(gaps, role):
    """Refuse an author where the ruling left gaps: only a fixer's accepted outcome answers them (check_gaps_answered)."""
    if role == 'author' and gaps:
        raise Failure('fixer_required', f"The ruling left {', '.join(gaps)}: dispatch a fixer, who changes the tests or "
                                        'gives a reason for each')


def ruling_route(answer, record, link):
    """Who acts next on a round whose ruling, question or limit stops it, in the shape of rejection_route, or None: the
    round then waits for its seats or its checker, is approved, or its BLOCKED verdict's own disposition routes it.

    Without a ruling, or with an approving one, nothing asks for a correction and nothing is vetoed (O4, A2).
    """
    name = answer['answer']
    if name not in ('correct', 'ask', 'limit'):
        return None
    reason = f'{answer_reason(answer)}.'

    def route(action, actor, more, command=None, can_block=False):
        return dict(action=action, actor=actor, canBlock=can_block, reason=f'{reason} {more}', command=command,
                    disposition=None, disputed=False, ruled=True)

    if name == 'correct':
        who = 'a fixer' if answer['gaps'] else 'the author or a fixer'
        return route('correct', 'coordinator', f'Dispatch {who}: the task lists these items. The corrected artifact needs a new '
                     'round, with both reviews and a ruling.')
    if name == 'ask':
        return route('ask', 'owner', 'Record the answer (review answer-request), or block with the question.',
                     ['review', 'answer-request', record, link, '--item', answer['unanswered'][0], '--answer', 'ANSWER'], True)
    return route('limit', 'owner', 'They may grant more rounds (review answer-request), or block with the decision.',
                 ['review', 'answer-request', record, link, '--rounds', 'ROUNDS'], True)


# Items across the ticket's decisions.

def statements(history):
    """Every item's statements in order: {id: [{gate, scope, order, ruling, item, carried}]}. A carried statement only
    says whether the later decision found the mistake; it never decides the item (D2)."""
    found = {}
    for order, row in enumerate(history):
        for ruling in row['rulings']:
            for item in ruling['items']:
                found.setdefault(item['id'], []).append(dict(
                    gate=row['gate'], scope=row['scope'], round=row['round'], order=order, ruling=ruling['sha256'],
                    item=item, carried=item['id'] in ruling['carried']))
    return found


def _decides(said):
    """The statement that gives an item its state: the last of its own decision, or of the one that took it over."""
    return next(item for item in reversed(said) if not item['carried'])


def _closed_downstream(said, decided):
    """Whether a tests ruling covers this plan gap now: the last word of some tests decision since the plan's own ruling
    closes it. A code ruling never does: it says the mistake is absent, and the missing test stays missing (D2)."""
    last = {}
    for item in said:
        if item['carried'] and item['gate'] == 'tests' and item['order'] > decided['order']:
            last[item['scope']] = item['item']['state']
    return any(state in ('CLOSED', 'WRONG') for state in last.values())


def open_items(history, look=None):
    """Every item of the ticket that is still open, with the ruling that left it, in order of first statement. look: the
    accepted last look that counts now, or None: it is each item's latest statement (ADR-052)."""
    found = []
    for said in statements(history).values():
        decided = _decides(said)
        if decided['item']['state'] in OPEN_STATES and not _closed_downstream(said, decided):
            found.append(decided)
    if look is None:
        return found
    said = {item['id']: dict(item=item, ruling=look['sha256'], look=look['round']) for item in look['items']}
    found = [dict(entry, **said.get(entry['item']['id'], {})) for entry in found]
    return [entry for entry in found if entry['item']['state'] in OPEN_STATES]


def unruled_findings(history, gate=None, scope=None):
    """The findings no ruling gave a state: [{ref, gate, scope, round, role, title, why, ...}], of one decision or all.

    Every accepted verdict of a checked round counts, also a replaced, blocked or rebound one (O3, A3). A rejection from
    before the rule counts as one finding, named by its digest, unless its decision was approved since (N9).
    """
    covered = {ref for row in history for ruling in row['rulings'] for item in ruling['items'] for ref in item['from']}
    found = []
    for index, row in enumerate(history):
        if gate is not None and (row['gate'], row['scope']) != (gate, scope):
            continue
        if not checked_decision(row['gate'], row['scope']):
            continue
        for verdict in row['verdicts']:
            entry = dict(gate=row['gate'], scope=row['scope'], round=row['round'], role=verdict['role'],
                         outcome=verdict.get('outcome'))
            if row['checked']:
                rows = [dict(entry, ref=finding_ref(verdict['sha256'], item['id']), **item)
                        for item in verdict['findings']]
            elif verdict['verdict'] != 'APPROVED':
                rows = [dict(entry, ref=finding_ref(verdict['sha256']), title='A rejection from before findings had ids',
                             why='Its whole text is the finding.', places='', mark='now', data_risk=False)]
            else:
                rows = []
            rows = [item for item in rows if item['ref'] not in covered]
            if rows and not row['checked'] and any(
                    _approved(later) for later in _mine(history[index:], row['gate'], row['scope'])):
                continue
            found += rows
    return found


def built_on(gate, scope):
    """The checked decision whose open gaps this one looks for: the plan for tests, the tests of the scope for code."""
    if gate == 'code':
        return 'tests', scope
    return ('tests', 'plan') if scope != 'plan' else None


def carried_gaps(history, gate, scope):
    """The open gaps of the decision this one builds on (C4): the plan's own gaps, also those an earlier tests ruling
    closed, so that a later change that undoes the coverage reopens them; for code, every gap the tests' last ruling
    states, the plan's among them."""
    base = built_on(gate, scope)
    rulings = [(row, ruling) for row in _mine(history, *base) for ruling in row['rulings']] if base else []
    if not rulings:
        return []
    row, last = rulings[-1]
    return [dict(item, round=row['round'], ruling=last['sha256']) for item in last['items'] if item['state'] == 'GAP']


def answered_items(history, answers):
    """The ids of the OWNER items the owner has answered: the next ruling judges the work against each answer."""
    known = {(item['ruling'], item['item']) for item in answers if item['kind'] == 'item'}
    decided = [_decides(said) for said in statements(history).values()]
    return sorted(found['item']['id'] for found in decided if found['item']['state'] == 'OWNER'
                  and (found['ruling'], found['item']['id']) in known)


def owed(history, gate, scope, on_route, answers=()):
    """What the next ruling of this decision must give a state (the `owes` of its dispatch).

    on_route(gate, scope): whether the active route still has a decision. A decision that left it hands its open items
    and unruled findings to the next ruling of the same gate (N3, B2). answers: the owner's.
    """
    carried = carried_gaps(history, gate, scope)
    inherited = {item['id'] for item in carried}
    items = []
    for identity, said in statements(history).items():
        decided = _decides(said)
        mine = (decided['gate'], decided['scope']) == (gate, scope)
        departed = (decided['gate'] == gate and not mine and not on_route(decided['gate'], decided['scope'])
                    and decided['item']['state'] in OPEN_STATES)
        if (mine or departed) and identity not in inherited:
            items.append(decided['item'])
    answered = {item['id'] for item in items}.intersection(answered_items(history, answers))
    findings = [item for item in unruled_findings(history)
                if (item['gate'], item['scope']) == (gate, scope)
                or item['gate'] == gate and not on_route(item['gate'], item['scope'])]
    return dict(gate=gate, prefix=item_prefix(gate, scope), answered=sorted(answered),
                findings=findings, items=items, carried=carried)


def reasons_that_count(outcomes):
    """The outcome whose reason counts for each gap: {id: outcome}. A reason counts until a later accepted fixer was handed that
    same gap again. outcomes: accepted fixer outcomes bound to one ruling, in order: [{gaps, gap_reasons}], gaps being the ids
    that the fixer's dispatch handed out."""
    found = {}
    for outcome in outcomes:
        found = {identity: given for identity, given in found.items() if identity not in outcome['gaps']}
        found.update(dict.fromkeys(outcome['gap_reasons'], outcome))
    return found


def fixer_gaps(before, outcomes):
    """What the next review round waits for, and a fixer is offered (asked), or None (B3, P2): the gaps that held the last ruled
    round. row: that round; gaps: their ids; answered: whether a fixer's outcome was accepted; open: those without a reason that
    counts (reasons_that_count).

    before: standing() of the decision. outcomes: the accepted fixer outcomes bound to that ruling, in order.
    """
    row = before['batch']
    if row is None:
        return None
    _, gaps = blocking(row['gate'], row['scope'], row['rulings'][-1]['items'], before['holds'])
    if not gaps:
        return None
    given = reasons_that_count(outcomes)
    return dict(row=row, gaps=gaps, answered=bool(outcomes), open=[identity for identity in gaps if identity not in given])


def check_gaps_answered(claim, artifact_changed):
    """Refuse the review round after a ruling that gaps held, unless a fixer answered them. claim: fixer_gaps(). A gap without a
    reason was changed, so the test artifact must differ; the same artifact needs a reason for every gap."""
    if claim is None:
        return
    if not claim['answered']:
        raise Failure('gaps_unanswered', f"The ruling left {', '.join(claim['gaps'])}: dispatch a fixer with it, and accept its "
                                         'outcome before the next review round')
    if claim['open'] and not artifact_changed:
        raise Failure('gaps_unanswered', f"The tests did not change, and {', '.join(claim['open'])} has no reason: fix it, "
                                         'or let the fixer say why it stays')
