"""Round identity: is a round record the pinned, well-formed one?"""


def _sha256(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def round_shape_valid(fields):
    """Whether a round record names its gate and scope and a positive ordinal."""
    return (isinstance(fields.get('gate'), str) and isinstance(fields.get('scope'), str)
            and type(fields.get('round')) is int and fields['round'] >= 1)


def round_pinned(fields, link, expected, opened):
    """Whether a round record sits at its pinned path for the pinned run and ticket, with a ledger, mode, decision and binding."""
    return not (link != expected['round'] or fields['run'] != opened['run'] or
                fields['ticket'] != opened['ticket'] or not isinstance(fields['assignments'], list) or
                fields.get('mode') not in ('light', 'full') or
                not isinstance(fields.get('decision'), str) or not fields['decision'].strip() or
                not _sha256(fields.get('binding')))


def accepted_digests_valid(assignments):
    """Whether every ledger entry is a mapping whose accepted outcome digest, if any, is a SHA-256."""
    return not any(not isinstance(item, dict) or ('outcome_sha256' in item and not _sha256(item['outcome_sha256']))
                   for item in assignments)


def round_matches(fields, record, run, ticket, gate, scope, number):
    """Whether a round record is the pinned one: record, run, ticket, gate, scope (ticket or cumulative when unscoped) and ordinal."""
    actual = fields.get('scope')
    return not (fields.get('record') != record or fields.get('run') != run or fields.get('ticket') != ticket
                or fields.get('gate') != gate or (scope is not None and actual != scope)
                or (scope is None and actual not in ('ticket', 'cumulative')) or fields.get('round') != number)
