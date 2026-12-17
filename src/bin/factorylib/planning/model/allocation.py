"""ID allocation."""
import copy
import re

from ...core import Failure
from .bodies import meaningful
from .identity import planning_id
from .project import PROCESS_IMPROVEMENT


def _allocation_failed(message):
    raise Failure('allocation_failed', message)


def note_slug(name):
    """The filename slug of a new note's title; Failure('allocation_failed') when it has none."""
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
    if not slug or '\n' in name or '\r' in name:
        _allocation_failed('Name must contain a single-line title with ASCII letters or digits')
    return slug


class IssuedIds:
    """The intake and ticket IDs a project has issued, refusing invalid IDs and duplicates."""

    def __init__(self, key, shared, managed_r):
        self.pattern = re.compile(planning_id(re.escape(key)))
        self.shared, self.managed_r = shared, managed_r
        self.found, self.suffixes = {}, {}

    def add(self, identifier, source, external=False):
        """Record an issued ID; Failure('allocation_failed') when it is invalid or collides."""
        match = self.pattern.fullmatch(identifier)
        if not match:
            _allocation_failed(f'Invalid issued ID: {identifier}')
        code, number = match.group(2), int(match.group(3))
        identity = (code, number)
        if identity in self.found and not external:
            _allocation_failed(f'Duplicate issued ID: {identifier}')
        if (self.shared and (code != 'R' or self.managed_r) and number in self.suffixes
                and self.suffixes[number] != identity):
            _allocation_failed(f'Duplicate shared ticket number: {number}')
        self.found[identity] = source
        if code != 'R' or self.managed_r:
            self.suffixes[number] = identity


def inventory_filename_id(key, stem, path):
    """The ID a project note's filename issues ('' when none); Failure('allocation_failed') when it is malformed."""
    filename = re.match(r'^(' + planning_id(re.escape(key)) + r')(?:-|$)', stem)
    file_id = filename.group(1) if filename else ''
    if not file_id and re.match(r'^[A-Z][A-Z0-9]*-[A-Z][A-Z0-9]*-\d+(?:-|$)', stem):
        _allocation_failed(f'Invalid filename ID: {path}')
    return file_id


def inventory_note_id(key, file_id, text, types, path):
    """The (ID, type) a project note issues, ('', None) when none; Failure('allocation_failed') when inconsistent."""
    pattern = re.compile(planning_id(re.escape(key)))
    fields = re.findall(r'(?im)^(Request Intake|Ticket|Epic) ID:[ \t]*([^\n]*)', text)
    if len(fields) > 1:
        _allocation_failed(f'Multiple IDs in {path}')
    ids = [value.strip() for _, value in fields if value.strip().lower() not in ('unallocated', '')]
    if ids and (not pattern.fullmatch(ids[0]) or (fields[0][0].lower() == 'request intake') != (pattern.fullmatch(ids[0]).group(2) == 'R')):
        _allocation_failed(f'Invalid or inconsistent body ID: {path}')
    body_id = ids[0] if ids else ''
    if file_id and body_id and file_id != body_id:
        _allocation_failed(f'Filename/body ID conflict: {path}')
    identifier = file_id or body_id
    if not identifier:
        return '', None
    code = pattern.fullmatch(identifier).group(2)
    if code != 'R' and code not in types and code != 'PI':
        _allocation_failed(f'Unregistered type in {path}')
    if fields and ids and code in types and code != 'R' and fields[0][0].lower() != types[code]['level']:
        _allocation_failed(f'ID field does not match type level: {path}')
    return identifier, code


def filed_feedback(text):
    """The Feedback entry IDs values a PI note files, as written."""
    return re.findall(r'(?im)^[ \t]*-[ \t]+Feedback entry IDs:[ \t]*(.*)$', text)


def allocation_type(kind, code, types):
    """Whether a note of this kind may take type code, and whether it is an epic; Failure('allocation_failed') otherwise."""
    if kind == 'ticket' and code == 'R':
        _allocation_failed('R is reserved for request intakes')
    if kind == 'ticket' and code != 'PI' and code not in types:
        _allocation_failed('Type must be registered in the project')
    return kind == 'ticket' and code != 'PI' and types[code]['level'] == 'epic'


def require_unnumbered_intake(meta, body, stem, key):
    """Whether an existing note is an unnumbered request intake of this project; Failure('allocation_failed') otherwise."""
    if meta.get('entity') != 'request-intake' or meta.get('projectKey') != key:
        _allocation_failed('Existing note must be a project request intake')
    values = re.findall(r'(?im)^Request Intake ID:[ \t]*([^\n]*)', body)
    if len(values) > 1 or (values and values[0].strip().lower() not in ('', 'unallocated')) or re.match(planning_id(re.escape(key), 'R') + r'(?:-|$)', stem):
        _allocation_failed('Existing intake is already numbered or ambiguous')


def filing_location(kind, epic, metadata, project):
    """The project-relative folder a new note of this kind is filed in; Failure('allocation_failed') when invalid."""
    location = metadata.get('intakeFilingLocation', 'intakes') if kind == 'intake' else ('epics' if epic else 'tickets')
    if not isinstance(location, str) or not location:
        _allocation_failed('Invalid filing location')
    if location.startswith(f'tickets-system/{project}/'):
        location = location[len(f'tickets-system/{project}/'):]
    return location


def note_template(kind, code, epic):
    """The (template filename, ID field label) of a new note of this kind and type."""
    template = 'request-intake-template.md' if kind == 'intake' else ('process-improvement-template.md' if code == 'PI' else ('epic-template.md' if epic else 'ticket-template.md'))
    label = 'Request Intake ID' if kind == 'intake' else ('Epic ID' if epic else 'Ticket ID')
    return template, label


def require_single_label(template_body, label):
    """Whether a template has exactly one ID field; Failure('allocation_failed') otherwise."""
    if len(re.findall(r'(?m)^' + re.escape(label) + r':', template_body)) != 1:
        _allocation_failed(f'Template must contain exactly one {label} field')


PI_EVIDENCE = (('Feedback entry IDs', 'feedback_entry_ids'), ('Actor/role', 'actor_role'), ('Run and ticket', 'run_ticket'),
               ('Observation', 'observation'), ('Impact', 'impact'), ('Affected instruction or tool', 'affected_tool'))


def require_pi_evidence(evidence):
    """Whether PI evidence has every sanitized single-line field; Failure('allocation_failed') otherwise.

    A field is substantive as readiness judges it (`meaningful`), so allocation never files evidence that
    `pi_evidence_violations` would reject (ADR-009).
    """
    required = tuple(name for _, name in PI_EVIDENCE)
    if not isinstance(evidence, dict) or any(not isinstance(evidence.get(k), str) or not evidence[k].strip() or '\n' in evidence[k] or '\r' in evidence[k] or not meaningful(evidence[k]) for k in required):
        _allocation_failed('PI evidence must contain substantive single-line feedback_entry_ids, actor_role, run_ticket, observation, impact and affected_tool')


def require_unfiled(consumed, entries):
    """Whether no feedback entry is already filed by another PI ticket; Failure('allocation_failed') otherwise."""
    duplicate = consumed & entries
    if duplicate:
        _allocation_failed(f'Feedback already filed: {", ".join(sorted(duplicate))}')


def fill_pi_evidence(template_body, evidence):
    """A PI template body with its Sanitized Evidence filled in; Failure('allocation_failed') when a field is not unique."""
    for label, key_name in PI_EVIDENCE:
        template_body, count = re.subn(r'(?m)^([ \t]*- ' + re.escape(label) + r':)[^\n]*', lambda m: m.group(1) + ' ' + evidence[key_name], template_body)
        if count != 1:
            _allocation_failed(f'PI template must contain exactly one {label} field')
    return template_body


def allocate_number(kind, code, metadata, found):
    """The number the next note takes: (number, project metadata migrated to issue it, whether counters stay shared).

    found holds the (type, number) of every issued ID.
    """
    metadata = copy.deepcopy(metadata)
    types = metadata['ticketTypes']
    shared = 'nextTicketNumber' in metadata
    high = lambda c: max((number for (typ, number) in found if typ == c), default=0)
    if kind == 'intake':
        number = max(metadata.get('nextIntakeNumber', 1), high('R') + 1)
        if 'nextIntakeNumber' not in metadata:
            if 'R' in types:
                del types['R']
            metadata['nextIntakeNumber'] = high('R') + 1
    else:
        if code == 'PI' and code not in types:
            types[code] = dict(PROCESS_IMPROVEMENT)
            if not shared:
                metadata['nextTicketNumbers'][code] = high(code) + 1
        if shared and 'R' not in types:
            del metadata['nextTicketNumber']
            metadata['nextTicketNumbers'] = {typ: high(typ) + 1 for typ in types}
            shared = False
        if shared:
            number = max(metadata['nextTicketNumber'], max((n for (t, n) in found if t != 'R' or 'R' in types), default=0) + 1)
        else:
            number = max(metadata['nextTicketNumbers'][code], high(code) + 1)
    return number, metadata, shared


def issued_id(key, code, number):
    """The ID of the note number of type code in project key."""
    return f'{key}-{code}-{number:03d}'


def advance_counter(metadata, kind, code, shared, number):
    """The project metadata with the counter that issued number moved past it."""
    metadata = copy.deepcopy(metadata)
    if kind == 'intake':
        metadata['nextIntakeNumber'] = number + 1
    elif shared:
        metadata['nextTicketNumber'] = number + 1
    else:
        metadata['nextTicketNumbers'][code] = number + 1
    return metadata


def number_intake(text, identifier):
    """An existing intake's text with its Request Intake ID set to identifier."""
    if re.search(r'(?im)^Request Intake ID:', text):
        return re.sub(r'(?im)^Request Intake ID:[^\n]*', f'Request Intake ID: {identifier}', text, count=1)
    parts = text.splitlines(keepends=True)
    end = next(i for i in range(1, len(parts)) if parts[i].strip() == '---')
    parts.insert(end + 1, f'Request Intake ID: {identifier}\n')
    return ''.join(parts)


def new_note_body(template_body, label, identifier, name, project):
    """A new note's body from its template: its ID, title and project filled in and its source intake cleared."""
    template_body = re.sub(r'(?m)^' + label + r':[^\n]*', lambda _: f'{label}: {identifier}', template_body, count=1)
    template_body = re.sub(r'(?m)^Title:[^\n]*', lambda _: f'Title: {name}', template_body, count=1)
    template_body = re.sub(r'(?m)^Project Note:[^\n]*', lambda _: f'Project Note: [[tickets-system/{project}/project]]', template_body, count=1)
    return re.sub(r'(?im)^([ \t]*(?:- )?Source intake:)[^\n]*', r'\1', template_body, count=1)
