"""A producer whose halted budget admitted a success takes the work a review makes necessary again (ADR-049)."""
from pathlib import Path
import subprocess
import sys

from support.cli import FACTORY
from support.handoff import digest, metadata
from support.proof import CORRECTED, ProofFixture
from support.retry import STRATEGY, UPGRADE
from support.ticket import refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import _rework
from factorylib.cli._final_commit import approved_state, committed
from factorylib.delivery.ticket import UNKNOWN

OWNED = CORRECTED + '# owned cleanup\n'
SPENT = ('strategiesUsed', 'upgradesUsed', 'roundStalls')


class AcceptedProofTest(ProofFixture):
    def answers(self):
        found = self.objective()
        return found['actions'], found['resetAvailable'], bool(self.budget().get('resolvedProgress'))

    def git(self, *args):
        return subprocess.run(['git', '-c', 'user.name=Factory Test', '-c', 'user.email=factory@example.invalid', *args],
                              cwd=self.root, check=True, text=True, capture_output=True, timeout=10).stdout.strip()

    def pending(self):
        """The decisions whose latest review is not approved."""
        return [(r['gate'], r['scope']) for r in self.factory('objective', 'inspect', self.record)['reviews']]

    def test_changed_tests_are_proved_again_on_the_same_budget(self):
        self.halted_then_proved()
        self.decide()
        self.assertEqual(self.answers(), (['review'], False, False))
        self.write_tests(3, OWNED)
        self.assertEqual(self.answers(), (['repair'], False, True))
        before = self.budget()
        # The proof of the tests as they were still proves nothing about the corrected ones.
        self.decide(proof=self.proved, violation='invalid_gate')
        # An identity that another round registered could settle the attempt: it is refused.
        path = self.next_round()
        self.prepare('proof', 3, path=path, assignment='tests-3', violation='assignment_reused')
        # A verifier is no attempt of the objective: it cannot spend its success.
        self.prepare('proof', 5, path=path, role='verifier', violation='retry_halted')
        path, prepared = self.prepare('proof', 5, path=path)
        self.assertEqual(metadata(path)['assignments'][0]['prerequisite'], 'proof')
        after = self.budget()
        self.assertEqual(after['pending']['resolution'], before['resolvedAttempt'])
        self.prepare('proof', 6, path=path, role='author', violation='retry_held')
        self.finish(path, prepared, 'proof-5', 5)
        self.record_retry(5, 'resolved', '--actual-model', UPGRADE)
        self.assertEqual({key: self.budget()[key] for key in SPENT}, {key: before[key] for key in SPENT})
        # One success, one dispatch: the next one needs another review that asks for a change, and the change.
        self.prepare('proof', 6, violation='retry_halted')
        self.decide()
        self.write_tests(4, OWNED + '# one more case\n')
        self.work('proof', 6)
        self.record_retry(6, 'resolved', '--actual-model', UPGRADE)
        # Both verdicts are still required: with one of them, the decision is not approved.
        path, evidence = self.decide(None)
        self.assertEqual(self.pending(), [('tests', 'ticket')])
        self.publish(path, 'fresh-b', evidence, attempt=self.number)
        self.assertEqual((self.pending(), self.answers()), ([], (['review'], False, False)))

    def test_neither_unchanged_tests_nor_a_dispute_admit_work(self):
        self.halted_then_proved()
        self.decide()
        path = self.next_round()
        self.prepare('proof', 5, path=path, violation='retry_halted')
        # The coordinator opened more work on the decision, and the budget has nothing left: the owner can renew it.
        self.assertEqual(self.answers(), (['review'], True, False))
        self.work('tests', 3, files={'README.md': 'Counting runs\n', 'copy.py': CORRECTED}, handed_in=['test_counts.py'])
        self.prepare('proof', 5, violation='retry_halted')
        # Half an edit is no correction, and neither is one that was taken back.
        self.work('tests', 4, tests=OWNED, stalled=True)
        self.prepare('proof', 5, violation='retry_halted')
        self.work('tests', 5, tests=CORRECTED)
        self.prepare('proof', 5, violation='retry_halted')
        # A disputed rejection asks for no work, even once the tests changed.
        self.dispose(self.decide(proof=self.proved), 'disputed_scope')
        self.write_tests(6, OWNED)
        self.prepare('proof', 5, violation='retry_halted')

    def test_a_preparation_lapses_when_the_correction_is_taken_back(self):
        self.halted_then_proved()
        self.dispose(self.decide(), 'artifact_defect')
        # The correction counts as the writer hands it in, among its evidence.
        self.work('tests', 3, tests=OWNED, handed_in=['test_counts.py'])
        self.assertEqual(self.answers(), (['repair'], False, True))
        path = self.next_round()
        ledger = path.read_bytes()
        _, prepared = self.prepare('proof', 5, path=path)
        registered = path.read_bytes()
        # Interrupted before it registered: the replay asks the same question again.
        path.write_bytes(ledger)
        self.assertEqual(self.objective()['actions'], ['continue', 'hold'])
        self.tests.write_text(CORRECTED)
        self.prepare('proof', 5, path=path, violation='dispatch_stale')
        path.write_bytes(registered)
        self.factory('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'], status=1,
                     violation='dispatch_stale')
        self.retire(prepared, 5)
        self.assertEqual(self.answers(), (['review'], True, False))
        self.tests.write_text(OWNED)
        self.prepare('proof', 6, violation='retry_halted')

    def test_the_author_corrects_its_own_rejected_tests(self):
        for attempt in (1, 2):
            self.work('proof', attempt, stalled=True)
            self.record_retry(attempt, 'stalled')
        self.record_retry(3, 'strategy', *STRATEGY)
        self.work('proof', 3, tests=CORRECTED)
        self.record_retry(3, 'resolved')
        # A worker that proves them and hands in the file it ran does not become a second author.
        self.work('tests', 1, handed_in=['test_counts.py'])
        self.decide()
        self.assertEqual(self.answers(), (['repair'], False, True))
        # A decision that left the route is not worked on, and its objective holds nothing.
        brief = self.delivery / 'ticket-run.md'
        routed = brief.read_bytes()
        self.factory('run', 'route', self.record, '--mode', 'full', '--staged', '--reason', 'Two boundaries')
        self.assertEqual(self.answers(), (['review'], False, False))
        brief.write_bytes(routed)
        self.work('proof', 4, tests=OWNED)
        self.record_retry(4, 'resolved')
        self.assertEqual(self.answers(), (['review'], False, False))

    def test_a_patch_ties_an_added_test_file_to_the_correction_and_a_later_stall_goes_to_the_owner(self):
        self.halted_then_proved()
        self.write_tests(3, OWNED)
        self.decide(patch=['test_counts.py'])
        # The reviewed patch applied again changes the checkout, and not the tests that the review bound: the gate
        # would take the same proof for them. Taking the change back corrects them, until it returns.
        self.tests.unlink()
        self.work('tests', 4, tests=OWNED)
        self.prepare('proof', 5, violation='retry_halted')
        self.work('tests', 5, tests=CORRECTED)
        self.assertEqual(self.answers(), (['repair'], False, True))
        self.work('tests', 6, tests=OWNED)
        path, prepared = self.prepare('tests', 7)
        self.finish(path, prepared, 'tests-7', 7,
                    handed_in=[self.patch('test_counts.py', 'notes.md', files={'notes.md': 'Counting runs\n'})])
        self.assertIn('notes.md', metadata(Path(prepared['outcome']))['progress']['changed_paths'])
        self.prepare('proof', 5, violation='retry_halted')
        # The writer hands in the file it added, and the patch of all its tests.
        path, prepared = self.prepare('tests', 8)
        both = ('test_counts.py', 'test_more.py')
        self.finish(path, prepared, 'tests-8', 8, handed_in=[self.patch(*both, files={'test_more.py': OWNED})])
        self.assertEqual(self.answers(), (['repair'], False, True))
        # The gate reads that patch as changed tests too: the proof it had no longer serves.
        self.decide(patch=both, proof=self.proved, violation='invalid_gate')
        # A stall after the success spends the one dispatch it admitted: the owner decides what follows.
        self.work('proof', 5, stalled=True)
        self.record_retry(5, 'stalled', '--actual-model', UPGRADE)
        found = self.objective()
        self.assertEqual((found['actions'], found['canBlock'], found['resetAction']), (['exhausted'], True, 'request_reset'))
        self.prepare('proof', 6, violation='retry_halted')

    def test_a_reviewed_patch_is_read_on_the_revision_its_tests_start_from(self):
        def commit(text, message):
            (self.root / 'test_año.py').write_text(text)
            self.git('add', 'test_año.py')
            self.git('commit', '--no-gpg-sign', '-qm', message)
            return self.git('rev-parse', 'HEAD')

        cases = ''.join(f'def test_{n}(): assert count([1] * {n}) == {n}\n' for n in range(12))
        (self.root / 'fixtures').mkdir()
        (self.root / 'fixtures/examples').write_text('[]')
        self.git('add', 'fixtures/examples')
        base = commit(cases, 'Old tests')
        refuses(self, 'invalid_closure', committed, self.root, base, 'fixtures')
        refuses(self, 'invalid_closure', committed, self.root / 'vanished', base, 'test_año.py')
        later = commit(cases.replace('test_0()', 'test_zero()'), 'Another name, far from the change')
        # The reviewed patch renames the file and corrects its last case; it applies to both commits.
        self.git('checkout', '-q', base)
        self.git('mv', 'test_año.py', 'test_new.py')
        (self.root / 'test_new.py').write_text(cases.replace('* 11) == 11', '* 11) == 12'))
        patch = self.delivery / 'rename.diff'
        patch.write_text(self.git('diff', '-M', 'HEAD') + '\n')
        self.assertIn('rename from "test_a\\303\\261o.py"', patch.read_text())
        expected = digest(self.root / 'test_new.py')
        item = dict(path='rename.diff', sha256=digest(patch))
        inputs = dict(artifact=[item], technical_artifact=item['path'], revision=base)
        refuses(self, 'invalid_closure', approved_state, self.root, self.delivery, dict(inputs, revision=self.base))
        approved = approved_state(self.root, self.delivery, inputs)
        self.assertEqual(approved, {'test_año.py': None, 'test_new.py': ('100644', expected)})

        def read(gate, scope, **inputs):
            return _rework._paths(self.root, self.delivery, item, inputs, {}, (gate, scope))

        self.assertEqual(read('tests', 'ticket', revision=later, baseline_revision=base), {'test_new.py': expected})
        self.assertEqual(read('tests', 'slice-01', revision=base, baseline_revision=later), {'test_new.py': expected})
        self.assertEqual(read('code', 'slice-01', revision=later, baseline_revision=base), {'test_new.py': expected})
        self.assertNotEqual(read('tests', 'slice-01', revision=later), {'test_new.py': expected})
        self.assertEqual(read('tests', 'ticket', revision=base, baseline_revision=self.base), {'test_new.py': UNKNOWN})
        # The file bound beside a patch that does not apply still shows its bytes, in either order.
        copy = dict(path='delivery/evidence/worktree/' + expected + '/test_new.py', sha256=expected)
        for artifacts in ([item, copy], [copy, item]):
            bound = dict(artifact=artifacts, revision=base, baseline_revision=self.base)
            found = _rework._reviewed(self.root, self.delivery, bound, dict(gate='code', scope='slice-01'), {})
            self.assertEqual(found, ({'test_new.py': expected}, set()))

    def test_a_patch_names_its_old_files_as_git_quotes_them(self):
        for written, name in ((b'test_old.py', 'test_old.py'), (b'"test_a\\303\\261o.py"', 'test_año.py'),
                              ('"test_año\\"old.py"'.encode(), 'test_año"old.py'),
                              (b'"old" to "new"', '"old" to "new"'), (b'"old', '"old'),
                              (b'"old.py", "new.py"', '"old.py", "new.py"'), (b'"old.py",', '"old.py",'),
                              (b'"\\x"', '"\\x"')):
            self.assertEqual(_rework._unquoted(written), name)
