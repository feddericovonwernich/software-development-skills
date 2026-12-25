"""Gather a checked decision's rounds, rulings and owner's answers, and ask GateRound what its round needs (ADR-051).

GateRound owns every answer here (gate/model/checked.py). Status, corrections, dispatch, round creation, blockage and
closure call this module and decide nothing themselves.
"""
from pathlib import Path

from ..core import Failure
from ..delivery.assignment import CHECKER, LAST_LOOK, REVIEW_SEATS, read_dispatch, require_latest_round, require_on_route
from ..delivery.gate import (
    REVIEWERS, answer_reason, asked, carried_gaps, check_correction_role, check_gaps_answered, check_ruling_finished,
    check_within_limit, checked_decision, fixer_gaps, gaps_that_hold, is_checked, latest_seats, owed, pins_ruling, reasons_that_count,
    round_answer, standing, technical_digest, unpinned_limit,
)
from ..planning import DELEGATE_LIMITS, personal, within


def ledger(link, root, fields):
    from .handoff import writer_ledger
    return writer_ledger(link, root, fields['record'])


def answers(opened):
    from ._owner_answers import recorded
    return recorded(opened)


def governed(opened, fields):
    """Whether new work on this decision follows its checker: a checked decision of a factory run with a journal."""
    if not opened['factory_run'] or not checked_decision(fields['gate'], fields['scope']):
        return False
    from .journal import _open
    managed = _open(Path(opened['factory_run']), opened, allow_legacy=True) is not None
    return pins_ruling({**fields, 'manifest': True}, managed)


def _verdicts(link, fields, outcome):
    """The accepted verdicts and rulings of one round, as the model reads them."""
    latest, checked = latest_seats(fields['assignments']), is_checked(fields)
    verdicts, rulings = [], []
    for item in fields['assignments']:
        if not item.get('outcome_sha256'):
            continue
        entry = dict(role=item['role'], sha256=item['outcome_sha256'], outcome=item['outcome'], number=fields['round'],
                     round=link)
        if item['role'] == CHECKER:
            found = outcome(link, item['assignment'], item['attempt'])[0]
            rulings.append(dict(entry, attempt=item['attempt'], items=found['items'], carried=set(found['carried']),
                                decisions_before=item.get('decisions_before')))
        elif item['role'] in REVIEWERS:
            found = outcome(link, item['assignment'], item['attempt'])[0]
            verdicts.append(dict(entry, verdict=found['verdict'], latest=item is latest[item['role']],
                                 findings=found['findings'] if checked else []))
    return dict(verdicts=verdicts, rulings=sorted(rulings, key=lambda item: item['attempt']))


def history(opened, brief, *, decision=None, checked=None, reports=None):
    """Every full review round of the ticket's checked decisions, or of one of them, in order, and whether a decision was
    renewed after its last round: (rows, renewed). Rounds from before the rule are among them, marked not checked."""
    from .gate import binds_current_approvals
    from .review import Checked, approval
    checked = checked or Checked()
    root = Path(opened['delivery_root'])
    keys, last, rows = {}, {}, []

    def renewed(key, end):
        return any(last[key] < event['after_rounds'] <= end and key in {keys.get(ref['path']) for ref in event['decisions']}
                   for event in brief.get('renewals', ())) if key in last else False

    def approve(link, binding):
        return lambda: approval(link, binding, checked=checked, reports=reports)['approved']

    def bound(fields):
        return lambda: binds_current_approvals(opened, fields)
    for index, link in enumerate(brief['rounds']):
        fields = checked.ledger(link, root, opened['record'])
        key = keys[link] = fields['gate'], fields['scope']
        if ('manifest' not in fields or fields.get('mode') != 'full' or fields.get('checklist') or not checked_decision(*key)
                or decision is not None and key != tuple(decision)):
            continue
        rows.append(dict(round=link, gate=key[0], scope=key[1], checked=is_checked(fields),
                         rule=fields.get('ruling_rule'), renewed=renewed(key, index),
                         approved=approve(link, fields['binding']), bound=bound(fields),
                         **_verdicts(link, fields, checked.outcome)))
        last[key] = index
    return rows, {key for key in last if renewed(key, len(brief['rounds']))}


def answer(opened, brief, link, fields, *, checked=None, reports=None):
    """GateRound's one answer for a checked round (round_answer)."""
    key = fields['gate'], fields['scope']
    rows, _ = history(opened, brief, decision=key, checked=checked, reports=reports)
    index = next(i for i, row in enumerate(rows) if row['round'] == str(link))
    return round_answer(rows[index], rows[:index], REVIEW_SEATS[fields['mode']], answers(opened))


def latest_answer(opened, brief, gate, scope):
    """The answer for the decision's latest review round, or None when that round has none: an unchecked round is judged by
    its verdicts until its decision is at the limit, and one that was renewed or approved is over."""
    rows, renewed = history(opened, brief, decision=(gate, scope))
    if not rows or renewed:
        return None
    row, earlier = rows[-1], rows[:-1]
    found = (round_answer(row, earlier, REVIEW_SEATS['full'], answers(opened)) if row['checked']
             else unpinned_limit(row, earlier, answers(opened)))
    return None if found is None or found['answer'] == 'approve' else dict(found, round=row['round'], row=row)


def limit_before_rule(opened, brief, link, fields):
    """The answer `limit` for this round from before the rule, or None: what status, admission and the owner's grant say."""
    if not governed(opened, fields):
        return None
    found = latest_answer(opened, brief, fields['gate'], fields['scope'])
    return found if found and not found['row']['checked'] and found['round'] == str(link) else None


def before(opened, brief, gate, scope):
    """GateRound's standing of a decision before its next round."""
    rows, renewed = history(opened, brief, decision=(gate, scope))
    return standing(rows, bool(renewed), answers(opened))


def _routed(brief):
    def on_route(gate, scope):
        try:
            require_on_route(dict(gate=gate, scope=scope, mode='full'), brief['routes'][-1])
        except (Failure, IndexError):
            return False
        return True
    return on_route


def owes(opened, brief, gate, scope, rows=None):
    """What the next ruling of a decision must give a state, over the whole ticket."""
    rows = history(opened, brief)[0] if rows is None else rows
    return owed(rows, gate, scope, _routed(brief), answers(opened))


def state(opened, brief, fields, link):
    """What the reviewer that continues and the checker of a checked round read: the decision's standing before the round,
    which gaps hold this round, what that ruling owes, the verdicts behind it, the last ruling, the answers given
    to it, and the reasons a fixer gave for the gaps it left."""
    rows, _ = history(opened, brief)
    key = fields['gate'], fields['scope']
    mine = [row for row in rows if (row['gate'], row['scope']) == key]
    index = next(i for i, row in enumerate(mine) if row['round'] == link)
    found = owes(opened, brief, *key, rows=rows)
    digests = {item['ref'].partition(':')[0] for item in found['findings']}
    digests |= {item['sha256'] for item in mine[index]['verdicts']}
    given = answers(opened)
    before_it = standing(mine[:index], mine[index]['renewed'], given)
    answered = before_it['ruled'] or before_it['batch']  # A fixer may answer after a renewal.
    questions = {item['id']: item for item in found['items'] if item['id'] in found['answered']}
    return dict(standing=before_it, holds=gaps_that_hold(mine[index], mine[:index]), owes=found, answered=answered,
                reasons=_gap_outcomes(opened, brief, key, answered['rulings'][-1]['sha256']) if answered else [],
                verdicts=[item for row in rows for item in row['verdicts'] if item['sha256'] in digests],
                ruling=next((row['rulings'][-1] for row in reversed(mine[:index + 1]) if row['rulings']), None),
                answers=[dict(item, question=questions[item['item']]) for item in given
                         if item['kind'] == 'item' and item['item'] in questions])


def reasons_text(outcomes, items):
    """The reasons of accepted fixer outcomes that count for the gaps they left as they were, for those who judge them, or ''."""
    titles, counting, parts = {item['id']: item['title'] for item in items}, reasons_that_count(outcomes), []
    for outcome in outcomes:
        rows = [f'## {identity} {titles[identity]}\n\n{reason}' for identity, reason in outcome['gap_reasons'].items()
                if counting.get(identity) is outcome]
        if rows:
            parts.append(f"The fixer {outcome['assignment']} gave these reasons (outcome `{outcome['sha256']}`). "
                         'A reason is a claim: check it against the files.\n\n' + '\n\n'.join(rows))
    return '# Why gaps were left as they are\n\n' + '\n\n'.join(parts) + '\n' if parts else ''


def answers_title(given):
    return 'Answers to what the last ruling asked' if not all(personal(item.get('approval')) for item in given) else "The owner's answers"


def _source(item):
    """Who stands behind an answer, where that is not the owner's own."""
    who, own = within(item.get('approval')), personal(item.get('approval'))
    if item.get('adr'):
        return (f"\n\nDecided by the factory, with the permission of {who}: `{item['adr']}`" if not own else
                f"\n\nDecided by the factory, with the owner's standing permission: `{item['adr']}`")
    return '' if own else f'\n\nGiven by {who}. {DELEGATE_LIMITS}'


def answers_text(given):
    """The answers to the questions of the last ruling, for its checker, each with who gave it."""
    return f"# {answers_title(given)}\n\nJudge the work against each answer and give its item another state.\n\n" + '\n\n'.join(
        f"## {item['item']} {item['question']['title']}\n\nQuestion: {item['question']['why']}\n\nAnswer: {item['answer']}"
        + _source(item) for item in given) + '\n'


# What may be opened, prepared, launched and accepted.

def _refuse_waiting(found):
    if found['answer'] == 'ask':
        raise Failure('owner_answer_required', f"The ruling asks the owner about {', '.join(found['unanswered'])}: get the "
                                               'answer first (review answer-request)')


def admit_round(opened, brief, fields, inputs=None):
    """Refuse a round of a checked decision at its limit, while a question waits, or before a fixer answered the gaps
    that held its last ruling. inputs: what a review round binds; None for a producing round."""
    if not governed(opened, fields):
        return
    decision = fields['gate'], fields['scope']
    current = before(opened, brief, *decision)
    _require_open(opened, brief, fields, current)
    claim = _claim(opened, brief, decision, current) if inputs is not None else None
    if claim:
        from .handoff import retained_inputs
        root = Path(opened['delivery_root'])
        ruled = retained_inputs(ledger(claim['row']['round'], root, fields), root)['inputs']
        check_gaps_answered(claim, technical_digest(ruled) != technical_digest(inputs))


def _require_open(opened, brief, fields, current):
    """Refuse new work on a decision whose checker or owner has to answer first, or that is at its limit. Returns the answer
    for its latest round."""
    found = latest_answer(opened, brief, fields['gate'], fields['scope'])
    check_ruling_finished(found, [item['assignment'] for item in unfinished(opened, brief, fields) if item['role'] == CHECKER])
    check_within_limit(current)
    if found:
        _refuse_waiting(found)
    return found


def _claim(opened, brief, decision, current):
    """The gaps a fixer still answers (fixer_gaps): what the next review round waits for, and what a fixer's task offers."""
    row = current['batch']
    return fixer_gaps(current, _gap_outcomes(opened, brief, decision, row['rulings'][-1]['sha256'])) if row else None


def _gap_outcomes(opened, brief, decision, ruling):
    """The accepted fixer outcomes of a decision that its dispatch bound to this ruling, in order."""
    from .handoff import _validate
    root = Path(opened['delivery_root'])
    found = []
    for link in brief['rounds']:
        fields = ledger(link, root, opened)
        if (fields['gate'], fields['scope']) != decision:
            continue
        for item in fields['assignments']:
            if item['role'] != 'fixer' or not item.get('outcome_sha256'):
                continue
            bound = read_dispatch(Path(item['dispatch']))[0].get('ruling')
            outcome = _validate(link, item['assignment'], item['attempt'])[0]
            if bound and bound['sha256'] == ruling and outcome['status'] == 'COMPLETE':
                found.append(dict(gaps=bound['gaps'], gap_reasons=outcome.get('gap_reasons', {}), assignment=item['assignment'],
                                  sha256=item['outcome_sha256']))
    return found


def unfinished(opened, brief, fields, but=None):
    """The review assignments of a decision that are neither accepted nor settled."""
    from .dispatch import launch_status
    root = Path(opened['delivery_root'])
    for link in brief['rounds']:
        current = ledger(link, root, fields)
        if (current['gate'], current['scope']) != (fields['gate'], fields['scope']) or 'manifest' not in current:
            continue
        for item in current['assignments']:
            if item['dispatch'] == but:
                continue
            try:
                state = launch_status(item)
            except Failure as exc:
                if exc.code != 'outcome_missing':
                    raise
                state = 'claimed'
            if state not in ('accepted', 'settled'):
                yield item


def admit_lane(opened, brief, link, fields, role, dispatch=None):
    """Refuse a dispatch, or its launch, that the answer for this checked decision does not ask for.

    dispatch: the prepared one a launch is about, None at preparation. A checker needs both verdicts and no other review
    of the decision unfinished: its snapshot is closed (N2, B1). No reviewer or producer works on past the limit.
    """
    if fields['gate'] == LAST_LOOK:
        from ._last_look import admit
        return admit(opened, brief, link, fields)
    if not governed(opened, fields):
        return
    if not is_checked(fields) and 'manifest' in fields:
        # A round from before the rule finishes as it began, unless its decision is at the limit.
        if limit_before_rule(opened, brief, link, fields):
            check_within_limit(before(opened, brief, fields['gate'], fields['scope']))
        return
    decision = fields['gate'], fields['scope']
    if 'manifest' not in fields:
        current = before(opened, brief, *decision)
        found = _require_open(opened, brief, fields, current)
        check_correction_role(asked(found, _claim(opened, brief, decision, current), role)[2], role)
        return
    found = answer(opened, brief, link, fields)
    if found['answer'] == 'limit':
        check_within_limit(dict(count=found['ended'], allowed=found['allowed']))
    if role != CHECKER:
        return require_open_snapshot(brief, link, fields, Path(opened['delivery_root']))
    require_latest(brief, link, fields, Path(opened['delivery_root']))
    waiting = [item['assignment'] for item in unfinished(opened, brief, fields, dispatch)]
    if waiting:
        raise Failure('review_unfinished', f"Finish or settle {', '.join(waiting)} first: the checker rules on a closed set "
                                           'of verdicts')
    if found['answer'] == 'outdated':
        raise Failure('ruling_not_due', answer_reason(found))
    if found['answer'] != 'check':
        raise Failure('ruling_not_due', 'A checker rules once both verdicts are accepted, neither is BLOCKED, and the round has '
                                        'no ruling, or every question of its last one has an answer')


def require_latest(brief, link, fields, root):
    """Refuse a checker's work on a round that is not its decision's latest: its ruling would decide nothing there."""
    links = brief['rounds']
    for later in links[links.index(str(link)) + 1:]:
        current = ledger(later, root, fields)
        if (current['gate'], current['scope']) == (fields['gate'], fields['scope']):
            require_latest_round(current, fields)


def require_open_snapshot(brief, link, fields, root):
    """Refuse a reviewer's attempt once a checker was prepared on this round or a later one of the decision: a verdict the
    ruling never saw would be lost, or would reopen it (N2, B1). A new view of the work needs a new round."""
    links = brief['rounds']
    for later in links[links.index(str(link)):]:
        current = ledger(later, root, fields)
        if ((current['gate'], current['scope']) == (fields['gate'], fields['scope'])
                and any(item['role'] == CHECKER for item in current['assignments'])):
            raise Failure('review_closed', 'A checker already rules on these verdicts: open a new round for another review')


def require_settled_checkers(opened, brief):
    """Refuse a route change while a checker of a decision it would remove has a reservation or dispatch to settle (C3).
    brief already holds the new route."""
    from . import retry
    root = Path(opened['delivery_root'])
    on_route = _routed(brief)
    for link in brief['rounds']:
        fields = ledger(link, root, opened)
        if on_route(fields['gate'], fields['scope']):
            continue
        waiting = [item for item in unfinished(opened, dict(brief, rounds=[link]), fields) if item['role'] == CHECKER]
        keys = {item['prerequisite'] for item in fields['assignments'] if item['role'] == CHECKER}
        if waiting or any(retry.project(root, key)['held'] for key in keys):
            raise Failure('invalid_route', f"The checker of {fields['gate']}/{fields['scope']} has an attempt to settle before "
                                           'this change removes its decision')


def routed_checker(opened, lanes):
    """Whether a reservation of this budget could still be spent: not a checker's whose decision left the active route (C3).
    lanes: the lanes the budget governs. Recording asks it, and inspection offers by it."""
    from ..delivery.ticket import read_brief
    if not lanes or any(lane['role'] != CHECKER for lane in lanes):
        return True
    on_route = _routed(read_brief(Path(opened['ticket_run']))[0])
    return any(on_route(lane['gate'], lane['scope']) for lane in lanes)


def require_routed_checker(opened, lanes):
    if not routed_checker(opened, lanes):
        raise Failure('invalid_route', "The active route no longer has this checker's decision: a later ruling of the same gate takes "
                                       'over what it left open')


# What a producer is given.

def producer_inputs(opened, brief, fields, metadata):
    """What a producer's dispatch of a checked decision lists: the plan's open gaps for a test author (N8), and the ruling a
    correction answers. metadata gets the ruling's identity; the text goes in the task."""
    if not governed(opened, fields) or metadata['role'] not in ('author', 'fixer'):
        return ''
    rows, _ = history(opened, brief)
    text = ''
    if fields['gate'] == 'tests' and (gaps := carried_gaps(rows, fields['gate'], fields['scope'])):
        text += ('\n\n## Gaps the plan review left to the tests\n\nCover each one that is in scope here, or say in your report why '
                 'not.\n\n' + '\n'.join(_row(item) for item in gaps))
    decision = fields['gate'], fields['scope']
    claim = _claim(opened, brief, decision, before(opened, brief, *decision))
    row, blocks, gaps = asked(latest_answer(opened, brief, *decision), claim, metadata['role'])
    if row is None:
        return text
    ruling = row['rulings'][-1]
    items = {item['id']: item for item in ruling['items']}
    metadata['ruling'] = dict(sha256=ruling['sha256'], blocks=blocks, gaps=gaps)
    text += ('\n\n## What the ruling asks for\n\nResolve every item below. Fix each everywhere it occurs, with the smallest change '
             "that does it. Don't add anything nobody asked for. Answer with one line per item.\n\n"
             + '\n'.join(_row(items[identity]) for identity in [*blocks, *gaps]))
    if gaps:
        text += ('\n\nFor each gap change or add a test that fails for the wrong product it describes. Do not answer that the code '
                 'review will check it. A gap you leave as it is needs its reason: pass it with your submission as gap_reasons, '
                 f"by id ({', '.join(gaps)}). The next ruling judges the reason.")
        if claim and claim['answered']:
            text += (' An earlier fixer answered this ruling already: keep the tests that cover these gaps, and give a reason for '
                     'each one that you leave open. A reason given before no longer counts for a gap in this list.')
    if metadata['role'] == 'fixer' and fields['scope'] != 'plan':
        from ._lane_inputs import shipped_text
        text += f"\n\n{shipped_text('fixer-check')}"
    return text


def _row(item):
    rows = [f"- {item['id']} [{item['state']}] {item['title']}", f"  why: {item['why']}"]
    return '\n'.join(rows + [f'  {label}: {item[name]}' for label, name in (('where', 'places'), ('resolved when', 'fix')) if item[name]])

