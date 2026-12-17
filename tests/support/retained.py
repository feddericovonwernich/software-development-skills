"""A staged delivery whose second slice's approved tests already pass on the first slice's candidate (ADR-022).

Built through the CLI as the closure fixtures are. Slice 01's approved candidate `retained` implements both
behaviours; tests/slice-02 approves `test_counts.py` with a baseline classified `existing` on that exact
commit. The code/slice-02 producer round is `self.f.round`, ready for a verification dispatch.
"""
import json
from pathlib import Path
import subprocess
import sys

from support import closure, factory_process
from support.handoff import digest, metadata
from support.objective import ObjectiveFixture
from support.observed_check import APPROVED_TEST, RUNNER

COUNTS = 'def count(runs):\n    return len(runs)\n'
# Fixture inputs retained from the worktree: Git ignores them, as a real checkout ignores orchestration scratch.
SCRATCH = ('body.md', '*.txt', 'design.md', 'test_summary.py', 'slice-*.py')


class RetainedFixture(ObjectiveFixture):
    baseline = 'existing'
    owned = False  # Whether a factory owner holds the ticket, so that block-ticket can stop it.

    def setUp(self):
        f = closure.ClosureFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        if self.owned:
            self.planning, self.ticket, _, self.report, self.outcome, _, self.transition = f.blocked_factory('full')
            # The owned ticket has its own delivery root: retain the inputs there.
            f.artifacts = {revision: f.retain(revision + '.txt', subprocess.check_output(
                ['git', 'show', f'{revision}:summary'], cwd=f.root, text=True, timeout=10)) for revision in f.artifacts}
            f.retain_inputs()
        self.setup_work(f)
        exclude = f.root / '.git/info/exclude'
        owner = ('/planning/', 'verification.md') if self.owned else ()  # The owned ticket's vault and block body.
        exclude.write_text(exclude.read_text() + ''.join(p + '\n' for p in (*SCRATCH, *owner)))
        f.review('architecture')
        f.review('tests', 'plan')
        self.retained = self.commit({'counts.py': COUNTS, 'junit.py': RUNNER}, 'Count runs')
        red = f.bind('slice-01-red', f.base, f'{f.base} setup passed; count missing\n')
        red[0].update(artifact=[f.retain('slice-01-test.py', 'assert count([1]) == 1\n')])
        red[0]['technical_artifact'] = red[0]['artifact'][0]['path']
        f.review('tests', 'slice-01', inputs=red)
        green = f.bind('slice-01-green', self.retained, f'{self.retained} setup and behavior passed\n')
        green[0]['baseline_revision'] = f.base
        self.slice_01 = f.review('code', 'slice-01', inputs=green, revision=self.retained,
                                 prerequisite='implement-slice-01')
        self.slice_01_writer = 'worker-author'
        self.tests = self.approve_tests()
        f.round = Path(self.call('round', 'create', f.record, 'code', '1', '--scope', 'slice-02',
                                 '--decision', 'Implement slice 02', '--binding', 'a' * 64)['round'])

    def commit(self, files, message):
        for name, text in files.items():
            (self.f.root / name).write_text(text)
        subprocess.run(['git', 'add', *files], cwd=self.f.root, check=True, timeout=10)
        subprocess.run(['git', '-c', 'user.name=Factory Test', '-c', 'user.email=factory@example.invalid',
                        'commit', '--no-gpg-sign', '-qm', message], cwd=self.f.root, check=True, timeout=10)
        revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=self.f.root, text=True,
                                           timeout=10).strip()
        self.f.artifacts[revision] = self.f.retain(revision + '.txt', message + '\n')
        return revision

    def approve_tests(self, number=2):
        """tests/slice-02: test_counts.py, observed on the retained candidate and classified by self.baseline."""
        f = self.f
        evidence = f.retain(f'slice-02-baseline-{number}.log',
                            f'{self.retained} setup passed; test_counts passed before any change\n')
        (f.root / 'test_counts.py').write_text(APPROVED_TEST)
        lines = APPROVED_TEST.splitlines()
        patch = f.retain(f'slice-02-test-{number}.diff', ''.join([
            'diff --git a/test_counts.py b/test_counts.py\n', 'new file mode 100644\n', '--- /dev/null\n',
            '+++ b/test_counts.py\n', f'@@ -0,0 +1,{len(lines)} @@\n', *(f'+{line}\n' for line in lines)]))
        inputs = dict(requirements=[f.requirements], artifact=[patch], technical_artifact=patch['path'],
                      evidence=[evidence], revision=self.retained, baseline_revision=f.base,
                      proof={**f.baseline_proof(evidence), 'baseline': self.baseline})
        return f.review('tests', 'slice-02', inputs=(inputs, evidence), number=number)

    def check(self, mode=''):
        path = self.f.delivery / 'check.json'
        argv = [sys.executable, '-B', 'junit.py', 'test_counts.py', 'report.xml', *([mode] if mode else [])]
        path.write_text(json.dumps({'setup': None, 'test': argv, 'report': {'format': 'junit', 'path': 'report.xml'},
                                    'timeout_seconds': 60}))
        return path

    def verify(self, number=1, *options, mode='', violation=None, role='author'):
        """Prepare and reserve a verification of the retained candidate; return the prepared result."""
        assignment, writer = f'verify-{number}', f'verifier-{number}'
        args = ('dispatch', 'prepare', self.f.round, role, '--prerequisite', 'implement-slice-02',
                '--assignment', assignment, '--attempt', str(number), '--writer', writer,
                '--body', self.body, '--verify-retained', '--check', self.check(mode), *options)
        if violation:
            found = self.violation(*args)
            self.assertEqual(found['code'], violation, found)
            return found
        prepared = self.call(*args)
        self.number, self.assignment, self.writer = str(number), assignment, writer
        self.dispatch, self.original = prepared['dispatch'], Path(prepared['outcome'])
        self.prepared = prepared
        return prepared

    def reserve(self, violation=None):
        return self.call('dispatch', 'reserve', self.dispatch, '--digest', self.prepared['sha256'],
                         status=int(bool(violation)), violation=violation)

    def run_check(self):
        return self.call('assignment', 'run-check', self.dispatch)

    def violation(self, *args):
        """The first violation of a CLI call that must fail."""
        result = factory_process.run([closure.FACTORY, '--root', self.f.root, *args], cwd=self.f.root,
                                     capture_output=True, text=True, timeout=60)
        report = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1, report)
        return report['violations'][0]

    def complete(self, violation=None):
        """Submit COMPLETE citing nothing but a note; the observed run is attached by publication."""
        self.log.write_text('Observed by the factory.\n')
        if violation:
            found = self.violation('assignment', 'complete', self.dispatch, '--body', self.body, '--evidence',
                                   self.log)
            self.assertEqual(found['code'], 'continuation_required', found)
            self.assertIn(violation, found['message'])
            self.assertFalse(self.original.exists())
            return found
        self.call('assignment', 'complete', self.dispatch, '--body', self.body, '--evidence', self.log)
        return metadata(self.original)

    def accept(self, violation=None):
        return self.call('handoff', 'accept', self.f.round, self.assignment, self.number, '--writer', self.writer,
                         '--digest', digest(self.original), status=int(bool(violation)), violation=violation)

    def objective(self):
        objectives = self.call('objective', 'inspect', self.f.record, 'implement-slice-02')['objectives']
        self.assertEqual(len(objectives), 1)
        return objectives[0]
