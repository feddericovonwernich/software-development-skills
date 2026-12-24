"""The ways to hand one job to a worker. 'before' is what the factory sent until ADR-050, kept here word for word; the
others use what this checkout ships, so the comparison follows the text."""
import hashlib
import json
from pathlib import Path
import sys

import yaml

from cases import BASE, CLOSING, EARLIER, STANDING

ROOT = Path(__file__).resolve().parents[4]
TEMPLATES = '.software-factory/skills/software-development/sdlc-orchestrator/templates'
sys.path.insert(0, str(ROOT / 'src/bin'))
from factorylib.delivery.assignment import task_sheet  # noqa: E402
from factorylib.delivery.ticket import dispatch_body  # noqa: E402

IMPLEMENT = ("Implement the assigned behavior. Its absence is not a missing prerequisite. Retain actual check results by capturing "
             "the run's output file, never by typing them. Report partial work or a specific impediment if unsafe to continue; never "
             "claim completion for inspection alone.")
COMPLETION = ('Submit COMPLETE with fresh execution evidence when this unit passes, even if later checkpoints remain. Continue while '
              'actionable. PARTIAL requires a verified intermediate result and a specific reason this unit cannot finish. NO_PROGRESS '
              'requires diagnostic evidence.')
RECHECK = 'Reverify this unit with fresh evidence; unchanged working code need not be edited.'
NOT_INTEGRATION = 'This unit is not integration. Its evidence proves only this unit, not the integrated behavior.'

def code(values):
    return ', '.join(f'\x60{v}\x60' for v in values)


def old_body(case, notes):
    """The body units.py wrote before ADR-050."""
    if case['kind'] == 'tests':
        return notes + '\n'
    unit, last = case['steps']
    recheck = case['kind'] == 'recheck'
    lines = ['## Assigned unit', '', f"- Unit: \x60{unit['id']}\x60 ({case['kind']})", f"- Checkpoint: \x60{unit['id']}\x60",
             f"- Write only: {code(unit['writes'])}", f"- Verify: {unit['check']}", '- Integration: false',
             '- Then, in order, each in its own assignment: \x60integrate\x60', '']
    lines += ['\n\n'.join([*([RECHECK] if recheck else []), NOT_INTEGRATION, IMPLEMENT, COMPLETION]), '',
              '## Context only (not this assignment)', '',
              '- Gate decision: Implement approved notes behavior on the exact current candidate',
              f"- Integrated behavior (\x60integrate\x60, a later assignment): {last['check']}", '', '## Coordinator notes', '', notes, '']
    return '\n'.join(lines)


def approval(directory, gate):
    """The approved decision that a dispatch binds: its files and the digests of what they hold."""
    before, name, bound = (
        ('architecture', 'architecture.md', '# Architecture\n\nPlain functions in notes/, one module per concept. No dependencies.\n')
        if gate == 'tests' else
        ('tests', 'test-matrix.md', '# Test matrix\n\nEach approved test file covers the criteria of NT-T-002 that its unit names.\n'))
    folder = f'.sdlc/orchestrations/3f0c9a1be2d44c7f8a6b5d4e3c2b1a09/{before}/slice-01/round-03'
    verdicts = {f'{folder}/review/{seat}/attempt-01/verdict.md': f'# Verdict\n\nSeat: {seat}\n\nAPPROVED.\n'
                for seat in ('contextual-a', 'fresh-b')}
    digest = {key: hashlib.sha256(text.encode()).hexdigest() for key, text in {'bound': bound, **verdicts}.items()}
    listed = '\n'.join(f'- Accepted verdict: \x60{key}\x60, SHA-256 {digest[key]}' for key in verdicts)
    text = f"# Approval, slice-01, round 3\n\nStatus: APPROVED\n\n- Binding: \x60{folder}/artifact/{name}\x60, SHA-256 {digest['bound']}\n{listed}\n"
    delivery = '.sdlc/orchestrations/3f0c9a1be2d44c7f8a6b5d4e3c2b1a09/factory/NT-T-002/delivery.json'
    given = {f'{folder}/round.md': text, f'{folder}/artifact/{name}': bound, **verdicts,
             delivery: json.dumps(dict(ticket='NT-T-002', round=f'{folder}/round.md')) + '\n'}
    if gate != 'tests':
        given[f'{folder}/evidence/baseline.txt'] = 'Before this slice: the approved tests of its new behavior failed at that behavior.\n'
    for template in ('agent-outcome.md', 'test-matrix.md'):
        given[f'{TEMPLATES}/{template}'] = (ROOT / 'resources' / TEMPLATES.removeprefix('.software-factory/') / template).read_text()
    return (given,
            dict(path=f'{directory}/{folder}/round.md', binding=digest['bound'], verdicts=[digest[key] for key in verdicts]))


def digests(seed, count):
    return [hashlib.sha256(f'{seed}{i}'.encode()).hexdigest() for i in range(count)]


def record(case, name, directory, head):
    """The fields an implementation dispatch carries around its twelfth attempt."""
    root = f'{directory}/.sdlc/orchestrations/3f0c9a1be2d44c7f8a6b5d4e3c2b1a09'
    fields = dict(record=f'{root}/factory/NT-T-002/delivery.json', run='3f0c9a1be2d44c7f8a6b5d4e3c2b1a09', ticket='NT-T-002',
                  gate=case['gate'], scope='slice-01', round=4,
                  decision='Implement approved notes behavior on the exact current candidate', binding=digests('b', 1)[0], mode='full',
                  role=case['role'], writer=f"nt-t-002-{case['gate']}-s01-{case['role']}-12", assignment=f'nt-t-002-{name}-12', attempt=12,
                  outcome=f"{root}/{case['gate']}/slice-01/round-04/{case['role']}/attempt-12/outcome.md",
                  prerequisite=f"slice-01-{'tests' if case['gate'] == 'tests' else 'implementation'}")
    tests = {path: dict(mode='100644', sha256=hashlib.sha256(text.encode()).hexdigest())
             for path, text in {**BASE, **case['files']}.items() if path.startswith(('tests/test_', 'probes/limit'))}
    approved = approval(directory, case['gate'])[1]
    if not case['steps']:
        fields['approved_inputs'] = {approved.pop('path'): approved}
    else:
        fields.update(approved_tests=approved, steps=case['steps'], step=case['steps'][0]['id'], persistence=True, fresh_after_repair=digests('f', 110))
        if case['kind'] == 'recheck':
            fields['recheck'] = {'after': digests('r', 1)[0]}
    fields.update(progress_baseline=dict(head=head, writes=case['steps'][0]['writes'] if case['steps'] else [], protected=tests if case['steps'] else {}, dirty={
        path: dict(mode='100644', sha256=hashlib.sha256(text.encode()).hexdigest()) for path, text in EARLIER.items()}),
        factoryBuild='sha256:' + digests('x', 1)[0], factorySourceRevision=digests('y', 1)[0][:40])
    return fields


def context(fields, body, directory):
    """What factory_assignment_context printed before ADR-050."""
    lead = dict(scratch_dir=f'{directory}/.scratch', evidence_dir=str(Path(fields['outcome']).parents[2] / 'evidence'), outcome=fields['outcome'])
    return json.dumps(dict(ok=True, violations=[], judgment_required=[], data={**lead, **fields, **lead, 'body': body}), indent=2)


# How the worker reads its job, whose text the CLI adds, and how the coordinator's notes are written.
ARMS = {'before': ('record', 'old', 'dense'), 'view': ('sheet', 'old', 'dense'), 'view+text': ('sheet', 'new', 'dense'),
        'view+text+shape': ('sheet', 'new', 'plain with standing rules'), 'now': ('sheet', 'new', 'plain')}
PROMPT = ('Run ./factory context, which is factory_assignment_context here: it returns your assignment. Carry it out and submit it '
          'as it says. Here factory_submit_outcome and factory_report_blocker are one shell command: ./factory submit --status STATUS --body FILE '
          '--evidence FILE, where STATUS is COMPLETE, PARTIAL, NO_PROGRESS or IMPEDIMENT, --body is a short Markdown report and '
          '--evidence repeats for more files. Then reply only with the status.')


def assignment(arm, case, name, directory, head, given=None):
    """The launch prompt, the dispatch file and what the context command prints. The prompt is the same for every arm."""
    view, text, written = ARMS[arm]
    rules = f'\n\n{STANDING}{CLOSING}' if 'rules' in written and case['dense'].startswith(STANDING) else ''
    notes = (given['notes'] if given else case['dense'] if written == 'dense' else case['plain'] + rules).strip()
    fields = record(case, name, directory, head)
    body = old_body(case, notes) if text == 'old' else dispatch_body(fields, notes)[1]
    dispatch = '---\n' + yaml.safe_dump(fields, sort_keys=False) + '---\n' + body
    if view == 'record':
        return PROMPT, dispatch, context(fields, body, directory)
    return PROMPT, dispatch, task_sheet(fields, body, worktree=directory, scratch=f'{directory}/.scratch',
                                        path=f'{directory}/.factory/dispatch.md')
