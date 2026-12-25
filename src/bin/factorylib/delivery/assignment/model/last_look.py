"""The last look: one ruling on the finished product about what the reviews of a ticket left open (ADR-052).

Pure. It gives each open item its last state and writes the issues for those that stay. It is no gate: it cannot block, and
it asks nothing itself. What is serious on the finished product goes to the owner, as private data and unproven claims do.
"""
from ....core import Failure
from .rulings import check_shape, list_entries, flag_of, text_of

STAYS = ('GAP', 'LATER', 'UNPROVEN')
_STATES = (*STAYS, 'CLOSED', 'WRONG')
# Only a tests round asks whether a test could show a gap. A checker that says so here is not refused, and it means nothing.
_ITEM = {'id', 'state', 'title', 'why', 'places', 'fix', 'from', 'data_risk', 'untestable', 'serious'}
_NEEDED = ('title', 'what', 'impact', 'done_when')
_PROOF = ('steps', 'expected', 'actual')
_CODE = 'invalid_ruling'


def owner_decides(item):
    """Whether the owner says where a leftover goes: an issue is public, an unproven claim may need none, and a serious
    problem may have to be fixed first."""
    return item['state'] == 'UNPROVEN' or item['data_risk'] or item.get('serious', False)


def _refuse(message, code=_CODE):
    raise Failure(code, message)


def _items(owed, items):
    found = {}
    for where, entry in list_entries(items, _ITEM, 'item', _CODE):
        old = owed.get(entry['id'])
        if old is None:
            _refuse(f"{where}: the last look gives a state to {', '.join(owed)} and to nothing else")
        if entry.get('state') not in _STATES:
            _refuse(f"{where}: state must be one of {', '.join(_STATES)}. The last look blocks nothing and asks nothing: a problem "
                    'that is serious on the finished product stays, with serious true')
        item = dict(id=entry['id'], state=entry['state'], title=text_of(entry, 'title', where, _CODE, required=True),
                    why=text_of(entry, 'why', where, _CODE, required=True), places=text_of(entry, 'places', where, _CODE),
                    fix=text_of(entry, 'fix', where, _CODE), **{'from': list(old['from'])},
                    data_risk=flag_of(entry, 'data_risk', where, _CODE) or old['data_risk'],  # No later text takes the mark off.
                    serious=flag_of(entry, 'serious', where, _CODE))
        check_shape(item, where)
        if item['state'] == 'GAP' and old['state'] != 'GAP':
            _refuse(f"{where} was {old['state']}, a problem of the product: it is no GAP, which is a missing test")
        if item['serious'] and item['state'] not in ('LATER', 'UNPROVEN'):
            _refuse(f"{where} is {item['state']}, so it is not serious on the finished product. If the mistake is really in it, the "
                    'item is LATER')
        found[item['id']] = item
    missing = [identity for identity in owed if identity not in found]
    if missing:
        _refuse(f"Give every item a state. Missing: {', '.join(missing)}", 'ruling_incomplete')
    return found


def _issue(number, entry, items, taken):
    where = f'Issue {number}'
    if not isinstance(entry, dict) or entry.keys() - {*_NEEDED, *_PROOF, 'items'}:
        _refuse(f"{where} must be an object with {', '.join(('title', 'items', 'what', *_PROOF, 'impact', 'done_when'))}")
    names = entry.get('items')
    if not isinstance(names, list) or not names or any(not isinstance(name, str) for name in names):
        _refuse(f'{where} names the ids of its items')
    for name in names:
        if name not in items or items[name]['state'] not in STAYS:
            _refuse(f'{where} names {name}, which is no item that stays')
        if name in taken:
            _refuse(f'{name} is in more than one issue')
        taken.add(name)
    if len(names) > 1 and (alone := [name for name in names if owner_decides(items[name])]):
        _refuse(f"{where}: the owner decides about {', '.join(alone)}, so each needs an issue of its own")
    # One defect is proven by its steps. A list of small ones gives the steps of each in its own item.
    needed = (*_NEEDED, *(_PROOF if [items[name]['state'] for name in names] == ['LATER'] else ()))
    words = {name: text_of(entry, name, where, _CODE, required=name in needed) for name in (*_NEEDED, *_PROOF)}
    if len(words['title']) > 200 or not words['title'].isprintable():
        _refuse(f'{where}: title must be one line of at most 200 characters')
    return dict({name: found for name, found in words.items() if found}, items=names)


def check_last_look(owes, items, issues):
    """(items, issues) as a last look publishes them, refused unless every open item has a state, and every one that stays is
    in exactly one issue. owes: the items [{id, state, from, data_risk}] of its dispatch."""
    found = _items({item['id']: item for item in owes['items']}, items)
    if not isinstance(issues, list):
        _refuse('Give the issues for the items that stay as a list')
    taken = set()
    written = [_issue(number, entry, found, taken) for number, entry in enumerate(issues, 1)]
    missing = [name for name, item in found.items() if item['state'] in STAYS and name not in taken]
    if missing:
        _refuse(f"Write the issue of every item that stays. Missing: {', '.join(missing)}", 'ruling_incomplete')
    return list(found.values()), written
