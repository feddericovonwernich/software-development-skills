"""Implementation objectives: blocking, authority, strategies and exhaustion."""
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from support.handoff import digest, metadata
from support.objective import ObjectiveFixture
from support.retry import UPGRADE, STRATEGY


class ObjectiveEscalationTest(ObjectiveFixture):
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
        self.reject_completion()
        self.assertEqual(self.no_progress(), 'NO_PROGRESS')
        state = self.inspect()
        self.assertFalse(state['canBlock'])
        self.assertNotIn('review', state['actions'])
        evidence = metadata(self.original)['evidence'][0]
        inputs = self.f.design_inputs(self.f.round, evidence)
        self.f.bound_review('final', 'ticket', 2, 'light', inputs, [], violation='unaccepted_handoff')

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
        self.transition('Blocked')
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
        self.transition('Blocked')
        self.call(*self.f.block, '--decision', 'Permit an alternative strategy after the exhausted attempts?')

    def test_exhaustion_requires_concrete_history_and_owner_decision(self):
        self.exhaust()
        state = self.inspect()
        self.assertEqual(state['actions'], ['exhausted'])
        self.assertEqual(state['retry']['totalStalls'], 4)
        self.assertEqual(len({a['outcome_sha256'] for a in state['attempts']}), 4)
        self.call(*self.f.block, status=1, violation='decision_required')
        self.transition('Blocked')
        self.call(*self.f.block, '--decision', 'Approve an alternative implementation boundary?')
        self.assertEqual(metadata(self.outcome)['status'], 'BLOCKED')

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

    def test_later_stall_after_success_exhausts(self):
        self.strategy('--steps', self.plan())
        self.storage()
        from factorylib.delivery.ticket import exhaustion_demonstrated as _demonstrated
        state = self.inspect()
        unbound = [r for r in state['retry']['records']
                   if not (r['assignment'] == 'counts-4' and r['disposition'] == 'prepared')]
        self.assertFalse(_demonstrated(unbound, state['attempts']))
        self.advance(5, 'integrate')
        self.assertEqual(self.no_progress(), 'NO_PROGRESS')
        self.record(5, 'stalled', '--actual-model', UPGRADE)
        self.assertEqual(self.inspect()['retry']['totalStalls'], 4)
        self.escalation(6)
