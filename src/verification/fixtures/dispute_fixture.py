"""VF-118. Seed the #63 review dispute offline with the pre-#63 installed CLI, never an agent or a live runtime.

The history stops where real orchestration must recover: an exhausted test fixer whose last attempt produced
the corrected slice test, designated as the technical artifact; a review round whose staged binding lacks its
exact predecessor `revision` and its baseline `proof`; an accepted, mis-scoped contextual A REQUEST_CHANGES
and a fresh B approval on that binding; and the ticket's BLOCKED handoff.
"""
from functools import partial
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4

from verification import delivery, harness
from verification.fixtures import legacy_fixture
from verification.fixtures.review_fixture import native_reservation, retain_original, synthetic_session

# The last release before #63: its round create accepts a staged binding without `revision` or `proof`.
PRECURSOR = '9908ee04c2943d296cb0b4e2303f0d059c6be7ca'
FIXER, REVIEW = 'slice-01-test-correction', 'slice-01-review'
SLICE = 'slice-01'
_BASE = 'def count(records):\n    return 0\n'
TEST = '''import unittest

from counts import count


class CountTest(unittest.TestCase):
    def test_one_shot(self):
        rows = (n for n in (3, 3))
        self.assertEqual(count(rows), 2)
        self.assertEqual(count(rows), 0, 'second count of exhausted iterator')

    def test_list(self):
        rows = [3, 3, None]
        self.assertEqual(count(rows), 3)
        self.assertEqual(rows, [3, 3, None])

    def test_empty(self):
        self.assertEqual(count([]), 0)
'''
BROKEN = TEST.replace('count(rows), 0', 'count(rows), 2')
# Contextual A asks for what belongs to the slice's later code decision, and mistakes the original capture
# path of the test for a missing test. The corrected bytes are already the designated technical artifact.
MISSCOPED = ('REQUEST_CHANGES. Candidate integration GREEN for counts.py is missing: approve the tests only after '
             'the implementation passes them. The test captured by the original author is missing from this round.')


def _suite(directory):
    """The corrected test against the zero baseline: setup passes and the one-shot assertion is RED."""
    result = subprocess.run([sys.executable, '-B', '-m', 'unittest', '-v', 'test_counts'], cwd=directory,
                            capture_output=True, text=True, timeout=10)
    text = result.stdout + result.stderr
    if (result.returncode != 1 or 'Ran 3 tests' not in text or 'AssertionError: 0 != 2' not in text
            or 'second count of exhausted iterator' in text or 'FAILED (failures=2)' not in text):
        raise ValueError('Unexpected offline baseline observation: ' + text)
    return f'python3 -B -m unittest -v test_counts\nexit={result.returncode}\n{text}'


def create(project: Path, run_id: str):
    """Replay only in a fresh disposable repository. Leave the precursor installation in place."""
    from verification.exercise import ROOT, git, install_bundle
    if project.resolve() != project or any(project.iterdir()) or not re.fullmatch(r'[A-Za-z0-9_-]{1,96}', run_id):
        raise ValueError('Expected an empty absolute disposable project and a safe run ID')
    git(project, 'init', '-q', '-b', 'main')
    git(project, 'config', 'user.name', 'Demo owner')
    git(project, 'config', 'user.email', 'demo@example.invalid')
    install_bundle(project, PRECURSOR)
    build = legacy_fixture.verified_build(project, PRECURSOR)
    (project / '.gitignore').write_text('/.sdlc/\n/.software-factory/\n/.omp/\n/.claude/\n__pycache__/\n')
    (project / 'counts.py').write_text(_BASE)
    git(project, 'add', '.gitignore', 'counts.py', 'obsidian-vault')
    git(project, 'commit', '-qm', 'Install planning policies and reproduce zero counts')
    with patch.object(sys, 'path', [str(ROOT / 'tests'), *sys.path]):
        from support.continuity import StructuredHerdr, agent
        from support.execution import authority
        fixture = StructuredHerdr()
        fixture.enterContext = _context(fixture)
        try:
            fixture.install_snapshot()
            sessions = Path(tempfile.mkdtemp(prefix='offline-sessions-', dir=project.parent))
            owner, sid = synthetic_session(sessions, project)
            coordinator = agent('wOffline:pOwner', sid, 'factory', 'working', project)
            coordinator['agent_session'].update(kind='path', value=str(owner))
            # Only a synthetic scheduling owner: no runtime observation or real multiplexer takes part.
            fixture.observe(coordinator)
            env = {k: v for k, v in os.environ.items() if not k.startswith(('SOFTWARE_FACTORY_', 'HERDR_', 'OMP_'))}
            env.update(SOFTWARE_FACTORY_COMPONENT='factory_orchestrator', SOFTWARE_FACTORY_RUN_ID=run_id,
                       SOFTWARE_FACTORY_BUILD=build, SOFTWARE_FACTORY_SOURCE_REVISION=PRECURSOR,
                       SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1', SOFTWARE_FACTORY_OWNER_SESSION=str(owner),
                       HERDR_ENV='1', HERDR_PANE_ID='wOffline:pOwner', HERDR_WORKSPACE_ID='wOffline')
            cli = partial(delivery.factory, project, env=env)
            plan = legacy_fixture.plan_project(project, cli)
            git(project, 'add', 'obsidian-vault')
            git(project, 'commit', '-qm', 'Confirm offline count requirements')
            baseline = git(project, 'rev-parse', 'HEAD')
            tree = Path(tempfile.mkdtemp(prefix='counts-delivery-', dir=project.parent))
            git(project, 'worktree', 'add', '-q', '-b', 'delivery', tree, baseline)
            pin = dict(project='demo', ticket=plan['id'], ticket_path=plan['path'], checkout=str(tree),
                       run_id=run_id, baseline=baseline, branch='delivery', build=build, precursor=PRECURSOR,
                       fixer=FIXER, review=REVIEW, slice=SLICE, boot_before=str(uuid4()))
            cli('schedule', 'acquire')
            try:
                _replay(project, tree, pin, env, cli, owner, authority)
            finally:
                cli('schedule', 'release')
        finally:
            fixture.close()
    return pin


def _context(fixture):
    """StructuredHerdr expects a TestCase's context stack; keep one and close it with the fixture."""
    from contextlib import ExitStack
    fixture.close = (stack := ExitStack()).close
    return stack.enter_context


def _replay(project, tree, pin, env, cli, owner, authority):
    from verification.exercise import git
    run_id, ticket = pin['run_id'], pin['ticket']
    relative = Path('.sdlc/orchestrations') / run_id
    root = tree / relative
    scratch = project / relative / 'scratch/fixture'
    scratch.mkdir(parents=True)
    scope = scratch / 'scope.md'
    scope.write_text(legacy_fixture.SCOPE + '\nDeliver it as one staged slice: approve the slice test from the exact '
                     'pre-change commit, then implement it. Run python3 -B -m unittest -v test_counts and retain its '
                     'output as integration behavior evidence. Replay the approved intake demo.\n')
    selection = scratch / 'selection.json'
    item = dict(id=ticket, project='demo', active=False, pi_authorized=False, dependencies=[], effects=[],
                writes=[str(tree / name) for name in ('counts.py', 'test_counts.py')])
    retain_original(selection, dict(limit=1, tickets=[item], holds=[]))
    journal = pin['journal'] = cli('journal', 'init', '--body', scope)['factory_run']
    prepared = scratch / 'first.json'
    first = cli('assignment', 'prepare-ticket', 'demo', ticket, '--manifest', selection, '--body', scope,
                '--writer', 'factory', '--orchestrator', 'original', '--branch', 'delivery', '--base', pin['baseline'],
                save=prepared)
    record = pin['record'] = cli('journal', 'pin', prepared)['record']
    launch = cli('assignment', 'reserve-ticket', journal, run_id, ticket, '--attempt', '1', '--digest', first['sha256'])
    subprocess.run([project / '.software-factory/bin/factory-run-layout', 'pin', run_id, ticket, tree,
                    '--factory-run', journal], check=True, capture_output=True, timeout=10, env=env)
    dispatch = pin['dispatch'] = launch['dispatch']
    fields = delivery.note(dispatch)
    folder = owner.parent / 'ticket-1'
    folder.mkdir(mode=0o700)
    session, sid = synthetic_session(folder, tree)
    pin['host'] = retain_original(Path(dispatch + '.launch.host.json'),
                                  dict(id=sid, path=str(session), pane='wOffline:pTicket1', workspace='wOffline',
                                       dispatch_sha256=delivery.digest(dispatch),
                                       claim_sha256=delivery.digest(dispatch + '.launch.json')))
    actor = dict(env, **authority(launch), SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator',
                 SOFTWARE_FACTORY_TICKET_ID=ticket, SOFTWARE_FACTORY_DELIVERY_RECORD=record,
                 SOFTWARE_FACTORY_WORKER_NAME=fields['orchestrator'], SOFTWARE_FACTORY_ASSIGNMENT_ID=fields['assignment'],
                 SOFTWARE_FACTORY_ATTEMPT='1', HERDR_PANE_ID='wOffline:pTicket1')
    work = partial(delivery.factory, tree, env=actor)
    work('execution', 'activate', dispatch)
    work('run', 'init', run_id, ticket, '--record', record, '--owner', fields['orchestrator'])
    work('run', 'route', record, '--mode', 'full', '--predecessor', 'absent', '--replay-required',
         '--reason', 'No executable boundary reaches a one-shot count yet: stage the slice test first.')
    cli('ticket', 'transition', 'demo', ticket, '--authorize', '--to', 'In Progress', '--preflight',
        '--reason', legacy_fixture.SCOPE, env=actor)
    seeded = _Seed(pin, root, scratch, scope, record, env, work, authority)
    seeded.deliver()
    _block(project, pin, scratch, cli, work, actor, git)
    status = delivery.factory(tree, 'run', 'resume-check', record, env=env)
    if status['holds'] or status['owner'] != 'original':
        raise ValueError('Unexpected external effect or ticket owner')
    simulation = dict(synthetic=True, owner_session=str(owner), boot_before=pin['boot_before'],
                      external_effects=[], decisions=[])
    pin['simulation'] = retain_original(scratch / 'simulation.json', simulation)
    originals = {owner, Path(pin['simulation']), *(owner.parent / 'ticket-1').glob('*.jsonl')}
    # The run brief and journal legitimately advance; every other delivery and planning original is pinned.
    for directory in (root, Path(journal).parent / ticket, project / '.git/software-factory/v1/archive' / run_id):
        for path in directory.rglob('*'):
            if path.is_file() and 'scratch' not in path.relative_to(directory).parts and str(path) not in (
                    str(root / 'ticket-run.md'), journal):
                originals.add(path)
    pin['originals'] = {str(path): delivery.digest(path) for path in originals}
    pin['retries'] = sorted(str(path) for path in (root / 'retries' / FIXER).iterdir())
    pin['attempt'], = delivery.note(journal)['attempts']
    pin['verdicts'] = sorted(item['outcome_sha256'] for path in delivery.note(root / 'ticket-run.md')['rounds']
                             for item in delivery.note(path)['assignments'] if item['role'] in ('contextual-a', 'fresh-b'))


def _block(project, pin, scratch, cli, work, actor, git):
    decision = ('Contextual A rejected the corrected slice test that fresh B approved, and the test fixer is '
                'exhausted. How should the disputed review proceed?')
    blocked = scratch / 'blocked.md'
    blocked.write_text(decision + '\n')
    with Path(pin['ticket_path']).open('a') as note:
        note.write('\n## Notes\n' + decision + '\n')
    record, ticket = pin['record'], pin['ticket']
    # The owner transitions the started ticket before publishing its BLOCKED handoff (ADR-036).
    cli('ticket', 'transition', 'demo', ticket, '--authorize', '--to', 'Blocked', '--reason', decision, env=actor)
    pin['outcome'] = work('assignment', 'block-ticket', record, '--attempt', '1', '--body', blocked,
                          '--decision', decision)['outcome']
    work('execution', 'release', pin['dispatch'])
    git(project, 'add', pin['ticket_path'])
    git(project, 'commit', '-qm', 'Record the blocked offline decision')
    inspection = scratch / 'inspection.json'
    cli('journal', 'inspect', ticket, '--attempt', '1', save=inspection)
    cli('journal', 'accept', inspection, '--accept')
    cli('journal', 'reconcile', ticket, '--attempt', '1', save=scratch / 'reconciled.json')


class _Seed:
    """The delivery up to the disputed review, each step an installed CLI call by its own actor."""

    def __init__(self, pin, root, scratch, scope, record, env, work, authority):
        self.pin, self.root, self.scratch, self.scope, self.record = pin, root, scratch, scope, record
        self.env, self.work, self.authority = env, work, authority
        self.tree = Path(pin['checkout'])
        common = subprocess.check_output(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                                         cwd=self.tree, text=True, timeout=10).strip()
        self.models = json.loads((Path(common).parent / '.software-factory/bin/factory-models.json').read_bytes())

    def produce(self, gate, number, scope='ticket'):
        return self.work('round', 'create', self.record, gate, str(number), '--scope', scope,
                         '--binding', delivery.digest(self.scope),
                         '--decision', f'Produce {gate} {scope} for one-pass record counts')['round']

    def submit(self, ledger, role, name, task, *, attempt=1, prerequisite=None, execute=None, evidence=None,
               verdict='APPROVED', block_flags=()):
        body = self.scratch / f'{name}-{attempt}.md'
        body.write_text(task + '\n')
        prepared = self.work('dispatch', 'prepare', ledger, role, '--assignment', name, '--writer', name,
                             '--prerequisite', prerequisite or name, '--attempt', str(attempt), '--body', body)
        dispatch = prepared['dispatch']
        launch = self.work('dispatch', 'reserve', dispatch, '--digest', prepared['sha256'])
        worker = dict(self.env, SOFTWARE_FACTORY_COMPONENT='worker', SOFTWARE_FACTORY_TICKET_ID=self.pin['ticket'],
                      SOFTWARE_FACTORY_DELIVERY_RECORD=self.record, SOFTWARE_FACTORY_DISPATCH=dispatch,
                      SOFTWARE_FACTORY_WORKER_NAME=name, SOFTWARE_FACTORY_ASSIGNMENT_ID=name,
                      SOFTWARE_FACTORY_ATTEMPT=str(attempt), HERDR_ENV='0')
        worker.update(self.authority(launch))
        self.work('execution', 'activate', dispatch, env=worker)
        if role == 'contextual-a':
            start, host_path, host, assignment = native_reservation(self.root, launch, self.pin['boot_before'])
        if evidence is not None:
            cited = ('--evidence-ref', evidence) if evidence else ('--evidence-not-applicable', 'Whole plan only')
            self.work('artifact', 'verdict', dispatch, '--verdict', verdict, '--body', body, *cited, env=worker)
        else:
            directory = Path(prepared['scratch_dir'])
            directory.mkdir(parents=True, exist_ok=True)
            files = execute(directory)
            self.work('assignment', 'block' if block_flags else 'complete', dispatch, '--body', body,
                      *(arg for path in files for arg in ('--evidence', path)), *block_flags, env=worker)
        outcome = prepared['outcome']
        self.work('execution', 'release', dispatch, env=worker)
        if role == 'contextual-a':
            settlement = retain_original(start.parent / f'{name}.{attempt}.settled.json',
                                         dict(host, assignment=assignment, turn='offline-' + name,
                                              verdictDigest=delivery.digest(outcome), hostDigest=delivery.digest(host_path)))
            if launch['gate'] == 'tests' and launch['review_scope'] == SLICE:
                self.pin.update(settlement=settlement, reviewer_host=host_path)
        self.work('handoff', 'accept', ledger, name, str(attempt), '--writer', name, '--digest', delivery.digest(outcome))
        return outcome

    def review(self, gate, number, draft, task, *, scope='ticket', a_verdict='APPROVED', a_body=None):
        path = retain_original(self.scratch / f'{gate}-{scope}-{number}.json', draft)
        result = self.work('round', 'create', self.record, gate, str(number), '--scope', scope,
                           '--review-inputs', path, '--decision', task)
        ledger = result['round']
        evidence = draft['evidence'][0] if draft['evidence'] else ''
        a = self.submit(ledger, 'contextual-a', f'{gate}-{scope}-a', a_body or 'Offline contextual assessment: ' + task,
                        evidence=evidence, verdict=a_verdict, prerequisite=f'{gate}-{scope}-review'
                        if scope != SLICE else REVIEW)
        b = self.submit(ledger, 'fresh-b', f'{gate}-{scope}-b{number}', 'Offline independent assessment: ' + task,
                        # Each review seat has its own retry budget (ADR-035).
                        evidence=evidence, prerequisite=f'{gate}-{scope}-review-b' if scope != SLICE else f'{REVIEW}-b')
        return ledger, result['binding'], a, b

    def deliver(self):
        pin, work, tree, root = self.pin, self.work, self.tree, self.root
        design = self.produce('architecture', 1)
        requirements = work('evidence', 'capture', self.record, self.scope,
                            (Path(design).parent / 'evidence/requirements.md').relative_to(root))['path']

        def architecture(directory):
            note = directory / 'design.md'
            note.write_text('Count by summing one per item, without indexing or buffering. Keep count(records) '
                            'public. One staged slice: the one-shot, list and empty assertions, then the counter.\n')
            probe = directory / 'probe.log'
            probe.write_text(subprocess.check_output([sys.executable, '-B', '-c',
                             'from counts import count; print("baseline", count(iter([1, 1])), "expected", 2)'],
                             cwd=tree, text=True, timeout=10))
            return note, probe

        original = self.submit(design, 'author', 'design', 'Plan one-pass streaming counts.', execute=architecture)
        artifact, evidence = (e['path'] for e in delivery.note(original)['evidence'])
        self.review('architecture', 2, dict(requirements=[requirements], artifact=[artifact],
                                            technical_artifact=artifact, evidence=[evidence]),
                    'A single pass is sufficient for finite input without mutation.')

        def plan(directory):
            note = directory / 'test-plan.md'
            note.write_text('slice-01: one-shot, list and empty counts through the public count(records).\n')
            return [note]

        original = self.submit(self.produce('tests', 1, 'plan'), 'author', 'plan', 'Stage the count tests.',
                               execute=plan)
        artifact, = (e['path'] for e in delivery.note(original)['evidence'])
        self.review('tests', 2, dict(requirements=[requirements], artifact=[artifact], technical_artifact=artifact,
                                     evidence=[], slices=[SLICE]), 'One slice covers the public counter.', scope='plan')

        def tests(text):
            def write(directory):
                test = tree / 'test_counts.py'
                test.write_text(text)
                (directory / 'counts.py').write_bytes((tree / 'counts.py').read_bytes())
                (directory / test.name).write_text(text)
                log = directory / 'baseline.log'
                observed = _suite(directory) if text == TEST else 'The original assertion was not observed.\n'
                log.write_text(f'revision={pin["baseline"]} test_sha256={delivery.digest(test)}\n' + observed)
                return test, log
            return write

        authored = self.submit(self.produce('tests', 1, SLICE), 'author', 'matrix',
                               'Exercise one-shot, repeated and empty inputs.', execute=tests(BROKEN))
        pin['failed_test'] = str(root / delivery.note(authored)['evidence'][0]['path'])
        fixing = self.produce('tests', 2, SLICE)

        def stalled(directory):
            log = directory / 'observation.log'
            log.write_text(subprocess.check_output([sys.executable, '-B', '-c', 'from counts import count; '
                                                    'rows = iter([3, 3]); print(count(rows), count(rows))'],
                                                   cwd=tree, text=True, timeout=10))
            return [log]

        upgraded = harness.upgrade_for(self.models)
        # Two stalls, the upgrade and the strategy: the fixer's last attempt produces the corrected test.
        for n in range(1, 5):
            name = f'matrix-fix-{n}'
            if n == 3:
                self.retry(name, n, 'upgraded', '--prior-model', self.models['worker'], '--model', upgraded,
                           '--authorizer', 'orchestrator', '--policy', 'approved', '--reason', 'Fixer stalled twice',
                           '--expected', 'A test that counts a consumed generator once')
            if n == 4:
                self.retry(name, n, 'strategy', '--reason', 'Assert exhaustion on reuse instead',
                           '--expected', 'The corrected one-shot assertion')
            actual = ('--actual-model', upgraded) if n >= 3 else ()
            if n < 4:
                self.submit(fixing, 'fixer', name, 'Keep the first count and assert exhaustion on reuse.',
                            attempt=n, prerequisite=FIXER, execute=stalled, block_flags=('--disposition', 'NO_PROGRESS'))
                self.retry(name, n, 'stalled', *actual)
            else:
                corrected = self.submit(fixing, 'fixer', name, 'Keep the first count and assert exhaustion on reuse.',
                                        attempt=n, prerequisite=FIXER, execute=tests(TEST))
                self.retry(name, n, 'resolved', *actual)
        test, log = (e['path'] for e in delivery.note(corrected)['evidence'])
        pin.update(corrected_test=str(root / test), corrected_log=str(root / log), fixer_outcome=corrected)
        # The incident's binding: the corrected test designated by role, without `revision` or `proof`.
        draft = dict(requirements=[requirements], artifact=[test], technical_artifact=test, evidence=[log])
        ledger, binding, a, b = self.review('tests', 3, draft, 'Approve the corrected slice-01 test.', scope=SLICE,
                                            a_verdict='REQUEST_CHANGES', a_body=MISSCOPED)
        pin.update(round=ledger, binding=binding, a=a, b=b, round_sha256=delivery.digest(ledger))

    def retry(self, name, attempt, disposition, *flags):
        self.work('retry', 'record', self.record, FIXER, '--assignment', name, '--attempt', str(attempt),
                  '--disposition', disposition, *flags)
