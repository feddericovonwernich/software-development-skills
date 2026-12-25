"""Planning records: the vault notes (projects, intakes, tickets, questions, docs and templates).

A vault note is Markdown with a YAML frontmatter mapping. For now the readers return what their
callers parsed before; typed records come with the Planning aggregates.
"""
import json
import re

import yaml

from .._records import note_text
from ..core import Failure, UniqueSafeLoader, load_note
from .model import (
    check_confirmation_event, check_delegation_event, check_permission_event, confirmed_text, counters_only, field, intake_confirmed, misplaced_parts, record_body, record_fields,
    record_view, validate_project,
)


def read_note(path, *, raw=None):
    """A vault note: (frontmatter, body)."""
    return load_note(path, raw=raw)


def parse_metadata(source):
    """Frontmatter YAML of a vault note being patched, parsed leniently (yaml.safe_load)."""
    return yaml.safe_load(source)


def parse_unique_metadata(source):
    """Frontmatter YAML of a vault note being patched, refusing duplicate keys."""
    return yaml.load(source, Loader=UniqueSafeLoader)


def read_policies(folder, names, code):
    """The texts of the vault's governing policy files in folder, in the order named.

    A file that cannot be opened or is not UTF-8 is a Failure(code): the vault's policies are
    unavailable, so nothing governed by them may proceed (ADR-010).
    """
    try:
        return tuple((folder / name).read_text(encoding='utf-8') for name in names)
    except (OSError, UnicodeError) as exc:
        raise Failure(code, f'Cannot read governing policies: {exc}') from exc


def permissions_record(permissions, checks, approval):
    """The text of a project's standing-permissions.md. It names no build: its bytes follow from the approval alone."""
    return note_text(record_fields(permissions, checks, approval), record_body(permissions, checks))


def permissions_view(text):
    """What a standing-permissions.md states, or None when it is absent or not such a record: it then allows nothing."""
    if text is None:
        return None
    try:
        return record_view(load_note(None, raw=text.encode())[0])
    except Failure:
        return None


def parse_permission_event(raw, sequence):
    """One event of a permission ledger, refused unless it is complete and in its place."""
    try:
        event = json.loads(raw)
    except ValueError:
        event = None
    return check_permission_event(event, sequence)


def parse_permission_request(raw):
    """A permission request, whose bytes its key already verified."""
    return json.loads(raw)


def parse_delegation_event(raw, sequence):
    """One event of a ledger of delegations, refused unless it is complete and in its place."""
    try:
        event = json.loads(raw)
    except ValueError:
        event = None
    return check_delegation_event(event, sequence)


def parse_delegation_request(raw):
    """A request to name a delegate, whose bytes its key already verified."""
    return json.loads(raw)


def confirmed_intake(raw):
    """Whether these bytes are an intake that says it is confirmed. One that cannot be read counts as confirmed."""
    if raw is None:
        return False
    try:
        metadata, body = load_note(None, raw=raw)
    except Failure:
        return b'request-intake' in raw
    return metadata.get('entity') == 'request-intake' and intake_confirmed(metadata, field(body, 'Interpretation status'))


def _comments(raw):
    """What the frontmatter says beside its values. Text after a `#` within a value is taken for a comment too."""
    return re.findall(r'(?m)(?:^|\s)#.*$', raw.decode().split('\n---', 1)[0])


def intake_text(raw):
    """The text of an intake note, given as bytes, that its owner confirms."""
    _, body = load_note(None, raw=raw)
    return confirmed_text(_entries(raw), body)


def misplaced(raw):
    """What the factory keeps in this intake note but not as the template writes it, so that it counts: see misplaced_parts."""
    _, body = load_note(None, raw=raw)
    whole = [key for key, _ in _entries(raw)] == [None]
    return [*(['The frontmatter would count'] if whole else []), *misplaced_parts(body)]


def _entries(raw):
    """Each top-level key of a note's frontmatter with its text as written, by the positions that YAML itself reads; None for the rest."""
    lines = raw.decode().splitlines(keepends=True)
    end = next(number for number, line in enumerate(lines) if number and line.strip() == '---')
    frontmatter = ''.join(lines[1:end])
    root = yaml.compose(frontmatter, Loader=UniqueSafeLoader)
    if root.flow_style or any(isinstance(event, yaml.AliasEvent) for event in yaml.parse(frontmatter, Loader=UniqueSafeLoader)):
        return [(None, frontmatter)]  # A key does not own its text alone.
    starts = [(key.value if isinstance(key, yaml.ScalarNode) else None, key.start_mark.index) for key, _ in root.value]
    ends = [*(start for _, start in starts), len(frontmatter)]
    return [(None, frontmatter[:ends[0]]), *((key, frontmatter[start:end]) for (key, start), end in zip(starts, ends[1:]))]


def parse_confirmation_event(raw, sequence):
    """One event of a ledger of confirmed intakes, refused unless it is complete and in its place."""
    try:
        event = json.loads(raw)
    except ValueError:
        event = None
    return check_confirmation_event(event, sequence)


def parse_confirmation_request(raw):
    """A request to confirm intakes, whose bytes its key already verified."""
    return json.loads(raw)


def _project_version(raw):
    metadata, body = load_note(None, raw=raw)
    validate_project(metadata)
    return dict(metadata=metadata, body=body, comments=_comments(raw))


def project_versions_settled(before, after):
    """Whether two versions of a project's note, as bytes, differ in the allocator's counters only."""
    if before is None or after is None:
        return False
    try:
        return counters_only(_project_version(before), _project_version(after))
    except (Failure, UnicodeError):
        return False
