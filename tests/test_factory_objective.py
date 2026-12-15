import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_factory_closure
from test_factory_handoff import digest, metadata
from test_factory_retry import UPGRADE, UPGRADE_REASON, STRATEGY


class ObjectiveTest(unittest.TestCase):
    def setUp(self):
        f = self.f = test_factory_closure.FactoryClosureTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.planning, self.ticket, _, self.report, self.outcome, _, self.transition = f.blocked_factory()
        self.call = f.factory
        self.body = f.delivery / 'instructions.md'
        self.body.write_text('Implement persistent run counts, including zero.')
        self.log = f.delivery / 'check.log'
        self.log.write_text('No count implementation found; tests not run.')
        self.product = f.root / 'counts.py'

    def prepare(self, number, *options, prerequisite='counts', violation=None, role='author'):
        self.number = str(number)
        self.writer = f'author-{number}'
        self.assignment = f'counts-{number}'
        prepared = self.call('dispatch', 'prepare', self.f.round, role, '--prerequisite', prerequisite,
                             '--assignment', self.assignment, '--attempt', self.number, '--writer', self.writer,
                             '--body', self.body, *options, status=int(bool(violation)), violation=violation)
        if not violation:
            self.dispatch = prepared['dispatch']
            self.original = Path(prepared['outcome'])
            return self.call('dispatch', 'reserve', self.dispatch, '--digest', prepared['sha256'])

    def submit(self, operation, *options):
        self.call('assignment', operation, self.dispatch, '--body', self.body, *options)
        self.call('handoff', 'accept', self.f.round, self.assignment, self.number,
                  '--writer', self.writer, '--digest', digest(self.original))
        return metadata(self.original)['disposition']

    def inspect(self):
        objectives = self.call('objective', 'inspect', self.f.record, 'counts')['objectives']
        self.assertEqual(len(objectives), 1)
        return objectives[0]

    def record(self, number, disposition, *options, violation=None):
        return self.call('retry', 'record', self.f.record, 'counts', '--assignment', f'counts-{number}',
                         '--attempt', str(number), '--disposition', disposition, *options,
                         status=int(bool(violation)), violation=violation)

    def stop(self, category, observation, resolution, *options):
        problem = dict(category=category, operation='Run counts offline', observation=observation,
                       impact='Cannot demonstrate the count', resolution=resolution)
        return self.submit('block', '--impediment', json.dumps(problem), *options)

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
            self.assertEqual(self.submit('block'), 'NO_PROGRESS')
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

    def exhaust(self, *, authority=False):
        for number in range(1, 5):
            if number == 3:
                self.record(number, 'upgraded', '--model', UPGRADE, *UPGRADE_REASON)
            if number == 4:
                self.record(number, 'strategy', *STRATEGY)
            reserved = self.prepare(number)
            if number >= 3:
                self.assertEqual(reserved['model'], UPGRADE)
            if authority and number == 4:
                self.stop('authorization', 'Export permission absent', 'Ask owner')
                self.record(4, 'resolved', '--actual-model', UPGRADE, '--reason', 'Owner approved export',
                            '--expected', 'Local export passes')
            else:
                self.assertEqual(self.submit('block'), 'NO_PROGRESS')
                self.record(number, 'stalled', *(['--actual-model', UPGRADE] if number >= 3 else []))
        self.prepare(5, violation='objective_held')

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

    def test_checkpoint_requires_distinct_integrated_verification(self):
        plan = self.f.delivery / 'steps.json'
        plan.write_text(json.dumps([dict(id='storage', writes=['counts.py'], check='Empty count is zero'),
                                    dict(id='integrate', writes=['cli.py'], check='CLI prints the stored count')]))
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
