"""The owner's answers to a checked decision: more review rounds at its limit, or the answer to one OWNER item (ADR-051).

An answer is asked for with a native form and binds the decision's history as the owner saw it. An OWNER item that is an
implementation decision can also be answered by a decision recorded with its ADR, where the owner's standing permission
`decide` allows it. An answer never approves anything: the checker's next ruling judges the work against it.
"""
import re

from ....core import Failure
from ....planning import DELEGATED_ROUNDS, attributed, given_by, personal

ANSWER_FIELD = 'review_answer'
APPROVE_ANSWER = 'Record this as my answer'
KINDS = ('rounds', 'item', 'leftover', 'look')
# What an event of the ledger repeats of its request, by kind.
_SUBJECT = {'rounds': ('gate', 'scope', 'round', 'rounds'),
            'item': ('gate', 'scope', 'round', 'ruling', 'item', 'answer'),
            'leftover': ('ruling', 'item', 'goes'),
            'look': ('round',)}
# What an answer about a leftover that was looked at once more also binds: where its issue goes, and what was merged.
_BOUND = ('repository', 'public', 'merged')


def _names(request):
    return _SUBJECT[request['kind']] + tuple(name for name in _BOUND if request['kind'] == 'leftover' and name in request)


def _short(text):
    text = text.strip() if isinstance(text, str) else ''
    if not text or len(text) > 2000 or any(not char.isprintable() and char != '\n' for char in text):
        raise Failure('invalid_answer', 'Give the answer as plain text (1-2000 characters)')
    return text


def rounds_subject(found, before, latest, link, rounds):
    """What a grant of more review rounds binds. found: the answer for the decision's latest round, or None when it has none;
    before: standing() after that round; latest: its path."""
    if link != latest or not found or found['answer'] != 'limit':
        raise Failure('answer_not_due', 'Only the latest round of a decision at its limit takes more review rounds')
    if type(rounds) is not int or rounds < 1:
        raise Failure('invalid_answer', 'Grant at least one review round')
    return dict(kind='rounds', rounds=rounds, count=before['count'], allowed=before['allowed'])


def _question(found, link, identity):
    if not found or found['answer'] != 'ask' or found['round'] != link or identity not in found['unanswered']:
        raise Failure('answer_not_due', 'Name an OWNER item of the last ruling that nobody has answered yet')
    ruling = found['row']['rulings'][-1]
    return ruling['sha256'], next(item for item in ruling['items'] if item['id'] == identity)


def item_subject(found, link, identity, text):
    """What the owner's answer to one OWNER item binds."""
    ruling, item = _question(found, link, identity)
    return dict(kind='item', ruling=ruling, item=identity, title=item['title'], question=item['why'], answer=_short(text))


def decided_item(found, link, identity, decision, adr):
    """The answer that a recorded decision gives to one OWNER item. decision: its entry in force, or None; adr: the text of
    its ADR. The ruling's acceptance kept how many decisions the ticket had; one that does not say so takes no decision."""
    ruling, item = _question(found, link, identity)
    if item['data_risk']:
        raise Failure('owner_answer_required', 'Private data, security or lost data is at stake: only the owner answers this')
    known = found['row']['rulings'][-1].get('decisions_before')
    if decision is None or known is None or decision['number'] <= known:
        raise Failure('invalid_answer', 'Record the decision that answers this item after the ruling that asks, with its ADR '
                                        '(decision record)')
    return dict(kind='item', ruling=ruling, item=identity, answer=f"{decision['question']}\n\n{adr.strip()}",
                decision=decision['number'], adr=decision['adr'], **given_by(decision.get('approval')))


def _by_the_owner(subject, answers):
    """Whether the owner themselves answered the same before: this item, or more rounds for this decision. An item keeps its id from
    one ruling to the next, and where a leftover goes is asked by that id alone."""
    same = {'rounds': ('gate', 'scope'), 'item': ('gate', 'scope', 'item'), 'leftover': ('item',)}[subject['kind']]
    return any(answer['kind'] == subject['kind'] and 'decision' not in answer and personal(answer.get('approval'))
               and all(answer[name] == subject[name] for name in same) for answer in answers)


def require_not_the_owners(event, decision, answers):
    """Refuse a decision, taken with the permission of the owner's delegate, that would replace what the owner answered themselves."""
    if not personal(decision.get('approval')) and _by_the_owner(event, answers):
        raise Failure('owner_answer_required', f"The owner answered {event['item']} themselves before, so only they change that")


def delegable_answer(request, data_risk, answers=()):
    """What a delegation must hold for its delegate to give this answer: (its kinds, ''), or ([], why only the owner can).
    data_risk: whether the item is about private data, security or lost data; answers: those the delivery has recorded."""
    if request['kind'] == 'look':
        return [], 'Only the owner closes a ticket without its last look'
    if _by_the_owner(request, answers):
        return [], 'The owner answered this themselves before, so only they change it'
    if request['kind'] == 'rounds':
        if request['rounds'] > DELEGATED_ROUNDS:
            return [], f'Only the owner grants more than {DELEGATED_ROUNDS} review rounds in one answer'
        return ['review-rounds'], ''
    return ['data-risk' if data_risk else {'item': 'items', 'leftover': 'leftovers'}[request['kind']]], ''


def look_waiver(status):
    """What the owner's word to close a ticket without its last look binds. status: the look's own, or None."""
    if not status or status['next']['action'] != 'exhausted':
        raise Failure('answer_not_due', 'A ticket closes without its last look only once the budget of its checker has ended')
    return dict(kind='look', round=status['round'])


def owner_answer(request, sequence, key, approval):
    """The ledger event of an approved request."""
    return dict({name: request[name] for name in _names(request)}, schema=1, sequence=sequence, kind=request['kind'],
                request=key, approval=approval)


def check_owner_answer(event, request):
    """Whether an event of the ledger is what its approved request says."""
    approval = event.get('approval')
    if (event['kind'] != request.get('kind') or any(event.get(name) != request.get(name) for name in {*_names(event), *_names(request)})
            or not isinstance(approval, dict) or approval.get('session') != request['session'] or not approval.get('call')
            or not attributed(approval, request)
            or not re.fullmatch('[a-f0-9]{64}', str(approval.get('result')))):
        raise Failure('invalid_answers', "An owner's answer does not match its request")


def check_decided_answer(event, decisions):
    """Whether an answer given by a decision names one the brief recorded. A later withdrawal is for the next ruling."""
    entry = next((entry for entry in decisions if entry['number'] == event.get('decision')), None)
    if event['kind'] != 'item' or entry is None or entry['adr'] != event.get('adr'):
        raise Failure('invalid_answers', 'An answer names a decision that the ticket never recorded')


def check_answer_request(raw_digest, key):
    if not isinstance(key, str) or raw_digest != key:
        raise Failure('invalid_answer', 'Use the request that review answer-request returned, unchanged')


def check_answer_fresh(request, state):
    """Whether the history an answer was asked for is still the current one."""
    if any(request.get(name) != value for name, value in state.items()):
        raise Failure('answer_stale', 'The decision moved on since the owner was asked: ask again on its current round')
