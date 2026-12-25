"""How the verifier itself judges a review round, without the factory's own decision (ADR-051).

A round that pins the ruling rule is decided by its checker: these functions read the original verdicts and the ruling
and say what they mean. Every other round is decided by its two verdicts. Factory code is never asked here.
"""
from pathlib import Path

from verification.delivery import digest, note

SEATS = {'contextual-a', 'fresh-b'}
CHECKER = 'checker'
_STATES = {'BLOCK', 'GAP', 'LATER', 'WRONG', 'UNPROVEN', 'OWNER', 'CLOSED'}


def checked(review):
    """Whether a checker decides this round."""
    rule = review.get('ruling_rule')
    if rule not in (None, 1) or isinstance(rule, bool):
        raise ValueError(f'Unknown ruling rule {rule!r}')
    return rule == 1


def _latest(review):
    seats = {}
    for item in review['assignments']:
        if item['role'] not in seats or item['attempt'] > seats[item['role']]['attempt']:
            seats[item['role']] = item
    return seats


def _published(item):
    return bool(item.get('outcome_sha256')) and Path(item['dispatch'] + '.launch.json').is_file()


def seats(review):
    """The two launched, accepted reviewers of a round, or nothing. A checker is no reviewer."""
    latest = _latest(review)
    if checked(review):
        latest.pop(CHECKER, None)
    if set(latest) != SEATS or len({item['writer'] for item in latest.values()}) != 2:
        return {}
    return latest if all(map(_published, latest.values())) else {}


def _original(review, item):
    """One accepted original of a checked round, replaced ones included, when it is still what the round recorded."""
    fields = note(item['outcome'])
    names = [name for name in ('role', 'assignment', 'attempt') if name in fields and name in item]
    if (digest(item['outcome']) != item['outcome_sha256'] or fields.get('binding') != review['binding']
            or fields.get('writer') != item['writer'] or any(fields[name] != item[name] for name in names)):
        raise ValueError(f"{item['outcome']} is not the original that its round accepted")
    return fields


def _refs(review, item):
    """The findings of one accepted verdict, as a ruling names them."""
    return {f"{item['outcome_sha256']}:{finding['id']}" for finding in _original(review, item).get('findings', ())}


def ruling(review):
    """The accepted ruling that decides a checked round, as (its assignment, its items), or (None, None).

    It must be an original of a launched checker who reviewed nothing here, on this binding, and must give every
    finding of the round a state.
    """
    item = _latest(review).get(CHECKER) if checked(review) else None
    if item is None or not _published(item):
        return None, None
    original = _original(review, item)
    others = {row['writer'] for row in review['assignments'] if row['role'] != CHECKER}
    if original['verdict'] != 'RULING' or original['status'] != 'COMPLETE' or item['writer'] in others:
        raise ValueError('The ruling is no original of an independent checker of this round')
    items = original['items']
    accepted = [row for row in review['assignments'] if row['role'] == CHECKER and _published(row)]
    named = {ref for row in accepted for entry in _original(review, row)['items'] for ref in entry['from']}
    owed = {ref for row in review['assignments'] if row['role'] in SEATS and row.get('outcome_sha256') for ref in _refs(review, row)}
    if any(entry['state'] not in _STATES for entry in items) or not owed <= named:
        raise ValueError('The ruling leaves a finding of its round without a state')
    return item, items


def _verdicts(review):
    read = (lambda item: _original(review, item)) if checked(review) else (lambda item: note(item['outcome']))
    found = [read(item) for item in seats(review).values()]
    return found if found and all(verdict['status'] == 'COMPLETE' for verdict in found) else []


def _blocks(review, items, ruled):
    gaps = review['gate'] == 'tests' and review['scope'] != 'plan' and not ruled
    return [entry['id'] for entry in items if entry['state'] in ('BLOCK', 'OWNER')
            or gaps and entry['state'] == 'GAP' and not entry['untestable']]


def approved(review, *, ruled=False):
    """Whether a round's originals approve it. ruled: whether an earlier round of the decision already has a ruling, so
    that its missing tests had their one chance to block."""
    verdicts = _verdicts(review)
    if not verdicts:
        return False
    if not checked(review):
        return all(verdict['verdict'] == 'APPROVED' for verdict in verdicts)
    _, items = ruling(review)
    return items is not None and not _blocks(review, items, ruled)


def rejected(review, *, ruled=False):
    """Whether a round's originals send the work back for a correction."""
    verdicts = _verdicts(review)
    if not verdicts:
        return False
    if not checked(review):
        return any(verdict['verdict'] == 'REQUEST_CHANGES' for verdict in verdicts)
    _, items = ruling(review)
    return items is not None and bool(_blocks(review, items, ruled))


def originals(review):
    """The accepted originals that decided a round: both verdicts, and the ruling of a checked one."""
    item, _ = ruling(review)
    return [*seats(review).values(), *([item] if item else [])]
