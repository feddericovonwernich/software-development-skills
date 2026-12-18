"""Implementation objectives: milestones and partial progress across attempts."""
from pathlib import Path
import subprocess
import sys

from support.handoff import digest, metadata
from support.objective import ObjectiveFixture
from support.retry import UPGRADE, UPGRADE_REASON, STRATEGY


class ObjectiveProgressTest(ObjectiveFixture):
    def test_verified_milestones_advance_without_retries(self):
        self.strategy('--steps', self.plan())
        plan = self.milestones()
        self.product.write_text('def load(runs): return list(runs)\n')
        self.log.write_bytes(subprocess.check_output(
            [sys.executable, '-B', '-c', 'from counts import load; print(load(iter([1, 2])))'], cwd=self.f.root))
        self.assertEqual(self.log.read_bytes(), b'[1, 2]\n')
        self.assertEqual(self.partial(), 'PARTIAL')
        self.assertTrue(self.settled(4)['canDecompose'])
        self.advance(5, 'storage', '--milestones', plan)
        plan.unlink()
        self.product.write_text('def load(runs): return list(runs)\ndef count(runs):\n    if not load(runs): return 0\n')
        first = self.verify_count('count([])', '0')
        state = self.settled(5)
        self.assertEqual(state['nextMilestone']['id'], 'many')
        self.assertEqual(state['verifiedMilestones'], 1)
        self.advance(6, 'storage')
        self.product.write_text('def load(runs): return list(runs)\ndef count(runs): return len(load(runs))\n')
        second = self.verify_count('count([1, 2])', '2')
        state = self.settled(6)
        self.assertEqual(state['verifiedMilestones'], 2)
        self.assertEqual(state['nextStep']['id'], 'storage')
        self.assertIsNone(state['nextMilestone'])
        self.advance(7, 'storage')
        self.assertEqual(metadata(Path(self.dispatch))['recheck']['after'], digest(second))
        parent = self.verify_count('count([]), count([1, 2])', '0 2')
        self.assertEqual(metadata(parent)['progress']['changed_paths'], {})
        self.assertEqual(self.settled(7)['nextStep']['id'], 'integrate')
        self.advance(8, 'integrate')
        self.integrate()
        inputs = self.f.design_inputs(self.f.round, metadata(self.original)['evidence'][0])
        self.f.bound_review('final', 'ticket', 2, 'light', inputs, [first, second, parent, self.original])

    def test_milestones_reject_cosmetic_reverted_and_recycled_work(self):
        self.product.write_text('def count(runs): return -1\n')
        self.prepare(1, '--steps', self.plan(), '--milestones', self.milestones())
        self.product.write_text('def count(runs): return 0\n')
        self.verify_count('count([])', '0')
        self.prepare(2)
        self.product.write_text('def count(runs): return len(runs)\n')
        self.reject_completion()  # Same evidence bytes, even though product code changed.
        self.log.write_text('Replayed the empty fixture')
        self.product.write_text('def count(runs):  return 0  # formatting only\n')
        self.reject_completion()
        self.product.write_text('def count(runs): return -1\n')
        self.reject_completion()
        self.assertEqual(self.inspect()['verifiedMilestones'], 1)
        self.product.write_text('def count(runs): return len(runs)\n')
        self.verify_count('count([1, 2])', '2')
        self.prepare(3)
        self.reject_completion()  # Parent cannot reuse the last child's evidence.

    def test_partial_product_recheck_survives_stall_but_not_drift(self):
        self.prepare(1, '--steps', self.plan())
        self.product.write_text('def count(runs): return len(runs)\n')
        self.log.write_bytes(subprocess.check_output(
            [sys.executable, '-B', '-c', 'from counts import count; print(count([]))'], cwd=self.f.root))
        self.assertEqual(self.partial(), 'PARTIAL')
        source = digest(self.original)
        self.record(1, 'resolved')
        self.prepare(2)
        self.assertEqual(metadata(Path(self.dispatch))['recheck']['after'], source)
        self.reject_completion()
        self.assertEqual(self.no_progress(), 'NO_PROGRESS')
        self.record(2, 'stalled')
        prepared = self.call('dispatch', 'prepare', self.f.round, 'author', '--prerequisite', 'counts',
                             '--assignment', 'counts-3', '--attempt', '3', '--writer', 'author-3', '--body', self.body)
        dispatch = Path(prepared['dispatch'])
        self.assertEqual(metadata(dispatch)['recheck']['after'], source)
        self.assertNotIn('progress_from', metadata(dispatch))
        original = self.product.read_bytes()
        self.product.write_text('def count(runs): return -1\n')
        self.call('dispatch', 'reserve', dispatch, '--digest', prepared['sha256'], status=1, violation='dispatch_stale')
        self.call('dispatch', 'settle', dispatch, '--never-launched', '--authorized', '--reason', 'Changed product')
        self.prepare(4)
        self.assertNotIn('recheck', metadata(Path(self.dispatch)))
        self.product.write_bytes(original)
        self.log.write_text('Reverted to the earlier implementation')
        self.reject_completion()

    def test_settled_partial_continues(self):
        self.partial_storage()
        state = self.settled(4)
        self.assertIn('continue', state['actions'])
        self.assertFalse(state['canBlock'])
        self.assertEqual(state['nextStep']['id'], 'storage')
        self.call(*self.f.block, '--decision', 'Abandon storage?', status=1, violation='recovery_required')
        self.prepare(5, prerequisite='replacement', violation='objective_changed')
        self.prepare(5, '--write-scope', 'other.py', violation='invalid_steps')
        self.advance(5, 'storage')
        self.storage()
        self.advance(6, 'integrate')
        self.integrate()

    def test_cosmetic_churn_is_bounded(self):
        self.partial_storage()
        self.settled(4)
        self.advance(5, 'storage')
        self.product.write_text('def count(runs): return 0  # empty case\n')
        self.log.write_bytes(subprocess.check_output(
            [sys.executable, '-B', '-c', 'from counts import count; print("two:", count([1, 2]))'], cwd=self.f.root))
        self.assertEqual(self.log.read_bytes(), b'two: 0\n')
        self.reject_completion()
        self.assertEqual(self.no_progress(), 'NO_PROGRESS')
        self.record(5, 'stalled', '--actual-model', UPGRADE)
        self.record(6, 'strategy', *STRATEGY, violation='strategy_not_allowed')
        self.record(6, 'upgraded', '--model', UPGRADE, *UPGRADE_REASON, violation='upgrade_not_allowed')
        self.escalation(6)

    def test_resume_partial_reserves_once(self):
        self.partial_storage()
        state = self.settled(4)
        self.assertEqual(self.inspect(), state)
        self.advance(5, 'storage')
        self.call('dispatch', 'reserve', self.dispatch, '--digest', digest(Path(self.dispatch)),
                  status=1, violation='dispatch_held')
        self.prepare(6, violation='objective_pending')
        pending = self.inspect()
        self.assertEqual(pending['actions'], ['reconcile'])
        self.assertEqual([r['dispatch'] for r in pending['retry']['records'] if r.get('verified_progress')],
                         [self.dispatch])
        self.storage()

    def test_interrupted_progress_preparation_requires_original_change(self):
        from factorylib._layout import layout
        from factorylib.cli.retry import dispatch_slot
        self.partial_storage()
        self.settled(4)
        dispatch = layout('paths', str(self.f.record), 'final', '1', '--role', 'author',
                          '--attempt', '5', '--worktree', str(self.f.root))['dispatch']
        with dispatch_slot(self.f.delivery, 'counts', 'counts-5', 5, dispatch, 'worker', progress=True):
            pass  # Interrupted between reservation and publishing dispatch.
        original = self.product.read_bytes()
        self.product.unlink()
        self.prepare(5, violation='objective_held')
        self.product.write_bytes(original)
        self.advance(5, 'storage')
        self.storage()

    def test_progress_and_holds_are_rechecked_before_claim(self):
        self.partial_storage()
        self.settled(4)
        prepared = self.call('dispatch', 'prepare', self.f.round, 'author', '--prerequisite', 'counts',
                             '--assignment', 'counts-5', '--attempt', '5', '--writer', 'author-5',
                             '--body', self.body)
        reserve = ('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'])
        original = self.product.read_bytes()
        self.product.unlink()
        self.call(*reserve, status=1, violation='dispatch_stale')
        self.product.write_bytes(original)
        self.call('hold', 'record', self.f.record, 'replay-1', '--effect', 'ledger')
        self.call(*reserve, status=1, violation='objective_held')
        self.assertFalse(Path(prepared['dispatch'] + '.launch.json').exists())

    def test_interrupted_repair_rebinds_only_surviving_product(self):
        self.prepare(1, '--steps', self.plan())
        self.product.write_text('def count(runs): return len(runs)\n')
        self.log.write_text('count([]) = 0')
        self.submit('complete', '--evidence', self.log)
        self.prepare(2)
        cli = self.f.root / 'cli.py'
        cli.write_text('from counts import count\nprint(count(iter([])))\n')
        self.log.write_text('CLI fails on iterators')
        self.partial()
        self.record(2, 'resolved')
        self.prepare(3, '--restart-step', 'storage', role='fixer')
        self.call('dispatch', 'settle', self.dispatch, '--authorized', '--writer-inactive',
                  '--reason', 'Repair writer exited before writing')
        self.prepare(4, role='fixer')
        self.product.write_text('def count(runs): return sum(1 for _ in runs)\n')
        self.log.write_text('count(iter([])) = 0')
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        repair = digest(self.original)
        self.prepare(5)
        self.assertEqual(metadata(Path(self.dispatch))['recheck']['after'], repair)
        self.log.write_bytes(subprocess.check_output([sys.executable, '-B', cli]))
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        self.prepare(6, '--restart-step', 'storage', role='fixer')
        self.product.write_text('def count(runs): return len(tuple(runs))\n')
        self.log.write_text('count(iter([1, 2])) = 2')
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        self.prepare(7, role='fixer')
        self.log.write_bytes(b'CLI after second repair: ' + subprocess.check_output([sys.executable, '-B', cli]))
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        self.prepare(8, role='fixer')
        self.log.write_text('No further product change')
        self.reject_completion()

    def test_partial_drift_cannot_unlock_an_exhausted_dispatch(self):
        self.partial_storage()
        self.settled(4)
        self.product.unlink()
        self.assertNotIn('continue', self.inspect()['actions'])
        self.prepare(5, violation='objective_held')

    def test_repeated_partial_work_before_halt_counts_as_stalls(self):
        for n in (1, 2, 3):
            self.prepare(n, *(['--steps', self.plan()] if n == 1 else []))
            self.product.write_text(f'def count(runs): return len(runs[:{n}])\n')
            self.log.write_text(f'count(range(4)) still truncates to {n}')
            self.assertEqual(self.partial(), 'PARTIAL')
            if n == 1:
                self.record(n, 'resolved')
            else:
                self.record(n, 'resolved', violation='recovery_required')
                self.record(n, 'stalled')
        self.prepare(4, violation='retry_halted')
        self.assertIn('upgrade', self.inspect()['actions'])
