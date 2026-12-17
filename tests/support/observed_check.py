"""Implementation checkpoints that bind a check the factory runs (ADR-023)."""
import json
from pathlib import Path
import sys

from support import closure, factory_process
from support.objective import ObjectiveFixture

# The approved test, as the tests round approved it at test_summary.py.
APPROVED_TEST = '''import unittest

from counts import count


class CountTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(count([]), 0)

    def test_many(self):
        self.assertEqual(count([1, 2]), 2)
'''
# A small JUnit runner, standing in for the project's own. Its last argument picks a misbehaviour.
RUNNER = '''import io
import os
import re
import sys
import time
import unittest
from xml.sax.saxutils import quoteattr

path, report, mode = sys.argv[1], sys.argv[2], (sys.argv[3:] or [''])[0]
cases = []


class Result(unittest.TextTestResult):
    def addSuccess(self, test):
        super().addSuccess(test)
        cases.append((test.id(), '<skipped/>' if mode == 'skip' else ''))

    def addFailure(self, test, error):
        super().addFailure(test, error)
        cases.append((test.id(), '<failure message="assertion"/>'))

    def addError(self, test, error):
        super().addError(test, error)
        cases.append((test.id(), '<error message="error"/>'))


suite = unittest.defaultTestLoader.loadTestsFromName(path[:-3])
stream = io.StringIO()
result = unittest.TextTestRunner(stream=stream, resultclass=Result, verbosity=2).run(suite)
# Without its timing, two runs of the same tests write byte-identical output.
sys.stderr.write(re.sub(r' in [0-9.]+s$', '', stream.getvalue(), flags=re.M))
if mode == 'empty':
    cases = []
if mode == 'touch':
    with open('counts.py', 'a') as product:
        product.write('# touched by the run\\n')
body = ''.join(f'<testcase name={quoteattr(name)}>{kind}</testcase>' for name, kind in cases)
if mode != 'build':
    with open(report, 'w') as output:
        output.write(f'<testsuite name="counts" tests="{len(cases)}">{body}</testsuite>')
if mode == 'hold' and os.path.exists('held.txt'):
    # Tell the test, through its pipe, that this run holds its report; then hold it until another run removes
    # it, or for a while.
    with open('held.txt', 'w') as held:
        held.write('held\\n')
    deadline = time.monotonic() + 5
    while os.path.exists(report) and time.monotonic() < deadline:
        time.sleep(0.05)
sys.exit(1 if mode == 'exit' or not result.wasSuccessful() else 0)
'''
JUNIT = '<testsuite name="counts" tests="2"><testcase name="test_empty"/><testcase name="test_many"/></testsuite>'


class ObservedCheckFixture(ObjectiveFixture):
    def setUp(self):
        f = closure.ClosureFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.setup_work(f)
        f.review('architecture')
        f.review('tests', inputs=f.snapshot(f.retain('test_counts.py', APPROVED_TEST), f.final[1]))
        f.round = Path(self.call('round', 'create', f.record, 'code', '1', '--binding', 'a' * 64,
                                 '--decision', 'Implement count behavior')['round'])
        (f.root / 'junit.py').write_text(RUNNER)

    def check(self, mode='', *, setup=None, test=None, report='report.xml', name='check.json'):
        path = self.f.delivery / name
        argv = test or [sys.executable, '-B', 'junit.py', 'test_summary.py', report, *([mode] if mode else [])]
        path.write_text(json.dumps({'setup': setup, 'test': argv, 'report': {'format': 'junit', 'path': report},
                                    'timeout_seconds': 60}))
        return path

    def storage(self, mode='', **options):
        """A first storage checkpoint that binds the check, with the implementation written."""
        self.prepare(1, '--steps', self.plan(), '--check', self.check(mode, **options))
        self.product.write_text('def count(runs): return len(runs)\n')

    def run_check(self, violation=None):
        return self.call('assignment', 'run-check', self.dispatch, status=int(bool(violation)), violation=violation)

    def refused(self, reason, evidence=None):
        """Completion is refused, nothing is published, and the refusal says what to do."""
        if evidence is None:
            self.log.write_text(JUNIT)
            evidence = self.log
        result = factory_process.run([closure.FACTORY, '--root', self.f.root, 'assignment', 'complete', self.dispatch,
                                      '--body', self.body, '--evidence', evidence],
                                     cwd=self.f.root, capture_output=True, text=True, timeout=60)
        report = json.loads(result.stdout)
        self.assertEqual((result.returncode, report['violations'][0]['code']), (1, 'continuation_required'), report)
        self.assertIn(reason, report['violations'][0]['message'])
        self.assertFalse(self.original.exists())

    def complete(self, evidence=None):
        if evidence is None:
            self.log.write_text('Observed by the factory.\n')
            evidence = self.log
        self.assertEqual(self.submit('complete', '--evidence', evidence), 'COMPLETE')
        return self.original
