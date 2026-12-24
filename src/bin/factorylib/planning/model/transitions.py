"""Ticket transitions."""
import re

from ...core import Failure
from .bodies import field, patch_text
from .readiness import RESUMABLE

STATUSES = ('Draft', 'Ready', 'In Progress', 'Blocked', 'Done', 'Cancelled')
TRANSITIONS = {('Ready', 'In Progress'), ('Blocked', 'In Progress'),
               ('In Progress', 'Blocked'), ('In Progress', 'Done')}
RECORDING = ('Blocked', 'Done')  # The transitions that record what the owner wrote in the ticket.


def require_authorization(authorize, reason):
    """Whether a ticket transition is authorized with a reason; Failure('authorization_required') otherwise."""
    if not authorize or not reason or not reason.strip():
        raise Failure('authorization_required', 'Explicit authorization and a reason are required')


def require_recovery_branch(recovery, branch):
    """Whether a recovered ticket transitions from its authorized successor planning branch; Failure('invalid_recovery') otherwise."""
    if recovery['planning'].get('branch') != branch:
        raise Failure('invalid_recovery', 'Return to the authorized successor planning branch')


def admit_transition(old, to, reason, body):
    """Whether a ticket may move from status old to to; Failure naming why not.

    Blocking or finishing records the body, so it must hold no patch text (ADR-039). Starting reads a body
    already recorded and does not judge it again: a handoff may bind those bytes, and must still resume.
    """
    if not isinstance(old, str) or old not in STATUSES:
        raise Failure('invalid_ticket', 'Expected a canonical ticket status')
    if (old, to) not in TRANSITIONS:
        raise Failure('invalid_transition', 'Requested ticket transition is not permitted')
    if to == 'Blocked' and reason not in body:
        raise Failure('blocker_missing', 'Record the blocker reason in the ticket body before blocking')
    problem = patch_text(body) if to in RECORDING else None
    if problem:
        raise Failure('patch_text', problem)


def require_restartable(status, *, left):
    """Refuse to start over a ticket whose status shows no interrupted delivery. One left behind may never have noted its start."""
    if status not in (*RESUMABLE, *(('Ready',) if left else ())):
        raise Failure('invalid_transition', f'A ticket starts over from In Progress or Blocked, not from {status}')


def ready_version(identifier, versions):
    """The commit and blob of a ticket's newest Ready version; versions are (commit, blob, note), newest first."""
    for commit, blob, (metadata, body) in versions:
        if metadata.get('status') == 'Ready' and field(body, 'Ticket ID') == identifier:
            return commit, blob
    raise Failure('no_ready_version', 'This branch never held the ticket as Ready at this path; plan it again')


def require_brief_pin(brief, opened):
    """Whether the delivery brief belongs to the planning pin; Failure('dispatch_identity') otherwise."""
    if brief.get('record') != opened['record']:
        raise Failure('dispatch_identity', 'Delivery brief differs from the planning pin')


def require_preflight(to, preflight):
    """Whether starting a ticket carries its capability preflight attestation; Failure('preflight_required') otherwise."""
    if to == 'In Progress' and not preflight:
        raise Failure('preflight_required', 'Explicit capability preflight attestation is required')


def require_closure(to, manifest):
    """Whether finishing a ticket names its verified closure manifest; Failure('closure_required') otherwise."""
    if to == 'Done' and not manifest:
        raise Failure('closure_required', 'A verified closure manifest is required')


def journal_pin(history, record):
    """Whether the journal's latest delivery of a ticket, which must be record, is complete; Failure('dispatch_identity') otherwise."""
    if not history or history[-1].get('record') != record:
        raise Failure('dispatch_identity', 'Delivery record differs from the planning journal')
    return history[-1].get('handoff', {}).get('outcome_status') == 'COMPLETE'


def single_pin(record, candidate):
    """The one open planning pin of a ticket: candidate, or Failure('dispatch_identity') when one was already found."""
    if record:
        raise Failure('dispatch_identity', 'Reconcile multiple planning pins for this ticket')
    return candidate


def blocking_record(record, assigned):
    """The delivery record a block applies to: the planning pin or the assigned record, which must agree."""
    if record and assigned and assigned != record:
        raise Failure('dispatch_identity', 'Use the pinned planning delivery record')
    return record or assigned


BLOCKER_NOTE_SECTIONS = ('Implementation Handoff', 'Notes')


_HEADING = re.compile(r'#{1,6}[ \t]+\S')
_LABEL = re.compile(r'[A-Za-z][^\n]*:[ \t]*')


def _structure(body):
    """The lines that open a section of a note body: its headings and its own `Label:` lines."""
    return {line.strip() for line in body.splitlines() if _HEADING.match(line) or _LABEL.fullmatch(line.rstrip('\r'))}


def _sections(body, boundaries):
    """A note body split at the given section lines and at every heading: each name's texts, in order.

    A label inside a blocker note's heading stays part of the note, as the template's Architecture-ready
    checklist does under Implementation Handoff.
    """
    parts = [['', '']]
    in_note = False
    for line in body.splitlines(keepends=True):
        heading = _HEADING.match(line)
        if heading or (line.strip() in boundaries and not in_note):
            parts.append([line.strip().lstrip('#').strip().rstrip(':').strip(), ''])
            in_note = _note(parts[-1][0]) if heading else in_note
        else:
            parts[-1][1] += line
    sections = {}
    for name, text in parts:
        sections.setdefault(name, []).append(text)
    return sections


def _note(name):
    """Whether a section name is a blocker note: Implementation Handoff or Notes, optional or not."""
    base = re.sub(r'\s*\(optional\)$', '', name, flags=re.IGNORECASE).strip().lower()
    return base in {section.lower() for section in BLOCKER_NOTE_SECTIONS}


def _lines(texts):
    return [line.rstrip() for line in ''.join(texts).splitlines() if line.strip()]


def _note_change(old, new):
    """The lines a note gained, or None when one of its lines was changed or removed.

    A kept line is the same line, or the same line extended (as when a blocker is written after a template's
    "Blocker details" bullet); kept lines stay in order. Every new or extended line is returned.
    """
    added, remaining = [], iter(_lines(new))
    for line in _lines(old):
        for candidate in remaining:
            if candidate == line:
                break
            if candidate.startswith(line):
                added.append(candidate)
                break
            added.append(candidate)
        else:
            return None
    return added + list(remaining)


def _compare(committed, current):
    (old_meta, old_body), (new_meta, new_body) = committed, current
    drift = [f'metadata: {key}' for key in sorted(old_meta.keys() | new_meta.keys(), key=str)
             if key != 'status' and old_meta.get(key) != new_meta.get(key)]
    boundaries = _structure(old_body)
    old, new = _sections(old_body, boundaries), _sections(new_body, boundaries)
    added = []
    for name in sorted(old.keys() | new.keys()):
        if _note(name):
            gained = _note_change(old.get(name, []), new.get(name, []))
            if gained is None:
                drift.append(f'section: {name} (existing text changed)')
            else:
                added += gained
        elif _lines(old.get(name, [])) != _lines(new.get(name, [])):
            drift.append(f"section: {name or '(before the first section)'}")
    return drift, added


def blocker_note_drift(committed, current):
    """What changed in a ticket besides its status and its blocker note, as labels in order (ADR-036).

    committed and current are (metadata, body) pairs. Both bodies split into the committed note's sections, so
    a label written inside a note stays part of it. The Blocked Gate records the blocker under Implementation
    Handoff or Notes, so those sections may grow; any other changed metadata key or section, and any changed or
    removed line of a note, is drift that a person confirms is in scope before the ticket resumes. Blank lines
    do not count.
    """
    return _compare(committed, current)[0]


def blocker_note_additions(committed, current):
    """The lines the blocker note sections gained, for a person to confirm they describe only the blocker."""
    return _compare(committed, current)[1]


def require_pin_identity(opened, ticket, root):
    """Whether an opened delivery record pins this ticket and planning checkout; Failure('dispatch_identity') otherwise."""
    if opened['ticket'] != ticket or opened['planning_root'] != str(root):
        raise Failure('dispatch_identity', 'Use the pinned ticket and planning checkout')
