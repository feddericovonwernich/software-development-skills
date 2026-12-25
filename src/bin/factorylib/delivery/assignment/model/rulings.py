"""Findings and rulings: what a reviewer of a checked round reports, and what the checker decides about each (ADR-051).

Pure. A finding's identity is its verdict's digest and its own id, so no later text can change what was claimed. The
checker gives every finding and every open item one state; its dispatch says which (`owes`), and a ruling is checked
against that dispatch alone, so a published ruling reads the same forever. What a ruling means for its round is
GateRound's answer (gate/model/checked.py).
"""
import re

from ....core import Failure
from .dispatch import SHA256

STATES = ('BLOCK', 'GAP', 'LATER', 'WRONG', 'UNPROVEN', 'OWNER', 'CLOSED')
# The states that leave something to take care of.
OPEN_STATES = ('BLOCK', 'GAP', 'LATER', 'UNPROVEN', 'OWNER')
# What a ruling's record holds where a reviewer's holds its verdict: it neither approves nor rejects.
RULING = 'RULING'
MARKS = ('now', 'later')
UNTESTABLE = 'No test can show this:'
_FINDING = {'id', 'mark', 'title', 'why', 'places', 'data_risk'}
# What the issue of a leftover states, when the checker can say it.
ISSUE_FIELDS = ('rule', 'steps', 'expected', 'actual', 'impact')
_ITEM = {'id', 'state', 'title', 'why', 'places', 'fix', 'from', 'data_risk', 'untestable', *ISSUE_FIELDS}
_ID = re.compile(r'[A-Za-z][A-Za-z0-9-]{0,31}')
_QUOTE = re.compile(r'"[^"\n]+"|`[^`\n]+`|“[^”\n]+”|```.+?```', re.S)
_SHORT = 12


def finding_ref(digest, identity=None):
    """How a dispatch and a ruling name one finding: its verdict's digest and its own id (A4). A rejection from
    before findings had ids is one finding, named by its digest alone (N9)."""
    return digest if identity is None else f'{digest}:{identity}'


def short_ref(ref):
    """The form of a finding's reference that a person or a model types."""
    digest, _, identity = ref.partition(':')
    return digest[:_SHORT] + (f':{identity}' if identity else '')


def _refuse(code, message):
    raise Failure(code, message)


def _text(entry, name, where, code, *, required=False):
    value = entry.get(name, '')
    if not isinstance(value, str) or (required and not value.strip()):
        _refuse(code, f'{where} needs {name} as nonblank text' if required else f'{where}: {name} must be text')
    return value.strip()


def _flag(entry, name, where, code):
    value = entry.get(name, False)
    if type(value) is not bool:
        _refuse(code, f'{where}: {name} must be true or false')
    return value


def _entries(entries, keys, what, code):
    """entries as a list of mappings with known keys and distinct ids, or a refusal that says which one is wrong."""
    if not isinstance(entries, list):
        _refuse(code, f'Give the {what}s as a list')
    seen = set()
    for number, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            _refuse(code, f'{what.capitalize()} {number} must be an object')
        unknown = sorted(str(key) for key in entry.keys() - keys)
        if unknown:
            _refuse(code, f"{what.capitalize()} {number} has unknown fields: {', '.join(unknown)}")
        identity = entry.get('id')
        if not isinstance(identity, str) or not _ID.fullmatch(identity):
            _refuse(code, f'{what.capitalize()} {number} needs an id such as F1')
        if identity in seen:
            _refuse(code, f'The id {identity} is given twice')
        seen.add(identity)
        yield f'{what.capitalize()} {identity}', entry


def check_findings(verdict, findings):
    """The findings a verdict of a checked round publishes, in one form (A4).

    A verdict that does not approve names at least one, and an approval none marked `now`: what the reviewer wants
    fixed before approval is a reason not to approve. The checker gives each a state; none is lost in prose.
    """
    code = 'invalid_findings'
    found = []
    for where, entry in _entries(findings if findings is not None else [], _FINDING, 'finding', code):
        if entry.get('mark') not in MARKS:
            _refuse(code, f"{where}: mark must be {' or '.join(MARKS)}")
        found.append(dict(id=entry['id'], mark=entry['mark'], title=_text(entry, 'title', where, code, required=True),
                          why=_text(entry, 'why', where, code, required=True),
                          places=_text(entry, 'places', where, code), data_risk=_flag(entry, 'data_risk', where, code)))
    if verdict != 'APPROVED' and not found:
        _refuse('findings_required', f'{verdict} in a checked round names its findings: give each an id, mark, title, '
                                     'why and places')
    if verdict == 'APPROVED' and any(item['mark'] == 'now' for item in found):
        _refuse('findings_conflict', 'An approval has no finding marked now: mark it later, or request changes')
    return found


def _sources(entry, where, owes):
    """The full references an item names in `from`: findings the ruling owes, and items known to it."""
    sources = entry.get('from', [])
    if not isinstance(sources, list) or any(not isinstance(ref, str) or not ref for ref in sources):
        _refuse('invalid_ruling', f'{where}: from must be a list of finding references and item ids')
    known = {short_ref(item['ref']): item['ref'] for item in owes['findings']}
    known.update({item['ref']: item['ref'] for item in owes['findings']})
    known.update({item['id']: item['id'] for item in [*owes['items'], *owes['carried']]})
    kept = {ref for item in owes['items'] if item['id'] == entry['id'] for ref in item.get('from', [])}
    known.update({short_ref(ref): ref for ref in kept})
    known.update({ref: ref for ref in kept})
    resolved = []
    for ref in sources:
        if ref not in known:
            _refuse('invalid_ruling', f'{where} names {ref}, which this ruling does not owe a state')
        if known[ref] not in resolved and known[ref] != entry['id']:
            resolved.append(known[ref])
    return resolved + sorted(kept - set(resolved))


def _risks(owes):
    risks = {item['ref'] for item in owes['findings'] if item.get('data_risk')}
    return risks | {item['id'] for item in [*owes['items'], *owes['carried']] if item.get('data_risk')}


def _check_state(item, where, gate, carried):
    """What each state must bring (N4): a reason nobody can check is no reason to drop a claim."""
    code, state = 'invalid_ruling', item['state']
    if state == 'GAP' and gate != 'tests':
        _refuse(code, f'{where}: a code review has no gaps. Give it BLOCK, LATER, WRONG or UNPROVEN')
    if state in ('WRONG', 'CLOSED') and not (item['places'] and _QUOTE.search(item['why'])):
        _refuse(code, f'{where} is {state}: quote the line that shows it in why, and name its file in places')
    if state in ('BLOCK', 'GAP') and not item['fix']:
        _refuse(code, f'{where} is {state}: say in fix what would resolve it')
    if state == 'UNPROVEN' and not item['fix']:
        _refuse(code, f'{where} is UNPROVEN: name in fix the smallest check that would settle it')
    if item['data_risk'] and state in ('LATER', 'UNPROVEN'):
        _refuse(code, f'{where} concerns private data, security or lost data: it cannot be {state}. Block it, ask the '
                      'owner, or show that it is wrong')
    says = item['fix'].startswith(UNTESTABLE)
    if item['untestable'] != says or item['untestable'] and state != 'GAP':
        _refuse(code, f'{where}: a gap no test can show has untestable true and a fix that begins "{UNTESTABLE}"')
    if says and not item['fix'][len(UNTESTABLE):].strip():
        _refuse(code, f'{where}: give the reason why no test can show it')
    if item['id'] in carried and gate == 'code' and state != 'CLOSED':
        _refuse(code, f"{where} was left by the test review. Close it if the product does not have the mistake; if it "
                      f"has it, give the mistake an item of its own with {item['id']} in from")
    if item['id'] in carried and state not in ('CLOSED', 'WRONG', 'GAP', 'BLOCK'):
        _refuse(code, f"{where} was left by the plan review: say whether the tests cover it (CLOSED) or not (GAP)")


def _check_coverage(found, owes):
    """Whether every finding, item and carried gap the ruling owes has a state (O3, C4, C5). A carried gap has one under its
    own id, or in the item for what was found of it: a mistake in the code, or a test that is still missing. An item that
    asks for nothing now would let the gap disappear."""
    takes = ('BLOCK',) if owes['gate'] == 'code' else ('BLOCK', 'GAP')
    taken = {ref for item in found.values() if item['state'] in takes for ref in item['from']}
    named = {ref for item in found.values() for ref in item['from']}
    missing = [short_ref(item['ref']) for item in owes['findings'] if item['ref'] not in named]
    missing += [item['id'] for item in owes['items'] if item['id'] not in found]
    missing += [item['id'] for item in owes['carried'] if item['id'] not in found and item['id'] not in taken]
    if missing:
        _refuse('ruling_incomplete', f"Give every claim a state. Missing: {', '.join(missing)}. Name a finding in the "
                                     'from of the item that decides it; restate an item under its own id; name a gap '
                                     f"of the earlier review only in the from of a {' or '.join(takes)} item")
    for identity in owes.get('answered', ()):
        if found[identity]['state'] == 'OWNER':
            _refuse('ruling_incomplete', f'The owner answered {identity}: judge the work against the answer and give '
                                         'it another state')


def check_ruling(owes, items):
    """The items a ruling publishes, in one form, refused unless they answer everything its dispatch owes.

    owes: gate; prefix, how the ids of new items begin, which makes them unique in the ticket; findings
    [{ref, data_risk}] without a state; items [{id, state, from, data_risk}] that this decision gave a state or took
    over; carried [{id, data_risk}], the open gaps of the decision it builds on; answered, the ids of the OWNER items
    the owner has answered.
    """
    code = 'invalid_ruling'
    known = {item['id'] for item in [*owes['items'], *owes['carried']]}
    carried = {item['id'] for item in owes['carried']}
    fresh = re.compile(re.escape(owes['prefix']) + r'[1-9][0-9]{0,3}')
    risks = _risks(owes)
    found = {}
    for where, entry in _entries(items, _ITEM, 'item', code):
        if entry.get('state') not in STATES:
            _refuse(code, f"{where}: state must be one of {', '.join(STATES)}")
        if entry['id'] not in known and not fresh.fullmatch(entry['id']):
            _refuse(code, f"{where}: number new items {owes['prefix']}1, {owes['prefix']}2 and so on")
        item = dict(id=entry['id'], state=entry['state'], title=_text(entry, 'title', where, code, required=True),
                    why=_text(entry, 'why', where, code, required=True), places=_text(entry, 'places', where, code),
                    fix=_text(entry, 'fix', where, code), **{'from': _sources(entry, where, owes)},
                    data_risk=_flag(entry, 'data_risk', where, code),
                    untestable=_flag(entry, 'untestable', where, code))
        # A merged item inherits the risk of what it was made from, and a restated one keeps its own.
        item['data_risk'] = item['data_risk'] or bool(risks & {item['id'], *item['from']})
        item.update({name: text for name in ISSUE_FIELDS if (text := _text(entry, name, where, code))})
        _check_state(item, where, owes['gate'], carried)
        found[item['id']] = item
    _check_coverage(found, owes)
    return list(found.values())


def ruling_fields(dispatch, identity, items):
    """The fields a ruling publishes: the assignment's identity, its items, and which of them another decision owns."""
    return dict(identity, verdict=RULING, status='COMPLETE', evidence=[], items=check_ruling(dispatch['owes'], items),
                carried=[item['id'] for item in dispatch['owes']['carried']])


def check_ruling_record(metadata, body, dispatch):
    """Refuse a ruling that is not exactly what its own dispatch asked for."""
    if (not body.strip() or metadata.get('verdict') != RULING or metadata.get('status') != 'COMPLETE'
            or metadata.get('evidence') != [] or not isinstance(metadata.get('binding'), str)
            or not SHA256.fullmatch(metadata['binding']) or 'owes' not in dispatch):
        _refuse('invalid_verdict', 'A ruling has a body, its assigned binding and the items its dispatch owes')
    if metadata != dict(metadata, **ruling_fields(dispatch, {}, metadata.get('items'))):
        _refuse('invalid_verdict', 'A ruling keeps its items in the form its publication gave them')


def check_gap_reasons(dispatch, reasons):
    """The reasons a fixer gives for the gaps it left as they were, refused unless its dispatch bound that gap."""
    gaps = (dispatch.get('ruling') or {}).get('gaps', [])
    if not isinstance(reasons, dict) or any(not isinstance(text, str) or not text.strip() for text in reasons.values()):
        _refuse('invalid_outcome', 'Give the reason of each gap left unchanged as text')
    unknown = sorted(set(reasons) - set(gaps))
    if unknown:
        _refuse('invalid_outcome', f"This assignment binds no gap {', '.join(unknown)}")
    return {identity: reasons[identity].strip() for identity in gaps if identity in reasons}
