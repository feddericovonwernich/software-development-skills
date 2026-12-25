"""Delegation: whom a project's owner lets answer for them, for which answers and until when (ADR-053). Pure.

The one question here is: may this answer count for the owner? `cli/_approval.py` asks it for every form. Which kinds an answer
is of, the aggregate that owns the request says; a request of no kind is always the owner's.
"""
from datetime import datetime, timedelta
import re

from ...core import Failure

DELEGATED_ROUNDS = 5  # The most review rounds that a delegate grants in one answer.
# What the owner can let a delegate answer, each as the naming form says it.
ANSWERS = {
    'ticket-permissions': 'what this factory may do for one ticket, until the run in which it is allowed ends: start it, commit, push, open '
                          'its pull request and merge it with the checks you approved, use its model logins, file its issues',
    'intakes': 'confirm what gets built',
    'review-rounds': f'grant more review rounds at the limit, at most {DELEGATED_ROUNDS} in one answer',
    'items': 'answer a question that a review asks you. With ticket-permissions, also let the factory take decisions inside a ticket '
             'itself, which can answer such questions',
    'leftovers': 'say where an open problem goes: it can become an issue in a public repository, and a ticket can close with a serious one',
    'data-risk': 'answer such questions and say where such problems go when private data, security or lost data is at stake',
    'budgets': 'start a new round for work that ran out of attempts',
}
USUAL_DAYS, MOST_DAYS = 7, 30
NAMING_FIELD = 'delegate_naming'
NAME_DELEGATE = 'I am the owner, and I name this delegate'
DELEGATE = 'delegate'  # The value of the delegate's choice on a form.
_TIME = '%Y-%m-%dT%H:%M:%SZ'
_NAME = re.compile(r'[^\W_](?:[^\W_]|[ .-]){0,39}')
_ROLES = {'owner', 'me', 'myself', 'nobody', 'factory', 'coordinator', 'delegate'}


# Naming a delegate

def moment(now):
    """A time in UTC as the ledger writes it. Two of them compare as text."""
    return now.strftime(_TIME)


def shown_moment(text):
    return datetime.strptime(text, _TIME).strftime('%Y-%m-%d %H:%M UTC')


def delegate_name(name, session):
    """The name of a delegate, refused where it could stand for the owner or for the factory. session: whether it has the form
    of a name that the factory gives its own sessions."""
    if not _NAME.fullmatch(name) or name != ' '.join(name.split()):
        raise Failure('invalid_delegation', 'Give the name as 1 to 40 letters, digits, spaces, dots or hyphens')
    if session or _ROLES & set(re.split(r'[ .-]+', name.casefold())):
        raise Failure('invalid_delegation', f'{name!r} can mean the owner or a session of the factory. Name the person or the assistant, who is '
                                            'neither')
    return name


def delegated_answers(values):
    """The kinds of answer in their one order, refusing an unknown or repeated one."""
    unknown = [value for value in values if value not in ANSWERS]
    if unknown or not values or len(set(values)) != len(values):
        raise Failure('invalid_delegation', f"Name each kind of answer once, and at least one: {', '.join(ANSWERS)}")
    return [name for name in ANSWERS if name in values]


def delegation_end(now, days):
    """The first moment without the delegation: a whole minute, as the owner reads it."""
    if not 1 <= days <= MOST_DAYS:
        raise Failure('invalid_delegation', f'A delegation lasts from 1 to {MOST_DAYS} days')
    return moment((now + timedelta(days=days)).replace(second=0, microsecond=0))


def require_fresh_naming(request, observed):
    """Refuse a naming whose ledger or coordinator changed since the owner saw its form: what the owner did later stands."""
    changed = [key for key, value in observed.items() if request.get(key) != value]
    if changed:
        raise Failure('delegation_stale', f"The {', '.join(changed)} changed since this form was made; request a new one if the owner still "
                                          'wants it')


def delegation_event(request, sequence, key, approval):
    return dict({name: request[name] for name in ('name', 'answers', 'until', 'run')}, schema=1, sequence=sequence, kind='delegation',
                request=key, approval=approval)


def end_delegation(sequence, reason):
    if not reason.strip():
        raise Failure('invalid_reason', 'Say why the delegation ends')
    return dict(schema=1, sequence=sequence, kind='withdrawal', reason=reason.strip())


def check_delegation_event(event, sequence):
    """Refuse an event that is not the next complete one of its ledger."""
    try:
        valid = event['schema'] == 1 and event['sequence'] == sequence
        if event['kind'] == 'delegation':
            datetime.strptime(event['until'], _TIME)
            valid = (valid and delegate_name(event['name'], False) and delegated_answers(event['answers']) == event['answers']
                     and event['request'] and event['run'] and event['approval']['call'] and DELEGATE not in event['approval'])
        else:
            valid = valid and event['kind'] == 'withdrawal' and event['reason']
    except (Failure, KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        raise damaged_delegations()
    return event


def named_as_asked(event, request, slug):
    """Whether a naming event says what its request does, and holds the owner's answer to that one."""
    try:
        return (all(request[key] == value for key, value in dict(
                    slug=slug, ledger=event['sequence'] - 1, **{name: event[name] for name in ('name', 'answers', 'until', 'run')}).items())
                and event['approval']['session'] == request['session'])
    except (KeyError, TypeError):
        return False


def damaged_delegations():
    return Failure('invalid_delegations', "The ledger of delegations is damaged; no delegate's answer counts until it is reconciled")


def delegation(events, now):
    """The delegation in force, or None. The last event decides, and its end is the first moment without it."""
    last = events[-1] if events else None
    return last if last and last['kind'] == 'delegation' and now < last['until'] else None


# The one answer

def offer(events, kinds, now):
    """What a request for an answer of these kinds keeps for the delegate: {name, delegation, kinds}, or None. The form then has
    a choice that names them."""
    found = delegation(events, now)
    if not found or not kinds or not set(kinds) <= set(found['answers']):
        return None
    return dict(name=found['name'], delegation=found['sequence'], kinds=list(kinds))


def answered_by(chosen, offered, events, now):
    """May this answer count for the owner? None when the owner gave it; {name, delegation} when the delegate did and may now.

    chosen: whether the delegate's own choice was picked; offered: what the request keeps for them; events: reads the ledger.
    An answer counts at the moment it is recorded, so the caller holds the ledger until it has written the answer.
    """
    if not chosen:
        return None
    if not offered:
        raise Failure('delegate_not_allowed', 'Only the owner answers this form')
    found = delegation(events(), now)
    if not found or (found['name'], found['sequence']) != (offered['name'], offered['delegation']):
        raise Failure('delegation_ended', 'The delegation ended or was replaced before this answer was recorded, so it does not count. '
                                          'Make a new request')
    if not set(offered['kinds']) <= set(found['answers']):
        raise Failure('delegate_not_allowed', f"The owner did not let their delegate answer this: {', '.join(offered['kinds'])}")
    return dict(name=found['name'], delegation=found['sequence'])


def attributed(approval, request):
    """Whether an answer names the delegate that its request was made for, or nobody but the owner."""
    offered = request.get('delegate') or {}
    return approval.get('delegate') in (None, {name: offered.get(name) for name in ('name', 'delegation')})


def personal(approval):
    """Whether the owner gave a recorded answer themselves. Only they change that one."""
    return not (approval or {}).get('delegate')


def answerer(approval):
    """Who gave a recorded answer, to begin a sentence. Without the name: a model may copy it into a public text."""
    return 'The owner' if personal(approval) else "The owner's delegate"


def within(approval):
    """Who gave a recorded answer, inside a sentence."""
    who = answerer(approval)
    return who[0].lower() + who[1:]


def given_by(approval):
    """What a view or a later record keeps of who gave an answer: the number of the delegation, or nothing for the owner. The name
    stays in the ledgers, since agents read the rest and can copy it."""
    return {} if personal(approval) else dict(approval=dict(delegate=dict(delegation=approval['delegate']['delegation'])))


# The delegate's choice on a form

def delegate_label(offered, label):
    return f"I am {offered['name']}, the owner's delegate: {label}"


def delegate_note(offered):
    return f"The owner uses the second choice. {offered['name']}, the owner's delegate, uses only the last one."


# What no answer of a delegate approves, whatever its free text says. No program can read that in a text.
DELEGATE_LIMITS = ("An answer of the owner's delegate approves no new account, key or live service, no deletion that cannot be undone, and no "
                   'weaker check. Those stay with the owner.')


def with_delegate(form, offered, *, field, label, limits=False):
    """The form with one more choice, for the delegate, right after the owner's. Without an offer it is the same form."""
    if not offered:
        return form
    above, choices = form.rsplit('<fieldset>', 1)
    notes = [*([DELEGATE_LIMITS] if limits else []), delegate_note(offered)]
    return (above + ''.join(f'<p>{note}</p>' for note in notes) + '<fieldset>' + choices.replace(
        '</fieldset>', f'<label><input type="radio" name="{field}" value="{DELEGATE}">{delegate_label(offered, label)}</label></fieldset>'))


def form_choices(form):
    """The labels of a form's choices, in order."""
    return re.findall(r'<label><input [^>]*>([^<]*)</label>', form)
