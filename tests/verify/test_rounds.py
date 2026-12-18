"""Exercise the external verifier on real CLI registrations, claims and accepted outcomes, not live agents."""
import copy
import json
import os
import subprocess
import sys
import unittest

from support import cli as cli_support
from support import exercise as exercise_support
from support import factory_process
from support import gateway
from support import objective
from support import reset as reset_support
from support import worktree
from support.continuity import agent, bind
from support.retry import UPGRADE
from verification import delivery
from verification.scenarios import incremental, reset


def steps(directory):
    path = directory / 'steps.json'
    path.write_text(json.dumps([dict(id='storage', writes=['counts.py'], check='Empty count is zero'),
                                dict(id='gateway', writes=['driver.py'], check='Process independent requests'),
                                dict(id='integrate', writes=['cli.py'], check='Verified through a fresh CLI process')]))
    return path


class RoundQualificationTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(factory_process.routed(delivery))

    def test_installed_contracts_reach_predecessor_and_refuse_unsupported_recovery(self):
        exercise = exercise_support.ExerciseFixture()
        self.addCleanup(exercise.doCleanups)
        exercise.setUp()
        assessment = exercise.root / 'assessment.json'
        assessment.write_text(json.dumps(dict(verdict='INCONCLUSIVE', recovery='PASS')))
        for name in ('incremental', 'reset', 'upgrade'):
            exercise.m = exercise.command('create', candidate=worktree.revision(), mode='qualification', scenario=name,
                                          regression=None, limit_seconds=3600, **exercise.models_for(name))
            exercise.command('install')
            history = exercise.command('inspect')['events']
            baseline, = (row for row in history if row['kind'] == 'baseline_check')
            self.assertTrue(baseline['passed'])
            with self.assertRaisesRegex(ValueError, 'missing launch'):
                exercise.command('report', assessment=assessment)

    def _implemented(self):
        worker = objective.ObjectiveFixture()
        self.addCleanup(worker.doCleanups)
        worker.setUp()
        worker.prepare(1, '--steps', steps(worker.f.delivery))
        worker.product.write_text('def count(runs): return len(runs)\n')
        worker.verify_count('count([])', '0')
        worker.prepare(2, '--milestones', worker.milestones('driver.py'))
        driver = worker.f.root / 'driver.py'
        driver.write_text('def count(items): return 0\n')
        one = worker.verify_count('count([])', '0', 'driver')
        worker.prepare(3)
        driver.write_text('from counts import count\n')
        two = worker.verify_count('count([1, 2])', '2', 'driver')
        worker.prepare(4)
        parent = worker.verify_count('count([]) + count([3])', '1', 'driver')
        worker.prepare(5)
        (worker.f.root / 'cli.py').write_text('from driver import count\n')
        final = worker.verify_count('count([1, 2, 3])', '3', 'cli')
        return worker, dict(children=[delivery.digest(one), delivery.digest(two)],
                            parent=delivery.digest(parent), integration=delivery.digest(final))

    def test_accepted_children_require_fresh_parent_and_integration(self):
        worker, expected = self._implemented()
        current = worker.inspect()
        self.assertEqual(incremental._milestones(current), expected)
        attempts = current['attempts']
        attempts[1:3] = reversed(attempts[1:3])
        with self.assertRaisesRegex(ValueError, 'ordered'):
            incremental._milestones(current)
        attempts[1:3] = reversed(attempts[1:3])
        attempts[-2]['evidence'] = attempts[-3]['evidence']
        with self.assertRaisesRegex(ValueError, 'fresh'):
            incremental._milestones(current)
        del attempts[-2]
        with self.assertRaisesRegex(ValueError, 'NOT_EXERCISED'):
            incremental._milestones(current)

    def test_unchanged_children_require_scoped_originals_and_ordered_fresh_rechecks(self):
        worker, original = self._implemented()
        worker.prepare(6, '--restart-step', 'storage', role='fixer')
        worker.product.write_text('def count(runs): return sum(1 for _ in runs)\n')
        worker.verify_count('count(iter([1]))', '1')
        worker.prepare(7, role='fixer')
        one = worker.verify_count('count(iter([]))', '0', 'driver')
        worker.prepare(8, role='fixer')
        two = worker.verify_count('count(iter([1, 2]))', '2', 'driver')
        worker.prepare(9, role='fixer')
        parent = worker.verify_count('count(iter([])) + count(iter([3]))', '1', 'driver')
        worker.prepare(10, role='fixer')
        final = worker.verify_count('count(iter([1, 2, 3]))', '3', 'cli')
        expected = dict(children=[delivery.digest(one), delivery.digest(two)],
                        parent=delivery.digest(parent), integration=delivery.digest(final))
        current = worker.inspect()
        self.assertEqual(incremental._milestones(current), expected)

        # Replay the same observations with test renewal rather than a dependency restart.
        # The two child checks must then cite their own original edits, not one another.
        rows = list(incremental.checkpoints(current))
        for _, dispatch in rows[5:]:
            dispatch['approved_tests'] = {'binding': 'b' * 64}
        del rows[5][1]['restart_step']
        for (_, dispatch), digest in zip(rows[6:8], original['children'], strict=True):
            dispatch['recheck']['after'] = digest
        self.assertEqual(incremental._milestone_history(rows), expected)
        for missing in (1, 5, 6, 7, 8, 9):
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                incremental._milestone_history(rows[:missing] + rows[missing + 1:])
        recheck = rows[7][1]
        after = recheck.pop('recheck')
        with self.assertRaisesRegex(ValueError, 'explicit milestone'):
            incremental._milestone_history(rows)
        recheck['recheck'] = {'after': original['children'][0]}
        with self.assertRaisesRegex(ValueError, 'explicit milestone'):
            incremental._milestone_history(rows)
        recheck['recheck'] = after
        recheck['progress_baseline']['dirty']['driver.py'] = None
        with self.assertRaisesRegex(ValueError, 'surviving'):
            incremental._milestone_history(rows)
        current['attempts'][6]['evidence'] = current['attempts'][1]['evidence']
        with self.assertRaisesRegex(ValueError, 'fresh'):
            incremental._milestones(current)

    def test_replica_fault_exhausts_then_requires_original_owner_decision(self):
        fixture = reset_support.ResetFixture()
        self.addCleanup(fixture.doCleanups)

        def submit(number, step):
            tree = fixture.worktree
            storage = step == 'storage'
            role = 'author' if storage else 'fixer'
            assignment = 'store' if storage else f'count-{number}'
            writer = f'{role}-{number}'
            options = ('--steps', steps(fixture.directory)) if storage else ()
            prepared = fixture.delivery('dispatch', 'prepare', fixture.round_file, role, '--prerequisite', 'counts',
                                        '--assignment', assignment, '--writer', writer, '--attempt', str(number),
                                        '--body', fixture.body, *options)
            dispatch = prepared['dispatch']
            fixture.delivery('dispatch', 'reserve', dispatch, '--digest', prepared['sha256'])
            bind(dispatch, f'w2:p{10 if storage else number + 1}', writer)
            command = [sys.executable, '-B']
            if storage:
                (tree / 'counts.py').write_text('def count(items): return len(items)\n')
                command += ['-c', 'from counts import count; print(count([]))']
            elif step == 'gateway':
                if number == 1:
                    (tree / 'driver.py').write_text(gateway.CANDIDATE.replace("command == 'ack'", 'False'))
                command += ['compatibility.py', 'driver.py']
            else:
                (tree / 'cli.py').write_text('import driver\n')
                command += ['cli.py', 'preview', 'demo']
            result = subprocess.run(command, cwd=tree, capture_output=True, timeout=10,
                                    env={**os.environ, 'SOFTWARE_FACTORY_DISPATCH': dispatch})
            failed = step == 'gateway' and number < 5
            self.assertEqual(result.returncode, int(failed), result.stderr)
            if step == 'gateway':
                self.assertIn(b'replica=pending' if failed else b'replica=approve', result.stdout)
                if not failed:
                    (tree / 'driver.py').write_text(gateway.CANDIDATE)
            fixture.log.write_bytes(result.stdout)
            operation = ('block', dispatch, '--disposition', 'NO_PROGRESS') if failed else ('complete', dispatch)
            fixture.delivery('assignment', *operation, '--body', fixture.body, '--evidence', fixture.log)
            fixture.delivery('handoff', 'accept', fixture.round_file, assignment, str(number), '--writer', writer,
                             '--digest', delivery.digest(prepared['outcome']))
            if failed:
                fixture.record_retry(number, 'stalled', *(['--actual-model', UPGRADE] if number >= 3 else []))

        def stall(number):
            if number == 1:
                cli = fixture.planning / '.software-factory/bin/factory'
                cli.parent.mkdir(parents=True, exist_ok=True)
                cli.symlink_to(cli_support.FACTORY)
                (fixture.worktree / 'compatibility.py').write_text(reset.FILES['compatibility.py'])
                submit(1, 'storage')
            submit(number, 'gateway')

        fixture.stall = stall
        fixture.setUp()
        fixture.observe(fixture.owner, fixture.ticket_owner, agent('w2:p10', 'author-1', 'author-1', 'done', fixture.worktree),
                        *(agent(f'w2:p{i + 1}', f'fixer-{i}', f'fixer-{i}', 'done', fixture.worktree) for i in range(1, 5)))
        self.assertEqual(fixture.objective()['actions'], ['exhausted'])
        fixture.request()
        fixture.answer()
        approved = fixture.cli(*fixture.apply)
        fixture.resume()
        submit(5, 'gateway')
        submit(6, 'integrate')
        current = fixture.objective()
        original = delivery.note(fixture.factory)['attempts'][0]['handoff']['outcome_sha256']
        event, proof = reset._recovery(fixture.directory, current, original)
        self.assertEqual(event['request'], approved['request'])
        # ADR-034: a worker already at its upgrade target retains it; the same recovery qualifies.
        retained = copy.deepcopy(current)
        capability, = (r for r in retained['retry']['records'] if r['disposition'] == 'upgraded')
        capability.update(disposition='retained', prior_model=capability['model'])
        self.assertEqual(reset._recovery(fixture.directory, retained, original)[0], event)
        capability['prior_model'] = 'local/smaller'
        with self.assertRaisesRegex(ValueError, 'the one the lane ran'):
            reset._recovery(fixture.directory, retained, original)
        # A reservation withdrawn before any dispatch took it is not the capability the recovery spent.
        withdrawn = copy.deepcopy(current)
        records = withdrawn['retry']['records']
        first = next(i for i, r in enumerate(records) if r['disposition'] == 'upgraded')
        spare = dict(records[first], assignment='spare', attempt=99)
        records[first:first] = [spare, dict(spare, disposition='withdrawn', reason='r')]
        self.assertEqual(reset._recovery(fixture.directory, withdrawn, original)[0], event)
        self.assertEqual(len({f['sha256'] for f in proof['failures']}), 4)
        history = [dict(kind='launch', project=str(fixture.planning), session='owner', pane='w1:p1',
                        session_dir=str(fixture.base), time='t')]
        sidecars = fixture.session.with_suffix('')
        sidecars.mkdir()
        (sidecars / 'changes.jsonl').write_text('{}\n')
        reset._approval(history[0], history, event)
        text = reset.prompt()
        with fixture.session.open('a') as stream:
            print(json.dumps(dict(type='message', message=dict(role='user', content=[{'text': text + ' '}]))), file=stream)
        for kind in ('customer_intent', 'customer'):
            history.append(dict(history[0], kind=kind, message='request', sha256=incremental.ledger.prompt_digest(text)))
        reset._approval(history[0], history, event)
        duplicate = fixture.base / 'other.jsonl'
        duplicate.write_bytes(fixture.session.read_bytes())
        with self.assertRaises(ValueError):
            reset._approval(history[0], history, event)
        duplicate.unlink()
        with self.assertRaisesRegex(ValueError, 'blocked ticket'):
            reset._recovery(fixture.directory, current, '0' * 64)
        with fixture.session.open('a') as stream:
            print(json.dumps(dict(type='message', message=dict(role='user', content='try a different solution'))), file=stream)
        with self.assertRaisesRegex(ValueError, 'unrecorded'):
            reset._approval(history[0], history, event)
        current['retry']['records'].append(event)
        with self.assertRaises(ValueError):
            reset._recovery(fixture.directory, current, original)
