"""Delegated decisions: what the factory decided with the owner's standing permission, each in an ADR (ADR-045). Pure.

The ticket brief keeps them as `{number, question, adr, author, after_rounds, withdrawn}`. after_rounds counts the rounds the
brief already had, so a later review is one that could see the decision.
"""
from ....core import Failure
from ....planning import given_by
from .closure import closure_failure, closure_route_mode, final_decisions


def in_force(decisions):
    return [entry for entry in decisions if not entry.get('withdrawn')]


def _text(value, message):
    value = ' '.join(value.split())
    if not value:
        raise Failure('invalid_decision', message)
    return value


def decision_adr(path):
    """The repository path of a decision's ADR."""
    parts = path.split('/')
    if not {'', '.', '..'}.isdisjoint(parts) or parts[0] in ('.git', '.sdlc') or not path.endswith('.md'):
        raise Failure('invalid_decision', "Name the ADR by its Markdown path in this ticket's checkout")
    return path


def withdrawn(decisions, number, reason, author, rounds):
    """The decisions with one of them dropped; its entry stays."""
    if not any(entry['number'] == number for entry in in_force(decisions)):
        raise Failure('invalid_decision', f'No decision {number} is in force')
    ending = dict(reason=_text(reason, 'Say why the decision no longer applies'), author=author, after_rounds=rounds)
    return [dict(entry, withdrawn=ending) if entry['number'] == number else entry for entry in decisions]


def recorded(decisions, question, adr, author, rounds, *, replaces=None, approval=None):
    """The decisions with one more, in force from now, which may replace an earlier one. approval: of the permission, when the
    owner's delegate gave it."""
    entry = dict(number=len(decisions) + 1, question=_text(question, 'State the question that was decided'), adr=decision_adr(adr),
                 author=author, after_rounds=rounds, withdrawn=None, **given_by(approval))
    if replaces is not None:
        decisions = withdrawn(decisions, replaces, f"Replaced by decision {entry['number']}", author, rounds)
    for other in in_force(decisions):
        if other['adr'] == entry['adr']:
            raise Failure('invalid_decision', f"Decision {other['number']} already names {entry['adr']}; replace it, or give this one "
                                              'its own ADR')
    return [*decisions, entry]


def decision_view(decisions, digests):
    """What a review or closure binds of the decisions in force: digests maps each ADR to its bytes' digest, or None."""
    return [dict(number=entry['number'], question=entry['question'], adr=entry['adr'], sha256=digests[entry['adr']], **given_by(entry.get('approval')))
            for entry in in_force(decisions)]


def require_complete_adr(entry, gaps):
    """Refuse an ADR that closure would refuse, before anybody spends a review on it."""
    if gaps:
        raise Failure('decision_adr_incomplete', f"The ADR {entry['adr']} lacks {', '.join(gaps)}")


def require_reviewed_decisions(view, bound):
    """Refuse review inputs that omit the ADR of a decision in force; bound are the digests of what they do bind."""
    for entry in view:
        if entry['sha256'] is None:
            raise Failure('decision_adr_missing', f"The ADR of decision {entry['number']} is not in the checkout: {entry['adr']}")
        if entry['sha256'] not in bound:
            raise Failure('decision_not_reviewed', f"Bind {entry['adr']}, the ADR of decision {entry['number']}, among the review's "
                                                   'requirements or artifacts: the reviewer judges what the factory decided')


def require_reviewed_intake(gate, scope, route, intake, requirements):
    """The plan and final reviewers compare the ticket's criteria with the intake it started from, so its text is an input.

    The final review is the one closure binds. The plan's is that of the staged plan or, on a full route without stages, of the
    tests. requirements are the digests the round binds as such. A ticket dispatched before dispatches named their intake
    keeps the reviews it has.
    """
    mode = closure_route_mode(route)
    final, _ = final_decisions(mode, route['staged'], route['docs_required'])
    plan = ('tests', 'plan' if route['staged'] else 'ticket') if mode == 'full' else final
    if intake and (gate, scope) in (plan, final) and intake['sha256'] not in requirements:
        kept = (f"List {intake['text']} of the delivery, the confirmed text of the intake {intake['id']}," if intake.get('text')
                else f"Retain the source intake {intake['id']} as this ticket's start named it and list it")
        raise Failure('intake_not_reviewed', f'{kept} among the requirements: this review compares the acceptance criteria with it',
                      {'intake': intake})


def require_closable_decisions(decisions, view, *, reviewed_at, bound, delivered, gaps):
    """Refuse a closure over a decision that its last review could not judge or whose ADR is not finished and delivered.

    reviewed_at is that review's position among the brief's rounds; bound the digests it binds; delivered maps each ADR to
    its digest in the delivered content; gaps to what the ADR lacks.
    """
    for entry in decisions:
        latest = max(entry['after_rounds'], (entry.get('withdrawn') or entry)['after_rounds'])
        if latest > reviewed_at:
            raise closure_failure(f"Decision {entry['number']} changed after the last review was opened; review the ticket again")
    for entry in view:
        name = f"decision {entry['number']}"
        if entry['sha256'] is None or entry['sha256'] not in bound or delivered[entry['adr']] != entry['sha256']:
            raise closure_failure(f"The ADR of {name} is not in the reviewed change as it is now: {entry['adr']}")
        if gaps[entry['adr']]:
            raise closure_failure(f"The ADR of {name} ({entry['adr']}) lacks {', '.join(gaps[entry['adr']])}")


def decisions_text(decisions):
    """The decisions in force, for a dispatch or a pull request, which can be public: it names no delegate. Empty when there are none."""
    if not decisions:
        return ''
    lines = ''.join(f"- {entry['question']} See `{entry['adr']}`.\n" for entry in decisions)
    by = [bool(given_by(entry.get('approval'))) for entry in decisions]
    who = "The owner's delegate" if all(by) else "The owner, or the owner's delegate," if any(by) else 'The owner'
    return f'## Decisions the factory took\n\n{who} allows the factory to decide these itself. Judge each one.\n\n{lines}'
