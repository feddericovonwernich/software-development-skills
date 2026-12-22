"""The names the factory gives the sessions it starts (ADR-044): the writer `dispatch prepare` names, and the owner of
a ticket's next attempt. They gather the names the delivery's records hold and ask the Assignment's naming."""
from pathlib import Path
import re

from .._layout import layout
from ..core import Failure
from ..delivery.assignment import LANES, check_ledger_entry, owner_name, read_dispatch, session_name
from ..delivery.gate import validate_history
from ..delivery.ticket import read_brief, read_ticket_dispatch
from ._review_continuation import continuing_writer
from .handoff import writer_ledger
from .round import layout_args


def _name(value):
    """A name a published dispatch records; a malformed one is refused like a malformed ledger entry."""
    if isinstance(value, str) and value:
        return value
    raise Failure('invalid_round', 'Malformed writer history')


def _published(path, read, key):
    """The name an already published original at path records under key, or None."""
    if path.is_symlink() or not path.is_file():
        return None
    value = read(path)[0].get(key)
    return value if isinstance(value, str) and value else None


def _owners(brief):
    """The ticket owners the delivery's brief records."""
    owners = [brief.get('owner'), *(entry.get('owner') for entry in brief.get('ownership') or [] if isinstance(entry, dict))]
    return {owner for owner in owners if isinstance(owner, str) and owner}


ATTEMPT = re.compile(r'attempt-[0-9]{2,6}')


def _brief(path):
    """The delivery's ticket brief, refused unless its history is well formed (validate_history)."""
    brief, _ = read_brief(path)
    validate_history(brief)
    return brief


def _writers(brief, root, record):
    """(gate, scope, lane, writer) for every assignment the delivery's registered rounds hold: each registered one, and
    each dispatch published at a lane's canonical attempt path, so an interrupted preparation keeps the name it
    published until it is replayed or settled. Nothing else under the delivery, such as a worker's scratch, counts."""
    found = []
    for link in brief['rounds']:
        ledger = writer_ledger(link, root, record)
        for item in ledger['assignments']:
            check_ledger_entry(item)
            found.append((ledger['gate'], ledger['scope'], item['role'], item['writer']))
        args = layout_args(Path(record), ledger['gate'], ledger['round'], ledger['scope'])
        for role in LANES:
            lane = Path(layout(*args, '--role', role, '--attempt', '1')['dispatch']).parent.parent
            for path in sorted(lane.glob('attempt-*/dispatch.md')):
                if (ATTEMPT.fullmatch(path.parent.name) and not path.parent.is_symlink() and not path.is_symlink()
                        and path.is_file()):
                    found.append((ledger['gate'], ledger['scope'], role, _name(read_dispatch(path)[0].get('writer'))))
    return found


def prepared_writer(opened, fields, role, attempt, worktree):
    """The writer of the dispatch of role and attempt in this round: the one an interrupted preparation already
    published there, the contextual original while it continues, or the lane's next session in its decision."""
    try:
        args = layout_args(Path(fields['record']), fields['gate'], fields['round'], fields['scope'])
        dispatch = Path(layout(*args, '--role', role, '--attempt', str(attempt), '--worktree', str(worktree))['dispatch'])
    except (KeyError, TypeError) as exc:
        raise Failure('invalid_round', 'Round is missing required fields') from exc
    recorded = _published(dispatch, read_dispatch, 'writer')
    if recorded:
        return recorded  # An interrupted preparation resumes as it was prepared.
    brief = _brief(Path(opened['ticket_run']))
    writers = _writers(brief, Path(opened['delivery_root']), opened['record'])
    original = continuing_writer(opened, brief, fields['gate'], fields['scope']) if role == 'contextual-a' else None
    return session_name(opened['ticket'], fields['gate'], fields['scope'], role, writers, taken=_owners(brief),
                        original=original)


def replacement_owner(opened, ticket, attempt, dispatches):
    """The owner of a ticket's next attempt (`prepare-replacement`, `question bind-answer`): the attempt's name,
    skipping one the ticket's dispatches or its delivery's records already hold, which `run handover` would refuse.
    An interrupted preparation of the attempt keeps the owner it published."""
    for number, _, fields, *_ in dispatches:
        if number == attempt and isinstance(fields.get('orchestrator'), str):
            return fields['orchestrator']
    # Each earlier attempt's assignment, owner and factory writer: an owner never writes its own dispatch.
    taken = {name for _, _, fields, assignment, owner, *_ in dispatches
             for name in (assignment, owner, fields.get('writer')) if isinstance(name, str)}
    brief = Path(opened['ticket_run'])
    if not brief.is_symlink() and brief.is_file():
        recorded = _brief(brief)
        taken |= _owners(recorded) | {writer for *_, writer in _writers(recorded, Path(opened['delivery_root']),
                                                                         opened['record'])}
    return owner_name(ticket, attempt, taken)


def published_ticket(path):
    """The names an interrupted `prepare-ticket` published at path: orchestrator, assignment and writer, or None."""
    names = {key: _published(path, read_ticket_dispatch, key) for key in ('orchestrator', 'assignment', 'writer')}
    return names if all(names.values()) else None
