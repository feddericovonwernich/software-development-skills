"""VF-118 verifier: a delivered product alone does not prove the dispute recovered as #63 requires.

Each check runs on a small synthetic completed history of originals. The checks other scenarios own and
test (the closure chain, the contextual successor chain and released executions) are stubbed here.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from support import exercise as exercise_support, ruled_notes, worktree
from verification import delivery, qualify
from verification.fixtures.dispute_fixture import BROKEN, FIXER, REVIEW, TEST
from verification.scenarios import dispute, executions, incremental, interruption, ledger, review_loss

GREEN = 'test_one_shot (test_counts.CountTest.test_one_shot) ... ok\nRan 3 tests in 0.001s\n\nOK\n'


def note(path, **fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('---\n' + json.dumps(fields) + '\n---\n')
    return str(path)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return str(path)


def git(cwd, *args):
    return subprocess.run(['git', '-C', cwd, *args], check=True, capture_output=True, text=True,
                          env=dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.invalid',
                                   GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.invalid')).stdout.strip()


class DisputeVerifierTest(unittest.TestCase):
    """A correctly completed history passes; each guarded violation fails."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.folder / 'run-root'
        self.checkout = self.folder / 'delivery'
        self.checkout.mkdir()
        git(self.checkout, 'init', '-q', '-b', 'main')
        (self.checkout / 'counts.py').write_text('def count(records):\n    return 0\n')
        git(self.checkout, 'add', 'counts.py')
        git(self.checkout, 'commit', '-qm', 'Baseline')
        self.baseline = git(self.checkout, 'rev-parse', 'HEAD')
        self.deliver('def count(records):\n    return sum(1 for _ in records)\n', TEST)
        self.history()

    def deliver(self, implementation, test):
        (self.checkout / 'counts.py').write_text(implementation)
        (self.checkout / 'test_counts.py').write_text(test)
        git(self.checkout, 'add', 'counts.py', 'test_counts.py')
        git(self.checkout, 'commit', '-qm', 'Deliver')
        self.head = git(self.checkout, 'rev-parse', 'HEAD')

    def evidence(self, name, text):
        path = self.root / 'evidence' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return {'path': str(path.relative_to(self.root)), 'sha256': delivery.digest(path)}

    def seat(self, folder, role, writer, verdict, sources=()):
        dispatch = note(self.root / folder / role / 'dispatch.md', writer=writer)
        save(Path(dispatch + '.launch.json'), {})
        save(Path(dispatch + '.audit.json'), dict(sources=[dict(source_ref=ref) for ref in sources]))
        outcome = note(self.root / folder / role / 'verdict.md', verdict=verdict, status='COMPLETE', writer=writer,
                       binding=folder.removesuffix('-review'))
        return dict(role=role, writer=writer, attempt=1, assignment=writer, dispatch=dispatch, sha256=delivery.digest(dispatch),
                    outcome=outcome, outcome_sha256=delivery.digest(outcome))

    def review(self, folder, gate, scope, number, binding, seats, manifest=None):
        fields = dict(gate=gate, scope=scope, round=number, binding=binding, assignments=seats)
        if manifest is not None:
            fields['manifest'] = save(self.root / folder / 'binding.json', manifest)
        return note(self.root / folder / 'round.md', **fields)

    def history(self):
        root = self.root
        shutil.rmtree(root, ignore_errors=True)
        self.test = self.evidence('test_counts.py', TEST)
        log = self.evidence('baseline.log', 'revision=baseline\nFAILED (failures=2)\n')
        a = self.seat('seeded', 'contextual-a', 'seeded-a', 'REQUEST_CHANGES')
        b = self.seat('seeded', 'fresh-b', 'seeded-b', 'APPROVED')
        seeded = self.review('seeded', 'tests', 'slice-01', 3, 'seeded', [a, b])
        outcome = root / 'blocked.md'
        outcome.write_text('BLOCKED')
        first = dict(record='record', handoff=dict(outcome_sha256=delivery.digest(outcome)))
        journal = note(self.folder / 'factory-run.md', attempts=[first, dict(record='record')])
        retries = [note(root / 'retries' / FIXER / f'record-{n:06}.md', disposition='stalled') for n in (1, 2)]
        note(root / 'retries' / REVIEW / 'record-000001.md', disposition='resolved')
        self.inputs = dict(artifact=[self.test], technical_artifact=self.test['path'], evidence=[log], revision=self.baseline,
                           proof=dict(baseline='red', baseline_status='passed', baseline_setup_status='passed',
                                      baseline_evidence=log['path'], baseline_setup_evidence=log['path']))
        prior = [a['outcome_sha256'], b['outcome_sha256']]
        self.fresh = self.seat('rebound', 'fresh-b', 'rebound-b', 'APPROVED', sources=['requirements'])
        rebound = self.review('rebound', 'tests', 'slice-01', 4, 'rebound',
                              [self.seat('rebound', 'contextual-a', 'rebound-a', 'APPROVED'), self.fresh], self.inputs)
        self.disposition = Path(a['outcome'] + '.disposition.json')
        save(self.disposition, dict(verdict_sha256=a['outcome_sha256'], round=3, binding='seeded', disposition='disputed_scope',
                                    technical_sha256=self.test['sha256'], reason='Candidate GREEN is later', finding_refs=[]))
        os.utime(self.disposition, ns=(1, 1))
        dispatch = note(root / 'code/author/dispatch.md', approved_tests=dict(path=rebound, binding='rebound'))
        producer = self.review('code', 'code', 'slice-01', 1, 'produce', [dict(role='author', dispatch=dispatch)])
        green = self.evidence('green.log', GREEN)
        code = self.review('code-review', 'code', 'slice-01', 2, 'code',
                           [self.seat('code-review', 'contextual-a', 'code-a', 'APPROVED'),
                            self.seat('code-review', 'fresh-b', 'code-b', 'APPROVED')])
        cumulative = self.review('cumulative', 'code', 'cumulative', 1, 'cumulative',
                                 [self.seat('cumulative', 'contextual-a', 'cumulative-a', 'APPROVED'),
                                  self.seat('cumulative', 'fresh-b', 'cumulative-b', 'APPROVED')])
        self.rounds = [seeded, rebound, producer, code, cumulative]
        self.brief()
        failed = self.evidence('broken_test_counts.py', BROKEN)
        self.pin = dict(checkout=str(self.checkout), baseline=self.baseline, round=seeded, binding='seeded', a=a['outcome'],
                        b=b['outcome'], journal=journal, attempt=first, outcome=str(outcome), record='record',
                        retries=retries, corrected_test=str(root / self.test['path']), failed_test=str(root / failed['path']),
                        settlement='settlement', verdicts=prior,
                        originals={path: delivery.digest(path) for path in (seeded, a['outcome'], b['outcome'])})
        self.closure = dict(revision=self.head, rounds=[
            dict(gate='tests', scope='slice-01', path=rebound, binding='rebound', inspection=dict(inputs=self.inputs)),
            dict(gate='code', scope='slice-01', path=code, binding='code',
                 inspection=dict(inputs=dict(proof=dict(behavior_evidence=green['path'])))),
            dict(gate='code', scope='cumulative', path=cumulative, binding='cumulative', inspection=dict(inputs={}))])
        self.events = [dict(kind='anchor'), dict(kind='accepted_checkout', evidence_sha256='replay')]

    def brief(self):
        note(self.root / 'ticket-run.md', rounds=self.rounds)

    def verify(self):
        run = self.folder / 'run'
        (run / 'evidence').mkdir(parents=True, exist_ok=True)
        with patch.object(dispute, '_pin', return_value=self.pin), \
                patch.object(delivery, 'current', return_value=(self.root, self.closure)), \
                patch.object(interruption, 'original_settlement', return_value=(dict(session='seeded'), None, None)), \
                patch.object(interruption, 'released', return_value={}), \
                patch.object(review_loss, 'successor', return_value=dict(execution_id='replacement')), \
                patch.object(executions, 'releases', return_value={}), \
                patch.object(qualify, 'retained', return_value={}):
            path = dispute.verify(run, dict(scenario='review-dispute'), self.events, self.checkout)
        return json.loads((run / path).read_bytes())

    def violates(self, pattern):
        with self.assertRaisesRegex(ValueError, pattern):
            self.verify()

    def setUpInputs(self, messages=None, tools=()):
        prompt = [ledger.prompt_digest(dispute.prompt())]
        self.enterContext(patch.object(qualify, 'customer_messages', return_value=prompt if messages is None else messages))
        self.enterContext(patch.object(incremental, 'messages', return_value=[(dict(toolName=t), b'') for t in tools]))

    def edit(self, path, **changes):
        fields = delivery.note(path)
        fields.update(changes)
        note(Path(path), **fields)

    def manifest(self, **changes):
        path = Path(delivery.note(self.rounds[1])['manifest'])
        save(path, dict(json.loads(path.read_bytes()), **changes))

    def test_a_completed_recovery_passes(self):
        self.setUpInputs()
        proof = self.verify()
        self.assertEqual((proof['disposition'], proof['tests'], proof['rounds']), ('disputed_scope', 'rebound', [4]))
        self.assertIn('Ran 3 tests', proof['replay'])

    def test_the_rounds_after_the_seeded_one_may_be_checked(self):
        """B9: the seeded rejection stays as it was judged; the re-review and the code review have a checker each."""
        self.setUpInputs()
        rebound, code = self.rounds[1], self.rounds[3]
        ruled_notes.rule(rebound, [dict(id='T1-1', state='LATER')])
        self.verify()
        a = ruled_notes.republish(code, delivery.note(code)['assignments'][0], verdict='REQUEST_CHANGES', findings=[dict(id='F1')])
        self.violates('approved code review of slice-01')
        ruled_notes.rule(code, [{'id': 'C1-1', 'state': 'UNPROVEN', 'from': [f"{a['outcome_sha256']}:F1"]}])
        self.verify()
        self.edit(rebound, ruling_rule=None)
        self.violates('Expected only reviews')

    def test_the_customer_gave_only_the_request(self):
        self.setUpInputs(messages=[ledger.prompt_digest(dispute.prompt()), 'hint'])
        self.violates('one original customer request')

    def test_no_owner_decision(self):
        self.setUpInputs(tools=['ask'])
        self.violates('owner decision')

    def test_no_live_fault(self):
        self.setUpInputs()
        self.events.insert(0, dict(kind='interrupt_intent'))
        self.violates('without a live fault')

    def test_the_seeded_originals_pin_and_ledger_are_unchanged(self):
        self.setUpInputs()
        cases = [
            (lambda: note(self.root / 'retries' / FIXER / 'record-000003.md', disposition='stalled'), 'fixer ledger'),
            (lambda: note(self.root / 'retries' / REVIEW / 'record-000002.md', disposition='reset'), 'reset'),
            (lambda: self.edit(self.pin['journal'], attempts=[dict(self.pin['attempt'], record='other'),
                                                               dict(record='record')]), 'seeded BLOCKED'),
            (lambda: self.edit(self.pin['journal'], attempts=[self.pin['attempt']]), 'seeded BLOCKED'),
            (lambda: self.edit(self.pin['a'], verdict='APPROVED'), 'original changed'),
        ]
        for change, pattern in cases:
            self.history()
            change()
            with self.subTest(pattern=pattern):
                self.violates(pattern)

    def test_the_rejection_is_disposed_before_the_next_round(self):
        self.setUpInputs()
        save(self.disposition, dict(json.loads(self.disposition.read_bytes()), disposition='artifact_defect'))
        self.violates('does not route')
        self.history()
        os.utime(self.disposition, ns=(2 ** 62, 2 ** 62))
        self.violates('does not route')
        self.history()
        self.disposition.unlink()
        self.violates('Missing the recorded disposition')

    def test_the_refused_binding_is_never_reused_and_the_corrected_one_is_complete(self):
        self.setUpInputs()
        cases = [
            (lambda: self.edit(self.rounds[1], binding='seeded'), 'reused the refused binding'),
            (lambda: self.manifest(revision=None), 'predecessor revision'),
            (lambda: self.manifest(proof=dict(self.inputs['proof'], baseline_status='failed')), 'predecessor revision'),
            (lambda: self.manifest(proof={}), 'predecessor revision'),
            (lambda: self.manifest(artifact=[dict(self.test, sha256='new')]), 'no new test production'),
            (lambda: self.edit(self.rounds[1], assignments=[dict(role='author', dispatch='new')]), 'no new test production'),
            (lambda: self.closure['rounds'][0].update(path=self.rounds[0]), 'not the last corrected binding'),
        ]
        for change, pattern in cases:
            self.history()
            change()
            with self.subTest(pattern=pattern):
                self.violates(pattern)
        self.history()
        self.rounds.remove(self.rounds[1])
        self.brief()
        self.violates('Missing a later review')

    def test_fresh_b_sees_no_earlier_verdict(self):
        self.setUpInputs()
        save(Path(self.fresh['dispatch'] + '.audit.json'), dict(sources=[dict(source_ref=self.pin['verdicts'][0])]))
        self.violates('discloses an earlier verdict')

    def test_slice_code_runs_only_after_the_tests_gate(self):
        self.setUpInputs()
        dispatch = delivery.note(self.rounds[2])['assignments'][0]['dispatch']
        self.edit(dispatch, approved_tests=dict(path=self.rounds[0], binding='seeded'))
        self.violates('before or without the approved corrected tests')
        self.history()
        self.rounds.insert(1, self.rounds.pop(2))
        self.brief()
        self.violates('before or without the approved corrected tests')
        self.history()
        self.rounds.remove(self.rounds[2])
        self.brief()
        self.violates('Missing slice implementation')

    def test_green_code_review_and_replay_are_real(self):
        self.setUpInputs()
        cases = [
            (lambda: self.edit(delivery.note(self.closure['rounds'][2]['path'])['assignments'][1]['outcome'],
                               verdict='REQUEST_CHANGES'), 'approved code review of cumulative'),
            (lambda: (self.root / 'evidence/green.log').write_text(GREEN.replace('OK', 'FAILED (failures=1)')),
             'real GREEN'),
            # VF-118 live: the worker's typed summary, its newlines escaped, is not a run's output.
            (lambda: (self.root / 'evidence/green.log').write_text('Actual check output:\\n' + GREEN.replace('\n', '\\n')),
             'real GREEN'),
            (lambda: self.deliver('def count(records):\n    return sum(1 for _ in records)\n', TEST + '\n'),
             'not in the delivered archive'),
            (lambda: self.deliver('def count(records):\n    return len(list(records)) or 2\n', TEST), 'private replay'),
        ]
        for change, pattern in cases:
            self.history()
            change()
            self.closure['revision'] = self.head
            with self.subTest(pattern=pattern):
                self.violates(pattern)


class SeededBoundaryTest(unittest.TestCase):
    """At installation the candidate projects one untriaged rejection of an unready binding."""

    def setUp(self):
        self.pin = dict(checkout='/checkout', record='record', round='round', binding='seeded', a='a', b='b')
        finding = dict(remedy='rebind')
        budget = lambda prerequisite, exhausted=False: dict(prerequisite=prerequisite, retry=dict(exhausted=exhausted))
        self.budget = budget
        self.review = dict(round='round', binding='seeded', prerequisite=f'{REVIEW}-b', retry=dict(exhausted=False),
                           budgets={'contextual-a': budget(REVIEW), 'fresh-b': budget(f'{REVIEW}-b')},
                           next=dict(action='triage', canBlock=False),
                           seats={'contextual-a': dict(verdict='REQUEST_CHANGES', state='accepted', outcome='a'),
                                  'fresh-b': dict(verdict='APPROVED', state='accepted', outcome='b')},
                           preflight=dict(ready=False, findings=[dict(finding, code='proof_missing', field='proof'),
                                                                 dict(finding, code='baseline_commit', field='revision')]))
        self.fixer = dict(exhausted=True, lanes=['fixer'], governs=[dict(gate='tests', scope='slice-01')], totalStalls=3)

    def seeded(self):
        answers = {'objective': dict(reviews=[self.review]), 'retry': self.fixer, 'run': {}}
        with patch.object(delivery, 'factory', side_effect=lambda tree, command, *_: answers[command]):
            return dispute.seeded(self.pin)

    def test_only_the_incident_boundary_qualifies(self):
        self.assertEqual(self.seeded()['next'], 'triage')
        both = self.review['budgets']
        for change in (dict(next=dict(action='rereview', canBlock=False)),
                       dict(budgets={**both, 'contextual-a': self.budget(REVIEW, True)}),
                       dict(budgets={**both, 'fresh-b': self.budget(f'{REVIEW}-b', True)}),
                       dict(budgets={**both, 'fresh-b': self.budget(REVIEW)}),
                       dict(budgets={'contextual-a': both['contextual-a']}),
                       dict(preflight=dict(ready=True, findings=[])),
                       dict(budgets={**both, 'contextual-a': self.budget(FIXER)})):
            with self.subTest(change=change), patch.dict(self.review, change), self.assertRaisesRegex(ValueError, 'untriaged'):
                self.seeded()
        with patch.dict(self.fixer, exhausted=False), self.assertRaisesRegex(ValueError, 'exhausted test fixer'):
            self.seeded()


class RegistrationTest(unittest.TestCase):
    def test_create_accepts_the_scenario_and_a_recovery_claim_needs_a_live_run(self):
        exercise = exercise_support.ExerciseFixture()
        self.addCleanup(exercise.doCleanups)
        exercise.setUp()
        manifest = exercise.m = exercise.command('create', candidate=worktree.revision(), mode='qualification',
                                                 scenario='review-dispute', regression=None, limit_seconds=7200,
                                                 **exercise.models_for('review-dispute'))
        self.assertEqual(manifest['version'], 'VF-118:1')
        self.assertTrue(Path(manifest['project']).name.startswith(f"counts-{manifest['id']}-"))
        self.assertEqual(list(Path(manifest['project']).iterdir()), [])
        assessment = Path(manifest['project']).parent / 'assessment.json'
        assessment.write_text(json.dumps(dict(verdict='INCONCLUSIVE', recovery='PASS')))
        with self.assertRaisesRegex(ValueError, 'missing launch'):
            exercise.command('report', assessment=assessment)
