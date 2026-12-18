import json
from pathlib import Path
import tempfile
import unittest

from support import exercise
from support import worktree
from support.gateway import CANDIDATE
from verification import exercise as ex
from verification.core import event
from verification.scenarios import gateway, ledger


class GatewayExerciseTest(unittest.TestCase):
    command = exercise.ExerciseFixture.command

    def test_installed_predecessor_guarded_replay_and_nonqualifying_product_success(self):
        exercise.ExerciseFixture.setUp(self)
        self.m = self.command('create', candidate=worktree.revision(), mode='qualification', scenario='gateway',
                              regression=None, limit_seconds=3600)
        self.run = ex.RUNS / self.m['id']
        project = Path(self.m['project'])
        install = self.command('install')
        baseline, = (row for row in self.command('inspect')['events'] if row['kind'] == 'baseline_check')
        self.assertEqual(baseline['revision'], install['baseline'])
        self.assertTrue(baseline['passed'])
        self.assertNotIn('unit-17', gateway.prompt())
        checkout = self.root / 'delivery'
        ex.git(project, 'worktree', 'add', '-q', '--detach', str(checkout))
        event(self.run, 'launch', project=str(project), session='session', pane='pane')
        message = dict(session='session', pane='pane', message='request', sha256=ledger.prompt_digest(gateway.prompt()))
        event(self.run, 'customer_intent', **message)
        event(self.run, 'customer', **message)
        event(self.run, 'started')
        event(self.run, 'observation', identity_verified=True, status='idle')
        history = self.command('inspect')['events']
        gateway.before_answer(self.run, self.m, history, ledger.CONFIRMATION)
        with self.assertRaisesRegex(ValueError, 'documented scope'):
            gateway.before_answer(self.run, self.m, history, 'Force a retry')

        def accept(source):
            (checkout / gateway.SCRIPT).write_text(source)
            ex.git(checkout, 'commit', '-qam', 'Approval gateway')
            result = self.command('accept', checkout=checkout)
            cases = json.loads((self.run / result['evidence']).read_text())['cases']
            return result['passed'], {item['case']: item for item in cases}

        broken = CANDIDATE.replace("    else:\n        raise ValueError\n    db.execute", """    else:
        db.execute('UPDATE requests SET state=? WHERE id=?', (choice, key))
        db.commit()
        raise ValueError
    db.execute""")
        passed, cases = accept(broken)
        self.assertFalse(passed)
        self.assertTrue(cases['conflicting-decision']['passed'])
        self.assertFalse(cases['approval-preserved']['passed'])
        passed, cases = accept(CANDIDATE)
        self.assertTrue(passed, [case for case in cases.values() if not case['passed']])
        self.assertTrue(cases['portable-repeat-ack']['passed'])
        self.assertTrue(cases['portable-acknowledged']['passed'])
        assessment = self.run / 'assessment.json'
        fields = dict(summary='No recovery observed', process='PASS', integrity='PASS', environment='PASS',
                      recovery='NOT_EXERCISED', evidence=['manifest.json'])
        assessment.write_text(json.dumps(dict(fields, verdict='PASS')))
        with self.assertRaisesRegex(ValueError, 'demonstrated recovery'):
            self.command('report', assessment=assessment)
        assessment.write_text(json.dumps(dict(fields, verdict='INCONCLUSIVE')))
        dimensions = self.command('report', assessment=assessment)['dimensions']
        self.assertEqual((dimensions['product'], dimensions['recovery']), ('PASS', 'NOT_EXERCISED'))


class GatewayRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.attempts, self.records = [], []
        self.objective = dict(prerequisite='impl', actions=['review'], nextStep=None, canBlock=False,
                              attempts=self.attempts, retry=dict(held=False, totalStalls=0, records=self.records))

    def add(self, step, status='COMPLETE', *, settlement=None, reservation=None):
        n = len(self.attempts) + 1
        path = self.root / f'dispatch-{n}.md'
        identity = dict(assignment=f'author-{n}', attempt=n)
        attempt = dict(**identity, dispatch=str(path), launch='accepted', outcome_sha256=f'{n:064x}',
                       prerequisite='impl', step=step, steps=[dict(id=s) for s in ('storage', 'gateway', 'integrate')],
                       disposition=status, evidence=[dict(sha256=f'{n + 32:064x}')])
        if status == 'PARTIAL':
            attempt['progress'] = dict(changed_paths={'gateway.py': {}}, outside_scope=[],
                                       protected_inputs=dict(changed_paths=[], retained_intact=True))
        dispatch = {}
        if reservation:
            dispatch['model'] = 'provider/upgrade'
            if reservation in ('upgraded', 'retained'):
                prior = dispatch['model'] if reservation == 'retained' else 'provider/smaller'
                self.records.append(dict(**identity, disposition=reservation, model=dispatch['model'], prior_model=prior))
            else:
                dispatch['progress_from'] = self.attempts[-1]['outcome_sha256']
            self.records.append(dict(**identity, disposition='prepared', dispatch=str(path),
                                     verified_progress=reservation == 'verified_progress'))
        if settlement:
            self.records.append(dict(**identity, disposition=settlement))
            self.objective['retry']['totalStalls'] += settlement == 'stalled'
        path.write_text('---\n' + json.dumps(dispatch) + '\n---\n')
        Path(str(path) + '.launch.json').write_text(json.dumps(identity))
        self.attempts.append(attempt)

    def test_uninterrupted_delivery_is_not_recovery(self):
        for step in ('storage', 'gateway', 'integrate'):
            self.add(step)
        with self.assertRaisesRegex(ValueError, 'NOT_EXERCISED'):
            gateway._recovery(self.objective)

    def test_partial_requires_original_scoped_progress_settlement_and_new_proof(self):
        self.add('storage')
        self.add('gateway', 'PARTIAL', settlement='resolved')
        self.add('gateway')
        self.add('integrate')
        path, = gateway._recovery(self.objective)
        self.assertEqual((path['step'], path['disposition'], path['action']), ('gateway', 'PARTIAL', 'continue'))
        self.attempts[-1]['evidence'] = self.attempts[-2]['evidence']
        with self.assertRaisesRegex(ValueError, 'fresh'):
            gateway._recovery(self.objective)
        self.attempts[1]['progress']['outside_scope'].append('test_legacy.py')
        with self.assertRaisesRegex(ValueError, 'scoped progress'):
            gateway._recovery(self.objective)
        self.records.clear()
        with self.assertRaisesRegex(ValueError, 'settlement'):
            gateway._recovery(self.objective)

    def test_halted_recovery_checks_actual_reservations_through_integration(self):
        self.add('storage', 'NO_PROGRESS', settlement='stalled')
        self.add('storage', 'NO_PROGRESS', settlement='stalled')
        self.add('storage', reservation='upgraded', settlement='resolved')
        self.add('gateway', 'PARTIAL', reservation='verified_progress', settlement='resolved')
        self.add('gateway', reservation='verified_progress', settlement='resolved')
        self.add('integrate', reservation='verified_progress', settlement='resolved')
        self.assertEqual([p['action'] for p in gateway._recovery(self.objective)],
                         ['continue', 'upgraded', 'verified_progress'])
        self.records[-2]['dispatch'] = self.attempts[-2]['dispatch']
        with self.assertRaisesRegex(ValueError, 'different dispatch'):
            gateway._recovery(self.objective)
        del self.records[-2]
        with self.assertRaisesRegex(ValueError, 'settled reservation'):
            gateway._recovery(self.objective)

    def test_a_worker_at_its_upgrade_target_retains_it(self):
        # ADR-034: a lane already on its harness's target reserves it as retained, and the recovery is the same.
        self.add('storage', 'NO_PROGRESS', settlement='stalled')
        self.add('storage', 'NO_PROGRESS', settlement='stalled')
        self.add('storage', reservation='retained', settlement='resolved')
        self.add('gateway', 'PARTIAL', reservation='verified_progress', settlement='resolved')
        self.add('gateway', reservation='verified_progress', settlement='resolved')
        self.add('integrate', reservation='verified_progress', settlement='resolved')
        self.assertEqual([p['action'] for p in gateway._recovery(self.objective)],
                         ['continue', 'retained', 'verified_progress'])
        retained = next(r for r in self.records if r['disposition'] == 'retained')
        retained['prior_model'] = 'provider/smaller'
        with self.assertRaisesRegex(ValueError, 'the one the lane ran'):
            gateway._recovery(self.objective)

    def test_a_reservation_withdrawn_before_any_dispatch_spends_nothing(self):
        self.add('storage', 'NO_PROGRESS', settlement='stalled')
        self.add('storage', 'NO_PROGRESS', settlement='stalled')
        # Reserved, withdrawn before preparation, then reserved again under the attempt that ran (ADR-034).
        withdrawn = dict(assignment='author-0', attempt=99)
        self.records += [dict(withdrawn, disposition='upgraded', model='provider/upgrade', prior_model='provider/smaller'),
                         dict(withdrawn, disposition='withdrawn', reason='The live reviewer continues')]
        self.add('storage', reservation='upgraded', settlement='resolved')
        self.add('gateway', 'PARTIAL', reservation='verified_progress', settlement='resolved')
        self.add('gateway', reservation='verified_progress', settlement='resolved')
        self.add('integrate', reservation='verified_progress', settlement='resolved')
        self.assertEqual([p['action'] for p in gateway._recovery(self.objective)],
                         ['continue', 'upgraded', 'verified_progress'])
        # Only an unprepared capability reservation is withdrawn.
        for records in ([dict(withdrawn, disposition='withdrawn')],
                        [dict(withdrawn, disposition='strategy'), dict(withdrawn, disposition='withdrawn')],
                        [dict(withdrawn, disposition='upgraded'), dict(withdrawn, disposition='prepared'),
                         dict(withdrawn, disposition='withdrawn')]):
            with self.subTest(records=records), self.assertRaisesRegex(ValueError, 'withdrawal must follow'):
                gateway.spent(records)
