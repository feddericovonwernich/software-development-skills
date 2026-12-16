import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from support import closure
from support.handoff import digest, metadata
from support.objective import ObjectiveFixture
from support.retry import UPGRADE, UPGRADE_REASON, STRATEGY


class ObjectiveTest(ObjectiveFixture):
    def test_missing_deliverable_cannot_block_a_ticket(self):
        with patch.dict(os.environ):
            os.environ.pop('SOFTWARE_FACTORY_DELIVERY_RECORD', None)
            os.environ.pop('SOFTWARE_FACTORY_RUN_ID', None)
            unpublished = self.f.record.rename(self.f.record.with_suffix('.pending'))
            self.transition('Blocked')
            self.transition('In Progress')
            unpublished.rename(self.f.record)
        self.prepare(1)
        self.assertEqual(self.stop('missing_deliverable', 'counts.py absent', 'Implement it',
                                   '--evidence', self.log), 'NO_PROGRESS')
        self.assertFalse(self.inspect()['canBlock'])
        self.call(*self.f.block, '--decision', 'Implement counts', status=1, violation='recovery_required')
        with patch.dict(os.environ), patch.object(self.f, 'root', self.planning):
            os.environ.pop('SOFTWARE_FACTORY_DELIVERY_RECORD', None)
            os.environ.pop('SOFTWARE_FACTORY_RUN_ID', None)
            block = ('ticket', 'transition', 'demo', 'DEM-T-001', '--authorize',
                     '--reason', 'Waiting for verification', '--to', 'Blocked')
            self.call(*block, status=1, violation='recovery_required')
            os.environ['SOFTWARE_FACTORY_DELIVERY_RECORD'] = str(self.f.record.with_suffix('.other'))
            self.call(*block, status=1, violation='dispatch_identity')
            os.environ['SOFTWARE_FACTORY_DELIVERY_RECORD'] = str(self.f.record)
            self.call(*block, status=1, violation='recovery_required')
        self.assertEqual(metadata(self.ticket)['status'], 'In Progress')
        self.assertFalse(self.report.exists() or self.outcome.exists())
        self.prepare(2, prerequisite='renamed', violation='objective_changed')
        self.prepare(2, violation='recovery_required')
        self.record(1, 'resolved', violation='recovery_required')
        self.record(1, 'stalled')
        self.prepare(2, '--write-scope', 'counts.py')
        self.product.write_text('def count(runs): return len(runs)\n')
        self.log.write_text('Verified the count of zero runs locally')
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        self.assertEqual(self.inspect()['actions'], ['review'])

    def test_completion_without_implementation_never_advances(self):
        self.prepare(1, '--write-scope', 'counts.py')
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'NO_PROGRESS')
        state = self.inspect()
        self.assertFalse(state['canBlock'])
        self.assertNotIn('review', state['actions'])
        evidence = metadata(self.original)['evidence'][0]
        inputs = self.f.design_inputs(self.f.round, evidence)
        self.f.bound_review('final', 'ticket', 2, 'light', inputs, [], violation='unaccepted_handoff')

    def test_dependency_repair_resumes_on_original_pin(self):
        self.prepare(1, '--write-scope', 'counts.py')
        check = [sys.executable, '-B', '-c', 'from fixture import runs; print(len(runs))']
        failure = subprocess.run(check, cwd=self.f.root, capture_output=True)
        self.assertIn(b'ModuleNotFoundError', failure.stderr)
        self.log.write_bytes(failure.stderr)
        self.assertEqual(self.stop('dependency', 'Cannot import fixture', 'Restore local fixture',
                                   '--evidence', self.log), 'IMPEDIMENT')
        self.assertIn('repair', self.inspect()['actions'])
        self.call(*self.f.block, status=1, violation='recovery_required')
        (self.f.root / 'fixture.py').write_text('runs = []\n')
        self.assertEqual(subprocess.check_output(check, cwd=self.f.root), b'0\n')
        self.record(1, 'resolved', violation='recovery_required')
        self.record(1, 'resolved', '--reason', 'Local fixture import now returns zero', '--expected', 'Empty count is zero')
        self.prepare(2, '--write-scope', 'counts.py')
        self.product.write_text('from fixture import runs\nprint(len(runs))\n')
        self.log.write_bytes(subprocess.check_output([sys.executable, '-B', self.product], cwd=self.f.root))
        self.assertEqual(self.log.read_bytes(), b'0\n')
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        self.assertEqual([a['disposition'] for a in self.inspect()['attempts']], ['IMPEDIMENT', 'COMPLETE'])

    def test_two_stalls_require_a_different_strategy(self):
        for number in (1, 2):
            self.prepare(number)
            self.record(number, 'resolved', violation='objective_pending')
            self.assertEqual(self.no_progress(), 'NO_PROGRESS')
            self.record(number, 'stalled')
        self.prepare(3, violation='retry_halted')
        self.record(3, 'strategy', '--reason', 'Different actor', violation='strategy_fields_required')
        self.call(*self.f.block, status=1, violation='recovery_required')
        self.record(3, 'strategy', *STRATEGY)
        self.prepare(3, '--write-scope', 'counts.py')
        self.assertEqual(self.inspect()['actions'], ['reconcile'])

    def test_unauthorized_operation_stops_without_redispatch(self):
        self.prepare(1)
        self.assertEqual(self.stop('authorization', 'No permission for export', 'Owner must approve export'), 'IMPEDIMENT')
        state = self.inspect()
        self.assertTrue(state['canBlock'])
        self.assertEqual(state['actions'], ['ask'])
        self.prepare(2, violation='recovery_required')
        self.call(*self.f.block, status=1, violation='decision_required')
        decision = 'Will the owner authorize the export?'
        self.call(*self.f.block, '--decision', decision)
        self.assertEqual(metadata(self.outcome)['decision'], decision)
        self.assertEqual(metadata(self.report)['decision'], decision)

    def test_resolved_authority_cannot_be_reused_to_block(self):
        self.prepare(1)
        self.stop('authorization', 'Export permission absent', 'Ask owner')
        self.record(1, 'resolved', '--reason', 'Owner approved the local export', '--expected', 'Local export passes')
        state = self.inspect()
        self.assertFalse(state['canBlock'])
        self.assertEqual(state['actions'], ['continue'])
        self.call(*self.f.block, '--decision', 'Approve export?', status=1, violation='recovery_required')
        self.prepare(2)

    def test_last_strategy_repair_allows_only_exhaustion_escalation(self):
        self.exhaust(authority=True)
        self.assertEqual(self.inspect()['actions'], ['exhausted'])
        self.call(*self.f.block, '--decision', 'Permit an alternative strategy after the exhausted attempts?')

    def test_exhaustion_requires_concrete_history_and_owner_decision(self):
        self.exhaust()
        state = self.inspect()
        self.assertEqual(state['actions'], ['exhausted'])
        self.assertEqual(state['retry']['totalStalls'], 4)
        self.assertEqual(len({a['outcome_sha256'] for a in state['attempts']}), 4)
        self.call(*self.f.block, status=1, violation='decision_required')
        self.call(*self.f.block, '--decision', 'Approve an alternative implementation boundary?')
        self.assertEqual(metadata(self.outcome)['status'], 'BLOCKED')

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

    def test_reapproved_tests_require_fresh_ordered_proof_not_reimplementation(self):
        f = closure.ClosureFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.setup_work(f)
        f.review('architecture')
        f.review('tests')
        f.round = Path(self.call('round', 'create', f.record, 'code', '1', '--binding', 'a' * 64,
                                 '--decision', 'Implement count behavior')['round'])
        plan = self.plan()
        steps = json.loads(plan.read_text())
        steps[-1]['writes'].append('counts.py')
        steps.insert(1, dict(id='display', writes=['display.py'], check='Display zero and multiple counts'))
        plan.write_text(json.dumps(steps))
        self.prepare(1, '--steps', plan)
        self.product.write_text('def count(runs): return len(runs)\n')
        self.verify_count('count([])', '0')
        self.prepare(2, '--milestones', self.milestones('display.py'))
        display = f.root / 'display.py'
        display.write_text('from counts import count\n')
        first = self.verify_count('count([])', '0', 'display')
        self.prepare(3)
        display.write_text('from counts import count as total\ndef count(items): return total(items)\n')
        second = self.verify_count('count([1, 2])', '2', 'display')
        self.prepare(4)
        self.verify_count('count([]), count([1, 2])', '0 2', 'display')
        self.prepare(5)
        self.product.write_text('def count(runs): return len(runs)\ndef empty(): return count([])\n')
        (f.root / 'cli.py').write_text('from display import count\n')
        integration = self.verify_count('count([])', '0', 'cli')

        self.call('run', 'route', f.record, '--mode', 'full', '--test-correction', '--reason', 'Support iterators')
        tests = f.review('tests', number=3, role='fixer', inputs=f.corrected('iterator-matrix'))
        f.round = Path(self.call('round', 'create', f.record, 'code', '2', '--binding', 'b' * 64,
                                 '--decision', 'Check corrected assertions')['round'])
        self.prepare(6, '--restart-step', 'integrate', role='fixer', violation='invalid_steps')
        self.prepare(6, role='fixer')
        fields = metadata(Path(self.dispatch))
        self.assertEqual(fields['approved_tests']['path'], tests['path'])
        self.assertEqual(fields['step'], 'storage')
        self.assertIn('recheck', fields)
        self.product.write_text('def count(runs): return sum(1 for _ in runs)\n')
        self.log.write_bytes(subprocess.check_output(
            [sys.executable, '-B', '-c', 'from counts import count; print(count(iter([1])))'], cwd=f.root))
        self.assertEqual(self.partial(), 'PARTIAL')
        self.record(6, 'resolved')
        self.prepare(7)
        self.reject_completion()
        self.assertEqual(self.no_progress(), 'NO_PROGRESS')
        self.record(7, 'stalled')
        self.prepare(8)
        self.verify_count('count(iter([])), count(iter([1]))', '0 1')
        self.prepare(9)
        self.assertEqual(metadata(Path(self.dispatch))['recheck']['after'], digest(first))
        self.log.write_text('display: count([]) -> 0\n')
        self.reject_completion()
        self.verify_count('count(iter([]))', '0', 'display')
        self.prepare(10)
        self.assertEqual(metadata(Path(self.dispatch))['recheck']['after'], digest(second))
        last = self.verify_count('count(iter([1, 2]))', '2', 'display')
        self.prepare(11)
        self.assertEqual(metadata(Path(self.dispatch))['recheck']['after'], digest(last))
        self.verify_count('count(iter([])), count(iter([1, 2]))', '0 2', 'display')
        self.prepare(12)
        self.assertEqual(metadata(Path(self.dispatch))['recheck']['after'], digest(integration))
        self.verify_count('count(iter([1, 2]))', '2', 'cli')
        state = self.inspect()
        self.assertEqual(state['actions'], ['review'])
        self.assertEqual(state['retry']['totalStalls'], 1)
        for item in state['attempts'][7:]:
            self.assertEqual(item['progress']['changed_paths'], {})

    def test_reapproved_child_prefix_excludes_pending_sibling_at_exhaustion(self):
        f = closure.ClosureFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.setup_work(f)
        f.review('architecture')
        f.review('tests')
        f.round = Path(self.call('round', 'create', f.record, 'code', '1', '--binding', 'a' * 64,
                                 '--decision', 'Implement count behavior')['round'])
        plan = self.plan()
        steps = json.loads(plan.read_text())
        for step in steps:
            step['writes'].append('display.py')
        plan.write_text(json.dumps(steps))
        children = self.milestones('cli.py')
        units = json.loads(children.read_text())
        units[1]['writes'] = ['display.py']
        children.write_text(json.dumps(units))
        self.strategy('--steps', plan)
        self.storage()
        self.prepare(5, '--milestones', children)
        (f.root / 'cli.py').write_text('from counts import count\n')
        first = self.verify_count('count([])', '0', 'cli')
        self.settled(5)
        self.prepare(6)
        display = f.root / 'display.py'
        display.write_text('from cli import count\n')
        second = self.verify_count('count([1, 2])', '2', 'display')
        self.settled(6)
        self.prepare(7)
        self.verify_count('count([]), count([1, 2])', '0 2', 'display')
        self.settled(7)
        self.call('run', 'route', f.record, '--mode', 'full', '--test-correction', '--reason', 'Support iterators')
        f.review('tests', number=3, role='fixer', inputs=f.corrected('iterator-matrix'))
        f.round = Path(self.call('round', 'create', f.record, 'code', '2', '--binding', 'b' * 64,
                                 '--decision', 'Check corrected assertions')['round'])
        self.prepare(8, role='fixer')
        self.product.write_text('def count(runs): return sum(1 for _ in runs)\n')
        display.write_text('from counts import count\n')
        self.verify_count('count(iter([1]))', '1')
        self.settled(8)
        # The pending sibling may need an edit. Its state must not stall the verified prefix.
        accepted = display.read_bytes()
        display.write_text('from cli import count\n')
        self.prepare(9)
        self.assertEqual(metadata(Path(self.dispatch))['recheck']['after'], digest(first))
        self.verify_count('count(iter([]))', '0', 'cli')
        state = self.settled(9)
        self.assertTrue(state['retry']['exhausted'])
        self.assertEqual(state['actions'], ['continue'])
        self.assertEqual(state['nextMilestone'], units[1])
        display.write_bytes(accepted)
        self.prepare(10)
        self.assertEqual(metadata(Path(self.dispatch))['recheck']['after'], digest(second))
        self.verify_count('count(iter([1, 2]))', '2', 'display')
        self.assertEqual(self.settled(10)['actions'], ['continue'])
        self.prepare(11)
        self.verify_count('count(iter([])), count(iter([1, 2]))', '0 2', 'display')
        self.assertEqual(self.settled(11)['actions'], ['review'])

    def test_dependency_repair_rechecks_children(self):
        self.prepare(1, '--steps', self.plan())
        self.product.write_text('def count(runs): return len(runs)\n')
        self.verify_count('count([])', '0')
        self.prepare(2, '--milestones', self.milestones('cli.py'))
        cli = self.f.root / 'cli.py'
        cli.write_text('from counts import count\nif __name__ == "__main__": print(count([]))\n')
        self.verify_count('count([])', '0', 'cli')
        self.prepare(3, '--restart-step', 'storage', role='fixer')
        self.product.write_text('def count(runs): return sum(1 for _ in runs)\n')
        repair = self.verify_count('count(iter([1]))', '1')
        state = self.inspect()
        self.assertEqual(state['nextMilestone']['id'], 'empty')
        self.prepare(4)
        self.assertEqual(metadata(Path(self.dispatch))['recheck']['after'], digest(repair))
        self.log.write_text('cli: count([]) -> 0\n')
        self.reject_completion()
        rechecked = self.verify_count('count(iter([]))', '0', 'cli')
        self.assertFalse(metadata(rechecked)['progress']['changed_paths'])
        state = self.inspect()
        self.assertEqual(state['nextMilestone']['id'], 'many')
        self.assertEqual(state['verifiedMilestones'], 1)
        self.prepare(5)
        self.assertNotIn('recheck', metadata(Path(self.dispatch)))

    def test_restarted_dependency_requires_each_child_without_rewriting_unchanged_siblings(self):
        plan = self.plan()
        steps = json.loads(plan.read_text())
        steps[-1]['writes'].append('display.py')
        plan.write_text(json.dumps(steps))
        children = self.milestones('cli.py')
        units = json.loads(children.read_text())
        units[1]['writes'] = ['display.py']
        children.write_text(json.dumps(units))

        self.prepare(1, '--steps', plan)
        self.product.write_text('def count(runs): return len(runs)\n')
        self.verify_count('count([])', '0')
        self.prepare(2, '--milestones', children)
        cli = self.f.root / 'cli.py'
        cli.write_text('from counts import count\nif __name__ == "__main__": print(count([]))\n')
        self.verify_count('count([])', '0', 'cli')
        self.prepare(3)
        (self.f.root / 'display.py').write_text('from cli import count\n')
        self.verify_count('count([1, 2])', '2', 'display')
        old_log = self.log.read_bytes()
        self.prepare(4)
        self.verify_count('count([]), count([1, 2])', '0 2', 'display')

        self.prepare(5, '--restart-step', 'storage', role='fixer')
        self.product.write_text('def count(runs): return sum(1 for _ in runs)\n')
        repair = self.verify_count('count(iter([1]))', '1')
        self.prepare(6, '--restart-step', 'integrate', role='fixer', violation='invalid_steps')
        self.prepare(6, role='fixer')
        self.assertEqual(metadata(Path(self.dispatch))['milestone'], units[0])
        cli.write_text('from counts import count\nif __name__ == "__main__": print(count(iter([])))\n')
        self.verify_count('count(iter([]))', '0', 'cli')
        self.prepare(7, role='fixer')
        dispatch = metadata(Path(self.dispatch))
        self.assertEqual(dispatch['milestone'], units[1])
        self.assertEqual(dispatch['recheck']['after'], digest(repair))
        self.log.write_bytes(old_log)
        self.reject_completion()
        second = self.verify_count('count(iter([1, 2]))', '2', 'display')
        self.assertEqual(metadata(second)['progress']['changed_paths'], {})
        self.prepare(8, role='fixer')
        self.assertEqual(metadata(Path(self.dispatch))['recheck']['after'], digest(second))
        self.verify_count('count(iter([])), count(iter([1, 2]))', '0 2', 'display')
        self.assertEqual(self.inspect()['actions'], ['review'])

    def test_decomposition_preserves_parent_contract(self):
        plan = self.plan()
        self.prepare(1, '--steps', plan)
        self.product.write_text('def count(runs): return len(runs)\n')
        storage = self.verify_count('count([])', '0')
        path = self.milestones('cli.py')
        one, two = json.loads(path.read_text())
        for invalid in ([one], [one] * 7, [one, dict(two, id=one['id'])], [one, dict(two, id='storage')],
                        [one, dict(two, writes=['cli.py.extra'])], [one, dict(two, check=' ')],
                        [one, dict(two, milestones=[one, two])], [one, dict(two, check=one['check'])]):
            path.write_text(json.dumps(invalid))
            self.prepare(2, '--milestones', path, violation='invalid_steps')
        self.prepare(2, '--milestones', self.milestones('cli.py'))
        child = metadata(Path(self.dispatch))
        self.assertEqual(child['steps'], json.loads(plan.read_text()))
        self.assertEqual(child['milestone'], one)
        self.assertTrue(child['persistence'])
        cli = self.f.root / 'cli.py'
        cli.write_text('from counts import count\n')
        first = self.verify_count('count([])', '0', 'cli')
        self.prepare(3, '--restart-step', 'integrate', role='fixer', violation='invalid_steps')
        self.prepare(3, '--milestones', path, violation='invalid_steps')
        self.prepare(3)
        cli.write_text('from counts import count\nif __name__ == "__main__": print(count([]))\n')
        second = self.verify_count('count([1, 2])', '2', 'cli')
        inputs = self.f.design_inputs(self.f.round, metadata(second)['evidence'][0])
        self.f.bound_review('final', 'ticket', 2, 'light', inputs, [storage, first, second],
                            violation='integration_required')
        self.prepare(4)
        parent = metadata(Path(self.dispatch))
        self.assertNotIn('milestone', parent)
        self.assertEqual(parent['steps'], child['steps'])
        self.log.write_bytes(subprocess.check_output([sys.executable, '-B', cli]))
        self.assertEqual(self.submit('complete', '--evidence', self.log, '--evidence', cli), 'COMPLETE')
        originals = [storage, first, second, self.original]
        execution, source = metadata(self.original)['evidence']
        inputs['evidence'] = [source]
        self.f.bound_review('final', 'ticket', 2, 'light', inputs, originals, violation='integration_required')
        inputs['evidence'] = [execution]
        self.f.bound_review('final', 'ticket', 2, 'light', inputs, originals)

    def test_decomposition_cannot_bypass_exhaustion(self):
        plan = self.milestones()
        self.strategy('--steps', self.plan(), '--milestones', plan)
        self.assertEqual(self.no_progress(), 'NO_PROGRESS')
        self.record(4, 'stalled', '--actual-model', UPGRADE)
        self.prepare(5, '--milestones', plan, role='fixer', violation='objective_held')
        self.prepare(5, '--milestones', plan, prerequisite='replacement', violation='objective_changed')
        state = self.inspect()
        self.assertEqual(state['actions'], ['exhausted'])
        self.assertEqual(state['resetAction'], 'request_reset')
        self.assertTrue(state['resetAvailable'])
        self.assertFalse(state['canDecompose'])
        self.assertEqual(state['nextMilestone']['id'], 'empty')
        self.assertEqual(state['retry']['totalStalls'], 4)
        renewed = self.reset_projection()
        self.assertIn('continue', renewed['actions'])
        self.assertFalse(renewed['canDecompose'])
        self.assertEqual(renewed['nextMilestone'], state['nextMilestone'])

    def test_strategy_completion_advances(self):
        self.strategy('--steps', self.plan())
        first = self.storage()
        self.advance(5, 'integrate')
        self.integrate()
        inputs = self.f.design_inputs(self.f.round, metadata(self.original)['evidence'][0])
        self.f.bound_review('final', 'ticket', 2, 'light', inputs, [first, self.original])

    def test_rejected_integration_reopens_bounded_repair_after_exhaustion(self):
        self.strategy('--steps', self.plan())
        first = self.storage()
        self.advance(5, 'integrate')
        cli = self.f.root / 'cli.py'
        cli.write_text('from counts import count\nprint(count([]))\n')
        self.log.write_text('CLI entrypoint added; storage must handle iterators')
        self.partial()
        self.settled(5)
        self.advance(6, 'storage', '--restart-step', 'storage', role='fixer')
        self.product.write_text('def count(runs): return len(list(runs))\n')
        self.log.write_text('Iterator support checked')
        self.submit('complete', '--evidence', self.log)
        repair = self.original
        self.settled(6)
        self.advance(7, 'integrate', role='fixer')
        self.integrate(recheck=True)
        inputs = self.f.design_inputs(self.f.round, metadata(self.original)['evidence'][0])
        originals = [first, repair, self.original]
        review = self.f.bound_review('final', 'ticket', 2, 'light', inputs, originals)
        self.assertEqual(self.inspect()['actions'], ['review'])
        rejection = self.f.publish(review, 'independent', inputs['evidence'][0], verdict='REQUEST_CHANGES')
        state = self.inspect()
        self.assertEqual(state['actions'], ['repair'])
        self.assertEqual(state['rejected_by'], digest(rejection))
        self.assertFalse(state['canBlock'])
        self.f.round = Path(self.call('round', 'create', self.f.record, 'final', '3', '--mode', 'light',
                                      '--binding', 'b' * 64, '--decision', 'Support iterators')['round'])
        self.prepare(8, violation='invalid_steps')
        self.advance(8, 'storage', '--restart-step', 'storage', role='fixer')
        self.product.write_text('def count(runs): return sum(1 for _ in runs)\n')
        self.log.write_bytes(subprocess.check_output(
            [sys.executable, '-B', '-c', 'from counts import count; print(count(iter([1])))'], cwd=self.f.root))
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        self.settled(8)
        originals.append(self.original)
        self.prepare(9, '--restart-step', 'storage', role='fixer', violation='invalid_steps')
        self.advance(9, 'integrate', role='fixer')
        output = subprocess.check_output([sys.executable, '-B', self.f.root / 'cli.py'])
        self.log.write_bytes(b'CLI after repair: ' + output)
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        self.assertEqual(self.settled(9)['actions'], ['review'])
        inputs['evidence'] = metadata(self.original)['evidence']
        review = self.f.bound_review('final', 'ticket', 4, 'light', inputs, [*originals, self.original])
        rejection = self.f.publish(review, 'independent', inputs['evidence'][0], verdict='REQUEST_CHANGES')
        decision = self.reset_projection()
        self.assertEqual(decision['actions'], ['repair'])
        self.assertEqual(decision['rejected_by'], digest(rejection))
        self.assertEqual(decision['restartSteps'], ['storage', 'integrate'])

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

    def test_dependency_restart_requires_fresh_proof(self):
        self.strategy('--steps', self.plan())
        first = self.storage()
        self.advance(5, 'integrate')
        cli = self.f.root / 'cli.py'
        cli.write_text('from counts import count\nprint(count(iter([])))\n')
        failure = subprocess.run([sys.executable, '-B', cli], capture_output=True)
        self.assertIn(b'TypeError', failure.stderr)
        self.log.write_bytes(failure.stderr)
        self.assertEqual(self.partial(), 'PARTIAL')
        stale = metadata(self.original)['evidence'][0]
        self.assertIn('repair', self.settled(5)['actions'])
        self.prepare(6, '--restart-step', 'storage', violation='invalid_steps')
        self.advance(6, 'storage', '--restart-step', 'storage', role='fixer')
        self.product.write_text('def count(runs): return sum(1 for _ in runs)\n')
        self.log.write_bytes(subprocess.check_output(
            [sys.executable, '-B', '-c', 'from counts import count; print(count(iter([1])))'], cwd=self.f.root))
        self.assertEqual(self.log.read_bytes(), b'1\n')
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        repair = self.original
        self.assertEqual(self.settled(6)['nextStep']['id'], 'integrate')
        self.advance(7, 'integrate', role='fixer')
        self.integrate(recheck=True)
        self.assertEqual(metadata(self.original)['progress']['changed_paths'], {})
        inputs = self.f.design_inputs(self.f.round, stale)
        originals = [first, repair, self.original]
        self.f.bound_review('final', 'ticket', 2, 'light', inputs, originals, violation='integration_required')
        inputs['evidence'] = metadata(self.original)['evidence']
        self.f.bound_review('final', 'ticket', 2, 'light', inputs, originals)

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

    def test_later_stall_after_success_exhausts(self):
        self.strategy('--steps', self.plan())
        self.storage()
        from factorylib.recovery.objective import _demonstrated
        state = self.inspect()
        unbound = [r for r in state['retry']['records']
                   if not (r['assignment'] == 'counts-4' and r['disposition'] == 'prepared')]
        self.assertFalse(_demonstrated(unbound, state['attempts']))
        self.advance(5, 'integrate')
        self.assertEqual(self.no_progress(), 'NO_PROGRESS')
        self.record(5, 'stalled', '--actual-model', UPGRADE)
        self.assertEqual(self.inspect()['retry']['totalStalls'], 4)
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
        from factorylib.recovery.retry import dispatch_slot
        self.partial_storage()
        self.settled(4)
        dispatch = layout('paths', str(self.f.record), 'final', '1', '--role', 'author',
                          '--attempt', '5', '--worktree', str(self.f.root))['dispatch']
        with dispatch_slot(self.f.delivery, 'counts', 'counts-5', 5, dispatch, progress=True):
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

    def test_recovery_invariants(self):
        self.partial_storage()
        self.assertEqual(self.inspect()['actions'], ['settle'])
        self.prepare(5, violation='recovery_required')
        self.record(4, 'unknown')
        state = self.inspect()
        self.assertEqual(state['actions'], ['reconcile'])
        self.assertFalse(state['canBlock'])
        self.prepare(5, violation='objective_held')
        self.call(*self.f.block, '--decision', 'Skip reconciliation?', status=1, violation='recovery_required')
        self.record(4, 'resolved', '--actual-model', 'other/model', violation='actual_model_mismatch')
        state = self.settled(4)
        self.assertIn('continue', state['actions'])
        self.check_decision_matrix(state)
        self.advance(5, 'storage')
        self.record(5, 'resolved', '--actual-model', UPGRADE, violation='objective_pending')
        self.storage()
        self.advance(6, 'integrate')
        self.assertEqual(self.no_progress(), 'NO_PROGRESS')
        self.record(6, 'resolved', '--actual-model', UPGRADE, violation='recovery_required')
        self.record(6, 'stalled', '--actual-model', UPGRADE)
        self.escalation(7)

    def test_checkpoint_requires_distinct_integrated_verification(self):
        plan = self.plan()
        self.prepare(1, '--steps', plan)
        self.product.write_text('def count(runs): return len(runs)\n')
        self.log.write_text('count([]) == 0')
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        first = self.original
        evidence = metadata(first)['evidence'][0]
        self.assertEqual(self.inspect()['nextStep']['id'], 'integrate')
        inputs = self.f.design_inputs(self.f.round, evidence)
        self.f.bound_review('final', 'ticket', 2, 'light', inputs, [first], violation='integration_required')
        self.prepare(2, '--steps', plan, violation='invalid_steps')
        self.prepare(2)
        self.assertEqual(metadata(Path(self.dispatch))['step'], 'integrate')
        cli = self.f.root / 'cli.py'
        cli.write_text('from counts import count\nprint(count([]))\n')
        self.log.write_bytes(subprocess.check_output([sys.executable, '-B', cli]))
        self.assertEqual(self.log.read_bytes(), b'0\n')
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        originals = [first, self.original]
        self.f.bound_review('final', 'ticket', 2, 'light', inputs, originals, violation='integration_required')
        inputs['evidence'] = metadata(self.original)['evidence']
        review = self.f.bound_review('final', 'ticket', 2, 'light', inputs, originals)
        self.assertEqual(metadata(review)['assignments'], [])
        self.assertFalse(self.outcome.exists())
        self.f.publish(review, 'independent', inputs['evidence'][0], verdict='REQUEST_CHANGES')
        self.f.round = Path(self.call('round', 'create', self.f.record, 'final', '3', '--mode', 'light',
                                      '--binding', 'b' * 64, '--decision', 'Correct storage')['round'])
        self.prepare(3, '--restart-step', 'storage', role='fixer')
        self.assertEqual(metadata(Path(self.dispatch))['step'], 'storage')
        self.product.write_text('def count(runs): return sum(1 for _ in runs)\n')
        self.log.write_text('Counts generators as well as lists')
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        self.assertEqual(self.inspect()['nextStep']['id'], 'integrate')
        self.f.bound_review('final', 'ticket', 4, 'light', inputs, originals + [self.original],
                            violation='integration_required')
        originals.append(self.original)
        self.prepare(4, role='fixer')
        self.assertEqual(metadata(Path(self.dispatch))['step'], 'integrate')
        output = subprocess.check_output([sys.executable, '-B', cli])
        self.assertEqual(output, b'0\n')
        self.log.write_bytes(b'CLI after generator fix: ' + output)
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        self.assertEqual(metadata(self.original)['progress']['changed_paths'], {})
        inputs['evidence'] = metadata(self.original)['evidence']
        approval = self.f.bound_review('final', 'ticket', 4, 'light', inputs, originals + [self.original])
        self.assertEqual(metadata(approval)['round'], 4)
