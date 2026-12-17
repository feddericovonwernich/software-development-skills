"""Feedback."""
import re

from ....core import Failure, component

FEEDBACK_FIELDS = {'id', 'actor_role', 'run', 'ticket', 'observation', 'impact', 'affected_tool'}
_SECRET = re.compile(r"(?i)(?:\b(?:password|secret|api[_ -]?key|token|authorization)\s*[:=]\s*\S+|\bBearer\s+\S+)")


def sanitized(value):
    """Whether feedback text is one non-blank line, without elision or anything that looks like a secret."""
    return (isinstance(value, str) and bool(value.strip()) and '\n' not in value and '\r' not in value
            and '...' not in value and not _SECRET.search(value))


def entry_ids(value):
    """The feedback entry ids a comma-separated list names, refusing duplicates and malformed ids."""
    ids = [item.strip() for item in value.split(',')]
    if len(set(ids)) != len(ids) or any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*:[1-9][0-9]*', item) for item in ids):
        raise Failure('invalid_feedback', 'Expected distinct comma-separated assignment:sequence IDs')
    return set(ids)


def authorized_assignments(data):
    """The authorized feedback writers by assignment, from the assignments JSON, refusing incomplete or duplicate entries."""
    if not isinstance(data, dict) or not isinstance(data.get('assignments'), list):
        raise Failure('invalid_assignments', 'Assignments JSON must contain an assignments list')
    rows = {}
    for item in data['assignments']:
        if not isinstance(item, dict) or any(not sanitized(item.get(key)) for key in ('assignment', 'writer', 'run', 'ticket', 'role')):
            raise Failure('invalid_assignments', 'Authorized assignment entry is incomplete')
        try:
            identifier = component(item['assignment'])
        except Failure:
            raise Failure('invalid_assignments', 'Authorized assignment identifier is invalid') from None
        if identifier in rows:
            raise Failure('invalid_assignments', 'Duplicate authorized assignment')
        rows[identifier] = {key: item[key] for key in ('writer', 'run', 'ticket', 'role')}
    return rows


def feedback_entries(fields, stem, authorized, ids):
    """The sanitized entries of one feedback original and its violations, as (entries, violations).

    `stem` is the original's file stem, `authorized` the authorized writers (or None to accept any) and
    `ids` the entry ids already collected, which this adds to.
    """
    entries, violations = [], []
    assignment, writer = fields.get('assignment'), fields.get('writer')
    base = {key: fields.get(key) for key in ('run', 'ticket', 'role')}
    if (not isinstance(assignment, str) or stem != assignment or not isinstance(writer, str) or
            not all(sanitized(value) for value in base.values())):
        return entries, [{'code': 'invalid_feedback', 'message': 'Invalid assignment identity'}]
    try:
        component(assignment)
    except Failure:
        return entries, [{'code': 'invalid_feedback', 'message': 'Invalid assignment identity'}]
    if authorized is not None and (assignment not in authorized or authorized[assignment] != {'writer': writer, **base}):
        return entries, [{'code': 'unauthorized_feedback', 'message': 'Feedback assignment is not authorized'}]
    items = fields.get('entries')
    if not isinstance(items, list) or not items:
        return entries, [{'code': 'invalid_feedback', 'message': 'Feedback entries are missing'}]
    for item in items:
        if not isinstance(item, dict) or set(item) - (FEEDBACK_FIELDS | {'suggestion'}) or not FEEDBACK_FIELDS <= set(item):
            violations.append({'code': 'invalid_feedback', 'message': 'Invalid feedback entry'})
            continue
        identifier = item.get('id')
        if (not isinstance(identifier, str) or not re.fullmatch(re.escape(assignment) + r':[1-9][0-9]*', identifier)
                or identifier in ids):
            violations.append({'code': 'duplicate_feedback_id', 'message': 'Invalid or duplicate feedback ID'})
            continue
        projected = {key: item.get(key) for key in FEEDBACK_FIELDS}
        if (projected['run'] != base['run'] or projected['ticket'] != base['ticket'] or
                projected['actor_role'] != f"{writer}/{base['role']}" or
                not all(sanitized(value) for key, value in projected.items() if key != 'id') or
                ('suggestion' in item and not sanitized(item['suggestion']))):
            violations.append({'code': 'invalid_feedback', 'message': 'Feedback entry is not sanitized or lacks authorized context'})
            continue
        ids.add(identifier)
        projected['assignment'], projected['writer'] = assignment, writer
        if 'suggestion' in item:
            projected['suggestion'] = item['suggestion']
        entries.append(projected)
    return entries, violations
