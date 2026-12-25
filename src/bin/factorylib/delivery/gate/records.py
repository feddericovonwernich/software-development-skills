"""GateRound records: the only code that parses a review round's files.

For now each reader returns what its callers parsed before (a frontmatter mapping and body, or
decoded JSON); typed records come with the GateRound aggregate.
"""
import json
import os
from pathlib import Path

from ...core import Failure, load_note


def read_round(path, *, raw=None):
    """A round ledger (`round.md`): (frontmatter, body)."""
    return load_note(path, raw=raw)


def parse_binding_manifest(text):
    """A review binding manifest, from its text."""
    return json.loads(text)


def parse_review_request(raw):
    """A reviewer request (`review-decisions/<digest>.json`), from its bytes."""
    return json.loads(raw)


def parse_review_approval(raw):
    """A reviewer approval receipt (`review-decisions/<digest>.approved.json`), from its bytes."""
    return json.loads(raw)


def parse_contextual_record(raw, *, object_pairs_hook):
    """An original of a contextual review series (host acknowledgment, launch claim or settlement), from its bytes."""
    return json.loads(raw, object_pairs_hook=object_pairs_hook)


def disposition_path(outcome):
    """Where the disposition of a rejecting verdict is kept: beside its original (ADR-017)."""
    return Path(str(outcome) + '.disposition.json')


def read_disposition(outcome):
    """The recorded disposition of the verdict at outcome, or None. A record is immutable once written."""
    path = disposition_path(outcome)
    if not os.path.lexists(path):
        return None
    if path.is_symlink() or not path.is_file():
        raise Failure('invalid_disposition', 'Unsafe disposition record')
    try:
        record = json.loads(path.read_bytes())
    except (UnicodeError, ValueError) as exc:
        raise Failure('invalid_disposition', 'Malformed disposition record') from exc
    if not isinstance(record, dict) or not isinstance(record.get('disposition'), str):
        raise Failure('invalid_disposition', 'Malformed disposition record')
    return record


def render_disposition(record):
    """The bytes of a disposition record."""
    return json.dumps(record, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def parse_answer_request(raw):
    """What the owner is asked about a checked decision (`owner-answers/requests/<digest>.json`), from its bytes."""
    try:
        request = json.loads(raw)
    except (UnicodeError, ValueError) as exc:
        raise Failure('invalid_answer', 'Malformed request to the owner') from exc
    if not isinstance(request, dict) or not isinstance(request.get('session'), str):
        raise Failure('invalid_answer', 'Malformed request to the owner')
    return request


def parse_owner_answer(raw, sequence):
    """One event of a delivery's ledger of owner's answers (ADR-051): review rounds granted to a decision at its limit, the
    answer to one OWNER item of a ruling, where one leftover goes, or that the ticket may close without its last look."""
    try:
        event = json.loads(raw)
    except (UnicodeError, ValueError) as exc:
        raise Failure('invalid_answers', "Malformed owner's answer") from exc
    fields = {'rounds': {'gate': str, 'scope': str, 'round': str, 'rounds': int},
              'item': {'gate': str, 'scope': str, 'round': str, 'ruling': str, 'item': str, 'answer': str},
              'leftover': {'ruling': str, 'item': str, 'goes': str},
              'look': {'round': str}}
    if (not isinstance(event, dict) or event.get('sequence') != sequence or event.get('kind') not in fields
            or any(type(event.get(name)) is not kind for name, kind in fields[event['kind']].items())
            or event['kind'] == 'rounds' and event['rounds'] < 1):
        raise Failure('invalid_answers', "Malformed owner's answer")
    return event
