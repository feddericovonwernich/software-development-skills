"""Assignment records: the only code that parses an assignment's files.

For now each reader returns what its callers parsed before (a frontmatter mapping and body, or
decoded JSON); typed records come with the Assignment aggregate.
"""
import json

from ...core import load_note

# The names of an assignment's records, as templates. `{dispatch}` is the dispatch path and
# `{outcome}` the outcome path; an outcome or verdict sits beside its round's dispatch.
OUTCOME = 'outcome.md'
VERDICT = 'verdict.md'
LAUNCH_CLAIM = '{dispatch}.launch.json'
LAUNCH_HOST = '{dispatch}.launch.host.json'
EXECUTION_EVENT = '{dispatch}.execution.{state}.json'
SETTLEMENT = '{dispatch}.settled.md'
CONTINUITY_MARKER = '{dispatch}.continuity.{marker}.json'
RECEIPT = '{outcome}.receipt.json'
# A contextual review series: the host observation of a reservation, and the settlement of one of
# its assignment attempts, which the native review continuation writes and _review_recovery reads.
REVIEW_HOST = '{reservation}.host.json'
REVIEW_SETTLEMENT = '{assignment}.{attempt}.settled.json'
RECORD_NAMES = {
    'outcome': OUTCOME, 'verdict': VERDICT, 'launch_claim': LAUNCH_CLAIM, 'launch_host': LAUNCH_HOST,
    'execution_event': EXECUTION_EVENT, 'settlement': SETTLEMENT, 'continuity_marker': CONTINUITY_MARKER,
    'receipt': RECEIPT, 'review_host': REVIEW_HOST, 'review_settlement': REVIEW_SETTLEMENT,
}


def read_dispatch(path, *, raw=None):
    """A dispatch (`dispatch.md` of a round, or any execution's dispatch): (frontmatter, body)."""
    return load_note(path, raw=raw)


def read_outcome(path, *, raw=None):
    """A round assignment's outcome or verdict (`outcome.md`, `verdict.md`): (frontmatter, body)."""
    return load_note(path, raw=raw)


def read_settlement(path, *, raw=None):
    """A dispatch settlement (`<dispatch>.settled.md`): (frontmatter, body)."""
    return load_note(path, raw=raw)


def read_feedback(path):
    """A feedback original in the assignment's feedback root: (frontmatter, body)."""
    return load_note(path)


def parse_launch_claim(raw):
    """The launch claim (`<dispatch>.launch.json`), from its bytes or text."""
    return json.loads(raw)


def parse_launch_host(raw):
    """The launch host observation (`<dispatch>.launch.host.json`), from its bytes."""
    return json.loads(raw)


def parse_execution_event(raw):
    """An execution state event (reserved, active or terminal), from its bytes."""
    return json.loads(raw)


def parse_continuation(raw):
    """A continuity stop marker (`<dispatch>.continuity.continue.json` and its kin), from its text."""
    return json.loads(raw)


def parse_upgrade_record(raw):
    """A session upgrade original (`<dispatch>.upgrade[.N][.started|.prompt].json`), from its bytes."""
    return json.loads(raw)


def read_validation(path, *, object_pairs_hook):
    """A handoff validation saved in the assignment's scratch directory."""
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=object_pairs_hook)
