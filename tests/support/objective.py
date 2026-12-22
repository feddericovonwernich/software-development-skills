"""Implementation objectives across attempts."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

from support import closure
from support.handoff import digest, metadata
from support.retry import UPGRADE, UPGRADE_REASON, STRATEGY


class ObjectiveFixture(unittest.TestCase):
    def setUp(self):
        f = self.f = closure.ClosureFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.planning, self.ticket, _, self.report, self.outcome, _, self.transition = f.blocked_factory()
        self.setup_work(f)

    def setup_work(self, f):
        self.f = f
        self.call = f.factory
        self.body = f.delivery / 'instructions.md'
        self.body.write_text('Implement persistent run counts, including zero.')
        self.log = f.delivery / 'check.log'
        self.log.write_text('No count implementation found; tests not run.')
        self.product = f.root / 'counts.py'

    def prepare(self, number, *options, prerequisite='counts', violation=None, role='author'):
        assignment, writer = f'counts-{number}', f'author-{number}'
        prepared = self.call('dispatch', 'prepare', self.f.round, role, '--prerequisite', prerequisite,
                             '--assignment', assignment, '--attempt', str(number), '--writer', writer,
                             '--body', self.body, *options, status=int(bool(violation)), violation=violation)
        if not violation:
            self.number, self.assignment, self.writer = str(number), assignment, writer
            self.dispatch = prepared['dispatch']
            self.original = Path(prepared['outcome'])
            return self.call('dispatch', 'reserve', self.dispatch, '--digest', prepared['sha256'])

    def submit(self, operation, *options):
        self.call('assignment', operation, self.dispatch, '--body', self.body, *options)
        self.call('handoff', 'accept', self.f.round, self.assignment, self.number,
                  '--writer', self.writer, '--digest', digest(self.original))
        return metadata(self.original)['disposition']

    def no_progress(self):
        return self.submit('block', '--disposition', 'NO_PROGRESS', '--evidence', self.log)

    def partial(self, reason='Need a fresh context for the remaining implementation'):
        handoff = dict(category='resource_limit', reason=reason)
        return self.submit('block', '--disposition', 'PARTIAL', '--handoff', json.dumps(handoff),
                           '--evidence', self.log)

    def reject_completion(self):
        self.call('assignment', 'complete', self.dispatch, '--body', self.body, '--evidence', self.log,
                  status=1, violation='continuation_required')
        self.assertFalse(self.original.exists())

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

    def strategy(self, *options):
        for number in range(1, 5):
            if number == 3:
                self.record(number, 'upgraded', '--model', UPGRADE, *UPGRADE_REASON)
            if number == 4:
                self.record(number, 'strategy', *STRATEGY)
            reserved = self.prepare(number, *(options if number == 1 else ()))
            if number >= 3:
                self.assertEqual(reserved['model'], UPGRADE)
            if number < 4:
                self.assertEqual(self.no_progress(), 'NO_PROGRESS')
                self.record(number, 'stalled', *(['--actual-model', UPGRADE] if number == 3 else []))

    def exhaust(self, *, authority=False):
        self.strategy()
        if authority:
            self.stop('authorization', 'Export permission absent', 'Ask owner')
            self.record(4, 'resolved', '--actual-model', UPGRADE, '--reason', 'Owner approved export',
                        '--expected', 'Local export passes')
        else:
            self.assertEqual(self.no_progress(), 'NO_PROGRESS')
            self.record(4, 'stalled', '--actual-model', UPGRADE)
        self.prepare(5, violation='objective_held')

    def plan(self):
        plan = self.f.delivery / 'steps.json'
        plan.write_text(json.dumps([dict(id='storage', writes=['counts.py'], check='Empty count is zero'),
                                    dict(id='integrate', writes=['cli.py'], check='CLI prints the stored count')]))
        return plan

    def settled(self, number):
        self.record(number, 'resolved', '--actual-model', UPGRADE)
        state = self.inspect()
        retry = state['retry']
        self.assertEqual((retry['totalStalls'], retry['upgradesUsed'], retry['strategiesUsed']), (3, 1, 1))
        self.assertEqual(retry['retainedModel'], UPGRADE)
        return state

    def advance(self, number, step, *options, role='author'):
        previous = digest(self.original)
        reserved = self.prepare(number, *options, role=role)
        self.assertEqual(reserved['model'], UPGRADE)
        dispatch = metadata(Path(self.dispatch))
        self.assertEqual(dispatch['progress_from'], previous)
        self.assertEqual(dispatch['step'], step)
        self.assertEqual(dispatch['progress_baseline']['writes'], ['cli.py' if step == 'integrate' else 'counts.py'])

    def storage(self):
        self.product.write_text('def count(runs): return len(runs)\n')
        self.log.write_bytes(subprocess.check_output(
            [sys.executable, '-B', '-c', 'from counts import count; print(count([]))'], cwd=self.f.root))
        self.assertEqual(self.log.read_bytes(), b'0\n')
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        state = self.settled(int(self.number))
        self.assertEqual(state['actions'], ['continue'])
        self.assertEqual(state['nextStep']['id'], 'integrate')
        self.assertFalse(state['canBlock'])
        return self.original

    def integrate(self, *, recheck=False):
        cli = self.f.root / 'cli.py'
        if not recheck:
            cli.write_text('from counts import count\nprint(count([]))\n')
        output = subprocess.check_output([sys.executable, '-B', cli])
        self.assertEqual(output, b'0\n')
        self.log.write_bytes(b'Integrated empty run count: ' + output)
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        self.assertEqual(self.settled(int(self.number))['actions'], ['review'])

    def partial_storage(self):
        self.strategy('--steps', self.plan())
        self.product.write_text('def count(runs): return 0\n')
        self.log.write_bytes(subprocess.check_output(
            [sys.executable, '-B', '-c', 'from counts import count; print(count([]), count([1]))'], cwd=self.f.root))
        self.assertEqual(self.log.read_bytes(), b'0 0\n')
        self.assertEqual(self.partial(), 'PARTIAL')

    def escalation(self, number):
        state = self.inspect()
        self.assertEqual(state['actions'], ['exhausted'])
        self.assertTrue(state['canBlock'])
        self.prepare(number, violation='objective_held')
        self.call(*self.f.block, status=1, violation='decision_required')
        decision = 'Authorize a different count implementation after exhausted recovery?'
        self.transition('Blocked')
        self.call(*self.f.block, '--decision', decision)
        self.assertEqual(metadata(self.report)['decision'], decision)
        self.assertEqual(metadata(self.outcome)['status'], 'BLOCKED')

    def milestones(self, name='counts.py'):
        path = self.f.delivery / 'milestones.json'
        path.write_text(json.dumps([
            dict(id='empty', writes=[name], check='Verify the empty list returns zero'),
            dict(id='many', writes=[name], check='Verify two items return two'),
        ]))
        return path

    def verify_count(self, expression, expected, module='counts'):
        output = subprocess.check_output([sys.executable, '-B', '-c',
                                          f'from {module} import count; print({expression})'], cwd=self.f.root)
        self.assertEqual(output.decode().strip(), expected)
        self.log.write_bytes(f'{module}: {expression} -> '.encode() + output)
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')
        return self.original

    def reset_projection(self):
        # Replay the ledger in memory, without writing an authorization or bypassing the CLI approval path.
        from factorylib._layout import layout
        from factorylib.cli.objective import _decision
        from factorylib.cli.retry import _state
        objective = self.inspect()
        self.assertTrue(objective['resetAvailable'])
        retry = objective['retry']
        last = objective['attempts'][-1]
        event = dict(disposition='reset', sequence=len(retry['records']) + 1, round=retry['round'] + 1,
                     assignment=last['assignment'], attempt=last['attempt'], objective_history=True)
        records = [*retry['records'], event]
        opened = layout('open', self.f.record, '--worktree', self.f.root)
        decision = _decision(objective['attempts'], dict(_state(records), records=records),
                             opened, metadata(Path(opened['ticket_run'])))
        self.assertEqual(decision['resetAction'], 'resume_authorized')
        self.assertFalse(decision['resetAvailable'])
        return decision

    def check_decision_matrix(self, state):
        from factorylib._layout import layout
        from factorylib.cli.objective import _decision
        # The opened delivery, as objective inspect has it: an exhausted objective's reset asks its lanes (#185).
        opened = layout('open', self.f.record, '--worktree', self.f.root)
        attempts = state['attempts']
        for exhausted in (False, True):
            for unknown in (False, True):
                for disposition in ('COMPLETE', 'PARTIAL', 'NO_PROGRESS', 'PENDING'):
                    with self.subTest(exhausted=exhausted, unknown=unknown, disposition=disposition):
                        latest = dict(attempts[-1], disposition=disposition)
                        retry = dict(state['retry'], exhausted=exhausted, unknown=unknown)
                        if not exhausted:
                            retry.update(actions=['upgrade', 'ask'], historicalUpgrades=0, upgradesUsed=0)
                        if disposition == 'NO_PROGRESS':
                            retry['records'] = [*retry['records'][:-1], dict(retry['records'][-1], disposition='stalled')]
                        decision = _decision([*attempts[:-1], latest], retry, opened, {})
                        if unknown or disposition == 'PENDING':
                            self.assertEqual(decision['actions'], ['reconcile'])
                        elif disposition == 'NO_PROGRESS':
                            self.assertIn('exhausted' if exhausted else 'upgrade', decision['actions'])
                        else:
                            self.assertIn('continue', decision['actions'])
                            self.assertEqual(decision['progress_from'], latest['outcome_sha256'])
                        self.assertEqual(decision['canBlock'], not unknown and exhausted and disposition == 'NO_PROGRESS')
