"""How the verifier itself judges a review round and what a ticket leaves behind, without the factory's own decision (ADR-051,
ADR-052).

A round that pins the ruling rule is decided by its checker: these functions read the original verdicts and the ruling
and say what they mean. Every other round is decided by its two verdicts. Factory code is never asked here.
"""
import json
from pathlib import Path

from verification.delivery import digest, note

SEATS = {'contextual-a', 'fresh-b'}
CHECKER = 'checker'
_OPEN = ('BLOCK', 'GAP', 'LATER', 'UNPROVEN', 'OWNER')
_STATES = {'BLOCK', 'GAP', 'LATER', 'WRONG', 'UNPROVEN', 'OWNER', 'CLOSED'}


def checked(review):
    """Whether a checker decides this round."""
    rule = review.get('ruling_rule')
    if rule not in (None, 1, 2) or isinstance(rule, bool):
        raise ValueError(f'Unknown ruling rule {rule!r}')
    return rule is not None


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


def _blocks(review, items, ruled, before):
    def holds(entry):
        if review['gate'] != 'tests' or review['scope'] == 'plan' or entry['state'] != 'GAP' or entry['untestable'] or ruled:
            return False
        return not before or review['ruling_rule'] == 1 or entry['data_risk']
    return [entry['id'] for entry in items if entry['state'] in ('BLOCK', 'OWNER') or holds(entry)]


def approved(review, *, ruled=False, before=False):
    """Whether a round's originals approve it. ruled: whether a round of the decision has a ruling since its last approval or
    renewal, so that no missing test blocks this one. before: whether one has a ruling from before that: then only a gap with
    a data risk still blocks, or any in a round of rule 1."""
    verdicts = _verdicts(review)
    if not verdicts:
        return False
    if not checked(review):
        return all(verdict['verdict'] == 'APPROVED' for verdict in verdicts)
    _, items = ruling(review)
    return items is not None and not _blocks(review, items, ruled, before)


def rejected(review, *, ruled=False, before=False):
    """Whether a round's originals send the work back for a correction. ruled and before: as approved() takes them."""
    verdicts = _verdicts(review)
    if not verdicts:
        return False
    if not checked(review):
        return any(verdict['verdict'] == 'REQUEST_CHANGES' for verdict in verdicts)
    _, items = ruling(review)
    return items is not None and bool(_blocks(review, items, ruled, before))


def originals(review):
    """The accepted originals that decided a round: both verdicts, and the ruling of a checked one."""
    item, _ = ruling(review)
    return [*seats(review).values(), *([item] if item else [])]


def _events(root, folder):
    return [json.loads(path.read_bytes()) for path in sorted((Path(root) / folder).glob('event-*.json'))]


def left_open(reviews):
    """The items that the rulings of a ticket's rounds, in order, left open: {id: item}. A ruling on an item of another
    decision only says whether the mistake is there, and a tests ruling can cover a gap of the plan that way."""
    said = {}
    for review in reviews:
        for row in review['assignments'] if checked(review) else ():
            if row['role'] != CHECKER or not row.get('outcome_sha256'):
                continue
            carried = {entry['id'] for entry in note(row['dispatch']).get('owes', {}).get('carried', ())}
            for entry in _original(review, row)['items']:
                if entry['id'] not in carried:
                    said[entry['id']] = entry
                elif review['gate'] == 'tests' and entry['id'] in said and entry['state'] in ('CLOSED', 'WRONG'):
                    said[entry['id']] = dict(said[entry['id']], state=entry['state'])
    return {name: entry for name, entry in said.items() if entry['state'] in _OPEN}


def _content(review):
    """The product that a review judged: its tests, its files, or its commit."""
    inputs = json.loads(Path(review['manifest']).read_bytes())
    bound = {item['path']: item['sha256'] for item in inputs['artifact']}
    if review['gate'] == 'tests':
        return bound.get(inputs.get('technical_artifact')) or [*bound.values()]
    if 'snapshot' not in inputs:
        return inputs.get('revision')
    return {name: entry and [entry['mode'], bound[entry['artifact']]] for name, entry in inputs['snapshot'].items()}


def looked(brief, closure, root):
    """What a closed ticket leaves behind as its last look states it: {id: item}, or None where its reviews left nothing or it
    closes item by item. brief: the ticket's; closure: its manifest; root: its delivery folder."""
    rounds = [note(path) for path in brief['rounds']]
    owed = left_open(rounds)
    if not brief.get('last_look') or not owed or any(answer['kind'] == 'look' for answer in _events(root, 'owner-answers')):
        return None
    bound = closure.get('last_look') or {}
    if bound.get('round') not in brief['rounds']:
        raise ValueError(f"The ticket closed without a last look at {', '.join(owed)}")
    review = note(bound['round'])
    item = _latest(review).get(CHECKER)
    if review['gate'] != 'last-look' or item is None or item.get('outcome_sha256') != bound['sha256'] or not _published(item):
        raise ValueError('The closure binds no accepted last look')
    before = rounds[:brief['rounds'].index(bound['round'])]
    for entry in closure['rounds']:
        approved = note(entry['path'])
        decision = approved['gate'], approved['scope']
        if entry['path'] in brief['rounds'][:len(before)] or decision[0] == 'architecture' or decision == ('tests', 'plan'):
            continue
        seen = [_content(old) for old in before if (old['gate'], old['scope']) == decision and old.get('manifest')]
        if not seen or seen[-1] != _content(approved):
            raise ValueError('Other work was approved after the last look')
    others = {row['writer'] for other in rounds if other['gate'] != 'last-look' for row in other['assignments']}
    ruled = _original(review, item)
    items = {entry['id']: entry for entry in ruled['items']}
    if item['writer'] in others or items.keys() != owed.keys() or any(
            entry['state'] not in _STATES - {'BLOCK', 'OWNER'} for entry in items.values()):
        raise ValueError('The last look is no independent ruling on exactly the open items')
    stays = {name: entry for name, entry in items.items() if entry['state'] in _OPEN}
    written = [name for issue in ruled['issues'] for name in issue['items']]
    alone = {name for name, entry in stays.items() if entry['state'] == 'UNPROVEN' or entry['data_risk'] or entry['serious']}
    if sorted(written) != sorted(stays) or any(len(issue['items']) > 1 and alone & {*issue['items']} for issue in ruled['issues']):
        raise ValueError('The last look does not give every open item its one issue')
    return stays


def unended(stays, ruling, root):
    """The items of a last look that no issue, ticket or word of the owner has ended yet. ruling: that look's digest, since an
    end or an answer about an earlier ruling ends nothing now."""
    ended = {event['item'] for event in _events(root, 'leftovers') if event['kind'] in ('issue', 'ticket') and event['ruling'] == ruling}
    said = {event['item']: event['goes'] for event in _events(root, 'owner-answers')
            if event['kind'] == 'leftover' and event['ruling'] == ruling}
    return [name for name in stays if name not in ended and said.get(name) in (None, 'issue', 'fix')]
