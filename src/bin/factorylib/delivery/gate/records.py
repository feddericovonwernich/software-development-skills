"""GateRound records: the only code that parses a review round's files.

For now each reader returns what its callers parsed before (a frontmatter mapping and body, or
decoded JSON); typed records come with the GateRound aggregate.
"""
import json

from ...core import load_note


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
