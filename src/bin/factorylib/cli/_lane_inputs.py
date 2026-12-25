"""What one lane of a checked round reads beyond the round's binding, and how it is told to work (ADR-051).

The factory writes these files beside that lane's dispatch and binds their digests there, never in the round, so a
fresh reviewer cannot be handed what others found. The texts are the ones the review evaluations ran on; they reach a
lane through its dispatch and not through a coordinator's memory.
"""
import difflib
import hashlib
from itertools import chain, count
from pathlib import Path

from . import _checked
from .._records import publish
from ..core import Failure, resource
from ..delivery.assignment import (
    ANSWERS, CARRIED_GAPS, CHANGES, CHECKER, CLAIMS, GAP_REASONS, LAST_LOOK, OPEN_ITEMS, UNTESTABLE, short_ref,
)
from ..delivery.gate import ANY_GAP, NO_GAP, RISKY_GAPS, blocking

_TEXTS = 'skills/software-development/sdlc-orchestrator/references/checked-review/'
_FINDINGS = '''## Your findings

Put the coverage list and what you checked in body. Give every problem as one entry of findings, and nothing else there:
- id: F1, F2 and so on;
- mark: "now" for fix now, "later" for the rest. An approval has only "later" findings, and may have none;
- title, why and places: the short name; the rule, the proof and the result; files and lines or sections;
- data_risk: true when private data, security or lost data is at stake.
A separate checker gives each finding a state and decides what blocks. It sees your words, not your reasoning, so each finding must stand on its own.'''
_CHECK = '''Check every claim against the files yourself. Reviewers can be wrong, can describe a gap that is covered elsewhere, and can call everything urgent. When you can't show it, it doesn't block. One exception: if you believe private data, security or lost data is at stake but can't settle it from the files, mark it OWNER instead of dropping it.

Merge the same or closely related problems into one item, and name every place it occurs, so that the author can fix the whole class at once.'''
_LATER_ROUND = '''This is a later round. For each BLOCK and GAP item, check whether the current version resolves it (changes.diff shows what changed). Add a new item only if a change caused it, or if it is serious and you can show it by the rule above. Settled items (LATER, WRONG, UNPROVEN, CLOSED) stay settled unless there is new evidence, or a change undid what settled them.'''
_READ = '''Read review_sources in the JSON text from factory_assignment_context, and call factory_review_source with each ID, such as {"source":"S1"}. Read every file in full; nothing can be run.'''


def shipped_text(name):
    return resource(f'{_TEXTS}{name}.md').read_text(encoding='utf-8').strip()


def _submit(prefix):
    return f'''## Submit your ruling

{_READ}

{CLAIMS} lists what you owe a state. Then call factory_submit_ruling once, with body (a short summary) and items. Each item has:
- id: a new item is {prefix}1, {prefix}2 and so on; an item of the list keeps its id;
- state, and title: a short name;
- why: the rule, where it is, and the proof; places: files and lines or sections;
- fix: what would resolve it, without designing it for the author;
- from: the references of the findings, and the ids of the items, that it decides. Every finding of the list is in the from of some item;
- data_risk: true when private data, security or lost data is at stake. Such an item is never LATER or UNPROVEN;
- untestable: true only for a gap whose fix begins "No test can show this:";
- for a BLOCK, GAP, LATER or UNPROVEN, when you can say it: rule, steps, expected, actual, impact. The issue of an item that stays open is written from these.
Include every item of the list with its current state. Keep each text short. The factory refuses a ruling that leaves a claim out.'''


_SUBMIT_LOOK = f'''## Submit your ruling

{_READ}

{CLAIMS} lists the items. Then call factory_submit_ruling once, with body (a short summary), items and issues.

Each item of the list is one entry of items, under its own id, with state, title, why, places, fix, data_risk and serious. from is [].

Each entry of issues has title, items (the ids it is about), what, steps, expected, actual, impact and done_when. A gap or an unproven claim has no steps, expected or actual unless they help: leave them out. Every item that stays is in exactly one issue, and no closed one is in any. When nothing stays, issues is [].'''


def _lines(rows, empty='- none'):
    return '\n'.join(rows) or empty


def _item(item):
    rows = [f"- {item['id']} [{item['state']}] {item['title']}: {item['why']}"]
    rows += [f'  {label}: {item[name]}' for label, name in (('Where', 'places'), ('Resolved when', 'fix')) if item.get(name)]
    if item.get('data_risk'):
        rows.append('  Private data, security or lost data is at stake.')
    return '\n'.join(rows)


def _finding(item):
    marks = f"{item['role']}, marked {item['mark']}" + (', private data, security or lost data' if item['data_risk'] else '')
    rows = [f"- `{short_ref(item['ref'])}` ({marks}) {item['title']}: {item['why']}"]
    return '\n'.join(rows + ([f"  Where: {item['places']}"] if item['places'] else []))


def _holds(fields, holds):
    """Which gaps hold this round, in plain words: the checker is told what GateRound will do (gaps_that_hold)."""
    if fields['gate'] != 'tests' or fields['scope'] == 'plan':
        return ''
    if holds == ANY_GAP:
        return 'A GAP holds this round, unless no test could show it. So all missing tests are written now, in one batch.\n\n'
    which = 'Any other GAP' if holds == RISKY_GAPS else 'A GAP'
    risky = ('A GAP about private data, security or lost data (data_risk true) holds this round, unless no test could show it. '
             if holds == RISKY_GAPS else '')
    return (f'{risky}{which} does not hold this round: an earlier round of this decision has a ruling already. State it all the '
            'same: it stays open and goes on to the code review. A BLOCK and an OWNER item hold every round.\n\n')


def _claims(fields, owes, holds):
    source = 'plan' if fields['gate'] == 'tests' else 'test'
    other = ''
    if owes['carried'] and fields['gate'] == 'tests' and fields['scope'] != 'ticket':
        other = (f"\n\nThis review is of {fields['scope']} alone. A gap that the plan puts in another slice stays GAP, with "
                 f'untestable true and a fix that begins "{UNTESTABLE} the plan puts it in slice-NN" and names that slice. It '
                 'does not hold this one, and the review of that slice gets it again.')
    return (f"# What this ruling owes a state\n\nDecision {fields['gate']}/{fields['scope']}, round {fields['round']}.\n\n"
            f"{_holds(fields, holds)}"
            f"## Findings\n\n{_lines([_finding(item) for item in owes['findings']])}\n\n"
            f"## The list so far\n\n{_lines([_item(item) for item in owes['items']])}\n\n"
            f"## Gaps the {source} review left open\n\n{_lines([_item(item) for item in owes['carried']])}{other}\n")


def _open_items(items, standing):
    """The list a narrow review checks, and what it leaves alone. A gap is open where it held the last ruled round."""
    row = standing['ruled']
    blocks, gaps = blocking(row['gate'], row['scope'], items, standing['holds'] if row is standing['batch'] else NO_GAP)
    live = [item for item in items if item['id'] in {*blocks, *gaps}]
    settled = [item for item in items if item not in live]
    return (f'# Open items\n\n{_lines([_item(item) for item in live])}\n\n'
            f'# Already settled, do not raise again without new evidence\n\n{_lines([_item(item) for item in settled])}\n')


def _carried(fields, gaps):
    if fields['gate'] == 'code':
        head = ('# Left by the test review\n\nMistakes that the approved tests would not notice. Each may or may not be in the '
                'product. Look for each one in the real code.')
    else:
        head = '# Left by the plan review\n\nCases the approved plan leaves to the tests. Look for the test that covers each one.'
    return f"{head}\n\n{_lines([_item(item) for item in gaps])}\n"


def _retained(before, after):
    """The retained files of two versions, each {name: path}. A name that a version has twice gets a number there, and a file
    that did not change keeps its name in both, so that no file hides another."""
    found, known = [], {}
    for inputs in (before, after):
        rows = [(Path(item['path']).name, item) for item in inputs['artifact']]
        files = {}
        for name, item in sorted(rows, key=lambda row: (row[0], row[1]['sha256']) not in known):
            labels = chain([known.get((name, item['sha256'])), name], (f'{name} ({number})' for number in count(2)))
            label = next(label for label in labels if label and label not in files)
            files[label] = item['path']
            known.setdefault((name, item['sha256']), label)
        found.append(files)
    return found


def _versions(root, before, after):
    """The content of two bound versions, by the name its reader knows: a product path, or the name of a retained file."""
    if before.get('snapshot') and after.get('snapshot'):
        found = [{name: entry and entry['artifact'] for name, entry in inputs['snapshot'].items()} for inputs in (before, after)]
    else:
        found = _retained(before, after)
    return [{name: (root / path).read_bytes() if path else None for name, path in files.items()} for files in found]


def _changes(root, before, after):
    """changes.diff: what differs between two bound versions. A file that is not text is only named."""
    (old, new), parts = _versions(root, before, after), []
    for name in sorted({*old, *new}):
        pair = old.get(name), new.get(name)
        if pair[0] == pair[1]:
            continue
        try:
            sides = [(raw or b'').decode('utf-8').splitlines(keepends=True) for raw in pair]
        except UnicodeDecodeError:
            parts.append(f'Not text, changed: {name}\n')
            continue
        # A file without a last newline must not run into the next line of the diff.
        parts += [line if line.endswith('\n') else line + '\n'
                  for line in difflib.unified_diff(*sides, f'before/{name}', f'after/{name}')]
    return ''.join(parts) or 'Nothing changed in the files under review.\n'


def _keep(root, target, name, text, purpose):
    path = Path(target['dispatch']).with_name(name)
    raw = text.encode()
    try:
        publish(path, text)
    except FileExistsError:
        if path.resolve() != path or not path.is_file() or path.read_bytes() != raw:
            raise Failure('original_mismatch', f'{path} differs from what this preparation would write') from None
    return dict(path=path.relative_to(root).as_posix(), sha256=hashlib.sha256(raw).hexdigest(), purpose=purpose)


def _reasons(root, target, state):
    """The fixers' reasons for the gaps they left, as a source of a lane that judges them, or nothing."""
    if not any(outcome['gap_reasons'] for outcome in state['reasons']):
        return []
    text = _checked.reasons_text(state['reasons'], state['answered']['rulings'][-1]['items'])
    return [_keep(root, target, GAP_REASONS, text, 'Why the fixer left gaps as they are')]


def _original(root, path, digest, purpose):
    return dict(path=Path(path).relative_to(root).as_posix(), sha256=digest, purpose=purpose)


def _owed(owes):
    """The dispatch keeps what a ruling is checked against; the words are in its claims file."""
    return dict(gate=owes['gate'], prefix=owes['prefix'], answered=owes['answered'],
                findings=[{key: item[key] for key in ('ref', 'data_risk')} for item in owes['findings']],
                items=[{key: item[key] for key in ('id', 'state', 'from', 'data_risk')} for item in owes['items']],
                carried=[{key: item[key] for key in ('id', 'data_risk')} for item in owes['carried']])


def instructions(opened, brief, fields, metadata, target):
    """The text a review lane of a checked round works by; its own sources and what it owes go in metadata."""
    from .handoff import retained_inputs
    root = Path(opened['delivery_root'])
    role = metadata['role']
    if role not in ('contextual-a', CHECKER):
        return f"\n\n{shipped_text('review-full')}\n\n{_FINDINGS}"
    state = _checked.state(opened, brief, fields, target['round'])
    standing, owes = state['standing'], state['owes']
    sources = metadata['lane_inputs'] = []
    ruled = standing['ruled']
    if ruled:
        before, after = (retained_inputs(ledger, root)['inputs'] for ledger in (_checked.ledger(ruled['round'], root, fields), fields))
        sources.append(_keep(root, target, CHANGES, _changes(root, before, after), 'What changed since the last version'))
    if role == 'contextual-a':
        if ruled:
            sources.append(_keep(root, target, OPEN_ITEMS, _open_items(owes['items'], standing), 'Open and settled items'))
        sources += _reasons(root, target, state)
        if owes['carried']:
            sources.append(_keep(root, target, CARRIED_GAPS, _carried(fields, owes['carried']),
                                 'Gaps an earlier review left open'))
        return f"\n\n{shipped_text('review-narrow' if ruled else 'review-full')}\n\n{_FINDINGS}"
    metadata['owes'] = _owed(owes)
    sources.append(_keep(root, target, CLAIMS, _claims(fields, owes, state['holds']), 'What this ruling owes a state'))
    sources += [_original(root, item['outcome'], item['sha256'], f"Verdict of {item['role']}, round {item['number']}")
                for item in state['verdicts']]
    if state['ruling']:
        sources.append(_original(root, state['ruling']['outcome'], state['ruling']['sha256'], 'The last ruling'))
    sources += _reasons(root, target, state)
    if state['answers']:
        sources.append(_keep(root, target, ANSWERS, _checked.answers_text(state['answers']),
                             _checked.answers_title(state['answers'])))
    kind = 'plan' if fields['scope'] == 'plan' else fields['gate']
    later = f'\n\n{_LATER_ROUND}' if ruled else ''
    return (f"\n\nYou are the checker. Two reviewers looked at one version. You decide which of their problems block this "
            f"decision. You did not write the version or the reviews, and you owe nothing to either side.\n\n"
            f"## What blocks\n\n{shipped_text(f'carry-{kind}')}\n\n{_CHECK}\n\n## States\n\n{shipped_text('sort')}{later}\n\n"
            f"{_submit(owes['prefix'])}")


def _left_open(items):
    def row(entry):
        found = _lines([_finding(item) for item in entry['findings']], '- none kept')
        return (f"## {entry['item']['id']}, left by the {entry['gate']} review of {entry['scope']}\n\n{_item(entry['item'])}\n\n"
                f'What the reviewers wrote:\n\n{found}')
    return '# What the reviews left open\n\n' + '\n\n'.join(row(entry) for entry in items) + '\n'


def look_text(root, metadata, target, approvals, rows, items):
    """The text the checker of a last look works by. approvals: the current decisions of the finished product; rows: the
    history of its reviews; items: the open ones, each with its findings."""
    metadata['owes'] = dict(gate=LAST_LOOK, items=[
        {key: entry['item'][key] for key in ('id', 'state', 'from', 'data_risk')} for entry in items])
    sources = {CLAIMS: _keep(root, target, CLAIMS, _left_open(items), 'The open items, with their findings')}
    rulings = {ruling['sha256']: ruling for row in rows for ruling in row['rulings']}
    for entry in items:
        kept = rulings[entry['ruling']]
        sources.setdefault(kept['sha256'], _original(root, kept['outcome'], kept['sha256'],
                                                     f"Ruling of {entry['gate']}/{entry['scope']} that left {entry['item']['id']}"))
        for finding in entry['findings']:
            verdict = finding['verdict']
            sources.setdefault(verdict['sha256'], _original(root, verdict['outcome'], verdict['sha256'],
                                                            f"Verdict of {verdict['role']}, round {verdict['number']}"))
    # The round binds what the final review read. A gap is closed by a test, and the documents belong to the product too.
    for (gate, scope), approval in approvals.items():
        if gate == 'documentation' or gate == 'tests' and scope != 'plan':
            for item in approval['inspection']['inputs']['artifact']:
                sources.setdefault(item['path'], dict(path=item['path'], sha256=item['sha256'], purpose=f'Approved {gate} of {scope}'))
    metadata['lane_inputs'] = list(sources.values())
    return f"\n\n{shipped_text('last-look')}\n\n{_SUBMIT_LOOK}\n"
