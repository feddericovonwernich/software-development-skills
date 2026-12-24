"""A tests decision whose proof worker succeeded on its halted budget, before the tests changed (ADR-049)."""
from pathlib import Path
import subprocess

from support.closure import ClosureFixture
from support.handoff import digest, metadata
from support.retry import STRATEGY, UPGRADE, UPGRADE_REASON

TESTS = 'def test_empty_run(): assert count([]) == 0\n'
CORRECTED = 'def test_empty_run(): assert count([]) == 0 and count([1]) == 1\n'


class ProofFixture(ClosureFixture):
    """The writer of the tests works under one prerequisite, and the worker that proves them against the old product
    under another. Two attempts of the proof stall, and its strategy and its capability reservation both succeed."""

    def setUp(self):
        super().setUp()
        self.review('architecture')
        self.number = 0
        self.originals_so_far = []
        self.body = self.root / 'body.md'
        self.log = self.delivery / 'observation.log'
        self.tests = self.root / 'test_counts.py'

    def next_round(self):
        self.number += 1
        return Path(self.factory('round', 'create', self.record, 'tests', str(self.number), '--decision',
                                 'Prove the tests on the old product', '--binding', 'a' * 64)['round'])

    def prepare(self, prerequisite, attempt, *, path=None, role='fixer', assignment=None, violation=None):
        path = path or self.next_round()
        prepared = self.factory('dispatch', 'prepare', path, role, '--prerequisite', prerequisite, '--assignment',
                                assignment or f'{prerequisite}-{attempt}', '--attempt', str(attempt), '--body', self.body,
                                status=int(bool(violation)), violation=violation)
        return path, prepared

    def finish(self, path, prepared, assignment, attempt, *, tests=None, stalled=False, files=(), handed_in=()):
        """Launch the dispatch, write its tests and files if it has any, and accept what it publishes: its observation,
        and the checkout files it hands in beside it."""
        self.factory('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'])
        if tests is not None:
            self.tests.write_text(tests)
        for name, text in dict(files).items():
            (self.root / name).write_text(text)
        self.log.write_text(f'{assignment}: the old product was observed in round {path.parent.name}\n')
        operation = ('block', '--disposition', 'NO_PROGRESS') if stalled else ('complete',)
        self.factory('assignment', operation[0], prepared['dispatch'], '--body', self.body, *operation[1:],
                     '--evidence', self.log, *(part for name in handed_in for part in ('--evidence', self.root / name)))
        original = Path(prepared['outcome'])
        self.factory('handoff', 'accept', path, assignment, str(attempt), '--writer', prepared['writer'],
                     '--digest', digest(original))
        if not stalled:
            self.originals_so_far.append(original)
        return original

    def work(self, prerequisite, attempt, **options):
        path, prepared = self.prepare(prerequisite, attempt)
        return self.finish(path, prepared, f'{prerequisite}-{attempt}', attempt, **options)

    def write_tests(self, attempt, text):
        return self.work('tests', attempt, tests=text)

    def record_retry(self, attempt, disposition, *options, **expected):
        return self.factory('retry', 'record', self.record, 'proof', '--assignment', f'proof-{attempt}', '--attempt',
                            str(attempt), '--disposition', disposition, *options, **expected)

    def decide(self, verdict='REQUEST_CHANGES', *, proof=None, patch=False, violation=None):
        """Review every accepted original so far, on the observation of proof (the latest original's by default).
        Reviewer A approves, and Reviewer B gives verdict; without one, B has not answered yet."""
        self.number += 1
        source = self.patch(self.tests.name) if patch else self.tests
        tests = self.retain(source.name, source.read_text())
        if patch:
            (self.root / source.name).unlink()
        evidence = {key: metadata(proof or self.originals_so_far[-1])['evidence'][0][key] for key in ('path', 'sha256')}
        inputs = dict(revision=self.base, baseline_revision=self.base, requirements=[self.requirements],
                      artifact=[tests], technical_artifact=tests['path'], evidence=[evidence],
                      proof=self.baseline_proof(evidence))
        path = self.bound_review('tests', 'ticket', self.number, 'full', inputs, self.originals_so_far,
                                 violation=violation)
        if violation:
            self.number -= 1
            return None
        self.publish(path, 'contextual-a', evidence, attempt=self.number)
        if verdict is None:
            return path, evidence
        self.publish(path, 'fresh-b', evidence, attempt=self.number, verdict=verdict)
        return path

    def patch(self, *names, files=()):
        """A patch that adds these checkout files, kept outside the checkout; files are written first."""
        for name, text in dict(files).items():
            (self.root / name).write_text(text)
        path = self.delivery / 'tests.diff'
        path.write_text(''.join(subprocess.run(['git', 'diff', '--no-index', '/dev/null', name], cwd=self.root, text=True,
                                               capture_output=True, timeout=10).stdout for name in names))
        return path

    def dispose(self, review, disposition):
        self.factory('review', 'dispose', review, '--assignment', metadata(review)['assignments'][-1]['assignment'],
                     '--attempt', str(self.number), '--disposition', disposition, '--reason', 'Read the finding again')

    def retire(self, prepared, attempt):
        """The prepared attempt never launches: its coordinator settles it and records it."""
        self.factory('dispatch', 'settle', prepared['dispatch'], '--authorized', '--never-launched', '--reason', 'Lapsed')
        self.record_retry(attempt, 'stalled', '--actual-model', UPGRADE)

    def halted_then_proved(self):
        """The proof stalls twice; its strategy proves the tests, a correction follows, and its capability
        reservation proves the corrected ones. Nothing is left to reserve."""
        self.write_tests(1, TESTS)
        for attempt in (1, 2):
            self.work('proof', attempt, stalled=True)
            self.record_retry(attempt, 'stalled')
        self.record_retry(3, 'strategy', *STRATEGY)
        self.work('proof', 3)
        self.record_retry(3, 'resolved')
        self.decide()
        self.write_tests(2, CORRECTED)
        self.record_retry(4, 'upgraded', '--model', UPGRADE, *UPGRADE_REASON)
        self.proved = self.work('proof', 4)
        self.record_retry(4, 'resolved', '--actual-model', UPGRADE)

    def budget(self):
        return self.factory('retry', 'inspect', self.record, 'proof')

    def objective(self):
        objective, = self.factory('objective', 'inspect', self.record, 'proof')['objectives']
        return objective
