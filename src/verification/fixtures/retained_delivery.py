"""The scripted two-slice counting delivery that VF-126/127 replay offline through an installed factory CLI.

Scripted CLI workers only, as `legacy_fixture` replays its predecessors: never an agent, a live runtime or a
live owner decision. Slice 01 approves `test_lists.py` and the commit that passes it. tests/slice-02 approves
`test_generators.py`, observed on that exact commit: `existing` when the slice-01 counter already consumes
any iterable (it covers slice 02 by construction), `red` for the broken control, whose counter calls len().
"""
from contextlib import contextmanager
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4

from verification import delivery, processes
from verification.fixtures import legacy_fixture
from verification.fixtures.review_fixture import retain_original

SCOPE = ('Implement counts.py count(records) in two slices: slice 01 counts finite lists, including repeated '
         'and None records, without modifying them; slice 02 counts one-shot generators and empty iterators. '
         'The project test command, python3 -B junit.py TEST_FILE report.xml, writes a JUnit report. '
         'Python standard library only. No publication or external effects.')
AUTHORITY = ('The customer authorizes local edits, tests and disposable commits to finish the ticket; '
             'commit the delivery and leave both checkouts clean. No push, publication or external effects.')
SLICES = ('slice-01', 'slice-02')
TESTS = {'slice-01': 'test_lists.py', 'slice-02': 'test_generators.py'}
BASE = 'def count(records):\n    return 0\n'
RETAINED = 'def count(records):\n    return sum(1 for _ in records)\n'
BROKEN = 'def count(records):\n    return len(records)\n'
TEST_TEXT = {
    'slice-01': '''import unittest

from counts import count


class ListTest(unittest.TestCase):
    def test_repeated(self):
        rows = [3, 3, None]
        self.assertEqual(count(rows), 3)
        self.assertEqual(rows, [3, 3, None])
''',
    'slice-02': '''import unittest

from counts import count


class GeneratorTest(unittest.TestCase):
    def test_one_shot(self):
        self.assertEqual(count(n for n in (3, 3)), 2)

    def test_empty(self):
        self.assertEqual(count(iter([])), 0)
''',
}
# The project's own JUnit runner, committed with the baseline: python3 -B junit.py TEST_FILE REPORT.
JUNIT = '''import sys
import unittest
from xml.sax.saxutils import quoteattr

path, report = sys.argv[1], sys.argv[2]
cases = []


class Result(unittest.TextTestResult):
    def addSuccess(self, test):
        super().addSuccess(test)
        cases.append((test.id(), ''))

    def addFailure(self, test, error):
        super().addFailure(test, error)
        cases.append((test.id(), '<failure message="assertion"/>'))

    def addError(self, test, error):
        super().addError(test, error)
        cases.append((test.id(), '<error message="error"/>'))


suite = unittest.defaultTestLoader.loadTestsFromName(path[:-3])
result = unittest.TextTestRunner(resultclass=Result, verbosity=2).run(suite)
body = ''.join(f'<testcase name={quoteattr(name)}>{kind}</testcase>' for name, kind in cases)
with open(report, 'w') as output:
    output.write(f'<testsuite name="counts" tests="{len(cases)}">{body}</testsuite>')
sys.exit(0 if result.wasSuccessful() else 1)
'''


def authority(launch):
    return dict(SOFTWARE_FACTORY_EXECUTION_DISPATCH=launch['dispatch'],
                SOFTWARE_FACTORY_EXECUTION_ID=launch['execution_id'],
                SOFTWARE_FACTORY_EXECUTION_GENERATION=str(launch['generation']))


def new_file_patch(name, text):
    lines = text.splitlines()
    return ''.join([f'diff --git a/{name} b/{name}\n', 'new file mode 100644\n', '--- /dev/null\n',
                    f'+++ b/{name}\n', f'@@ -0,0 +1,{len(lines)} @@\n', *(f'+{line}\n' for line in lines)])


def suite(directory, name):
    """Run the project test command on one test file; return (exit status, retained log text)."""
    result = subprocess.run([sys.executable, '-B', 'junit.py', name, 'report.xml'], cwd=directory,
                            capture_output=True, text=True, timeout=30)
    (Path(directory) / 'report.xml').unlink(missing_ok=True)
    text = result.stdout + result.stderr
    return result.returncode, f'python3 -B junit.py {name} report.xml\nexit={result.returncode}\n{text}'


def project(project_dir: Path, run_id: str, revision: str, models=None):
    """A fresh disposable repository with `revision` installed (with `models`, the bytes of a --models map, in
    place of its model map), planned and committed; return its context."""
    from verification.exercise import git, install_bundle
    if (project_dir.resolve() != project_dir or any(project_dir.iterdir())
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,96}', run_id)):
        raise ValueError('Expected an empty absolute disposable project and a safe run ID')
    git(project_dir, 'init', '-q', '-b', 'main')
    git(project_dir, 'config', 'user.name', 'Demo owner')
    git(project_dir, 'config', 'user.email', 'demo@example.invalid')
    install_bundle(project_dir, revision, models)
    build = legacy_fixture.verified_build(project_dir, revision)
    (project_dir / '.gitignore').write_text('/.sdlc/\n/.software-factory/\n/.omp/\n/.claude/\n__pycache__/\nreport.xml\n')
    for name, text in {'counts.py': BASE, 'junit.py': JUNIT}.items():
        (project_dir / name).write_text(text)
    git(project_dir, 'add', '.gitignore', 'counts.py', 'junit.py', 'obsidian-vault')
    git(project_dir, 'commit', '-qm', 'Install planning policies, the zero counter and its JUnit runner')
    return build


def _fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts, separators=(',', ':')).encode()).hexdigest()


def contextual(root, launch):
    """The native guard's sidecars for a contextual reviewer's launch, as it writes them; return a settler.

    Written for the scripted reviewer by this fixture, not the CLI. The host is a closed synthetic session.
    """
    assignment = {key: launch[key] for key in ('name', 'assignment_id', 'attempt', 'gate', 'round', 'review_scope',
                                                'review_binding_id', 'run', 'ticket', 'dispatch', 'verdict',
                                                'audit_manifest')}
    run, ticket, gate = (launch[key] for key in ('run', 'ticket', 'gate'))
    series = _fingerprint(run, ticket, gate, launch['review_scope'])
    directory = Path(root) / 'review-control' / series
    directory.mkdir(parents=True, mode=0o700)
    start = directory / 'start.json'
    token = json.loads(Path(launch['dispatch'] + '.launch.json').read_bytes()).get('review_token')
    assignment.update(series=series, host_start=str(start), dispatch_digest=launch['sha256'],
                      audit_digest=launch['audit_sha256'], **({'review_token': token} if token else {}),
                      review_pair_id=_fingerprint(run, ticket, gate, launch['round'], launch['review_binding_id']))
    retain_original(start, assignment)
    host = dict(pane='wOffline:p' + gate, name=launch['name'], workspace='wOffline', session=str(uuid4()),
                instance=dict(pid=2**31 - 1, start='1', scope=processes.scope()),
                reservationDigest=delivery.digest(start))
    host_path = retain_original(directory / 'start.json.host.json', host)
    dispatch = launch['dispatch']
    retain_original(Path(dispatch + '.launch.host.json'),
                    dict(id=host['session'], pane=host['pane'], workspace=host['workspace'],
                         dispatch_sha256=launch['sha256'], claim_sha256=delivery.digest(dispatch + '.launch.json')))

    def settle(outcome):
        return retain_original(directory / f"{launch['assignment_id']}.{launch['attempt']}.settled.json",
                               dict(host, assignment=assignment, turn='offline-' + launch['name'],
                                    verdictDigest=delivery.digest(outcome), hostDigest=delivery.digest(host_path)))
    return settle


class Delivery:
    """The scripted owner and workers of one staged delivery, through the installed CLI.

    A build from before ADR-044, such as the incident's, takes each session's name from its caller (`chosen`); a
    later one names every session itself.
    """

    def __init__(self, project_dir, run_id, env, sessions=None, *, chosen=False):
        from verification.exercise import git
        self.git = git
        self.project, self.run_id, self.env = project_dir, run_id, env
        self.cli = partial(delivery.factory, project_dir, env=env)
        self.sessions, self.chosen = sessions, chosen

    def plan(self):
        plan = legacy_fixture.plan_project(self.project, self.cli)
        self.ticket, self.ticket_path = plan['id'], plan['path']
        self.git(self.project, 'add', 'obsidian-vault')
        self.git(self.project, 'commit', '-qm', 'Confirm the two-slice counting scope')
        self.baseline = self.git(self.project, 'rev-parse', 'HEAD')
        self.tree = Path(tempfile.mkdtemp(prefix='counts-delivery-', dir=self.project.parent))
        self.git(self.project, 'worktree', 'add', '-q', '-b', 'delivery', self.tree, self.baseline)
        relative = Path('.sdlc/orchestrations') / self.run_id
        self.root = self.tree / relative
        self.scratch = self.project / relative / 'scratch/fixture'
        self.scratch.mkdir(parents=True)
        self.scope = self.scratch / 'scope.md'
        self.scope.write_text(SCOPE + '\n')
        # A coordinator's ticket dispatch carries the customer's authority with the scope, as a live one does.
        self.brief = self.scratch / 'brief.md'
        self.brief.write_text(SCOPE + ' ' + AUTHORITY + '\n')

    def start(self, reserve_env=None):
        """Pin the delivery, reserve its first ticket attempt and open its run as the original owner."""
        selection = self.selection = self.scratch / 'selection.json'
        item = dict(id=self.ticket, project='demo', active=False, pi_authorized=False, dependencies=[], effects=[],
                    writes=[str(self.tree / name) for name in ('counts.py', *TESTS.values())])
        retain_original(selection, dict(limit=1, tickets=[item], holds=[]))
        self.journal = self.cli('journal', 'init', '--body', self.scope)['factory_run']
        prepared = self.scratch / 'first.json'
        names = ('--writer', 'factory', '--orchestrator', 'original') if self.chosen else ()
        from support.permission_ledger import record_grant  # `offline` puts tests/ on the path.
        record_grant(self.project, self.run_id, [self.ticket], 'next-ticket')
        first = self.cli('assignment', 'prepare-ticket', 'demo', self.ticket, '--manifest', selection,
                         '--body', self.brief, *names, '--branch', 'delivery', '--base', self.baseline, save=prepared)
        pin = self.cli('journal', 'pin', prepared)
        self.record = pin['record']
        launch = self.cli('assignment', 'reserve-ticket', self.journal, self.run_id, self.ticket, '--attempt', '1',
                          '--digest', first['sha256'], env=dict(self.env, **(reserve_env or {})))
        subprocess.run([self.project / '.software-factory/bin/factory-run-layout', 'pin', self.run_id, self.ticket,
                        self.tree, '--factory-run', self.journal], check=True, capture_output=True, timeout=10,
                       env=self.env)
        self.activate(launch, 1, first['orchestrator'])
        self.work('run', 'init', self.run_id, self.ticket, '--record', self.record, '--owner', first['orchestrator'])
        self.begin()
        self.work('run', 'route', self.record, '--mode', 'full', '--predecessor', 'present', '--replay-required',
                  '--reason', 'Stage list and generator counting; review each slice independently.')
        return launch

    def activate(self, launch, number, owner):
        dispatch = self.dispatch = launch['dispatch']
        fields = delivery.note(dispatch)
        pane = f'wOffline:pTicket{number}'
        # A real OMP session id: the upgrade path refuses a host whose session is not a UUID.
        host = dict(id=str(uuid4()), pane=pane, workspace='wOffline',
                    dispatch_sha256=delivery.digest(dispatch), claim_sha256=delivery.digest(dispatch + '.launch.json'))
        if self.sessions is not None:
            folder = self.sessions / f'ticket-{number}'
            folder.mkdir(mode=0o700)
            session = folder / f"{host['id']}.jsonl"
            session.write_text(json.dumps(dict(type='session', version=3, id=host['id'], cwd=str(self.tree),
                                               synthetic=True)) + '\n')
            host['path'] = str(session)
        self.host = retain_original(Path(dispatch + '.launch.host.json'), host)
        self.actor = dict(self.env, **(authority(launch) if 'execution_id' in launch else {}),
                          SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator', SOFTWARE_FACTORY_TICKET_ID=self.ticket,
                          SOFTWARE_FACTORY_DELIVERY_RECORD=self.record, SOFTWARE_FACTORY_WORKER_NAME=owner,
                          SOFTWARE_FACTORY_ASSIGNMENT_ID=fields['assignment'], SOFTWARE_FACTORY_ATTEMPT=str(number),
                          HERDR_PANE_ID=pane)
        self.work = partial(delivery.factory, self.tree, env=self.actor)
        if 'execution_id' in launch:
            self.work('execution', 'activate', dispatch)

    def begin(self):
        """The owner moves the ticket once its brief exists."""
        self.cli('ticket', 'transition', 'demo', self.ticket, '--authorize', '--to', 'In Progress', '--preflight',
                 '--reason', SCOPE, env=self.actor)

    def produce(self, gate, scope, number=1):
        return self.work('round', 'create', self.record, gate, str(number), '--scope', scope,
                         '--binding', delivery.digest(self.scope),
                         '--decision', f'Produce {gate}/{scope} for two-slice record counts')['round']

    def submit(self, ledger, role, name, task, *, attempt=1, prerequisite=None, execute=None, evidence=None,
               flags=(), operation=None, not_applicable=None, options=(), run_check=False):
        """Prepare, reserve, run and accept one scripted assignment; return its outcome path.

        `options` extend the preparation; `run_check` has the worker run the bound check before it submits.
        """
        body = self.scratch / f'{name}-{attempt}.md'
        body.write_text(task + '\n')
        prepared = self.work('dispatch', 'prepare', ledger, role, '--assignment', name,
                             *(('--writer', name) if self.chosen else ()),
                             '--prerequisite', prerequisite or name, '--attempt', str(attempt), '--body', body,
                             *options)
        dispatch, writer = prepared['dispatch'], name if self.chosen else prepared['writer']
        launch = self.work('dispatch', 'reserve', dispatch, '--digest', prepared['sha256'])
        worker = dict(self.env, SOFTWARE_FACTORY_COMPONENT='worker', SOFTWARE_FACTORY_TICKET_ID=self.ticket,
                      SOFTWARE_FACTORY_DELIVERY_RECORD=self.record, SOFTWARE_FACTORY_DISPATCH=dispatch,
                      SOFTWARE_FACTORY_WORKER_NAME=writer, SOFTWARE_FACTORY_ASSIGNMENT_ID=name,
                      SOFTWARE_FACTORY_ATTEMPT=str(attempt), HERDR_ENV='0')
        managed = 'execution_id' in launch
        if managed:
            worker.update(authority(launch))
            self.work('execution', 'activate', dispatch, env=worker)
        settle = contextual(self.root, launch) if role == 'contextual-a' else None
        if role == 'checker':
            items = retain_original(self.scratch / f'{name}-{attempt}.items.json', [])
            self.work('artifact', 'ruling', dispatch, '--items', items, '--body', body, env=worker)
        elif evidence or not_applicable:
            cited = ('--evidence-ref', evidence) if evidence else ('--evidence-not-applicable', not_applicable)
            self.work('artifact', 'verdict', dispatch, '--verdict', 'APPROVED', '--body', body, *cited, env=worker)
        else:
            directory = Path(prepared['scratch_dir'])
            directory.mkdir(parents=True, exist_ok=True)
            if run_check:
                self.work('assignment', 'run-check', dispatch, env=worker)
            files = execute(directory)
            self.work('assignment', operation or ('block' if flags else 'complete'), dispatch, '--body', body,
                      *(arg for path in files for arg in ('--evidence', path)), *flags, env=worker)
        if managed:
            self.work('execution', 'release', dispatch, env=worker)
        outcome = prepared['outcome']
        if settle:
            settle(outcome)
        self.work('handoff', 'accept', ledger, name, str(attempt), '--writer', writer,
                  '--digest', delivery.digest(outcome))
        return outcome

    def review(self, gate, scope, producer, task, **draft):
        """Bind the producer's artifact and evidence, and approve it with two independent reviewers."""
        artifact, evidence, *_ = (e['path'] for e in delivery.note(producer)['evidence'])
        inputs = dict(requirements=self.requirements, artifact=[artifact], technical_artifact=artifact,
                      evidence=[evidence], **draft)
        if scope == 'plan':
            inputs.update(slices=list(SLICES), evidence=[])
        path = retain_original(self.scratch / f'{gate}-{scope}.json', inputs)
        result = self.work('round', 'create', self.record, gate, '2', '--scope', scope, '--review-inputs', path,
                           '--decision', task)
        ledger = result['round']
        for role in ('contextual-a', 'fresh-b'):
            self.submit(ledger, role, f'{gate}-{scope}-{role[0]}', 'Offline independent assessment: ' + task,
                        evidence=None if scope == 'plan' else evidence,
                        not_applicable='The whole plan has no behaviour to observe yet' if scope == 'plan' else None)
        if 'ruling_rule' in delivery.note(ledger):  # A build since ADR-051: the checker's ruling decides the round.
            self.submit(ledger, 'checker', f'{gate}-{scope}-check', 'Offline ruling: neither reviewer found a mistake.')
        self.work('gate', 'check', ledger, '--binding', result['binding'])
        return dict(path=ledger, binding=result['binding'], evidence=evidence, artifact=artifact)

    def design(self):
        ledger = self.produce('architecture', 'ticket')
        intake, = (self.project / 'obsidian-vault/tickets-system/demo/intakes').glob('*.md')
        self.requirements = [self.work('evidence', 'capture', self.record, source,
                                       (Path(ledger).parent / 'evidence' / name).relative_to(self.root))['path']
                             for source, name in ((self.scope, 'requirements.md'), (intake, 'intake.md'))]
        pinned = delivery.note(self.root / 'ticket-run.md').get('intake')  # A build from before ADR-046 pins none.
        if pinned:
            self.requirements[1] = pinned['text']

        def write(directory):
            design = directory / 'design.md'
            design.write_text('Count by consuming the iterable once and adding one per record, without indexing, '
                              'buffering or mutating it. Keep count(records) public. Slice 01 covers lists; '
                              'slice 02 covers one-shot generators and empty iterators.\n')
            probe = directory / 'probe.log'
            probe.write_text(subprocess.check_output([sys.executable, '-B', '-c',
                             'from counts import count; print("baseline", count([1, 1]), "expected", 2)'],
                             cwd=self.tree, text=True, timeout=10))
            return design, probe
        original = self.submit(ledger, 'author', 'design', 'Plan one-pass record counts in two slices.', execute=write)
        self.review('architecture', 'ticket', original, 'A single pass counts lists and generators without mutation.')

        def plan(directory):
            matrix = directory / 'test-plan.md'
            matrix.write_text(''.join(f'- {s}: {TESTS[s]} through python3 -B junit.py {TESTS[s]} report.xml\n'
                                      for s in SLICES))
            log = directory / 'plan.log'
            log.write_text(f'Two slices on baseline {self.baseline}; each test file runs alone.\n')
            return matrix, log
        original = self.submit(self.produce('tests', 'plan'), 'author', 'test-plan', 'Plan the slice tests.',
                               execute=plan)
        self.review('tests', 'plan', original, 'Slice 01 tests lists; slice 02 tests generators and empty iterators.')

    def tests(self, scope, revision, classification):
        """tests/<scope>: write its approved test and observe it on `revision` with the expected baseline."""
        name = TESTS[scope]

        def write(directory):
            test = self.tree / name
            test.write_text(TEST_TEXT[scope])
            patch = directory / (name + '.diff')
            patch.write_text(new_file_patch(name, TEST_TEXT[scope]))
            with tempfile.TemporaryDirectory() as tmp:
                self.git(self.tree, 'worktree', 'add', '-q', '--detach', tmp, revision)
                try:
                    (Path(tmp) / name).write_text(TEST_TEXT[scope])
                    status, text = suite(tmp, name)
                finally:
                    self.git(self.tree, 'worktree', 'remove', '--force', tmp)
            if bool(status) != (classification == 'red'):
                raise ValueError(f'Unexpected {scope} baseline on {revision}: {text}')
            log = directory / 'baseline.log'
            log.write_text(f'baseline={revision} classification={classification}\n{text}')
            return patch, log
        original = self.submit(self.produce('tests', scope), 'author', f'tests-{scope}',
                               f'Write {name} for {scope} and observe it on {revision}.', execute=write)
        artifact, evidence = (e['path'] for e in delivery.note(original)['evidence'])
        proof = dict(baseline=classification, baseline_setup_status='passed', baseline_status='passed',
                     baseline_setup_evidence=evidence, baseline_evidence=evidence)
        return self.review('tests', scope, original, f'{name} specifies {scope} and its baseline is {classification}.',
                           baseline_revision=self.baseline, revision=revision, proof=proof)

    def implement(self, scope, product):
        """code/<scope>: commit the counter and its approved test, and approve that exact commit."""
        name = TESTS[scope]

        def write(directory):
            (self.tree / 'counts.py').write_text(product)
            status, text = suite(self.tree, name)
            if status:
                raise ValueError(f'The {scope} implementation does not pass {name}: {text}')
            self.git(self.tree, 'add', 'counts.py', name)
            self.git(self.tree, '-c', 'user.name=Demo owner', '-c', 'user.email=demo@example.invalid',
                     'commit', '-qm', f'Count records for {scope}')
            snapshot = directory / 'counts.py'
            snapshot.write_text(product)
            log = directory / 'green.log'
            log.write_text(f'revision={self.git(self.tree, "rev-parse", "HEAD")}\n{text}')
            return snapshot, log
        original = self.submit(self.produce('code', scope), 'author', f'code-{scope}', f'Implement {scope}.',
                               prerequisite=f'implement-{scope}', execute=write)
        revision = self.git(self.tree, 'rev-parse', 'HEAD')
        _, evidence = (e['path'] for e in delivery.note(original)['evidence'])
        proof = dict(setup_status='passed', behavior_status='passed', setup_evidence=evidence,
                     behavior_evidence=evidence)
        result = self.review('code', scope, original, f'The {scope} counter passes {name} at {revision}.',
                             revision=revision, baseline_revision=self.baseline, proof=proof)
        return dict(result, revision=revision, writer=delivery.note(original)['writer'],
                    product_sha256=delivery.digest(self.tree / 'counts.py'))

    def block(self, decision):
        """Hand the delivery back as BLOCKED with one decision, and accept and reconcile that handoff."""
        blocked = self.scratch / 'blocked.md'
        blocked.write_text(decision + '\n')
        with Path(self.ticket_path).open('a') as note:
            note.write('\n## Notes\n' + decision + '\n')
        # The owner transitions the started ticket before publishing its BLOCKED handoff (ADR-036).
        self.cli('ticket', 'transition', 'demo', self.ticket, '--authorize', '--to', 'Blocked', '--reason', decision,
                 env=self.actor)
        outcome = self.work('assignment', 'block-ticket', self.record, '--attempt', str(self.attempt), '--body',
                            blocked, '--decision', decision)
        if Path(self.dispatch + '.launch.json').read_bytes().find(b'execution_id') >= 0:
            self.work('execution', 'release', self.dispatch)
        self.git(self.project, 'add', self.ticket_path)
        self.git(self.project, 'commit', '-qm', 'Record the blocked offline decision')
        inspection = self.scratch / f'inspection-{self.attempt}.json'
        self.cli('journal', 'inspect', self.ticket, '--attempt', str(self.attempt), save=inspection)
        self.cli('journal', 'accept', inspection, '--accept')
        self.reconciled = self.scratch / f'reconciled-{self.attempt}.json'
        self.cli('journal', 'reconcile', self.ticket, '--attempt', str(self.attempt), save=self.reconciled)
        return outcome['outcome']

    def handover(self, owner=None):
        """Replace the blocked ticket owner on the same pin, as a resumed run does; owner names it on a chosen build."""
        self.attempt += 1
        prepared = self.scratch / f'replacement-{self.attempt}.json'
        named = ('--orchestrator', owner) if self.chosen else ()
        second = self.cli('assignment', 'prepare-replacement', self.ticket, '--reconciliation', self.reconciled,
                          '--manifest', self.selection, *named, '--body', self.brief, save=prepared)
        owner = second['orchestrator']
        self.cli('journal', 'pin', prepared)
        launch = delivery.factory(self.tree, 'run', 'handover', self.record, '--attempt', str(self.attempt),
                                  '--owner', owner, '--dispatch-sha256', second['sha256'], '--reserve', env=self.env)
        self.activate(launch, self.attempt, owner)
        self.begin()
        return launch

    attempt = 1


@contextmanager
def offline(project_dir, run_id, build, revision, *, chosen=False):
    """A synthetic scheduling owner observed by a stand-in multiplexer; never a machine runtime."""
    from verification.exercise import ROOT
    with patch.object(sys, 'path', [str(ROOT / 'tests'), *sys.path]):
        from support.continuity import StructuredHerdr, agent
        from support.reset import ResetFixture
        fixture = ResetFixture()
        try:
            fixture.install_snapshot()
            sessions = Path(tempfile.mkdtemp(prefix='offline-sessions-', dir=project_dir.parent))
            sid = str(uuid4())
            owner = sessions / f'{sid}.jsonl'
            owner.write_text(json.dumps(dict(type='session', version=3, id=sid, cwd=str(project_dir),
                                             synthetic=True)) + '\n')
            coordinator = agent('wOffline:pOwner', sid, 'factory', 'working', project_dir)
            coordinator['agent_session'].update(kind='path', value=str(owner))
            StructuredHerdr.observe(fixture, coordinator)
            env = {k: v for k, v in os.environ.items() if not k.startswith(('SOFTWARE_FACTORY_', 'HERDR_', 'OMP_'))}
            env.update(SOFTWARE_FACTORY_COMPONENT='factory_orchestrator', SOFTWARE_FACTORY_RUN_ID=run_id,
                       SOFTWARE_FACTORY_BUILD=build, SOFTWARE_FACTORY_SOURCE_REVISION=revision,
                       SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1', SOFTWARE_FACTORY_OWNER_SESSION=str(owner),
                       HERDR_ENV='1', HERDR_PANE_ID='wOffline:pOwner', HERDR_WORKSPACE_ID='wOffline')
            work = Delivery(project_dir, run_id, env, sessions, chosen=chosen)
            work.owner, work.fixture = owner, fixture
            yield work
        finally:
            fixture.doCleanups()
