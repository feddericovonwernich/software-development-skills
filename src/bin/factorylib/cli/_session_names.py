"""The names the factory gives the sessions it starts (ADR-044): the writer `dispatch prepare` names, and the owner of
a ticket's next attempt. They gather the names the delivery's records hold and ask the Assignment's naming."""
import os
from pathlib import Path
import re

from .._layout import LANE_DIRECTORIES, layout
from ..core import Failure
from ..delivery.assignment import (LANES, check_dispatch_identity, check_ledger_entry, owner_name, read_dispatch,
                                   session_name)
from ..delivery.gate import validate_history
from ..delivery.ticket import read_brief, read_ticket_dispatch, recorded_owners
from ._review_continuation import continuing_writer
from ._ticket_dispatches import _dispatches
from .handoff import writer_ledger
from .round import layout_args


def _published(path, read, key):
    """The name an already published original at path records under key, or None."""
    if path.is_symlink() or not path.is_file():
        return None
    value = read(path)[0].get(key)
    return value if isinstance(value, str) and value else None


def _ticket_names(dispatches):
    """Each ticket dispatch's assignment, owner and factory writer: an earlier attempt's sessions and its author."""
    return {name for _, _, fields, assignment, owner, *_ in dispatches
            for name in (assignment, owner, fields.get('writer')) if isinstance(name, str)}


def _taken(opened, brief, dispatches=None):
    """The names the delivery's records give sessions other than its workers: the ticket owners its brief records
    (recorded_owners) and, for a factory ticket, its dispatches' names (_ticket_names)."""
    if dispatches is None:
        dispatches = _dispatches(opened['factory_run'], opened['run'], opened['ticket']) if opened.get('factory_run') else []
    return set(recorded_owners(brief)) | _ticket_names(dispatches)


ATTEMPT = re.compile(r'attempt-([0-9]{1,6})')
IDENTITY = ('record', 'gate', 'scope', 'round', 'role', 'attempt', 'assignment', 'writer')


def _published_writer(path, pinned):
    """The writer of the dispatch published at path, the layout's path for pinned's lane and attempt; a dispatch there
    whose identity is malformed (check_dispatch_identity) or names another location is a damaged record, refused, as
    is a symlink or anything but a file there."""
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        raise Failure('invalid_round', f'The dispatch path {path} is not a published dispatch file')
    fields = read_dispatch(path)[0]
    try:
        check_dispatch_identity({key: fields.get(key) for key in IDENTITY})
    except Failure as exc:
        raise Failure(exc.code, f'{exc}: {path}', exc.details) from None
    if any(fields.get(key) != value for key, value in pinned.items()):
        raise Failure('invalid_round', f'The dispatch at {path} does not belong to its round, lane and attempt')
    return fields['writer']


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
        directory = Path(layout(*args)['round']).parent
        for role in LANES:
            for attempt in sorted((directory / LANE_DIRECTORIES[role]).glob('attempt-*')):
                found += _lane_attempt(args, ledger, record, role, attempt)
    return found


def _lane_attempt(args, ledger, record, role, entry):
    """[(gate, scope, lane, writer)] for the dispatch at entry, a lane's attempt-* entry, when the layout gives it an
    attempt: an attempt directory with no dispatch gives none, and a link at or inside one, dangling or not, is
    refused naming it."""
    match = ATTEMPT.fullmatch(entry.name)
    number = int(match.group(1)) if match else 0
    if not number:
        return []  # Not an attempt the layout numbers.
    try:
        expected = layout(*args, '--role', role, '--attempt', str(number))
    except Failure:
        # The layout refuses a link at or inside an attempt; the factory never links a lane's records, so name it.
        inside = () if entry.is_symlink() or not entry.is_dir() else sorted(entry.iterdir())
        linked = next((path for path in (entry, *inside) if path.is_symlink()), None)
        if linked:
            raise Failure('invalid_round', f'The attempt path {linked} is a link, not a published record') from None
        raise
    path = Path(expected['dispatch'])
    if path.parent != entry or not os.path.lexists(path):
        return []  # Not the layout's own name for this attempt (attempt-001), or nothing published there.
    return [(ledger['gate'], ledger['scope'], role,
             _published_writer(path, _pinned(ledger, record, role, number, expected['outcome'])))]


def _pinned(round_fields, record, role, attempt, outcome):
    """The location a dispatch for role and attempt in this round must name."""
    return dict(record=record, gate=round_fields['gate'], scope=round_fields['scope'], round=round_fields['round'],
                role=role, attempt=attempt, outcome=outcome)


def prepared_writer(opened, fields, role, attempt, worktree):
    """The writer of the dispatch of role and attempt in this round: the one an interrupted preparation already
    published there, the contextual original while it continues, or the lane's next session in its decision."""
    # Every published attempt of the delivery's registered rounds, this round's included, is read and checked first,
    # so a damaged one is refused alike whichever attempt is being prepared.
    brief = _brief(Path(opened['ticket_run']))
    writers = _writers(brief, Path(opened['delivery_root']), opened['record'])
    try:
        args = layout_args(Path(fields['record']), fields['gate'], fields['round'], fields['scope'])
        target = layout(*args, '--role', role, '--attempt', str(attempt), '--worktree', str(worktree))
    except (KeyError, TypeError) as exc:
        raise Failure('invalid_round', 'Round is missing required fields') from exc
    dispatch = Path(target['dispatch'])
    if os.path.lexists(dispatch):
        # An interrupted preparation resumes as it was prepared, if its dispatch is the one this location holds.
        return _published_writer(dispatch, _pinned(fields, fields['record'], role, attempt, target['outcome']))
    original = continuing_writer(opened, brief, fields['gate'], fields['scope']) if role == 'contextual-a' else None
    return session_name(opened['ticket'], fields['gate'], fields['scope'], role, writers, taken=_taken(opened, brief),
                        original=original)


def replacement_owner(opened, ticket, attempt, dispatches):
    """The owner of a ticket's next attempt (`prepare-replacement`, `question bind-answer`): the attempt's name,
    skipping one the ticket's dispatches or its delivery's records already hold, which `run handover` would refuse.
    An interrupted preparation of the attempt keeps the owner it published."""
    for number, _, fields, *_ in dispatches:
        if number == attempt and isinstance(fields.get('orchestrator'), str):
            return fields['orchestrator']
    # Each earlier attempt's assignment, owner and factory writer: an owner never writes its own dispatch.
    taken = _ticket_names(dispatches)
    brief = Path(opened['ticket_run'])
    if not brief.is_symlink() and brief.is_file():
        recorded = _brief(brief)
        taken |= _taken(opened, recorded, dispatches) | {
            writer for *_, writer in _writers(recorded, Path(opened['delivery_root']), opened['record'])}
    return owner_name(ticket, attempt, taken)


def published_ticket(path):
    """The names an interrupted `prepare-ticket` published at path: orchestrator, assignment and writer, or None."""
    names = {key: _published(path, read_ticket_dispatch, key) for key in ('orchestrator', 'assignment', 'writer')}
    return names if all(names.values()) else None


def published_intake(path):
    """The intake as an interrupted `prepare-ticket` published it at path, perhaps from before ADR-046, or None."""
    if path.is_symlink() or not path.is_file():
        return None
    return read_ticket_dispatch(path)[0].get('intake')


def names_dependencies(path):
    """Whether the dispatch at path names what its ticket waits on: every one but those an earlier release published."""
    return path.is_symlink() or not path.is_file() or 'dependencies' in read_ticket_dispatch(path)[0]
