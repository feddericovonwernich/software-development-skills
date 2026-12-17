"""The seats of a review round and the route that may fill a contextual seat. Pure: observations of the series in, a route out.

The resolver observes the series (the original contextual host, its runtime and its settlement) and
asks contextual_route; a dispatch for the seat is then checked against the route with admit_contextual.
"""

# What a reviewer may decide.
VERDICTS = ('APPROVED', 'REQUEST_CHANGES', 'BLOCKED')


def contextual_route(previous, authority, runtime, instance):
    """The legal route for the next contextual assignment after `previous`, the last one in the series.

    authority is the writer classification of the previous dispatch, runtime its pane state (settled,
    working, blocked, ...) and instance whether its process is live. Returns dict(action, reason) with,
    for routes that start a review, the writer it needs ('original' or 'fresh') and the round ('later'
    for a continuation, which must not reuse the previous round).
    """
    if authority == 'held':
        if runtime in ('working', 'blocked') and instance == 'live':
            return dict(action='wait', reason='The original contextual reviewer is busy')
        return dict(action='hold', reason='Reconcile conflicting or unavailable reviewer identity and runtime')
    if runtime == 'settled' and 'retirement_digest' not in previous:
        return dict(action='continue', writer='original', round='later', reason='Verified the settled contextual session')
    if 'retirement_digest' in previous:
        return dict(action='replace', writer='fresh', restart_reason='retired',
                    reason='Unpublished reviewer execution explicitly retired')
    if authority == 'legacy_unknown':
        return dict(action='request_decision', writer='fresh',
                    reason='Confirm inactivity of the historical reviewer on another boot')
    return dict(action='replace', writer='fresh', restart_reason='pane_lost', reason=f'Previous reviewer absent ({authority})')


def admit_contextual(route, target, previous, *, names, round_number, assignment, invalid):
    """Hold a dispatch the route cannot accept: dict(action='hold', ...), or None when it may proceed.

    round_number and assignment identify the previous contextual assignment; names are the writers
    already used in the series.
    """
    if route['action'] == 'continue':
        if invalid or target.get('model') or target['round'] <= round_number or target['assignment'] == assignment:
            return dict(action='hold', reason='The live reviewer cannot receive this assignment; reconcile its host')
        if target['writer'] != previous['predecessor_name']:
            return dict(action='hold', required_action='continue', reason='Settle this dispatch as never launched '
                        'and prepare another attempt with the original contextual writer')
    elif route.get('writer') == 'fresh' and target['writer'] in names:
        return dict(action='hold', required_action='replace', reason='Settle this dispatch as never launched '
                    'and prepare another attempt with a fresh contextual writer')
    return None


def latest_seats(assignments):
    """The latest assignment of each role in a round's ledger, by attempt."""
    latest = {}
    for item in assignments:
        role = item['role']
        if role not in latest or item['attempt'] > latest[role]['attempt']:
            latest[role] = item
    return latest


# Moved from cli/handoff.py, cli/artifact.py and cli/evidence.py: is a round record the pinned, well-formed one?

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
