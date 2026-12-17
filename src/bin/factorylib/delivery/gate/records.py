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
