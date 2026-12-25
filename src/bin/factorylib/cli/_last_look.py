"""The last look at what a ticket's checked reviews left open: its round, its lane, and the one that counts now (ADR-052).

Its rounds stand in the ticket brief beside the gates' ones, so budgets, session names, handover and recovery hold for its
checker as they are. They bind no review manifest, so no gate, limit or approval reads them.
"""
import json
from pathlib import Path

from . import _checked
from .._layout import layout
from .._records import publish, render
from ..core import Failure
from ..delivery.assignment import CHECKER, LAST_LOOK
from ..delivery.gate import check_look_due, current_look, latest_seats, look_status, look_subject, open_items
from ..delivery.ticket import look_pin, read_brief

SCOPE = 'ticket'


def wanted(opened, brief):
    """Whether this delivery's closure asks for a last look: the pin says so, unless the owner lets it close without one."""
    return bool(look_pin(brief)) and not any(row['kind'] == 'look' for row in _checked.answers(opened))


def checked_rows(opened, brief, reports=None):
    """The history of the ticket's reviews, or nothing where no checker ever ruled."""
    rows = _checked.history(opened, brief, reports=reports)[0]
    return rows if any(row['checked'] for row in rows) else []


def findings(rows, item):
    """The findings behind an item, each with the verdict that reported it."""
    verdicts = {verdict['sha256']: verdict for row in rows for verdict in row['verdicts']}
    found = []
    for ref in item['from']:
        digest, _, identity = ref.partition(':')
        verdict = verdicts.get(digest, {})
        found += [dict(entry, ref=ref, role=verdict['role'], verdict=verdict) for entry in verdict.get('findings', [])
                  if entry['id'] == identity]
    return found


def _rounds(opened, brief):
    root = Path(opened['delivery_root'])
    ledgers = ((link, _checked.ledger(link, root, opened)) for link in brief['rounds'])
    return [(link, fields) for link, fields in ledgers if fields['gate'] == LAST_LOOK]


def accepted(opened, brief):
    """Every accepted last look, in order."""
    from .handoff import _validate
    found = []
    for link, fields in _rounds(opened, brief):
        for item in fields['assignments']:
            if item.get('outcome_sha256'):
                ruling = _validate(link, item['assignment'], item['attempt'])[0]
                found.append(dict(round=link, sha256=item['outcome_sha256'], subject=fields['look_subject'], items=ruling['items'],
                                  issues=ruling['issues']))
    return found


def _approvals(opened, brief):
    """The current approvals closure would bind, or None while a gate is still to be approved."""
    from .gate import final_approvals
    try:
        return final_approvals(opened, brief, producing=True)
    except Failure:
        return None


def _subject(rows, current):
    return look_subject({key: entry['inspection']['inputs'] for key, entry in current.items()}, open_items(rows))


def closed_on(opened, brief, looks=None):
    """The last look that the accepted closure binds, or None. A report that says COMPLETE without one closed nothing, as long
    as items are open: its closure is refused."""
    from ._candidate import accepted_closure
    from .objective import is_closed
    if not is_closed(opened, brief):
        return None
    try:
        bound = accepted_closure(opened, brief).get('last_look') or {}
    except Failure:
        return None
    return next((look for look in (accepted(opened, brief) if looks is None else looks) if look['sha256'] == bound.get('sha256')), None)


def counting(opened, brief, rows, current=None):
    """The accepted last look that counts now, or None. An accepted closure binds its own, whatever happens to the checkout
    later; otherwise it is the one that ruled on this product and these items. current: the approvals closure binds."""
    looks = accepted(opened, brief) if wanted(opened, brief) else []
    if not looks:
        return None
    if current is None:
        bound = closed_on(opened, brief, looks)
        if bound:
            return bound
        found = _approvals(opened, brief)
        if found is None:
            return None
        current = found['current']
    return current_look(looks, _subject(rows, current))


def binding(look):
    """What a closure manifest keeps of the last look it closes on."""
    return {key: look[key] for key in ('round', 'sha256')}


def _due(opened, brief):
    """The approvals and the subject of a last look that may be made now, or a refusal."""
    from .gate import final_approvals
    if not wanted(opened, brief):
        raise Failure('look_not_due', 'This delivery closes without a last look')
    if closed_on(opened, brief):
        raise Failure('look_not_due', 'The ticket is closed, and its closure binds the last look it had')
    approved = final_approvals(opened, brief, producing=True)
    if approved is None:
        raise Failure('look_not_due', 'The last look comes once every gate of the ticket is approved')
    rows = checked_rows(opened, brief)
    subject = _subject(rows, approved['current'])
    check_look_due(open_items(rows), accepted(opened, brief), subject)
    return approved, subject


def open_round(args):
    """Open the round of the last look, or return the one that is open for the same product and items."""
    from .artifact import owner_reports, require_linked_report
    from ..delivery.ticket import require_no_handoff
    from .dispatch import launch_status
    from .retry import check_registered_preparations
    from .round import layout_args, locked, publish_or_recover, replace, validate_history
    from .ticket import check_planning
    opened = layout('open', str(Path(args.record).absolute()), '--worktree', str(args.root))
    path = Path(opened['ticket_run'])
    with locked(path.parent):
        brief, body = read_brief(path)
        validate_history(brief)
        check_planning(opened, brief)
        require_linked_report(path.parent, brief)
        require_no_handoff(*owner_reports(opened, brief), 'round')
        approved, subject = _due(opened, brief)
        earlier = _rounds(opened, brief)
        if earlier:
            link, last = earlier[-1]
            if last['look_subject'] == subject:
                return dict(last, round_number=last['round'], round=link)
            check_registered_preparations(opened['delivery_root'], link, last['assignments'])
            waiting = [item['assignment'] for item in last['assignments'] if launch_status(item) not in ('accepted', 'settled')]
            if waiting:
                raise Failure('review_unfinished', f"Accept or settle {', '.join(waiting)} first: it looks at an earlier product")
        number = len(earlier) + 1
        link = Path(layout(*layout_args(opened['record'], LAST_LOOK, number, SCOPE), '--worktree', str(args.root))['round'])
        final = approved['current'][approved['final']]
        retained = link.with_name('binding.json')
        publish_original(retained, json.dumps(final['inspection']['inputs'], ensure_ascii=False, sort_keys=True) + '\n')
        fields = {'record': opened['record'], 'gate': LAST_LOOK, 'scope': SCOPE, 'round': number, 'run': opened['run'],
                  'ticket': opened['ticket'], 'decision': 'Look once more at what the reviews left open', 'binding': final['binding'],
                  'mode': approved['mode'], 'assignments': [], 'input_manifest': str(retained), 'look_subject': subject}
        publish_or_recover(link, render(fields, '# Last look\n'))
        brief['rounds'].append(str(link))
        replace(path, brief, body)
    return dict(fields, round_number=number, round=str(link))


def publish_original(path, text):
    try:
        publish(path, text)
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.read_bytes() != text.encode():
            raise Failure('original_mismatch', f'{path} differs from what this round would bind') from None


def admit(opened, brief, link, fields):
    """Refuse a checker's dispatch, or its launch, on a last look that is not due on this product and these items."""
    _checked.require_latest(brief, link, fields, Path(opened['delivery_root']))
    if _due(opened, brief)[1] != fields['look_subject']:
        raise Failure('look_outdated', 'The product or its open items changed since this round was opened: open a new last look '
                                       '(leftover look)')


def instructions(opened, brief, metadata, target):
    """The text the checker of a last look works by; its own sources and what it owes go in metadata."""
    from ._lane_inputs import look_text
    rows = checked_rows(opened, brief)
    return look_text(Path(opened['delivery_root']), metadata, target, _approvals(opened, brief)['current'], rows,
                     [dict(entry, findings=findings(rows, entry['item'])) for entry in open_items(rows)])


def status(opened, brief, unknown):
    """What the last look still needs before the ticket can close, in the shape of a review's status, or None."""
    from ._review_status import _retry, lane_prerequisites, seat
    from .leftover import found_now
    from ..delivery.retry import governed_rows, reset_scope
    from .retry import registrations
    if not wanted(opened, brief) or closed_on(opened, brief):
        return None
    rows = checked_rows(opened, brief)
    items = open_items(rows)
    approved = _approvals(opened, brief) if items else None
    if approved is None:
        return None
    root, lane, rounds = Path(opened['delivery_root']), (LAST_LOOK, SCOPE, CHECKER), _rounds(opened, brief)
    link, fields = rounds[-1] if rounds else (None, dict(round=0, binding=None, assignments=[]))
    current = fields.get('look_subject') == _subject(rows, approved['current'])
    item = latest_seats(fields['assignments']).get(CHECKER) if current else None
    prerequisite = lane_prerequisites(rounds, [CHECKER])[CHECKER]
    budget = dict(prerequisite=prerequisite, retry=_retry(opened, root, prerequisite, lane, link, {
        row['dispatch'] for row in fields['assignments'] if row.get('outcome_sha256')}))
    if prerequisite:
        governed = governed_rows(prerequisite, registrations(opened))
        budget['renewable'] = reset_scope({(row['gate'], row['scope'], row['role']) for row in governed}, lane)
    left = found_now(opened, brief, rows, approved['current']) if item and item.get('outcome_sha256') else []
    return look_status(dict(
        record=opened['record'], round=link, number=fields['round'], gate=LAST_LOOK, scope=SCOPE, mode=approved['mode'],
        binding=fields['binding'], current=current, seats={CHECKER: seat(link, item)} if item else {}, budgets={CHECKER: budget},
        prerequisite=prerequisite, retry=budget['retry'], effects_unknown=unknown, onRoute=True,
        asked=[entry['item']['id'] for entry in left if entry['item']['serious'] and entry['goes'] is None],
        fix=[entry['item']['id'] for entry in left if entry['goes'] == 'fix']))
