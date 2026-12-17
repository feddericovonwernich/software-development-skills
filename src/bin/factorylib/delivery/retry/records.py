"""RetryBudget records: the only code that parses the retry ledgers and reset requests.

For now each reader returns what its callers parsed before; typed records come with the RetryBudget aggregate.
"""
import json

from ...core import load_note


def read_retry_record(path):
    """A retry ledger entry (`retries/<prerequisite>/record-NNNNNN.md`): (frontmatter, body)."""
    return load_note(path)


def parse_retry_request(raw):
    """A reset request (`retry-requests/<digest>.json`), from its bytes."""
    return json.loads(raw)
