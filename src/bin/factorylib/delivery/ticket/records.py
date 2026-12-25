"""TicketDelivery records: the only code that parses a ticket run's files.

For now each reader returns what its callers parsed before (a frontmatter mapping and body, or
decoded JSON); typed records come with the TicketDelivery aggregate.
"""
import json

from ...core import Failure, load_note


def read_brief(path, *, raw=None):
    """The ticket brief (`ticket-run.md`): (frontmatter, body)."""
    return load_note(path, raw=raw)


def read_ticket_dispatch(path, *, raw=None):
    """A ticket orchestrator's dispatch (`ticket-dispatch[-NN].md`): (frontmatter, body)."""
    return load_note(path, raw=raw)


def read_ticket_outcome(path, *, raw=None):
    """A ticket orchestrator's outcome (`outcome-NN.md`): (frontmatter, body)."""
    return load_note(path, raw=raw)


def read_journal(path, *, raw=None):
    """The coordinator journal (`factory-run.md`): (frontmatter, body)."""
    return load_note(path, raw=raw)


def read_report(path):
    """A verification or blocked report revision linked from the brief: (frontmatter, body)."""
    return load_note(path)


def read_hold_event(path):
    """An effect hold event (`holds/event-NNNNNN.md`): (frontmatter, body)."""
    return load_note(path)


def parse_pin(raw):
    """The delivery pin (`delivery.json`), from its bytes or text."""
    return json.loads(raw)


def parse_closure_manifest(raw):
    """A closure manifest, from its bytes."""
    return json.loads(raw)


def parse_coordination_event(raw):
    """An archived coordination history event, from its bytes."""
    return json.loads(raw)


def parse_recovery_event(raw):
    """A recovery ledger event, from its bytes."""
    return json.loads(raw)


def parse_archive_manifest(raw):
    """A preserved archive's `manifest.json`, from its bytes."""
    return json.loads(raw)


def parse_leftover_end(raw, sequence):
    """One event of a delivery's ledger of leftovers (`leftovers/event-NNNNNN.json`): where one item of a ruling
    went, or that a request to file it left and what is known of it."""
    try:
        event = json.loads(raw)
    except (UnicodeError, ValueError) as exc:
        raise Failure('invalid_leftovers', 'Malformed end of a leftover') from exc
    if (not isinstance(event, dict) or event.get('sequence') != sequence or event.get('kind') not in ('issue', 'ticket', 'owner', 'request', 'unfiled')
            or any(not isinstance(event.get(name), str) or not event[name] for name in ('ruling', 'item', 'at'))):
        raise Failure('invalid_leftovers', 'Malformed end of a leftover')
    return event


def parse_legacy_request(raw):
    """A legacy execution inventory request (`execution-requests/<digest>.json`), from its bytes."""
    return json.loads(raw)


def parse_legacy_receipt(raw):
    """An approved legacy execution decision receipt, from its bytes."""
    return json.loads(raw)
