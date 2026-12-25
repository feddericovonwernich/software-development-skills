"""Session names (ADR-044): the factory, never a model, names every session it starts.

A name is built from the ticket and the work, and the same string is the session's Herdr agent name and its writer
identity in the records. It is at most 32 characters of [a-z0-9_-] and starts with a letter, as Herdr requires:
- the coordinator: `<key>-factory`, for its project key; it is also the writer of the project's ticket dispatches;
- a ticket owner: `<ticket>-owner-<attempt>`;
- a worker: `<ticket>-<decision>-<lane>-<n>`. The decision is the gate and scope (`arch`, `plan` for the tests plan,
  `tests-s01`, `code-s01`, `code-all`, `docs`, `final`, `last` for the last look); the lane is `author`, `fixer`,
  `verifier`, `a`, `b`, `review` or `check`; n counts the lane's sessions in that decision. A contextual Reviewer A that continues keeps its name.
A name longer than 32 characters shortens the project key in its ticket part; one that cannot fit even so is refused.
A standalone delivery's ticket ID need not be a planning ID: it is lowercased and shortened from its end instead.
Every new name skips one the delivery's records already hold, so it never takes an earlier session's identity.
"""
import re

from ....core import Failure
from ....planning import planning_id
from .vocabulary import LAST_LOOK

LIMIT = 32
TICKET = re.compile(planning_id())
GATE_WORDS = {'architecture': 'arch', 'documentation': 'docs', LAST_LOOK: 'last'}
LANE_WORDS = {'author': 'author', 'fixer': 'fixer', 'verifier': 'verifier', 'contextual-a': 'a', 'fresh-b': 'b',
              'independent': 'review', 'checker': 'check'}
COORDINATOR_SUFFIX = '-factory'


def names_session(name):
    """Whether a name has the form of one that the factory gives its sessions."""
    lanes = '|'.join(LANE_WORDS.values())
    return bool(re.fullmatch(rf'.+{COORDINATOR_SUFFIX}|.+-owner-\d+(?:-\d+)?|.+-(?:{lanes})-\d+', name.casefold()))


def decision_word(gate, scope):
    """The decision part of a worker's name: its gate, and its scope unless that is the whole ticket."""
    if (gate, scope) == ('tests', 'plan'):
        return 'plan'
    word = GATE_WORDS.get(gate, gate)
    staged = re.fullmatch(r'slice-([0-9]{2,6})', scope) if isinstance(scope, str) else None
    if scope == 'ticket':
        return word
    if scope == 'cumulative':
        return f'{word}-all'
    if staged:
        return f'{word}-s{staged[1]}'
    raise Failure('invalid_route', f'No session name for scope {scope}')


def _ticket_parts(ticket):
    match = TICKET.fullmatch(ticket) if isinstance(ticket, str) else None
    if not match:
        raise Failure('dispatch_identity', 'Expected a canonical ticket ID to name a session')
    return match.groups()


def _fit(ticket, rest):
    """The ticket's ID in lowercase followed by rest, its project key shortened when the whole would not fit. A
    standalone delivery's ID, which no planning record names, keeps as much of its start as fits."""
    if not isinstance(ticket, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,96}', ticket):
        raise Failure('dispatch_identity', 'Expected a delivery ticket ID to name a session')
    match = TICKET.fullmatch(ticket)
    if match:
        key, code, number = (part.lower() for part in match.groups())
        head, tail = key, f'-{code}-{number}{rest}'
    else:
        head, tail = ('' if ticket[0].isalpha() else 't') + ticket.lower(), rest
    room = LIMIT - len(tail)
    if room < 1:
        raise Failure('name_unavailable', f'No session name of {LIMIT} characters fits {ticket}{rest}')
    return head[:room] + tail


def coordinator_name(key):
    """The coordinator of the project with key, and the writer of that project's ticket dispatches."""
    return key.lower()[:LIMIT - len(COORDINATOR_SUFFIX)] + COORDINATOR_SUFFIX


def coordinator_label(key):
    """The label of the coordinator's Herdr workspace: the project key, when the checkout has one project."""
    return f'Software Factory - {key}' if key else 'Software Factory'


def factory_writer(ticket):
    """The writer of a ticket's dispatches: the coordinator of the ticket's project."""
    return coordinator_name(_ticket_parts(ticket)[0])


def owner_name(ticket, attempt, taken=()):
    """The owner of a ticket's attempt; each attempt is a new session with its own name. taken holds the names the
    delivery's records already use: a name an earlier release gave another session there is skipped."""
    name, number = _fit(ticket, f'-owner-{attempt}'), 1
    while name in taken:
        number += 1
        name = _fit(ticket, f'-owner-{attempt}-{number}')
    return name


def session_name(ticket, gate, scope, lane, writers, *, taken=(), original=None):
    """The name of the session a dispatch of lane in the (gate, scope) decision runs.

    writers are (gate, scope, lane, writer) for every assignment the delivery's rounds record or an interrupted
    preparation published; taken holds the delivery's other names, such as its ticket owners. original names the
    contextual Reviewer A this dispatch continues, which keeps its name. Any other dispatch starts a session numbered
    after the lane's sessions in the decision, skipping a name the delivery already used.
    """
    if original is not None:
        return original
    if lane not in LANE_WORDS:
        raise Failure('invalid_role', f'No session name for lane {lane}')
    used = {writer for g, s, role, writer in writers if (g, s, role) == (gate, scope, lane)}
    taken = {*taken, *(writer for *_, writer in writers)}
    number = len(used) + 1
    while (name := _fit(ticket, f'-{decision_word(gate, scope)}-{LANE_WORDS[lane]}-{number}')) in taken:
        number += 1
    return name
