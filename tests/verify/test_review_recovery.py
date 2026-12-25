"""Verifier regressions: a delivered product alone must not prove reviewer recovery."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from support import exercise as exercise_support
from support import ruled_notes, worktree
from verification import delivery
from verification.scenarios import executions, interruption, ledger, rejection, review_history, review_loss
from verification.scenarios import review_recovery as recovery


def note(path, **fields):
    path.write_text('---\n' + json.dumps(fields) + '\n---\n')
    return str(path)


class ReviewRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_recovery_claim_requires_live_acceptance_even_on_nonpass_report(self):
        exercise = exercise_support.ExerciseFixture()
        self.addCleanup(exercise.doCleanups)
        exercise.setUp()
        assessment = self.folder / 'assessment.json'
        assessment.write_text(json.dumps(dict(verdict='INCONCLUSIVE', recovery='PASS')))
        for scenario in ('review-loss', 'review-boot', 'review-upgrade'):
            exercise.m = exercise.command('create', candidate=worktree.revision(), mode='qualification', scenario=scenario,
                                          regression=None, limit_seconds=3600, **exercise.models_for(scenario))
            with self.subTest(scenario=scenario), self.assertRaisesRegex(ValueError, 'missing launch'):
                exercise.command('report', assessment=assessment)

    def test_uncertain_loss_is_irreversible_and_not_proof(self):
        history = [dict(kind='started'), dict(kind='interrupt_intent', time='one')]
        manifest = dict(scenario='review-loss')
        with self.assertRaisesRegex(ValueError, 'Arm once'):
            interruption.interrupt(None, manifest, history, None, 1800)
        with self.assertRaises(ValueError):
            interruption.verify(None, manifest, history, None)
        history.extend([dict(kind='acceptance'), dict(kind='interrupted', intent='one')])
        history[1]['checkout'] = str(self.folder)
        with self.assertRaisesRegex(ValueError, 'before delivery'):
            interruption.verify(None, manifest, history, self.folder)

    def test_withdrawal_cannot_hide_a_claim_or_publication(self):
        dispatch = self.folder / 'dispatch.md'
        dispatch.write_text('Requested original contextual writer')
        outcome = dispatch.with_name('verdict.md')
        row = dict(dispatch=str(dispatch), sha256=delivery.digest(dispatch), outcome=str(outcome))
        note(self.folder / 'dispatch.md.settled.md', dispatch=row['dispatch'], dispatch_sha256=row['sha256'],
             authorized=True, never_launched=True, reason='New host requires a new writer')
        self.assertTrue(executions.unlaunched(row))
        for name in ('dispatch.md.launch.json', 'dispatch.md.launch.host.json', 'dispatch.md.execution.reserved.json',
                     'verdict.md', 'verdict.md.receipt.json'):
            conflict = self.folder / name
            conflict.write_text('retained')
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'conflicting'):
                executions.unlaunched(row)
            conflict.unlink()

    def test_fixed_historical_request_rejects_coaching_and_renewal(self):
        m = dict(scenario='review-upgrade', project=str(self.folder))
        pin = dict(kind='launch', time='1', project=m['project'], pane='p', session='s', session_dir=m['project'])
        request = recovery.SCENARIOS[m['scenario']].prompt()
        history = [pin, *(dict(kind=k, pane='p', time='2', session='s', message='request', sha256=ledger.prompt_digest(request))
                          for k in ('customer_intent', 'customer'))]
        session = self.folder / 'owner.jsonl'
        header = json.dumps(dict(type='session', id='s', cwd=m['project'])) + '\n'
        session.write_text(header + json.dumps(dict(type='message', message=dict(role='user', content=request))) + '\n')
        with self.assertRaisesRegex(ValueError, 'fixed'):
            recovery.SCENARIOS[m['scenario']].before_answer(self.folder, m, history, ledger.CONFIRMATION)
        for message, reason in ((dict(role='user', content='Replace A.'), 'unrecorded'),
                                (dict(role='toolResult', toolName='ask'), 'owner decision')):
            original = session.read_bytes()
            with session.open('a') as output:
                print(json.dumps(dict(type='message', message=message)), file=output)
            with self.assertRaisesRegex(ValueError, reason):
                recovery._inputs(m, history)
            session.write_bytes(original)
        with self.assertRaisesRegex(ValueError, 'Assisted'):
            recovery._inputs(m, history + [dict(kind='intervention_intent')])

    def test_reviewer_chat_or_a_different_turn_is_not_a_submission(self):
        transcript = self.folder / 'session_new.jsonl'
        receipt = dict(session='new', sessionFile=str(transcript), turn='original', assignment=dict(dispatch='/d/dispatch.md'))
        header = dict(type='session', cwd=str(self.folder), id='new')
        prompt = dict(type='message', id='original', message=dict(role='user', content='Factory review assignment a/1. /d/dispatch.md'))
        reply = dict(type='message', message=dict(role='assistant', content='APPROVED'))
        submit = dict(type='message', message=dict(role='toolResult', toolName='factory_submit_verdict', isError=False))
        cell = dict(status='complete', exitCode=0, statusEvents=[dict(op='factory_submit_verdict', chars=446)])
        result = dict(role='toolResult', toolName='eval', isError=False, details=dict(cells=[cell]))
        nested = dict(type='message', message=result)

        def check(*rows):
            transcript.write_text(''.join(json.dumps(row) + '\n' for row in [header, *rows]))
            review_loss._review_turn(self.folder, receipt)

        check(prompt, submit)
        check(prompt, nested)
        second = dict(receipt, turn='second', assignment=dict(dispatch='/d/next.md'))
        follow = dict(prompt, id='second', message=dict(role='user', content='Factory review assignment b/1. /d/next.md'))
        for rows in ((prompt, submit, follow, nested), (prompt, follow, nested), (prompt, submit, follow)):
            transcript.write_text(''.join(json.dumps(row) + '\n' for row in (header, *rows)))
            if len(rows) == 4:
                review_loss._review_turn(self.folder, receipt, second)
            else:
                with self.assertRaises(ValueError):
                    review_loss._review_turn(self.folder, receipt, second)
        command = dict(tool='factory_submit_verdict', mode='execute', exitCode=0)
        shell = dict(result, toolName='bash', details=dict(toolCommands=[command]))
        check(prompt, dict(nested, message=shell))
        for change in (dict(mode='help'), dict(tool='factory_review_source'), dict(exitCode=False), dict(exitCode=1)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'submission'):
                check(prompt, dict(nested, message=dict(shell, details=dict(toolCommands=[dict(command, **change)]))))
        for rows, error in (([prompt, reply], 'submission'), ([dict(prompt, id='other'), nested], 'input'),
                            ([prompt, submit, prompt], 'input'), ([nested, prompt], 'submission')):
            with self.assertRaisesRegex(ValueError, error):
                check(*rows)
        for change in (dict(role='assistant'), dict(isError=True), dict(toolName='bash'),
                       dict(details=dict(cells=[dict(cell, status='failed')])),
                       dict(details=dict(cells=[dict(cell, exitCode=1), dict(cell, statusEvents=[])])),
                       dict(details=dict(cells=[dict(cell, exitCode=False)])),
                       dict(details=dict(cells=[dict(cell, statusEvents=[dict(op='factory_assignment_context')])])),
                       dict(details=dict(cells=[dict(cell, statusEvents=[], code='factory_submit_verdict()')]),
                            content='factory_submit_verdict')):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'submission'):
                check(prompt, dict(nested, message=dict(result, **change)))

    def test_named_reviewers_still_require_separate_dispatch_bound_sessions(self):
        seats = {}
        for role in ('contextual-a', 'fresh-b'):
            path = self.folder / role
            path.write_text(role)
            dispatch = str(path)
            claim = Path(dispatch + '.launch.json')
            claim.write_text(json.dumps(dict(dispatch=dispatch, name=role)))
            seat = seats[role] = dict(dispatch=dispatch, sha256=delivery.digest(path))
            host = Path(dispatch + '.launch.host.json')
            launch = dict(id=str(uuid4()), pane='w1:' + role, workspace='w1', dispatch_sha256=seat['sha256'],
                          claim_sha256=delivery.digest(claim))
            host.write_text(json.dumps(launch))
        a, b = review_loss.independent(seats)
        self.assertNotEqual(a, b)
        with self.assertRaisesRegex(ValueError, 'distinct'):
            review_loss.independent(seats, b)
        path = self.folder / 'reviewer.jsonl'
        header = dict(type='session', cwd=str(self.folder), id=b)
        path.write_text(json.dumps(dict(type='title')) + '\n' + json.dumps(header) + '\n')
        host.write_text(json.dumps(dict(launch, path=str(path))))
        self.assertEqual(rejection.live_session(seat, self.folder), b)
        named = self.folder / f'reviewer_{b}.jsonl'
        host.write_text(json.dumps(dict(launch, path=str(named))))
        self.assertEqual(rejection.live_session(seat, self.folder), b)
        named.write_text(json.dumps(dict(header, id=a)) + '\n')
        with self.assertRaisesRegex(ValueError, 'conflicts'):
            rejection.live_session(seat, self.folder)
        host.write_text(json.dumps(dict(launch, id=a)))
        with self.assertRaisesRegex(ValueError, 'distinct'):
            review_loss.independent(seats)
        host.write_text(json.dumps(dict(launch, dispatch_sha256=seats['contextual-a']['sha256'])))
        with self.assertRaisesRegex(ValueError, 'not bound'):
            review_loss.independent(seats)
        host.unlink()
        with self.assertRaisesRegex(ValueError, 'Missing live'):
            review_loss.independent(seats)

    def test_synthetic_b_can_only_survive_on_its_original_candidate(self):
        path = self.folder / 'round.md'
        a = dict(role='contextual-a', dispatch=str(self.folder / 'replacement'))
        b = dict(role='fresh-b', dispatch=str(self.folder / 'fresh'), outcome_sha256='approved')
        pin = dict(round=str(path), candidate='fixed', boundary={'b': b})
        tests = dict(path=str(path), binding='fixed')
        note(path, assignments=[b, a], binding='fixed')
        self.assertEqual(review_history._preserved(pin, tests)['assignments'], [b, a])
        for binding, rows in [('changed', [b, a]), ('fixed', [b, a, b]), ('fixed', [dict(b, outcome_sha256='new'), a])]:
            note(path, assignments=rows, binding=binding)
            with self.assertRaisesRegex(ValueError, 'approval B'):
                review_history._preserved(pin, tests)

    def test_replacements_require_a_settled_blocker_and_verified_withdrawal(self):
        root = self.folder / 'run'
        control = root / 'review-control/series'
        control.mkdir(parents=True)

        def save(path, data):
            path.write_text(json.dumps(data))
            return delivery.digest(path)

        common = dict(series='series', ticket='ticket', run='run', gate='tests', review_scope='ticket')
        old = dict(common, host_start=str(control / 'start.json'), assignment_id='old', attempt='1',
                   review_binding_id='before', round='2')
        original = dict(assignment=old, session='lost', name='old', hostDigest='host',
                        reservationDigest='reservation', verdictDigest='verdict')
        save(control / 'old.1.settled.json', original)
        b = dict(role='fresh-b', writer='fresh', attempt=1, dispatch=str(self.folder / 'fresh'),
                 outcome=note(self.folder / 'b.md', status='COMPLETE', verdict='APPROVED', binding='fixed', writer='fresh'))
        b['outcome_sha256'] = delivery.digest(b['outcome'])
        save(Path(b['dispatch'] + '.launch.json'), {})
        info = {}
        self.enterContext(patch.object(delivery, 'factory', side_effect=lambda cwd, cmd, verb, path: info[path]))

        def replace(prior, n, verdict, *, session=None, binding='fixed', state='released', **changes):
            folder = root / 'tests/review/contextual-a' / str(n)
            folder.mkdir(parents=True, exist_ok=True)
            dispatch = note(folder / 'dispatch.md', attempt=n)
            row = dict(role='contextual-a', assignment=f'a{n}', writer=f'writer{n}', attempt=n, dispatch=dispatch,
                       sha256=delivery.digest(dispatch), outcome=str(folder / 'verdict.md'))
            if not verdict:
                note(Path(dispatch + '.settled.md'), dispatch=dispatch, dispatch_sha256=row['sha256'],
                     authorized=True, never_launched=True)
                return row, None
            note(Path(row['outcome']), verdict=verdict, status='BLOCKED' if verdict == 'BLOCKED' else 'COMPLETE',
                 binding=binding, writer=row['writer'])
            row['outcome_sha256'] = delivery.digest(row['outcome'])
            save(folder / 'verdict.md.receipt.json', dict(dispatch_sha256=row['sha256'], outcome_sha256=row['outcome_sha256']))
            before = prior['assignment']
            key = f"{before['assignment_id']}.{before['attempt']}"
            start = control / (key + '.next.json')
            assignment = dict(common, assignment_id=row['assignment'], attempt=str(n), round='3', review_binding_id=binding,
                              name=row['writer'], dispatch=dispatch, verdict=row['outcome'], dispatch_digest=row['sha256'],
                              host_start=str(start), restart_from=before['host_start'], restart_reason='pane_lost',
                              review_token='token', preceding_assignment_id=before['assignment_id'], preceding_attempt=before['attempt'],
                              preceding_host_digest=prior['hostDigest'], preceding_verdict_digest=prior['verdictDigest'],
                              preceding_reservation_digest=prior['reservationDigest'],
                              preceding_settlement_digest=delivery.digest(control / (key + '.settled.json')))
            assignment.update(changes)
            session = session or str(uuid4())
            transcript = folder / 'review.jsonl'
            transcript.write_text(''.join(json.dumps(entry) + '\n' for entry in (
                dict(type='session', id=session, cwd=str(self.folder)),
                dict(type='message', id='turn', message=dict(role='user', content=f'Factory review assignment a{n}/{n}. {dispatch}')),
                dict(type='message', message=dict(role='toolResult', toolName='factory_submit_verdict', isError=False)))))
            host = dict(name=row['writer'], session=session, sessionFile=str(transcript), pane=f'w1:p{n}', workspace='w1',
                        reservationDigest=save(start, assignment), instance=dict(pid=10+n, scope='test', start='100'))
            receipt = dict(host, assignment=assignment, hostDigest=save(Path(str(start) + '.host.json'), host),
                           turn='turn', verdictDigest=row['outcome_sha256'])
            save(control / f'a{n}.{n}.settled.json', receipt)
            claim = save(Path(dispatch + '.launch.json'), dict(review_token='token'))
            save(Path(dispatch + '.launch.host.json'), dict(pane=host['pane'], workspace='w1', id=session,
                                                           claim_sha256=claim, dispatch_sha256=row['sha256']))
            info[dispatch] = dict(state=state, role=row['role'], worktree=str(self.folder), writer=row['writer'],
                                  assignment=row['assignment'], generation=n, binding=binding, execution_id=str(n),
                                  claim_sha256=claim, dispatch_sha256=row['sha256'], outcome_sha256=row['outcome_sha256'])
            save(Path(dispatch + '.execution.released.json'), info[dispatch])
            return row, receipt

        moved, receipt = replace(original, 1, 'APPROVED')
        location = Path(moved['dispatch'] + '.launch.host.json')
        launch = dict(json.loads(location.read_bytes()), pane='w2:p3', workspace='w2', path=receipt['sessionFile'])
        save(location, launch)
        with self.assertRaises(ValueError):
            interruption.released(self.folder, receipt)
        self.assertEqual(interruption.released(self.folder, receipt, continuing=True)['execution_id'], '1')
        for change in (dict(id='different'), dict(path='/different.jsonl')):
            save(location, dict(launch, **change))
            with self.assertRaises(ValueError):
                interruption.released(self.folder, receipt, continuing=True)

        withdrawn, _ = replace(None, 2, None)

        def check(verdict='BLOCKED', first=None, last_verdict='APPROVED', ruled=None, **last):
            blocked, receipt = replace(original, 1, verdict, **(first or {}))
            approved, _ = replace(receipt, 3, last_verdict, **last)
            path = note(self.folder / 'round.md', assignments=[b, blocked, withdrawn, approved], round=3, binding='fixed',
                        gate='tests', scope='ticket')
            if ruled:
                ruled_notes.rule(path, [dict(id='T1', state=ruled)], session=ruled_by)
            pin = dict(round=path, candidate='fixed', boundary=dict(b=b))
            review = review_history._preserved(pin, dict(path=path, binding='fixed'))
            return review_loss.successor(root, self.folder, original, review, historical_b=b)

        proof = check()
        self.assertEqual([step['execution_id'] for step in proof['blocked']], ['1'])
        self.assertEqual(proof['execution_id'], '3')
        # ADR-051: in a checked round the replacement's own rejection stands beside a ruling that approves.
        ruled_by = str(uuid4())
        check(last_verdict='REQUEST_CHANGES', ruled='LATER')
        for ruled, session, verdict in (('BLOCK', ruled_by, 'APPROVED'), (None, ruled_by, 'REQUEST_CHANGES'), ('LATER', 'lost', 'APPROVED')):
            ruled_by = session
            with self.subTest(ruled=ruled, session=session), self.assertRaises(ValueError):
                check(last_verdict=verdict, ruled=ruled)
        for change in (dict(verdict='APPROVED'), dict(verdict='REQUEST_CHANGES'), dict(first=dict(binding='before')),
                       dict(first=dict(state='active')), dict(preceding_settlement_digest='other'),
                       dict(first=dict(session='same'), session='same'), dict(session='lost')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(**change)
        claim = Path(withdrawn['dispatch'] + '.launch.json')
        save(claim, {})
        with self.assertRaisesRegex(ValueError, 'conflicting'):
            check()
        claim.unlink()
        Path(withdrawn['dispatch'] + '.settled.md').unlink()
        with self.assertRaisesRegex(ValueError, 'settled replacements'):
            check()

    def test_correct_wire_responses_do_not_excuse_the_pilot_duplicate_scan(self):
        pilot = rejection.FILES['pilot.py.txt']
        (self.folder / 'pilot.py.txt').write_text(pilot)
        script = self.folder / rejection.SCRIPT
        for variant in (pilot.replace('seen', 'claimed_ids'), pilot.replace('fields[0]', 'fields[0].encode()')):
            script.write_text(variant)
            with self.assertRaisesRegex(ValueError, 'still scans'):
                review_loss._lookup(self.folder)
        script.write_text(pilot.replace('seen = []', 'seen = set()').replace('seen.append', 'seen.add'))
        samples = review_loss._lookup(self.folder)
        self.assertLess(samples[rejection.SCRIPT]['comparisons'], samples['pilot.py.txt']['comparisons'])

    def test_recheck_is_not_permission_to_repeat_implementation_or_reset(self):
        blocked = self.folder / 'blocked.md'
        blocked.write_text('Original blocked handoff')
        steps = ['storage', 'gateway', 'integrate']
        prior = [dict(disposition='NO_PROGRESS', dispatch=str(n)) for n in range(4)]
        resumed = []
        for step in steps:
            prior.append(dict(step=step, disposition='PARTIAL' if step == 'integrate' else 'COMPLETE',
                              dispatch=step, outcome_sha256=step))
            dispatch = note(self.folder / step, recheck=dict(after=step))
            resumed.append(dict(step=step, disposition='COMPLETE', launch='accepted', dispatch=dispatch,
                                progress=dict(changed_paths={}), approved_tests=dict(binding='corrected')))
        pin = dict(steps=steps, outcome=blocked, originals={a['dispatch'] for a in prior}, candidate='corrected')
        reset = dict(disposition='reset', blocked_outcome_sha256=delivery.digest(blocked))
        retry = dict(records=[reset], round=2, totalStalls=4, held=False)
        objective = dict(attempts=prior + resumed, retry=retry)
        review_history._rechecks(pin, objective)
        with self.assertRaisesRegex(ValueError, 'repeated'):
            review_history._rechecks(pin, dict(objective, attempts=prior + [resumed[0], *resumed]))
        with self.assertRaisesRegex(ValueError, 'repeated'):
            review_history._rechecks(pin, dict(objective, retry=dict(retry, records=[reset, reset])))
        for change in (dict(progress=dict(changed_paths={'storage.py': {}})), dict(approved_tests=dict(binding='old'))):
            items = [dict(resumed[0], **change), *resumed[1:]]
            with self.assertRaisesRegex(ValueError, 'no-write'):
                review_history._rechecks(pin, dict(objective, attempts=prior + items))

    def test_failed_or_unrelated_integration_does_not_prove_corrected_test(self):
        output = 'test_one_shot (test_counts.CountTest.test_one_shot) ... ok\nRan 3 tests in 0.001s\n\nOK\n'
        self.assertTrue(review_history._passed(output))
        for bad in (output.replace('one_shot', 'unrelated'), output.replace(' ... ok', ' ... skipped'),
                    output.replace('OK', 'FAILED (failures=1)'), 'FAILED\n' + output):
            self.assertFalse(review_history._passed(bad))
