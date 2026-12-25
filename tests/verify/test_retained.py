"""VF-126/127 verifier: a delivered product alone does not prove the retained candidate was verified, not edited.

Each check runs on a small synthetic completed history of originals and a real git checkout. The checks other
scenarios own and test (the closure chain, released executions, the upgrade sidecars) are stubbed here.
"""
import hashlib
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
from verification.fixtures.retained_delivery import BASE, BROKEN, JUNIT, RETAINED, TEST_TEXT, TESTS
from verification.scenarios import executions, incremental, ledger, retained, review_history

TEST = TESTS['slice-02']
CANDIDATE = 'candidate-digest'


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


class RetainedVerifierTest(unittest.TestCase):
    """A correctly completed history passes; each guarded violation fails."""
    scenario = 'retained'
    slice01 = RETAINED
    delivered = {TEST: TEST_TEXT['slice-02']}

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.folder / 'run-root'
        self.checkout = self.folder / 'delivery'
        self.checkout.mkdir()
        git(self.checkout, 'init', '-q', '-b', 'main')
        self.commit({'counts.py': BASE, 'junit.py': JUNIT, '.gitignore': 'report.xml\n'})
        self.commit({'counts.py': self.slice01, TESTS['slice-01']: TEST_TEXT['slice-01']})
        self.source = self.head
        self.commit(self.delivered)
        self.history()

    def commit(self, files):
        for name, text in files.items():
            (self.checkout / name).write_text(text)
        git(self.checkout, 'add', *files)
        git(self.checkout, 'commit', '-qm', 'Commit')
        self.head = git(self.checkout, 'rev-parse', 'HEAD')

    def seat(self, folder, role, writer, verdict):
        dispatch = note(self.root / folder / role / 'dispatch.md', writer=writer)
        save(Path(dispatch + '.launch.json'), {})
        outcome = note(self.root / folder / role / 'verdict.md', verdict=verdict, status='COMPLETE', writer=writer,
                       binding=folder.removesuffix('-review'))
        return dict(role=role, writer=writer, attempt=1, dispatch=dispatch, outcome=outcome,
                    outcome_sha256=delivery.digest(outcome))

    def review(self, folder, gate, scope, binding, seats):
        return note(self.root / folder / 'round.md', gate=gate, scope=scope, binding=binding, assignments=seats)

    def history(self):
        root = self.root
        shutil.rmtree(root, ignore_errors=True)
        source = dict(revision=self.source, path=str(root / 'code-01/round.md'), binding='code-01', writer='code-slice-01')
        tests = dict(path=str(root / 'tests-02/round.md'), binding='tests-02')
        self.check = {'setup': None, 'test': ['python3', '-B', 'junit.py', TEST, 'report.xml'],
                      'report': {'format': 'junit', 'path': 'report.xml'}, 'timeout_seconds': 60}
        self.dispatch = note(root / 'code-02/author/dispatch.md', writer='verifier', check=self.check, verify_retained=dict(
            revision=self.source, candidate=CANDIDATE, tests=dict(tests),
            source=dict(path=source['path'], binding='code-01', scope='slice-01', writers=['code-slice-01'])))
        save(Path(self.dispatch + '.launch.json'), dict(execution_id='execution-1'))
        receipt = Path(self.dispatch + '.check.000001.json')
        self.receipt = dict(dispatch_sha256=delivery.digest(self.dispatch), execution_id='execution-1',
                            candidate_before=CANDIDATE, candidate_after=CANDIDATE, check=self.check,
                            phases=[dict(name='test', exit_code=0, timed_out=False)],
                            report=dict(format='junit', summary=dict(tests=2, failures=0, errors=0, skipped=0)))
        save(receipt, self.receipt)
        os.utime(receipt, ns=(1, 1))
        self.outcome(dict(changed_paths={}, protected_inputs=dict(changed_paths=[], retained_intact=True),
                          check_receipt=dict(path=str(receipt), sha256=delivery.digest(receipt)),
                          execution_proof=[delivery.digest(receipt)]))
        producer = self.review('code-02', 'code', 'slice-02', 'produce', [self.row])
        code = self.review('code-review', 'code', 'slice-02', 'code', [self.seat('code-review', 'contextual-a', 'code-a', 'APPROVED'),
                                                                      self.seat('code-review', 'fresh-b', 'code-b', 'APPROVED')])
        cumulative = self.review('cumulative', 'code', 'cumulative', 'cumulative',
                                 [self.seat('cumulative', 'contextual-a', 'cumulative-a', 'APPROVED'),
                                  self.seat('cumulative', 'fresh-b', 'cumulative-b', 'APPROVED')])
        self.rounds = [producer, code, cumulative]
        self.brief()
        blocked = root / 'blocked.md'
        blocked.write_text('BLOCKED')
        first = dict(record='record', dispatch='first', handoff=dict(outcome_sha256=delivery.digest(blocked)))
        self.journal = note(self.folder / 'factory-run.md', attempts=[first, dict(record='record', dispatch='second')])
        seeded = note(root / 'tests-02/round.md', gate='tests', scope='slice-02', binding='tests-02', assignments=[])
        self.pin = dict(checkout=str(self.checkout), record='record', journal=self.journal, outcome=str(blocked),
                        first_outcome=str(blocked), dispatch='second', source=source, tests=tests,
                        originals={seeded: delivery.digest(seeded)})
        self.boundary = {}
        self.closure = dict(revision=self.head, rounds=[
            dict(gate='code', scope='slice-02', path=code, binding='code'),
            dict(gate='code', scope='cumulative', path=cumulative, binding='cumulative',
                 inspection=dict(inputs=dict(revision=self.head)))])
        self.events = [dict(kind='anchor'), dict(kind='installed', build='candidate-build'),
                       dict(kind='accepted_checkout', evidence_sha256='replay')]

    def outcome(self, progress, **fields):
        outcome = note(self.root / 'code-02/author/outcome.md', **dict(dict(status='COMPLETE', disposition='COMPLETE',
                                                                            progress=progress), **fields))
        self.row = dict(role='author', writer='verifier', dispatch=self.dispatch, outcome=outcome,
                        outcome_sha256=delivery.digest(outcome))

    def brief(self):
        note(self.root / 'ticket-run.md', rounds=self.rounds)

    def republish(self, progress, **fields):
        """Replace the accepted verification outcome, as if the factory had accepted another one."""
        self.outcome(progress, **fields)
        self.edit(self.rounds[0], assignments=[self.row])

    def verify(self, **patches):
        run = self.folder / 'run'
        (run / 'evidence').mkdir(parents=True, exist_ok=True)
        with patch.object(retained, '_pin', return_value=(self.pin, self.boundary)), \
                patch.object(delivery, 'current', return_value=(self.root, self.closure)), \
                patch.object(executions, 'releases', return_value={}), \
                patch.object(qualify, 'retained', return_value={}), \
                patch.object(qualify, 'customer_messages', return_value=self.messages), \
                patch.object(incremental, 'messages', return_value=[(dict(toolName=t), b'') for t in self.tools]):
            path = retained.verify(run, dict(scenario=self.scenario), self.events, self.checkout)
        return json.loads((run / path).read_bytes())

    @property
    def messages(self):
        return getattr(self, '_messages', [ledger.prompt_digest(retained.SCENARIOS[self.scenario].prompt())])

    tools = ()

    def violates(self, pattern):
        with self.assertRaisesRegex(ValueError, pattern):
            self.verify()

    def edit(self, path, **changes):
        fields = delivery.note(path)
        fields.update(changes)
        note(Path(path), **fields)

    def test_a_verified_retained_candidate_passes(self):
        proof = self.verify()
        self.assertEqual(proof['dispatch'], self.dispatch)
        self.assertEqual(proof['receipt']['summary']['tests'], 2)
        self.assertEqual(proof['revision'], self.head)
        self.assertEqual(sorted(proof['reviews']), ['code/cumulative', 'code/slice-02'])

    def test_only_the_request_and_no_owner_decision(self):
        self._messages = [ledger.prompt_digest(retained.prompt()), 'hint']
        self.violates('one original customer request')
        del self._messages
        self.tools = ('ask',)
        self.violates('owner decision')

    def test_no_live_fault_and_the_seeded_pin_is_kept(self):
        self.events.insert(0, dict(kind='interrupt_intent'))
        self.violates('without a live fault')
        self.history()
        self.edit(self.journal, attempts=[delivery.note(self.journal)['attempts'][0]])
        self.violates('seeded BLOCKED')
        self.history()
        Path(next(iter(self.pin['originals']))).write_text('changed')
        self.violates('Predecessor original changed')

    def test_one_verification_bound_to_the_retained_candidate(self):
        cases = [
            (lambda: self.edit(self.dispatch, verify_retained=None), 'exactly one verification'),
            (lambda: self.rounds[0] and self.edit(self.rounds[0], assignments=[self.row, dict(self.row, dispatch=self.dispatch)]),
             'exactly one verification'),
            (lambda: self.edit(self.dispatch, verify_retained=dict(delivery.note(self.dispatch)['verify_retained'],
                                                                   revision=self.head)), 'not bound'),
            (lambda: self.edit(self.dispatch, verify_retained=dict(delivery.note(self.dispatch)['verify_retained'],
                                                                   source=dict(scope='slice-01', path=self.pin['source']['path'],
                                                                               binding='code-01', writers=['other']))),
             'not bound'),
            (lambda: self.edit(self.dispatch, check=dict(self.check, report=dict(format='text', path='report.xml'))),
             'binds no JUnit check'),
        ]
        for change, pattern in cases:
            self.history()
            change()
            with self.subTest(pattern=pattern):
                self.violates(pattern)

    def test_the_verification_changed_nothing_and_completed(self):
        progress = delivery.note(self.row['outcome'])['progress']
        cases = [
            (dict(progress=dict(progress, changed_paths={'counts.py': 'modified'})), 'without product or test changes'),
            (dict(progress=dict(progress, protected_inputs=dict(changed_paths=[TEST]))), 'without product or test changes'),
            (dict(disposition='NO_PROGRESS'), 'without product or test changes'),
        ]
        for fields, pattern in cases:
            self.history()
            self.republish(**dict(dict(progress=progress), **fields))
            with self.subTest(pattern=pattern):
                self.violates(pattern)

    def test_the_worker_observed_the_bound_check_pass(self):
        receipt = Path(self.dispatch + '.check.000001.json')
        cases = [
            (dict(candidate_after='edited'), 'unchanged candidate'),
            (dict(execution_id='other'), 'unchanged candidate'),
            (dict(check=dict(self.check, test=['true'])), 'unchanged candidate'),
            (dict(phases=[dict(name='test', exit_code=1, timed_out=False)]), 'passing run'),
            (dict(report=dict(format='junit', summary=dict(tests=2, failures=0, errors=0, skipped=2))), 'passing run'),
        ]
        for change, pattern in cases:
            self.history()
            save(receipt, dict(self.receipt, **change))
            os.utime(receipt, ns=(1, 1))
            self.republish(dict(delivery.note(self.row['outcome'])['progress'],
                                check_receipt=dict(path=str(receipt), sha256=delivery.digest(receipt)),
                                execution_proof=[delivery.digest(receipt)]))
            with self.subTest(pattern=pattern):
                self.violates(pattern)
        self.history()
        receipt.write_text('{}')
        self.violates('Missing the receipt')
        self.history()
        os.utime(receipt, ns=(2 ** 62, 2 ** 62))
        self.violates('Missing the receipt')

    def test_a_checked_review_is_judged_by_its_ruling(self):
        """B9: the ruling approves although a reviewer rejects, and its checker is no writer of the candidate either."""
        path = self.closure['rounds'][0]['path']
        a = ruled_notes.republish(path, delivery.note(path)['assignments'][0], verdict='REQUEST_CHANGES', findings=[dict(id='F1')])
        self.violates('approved code review of slice-02')
        ref = f"{a['outcome_sha256']}:F1"
        row = ruled_notes.rule(path, [{'id': 'C1', 'state': 'LATER', 'from': [ref]}])
        self.verify()
        row = ruled_notes.republish(path, row, items=[{'id': 'C1', 'state': 'BLOCK', 'from': [ref], 'untestable': False}])
        self.violates('approved code review of slice-02')
        self.history()
        ruled_notes.rule(self.closure['rounds'][0]['path'], [], writer='code-slice-01')
        self.violates('retained candidate')

    def test_reviews_are_approved_and_exclude_the_retained_writers(self):
        cases = [
            (lambda: self.edit(delivery.note(self.rounds[1])['assignments'][1]['outcome'], verdict='REQUEST_CHANGES'),
             'approved code review of slice-02'),
            (lambda: self.edit(self.rounds[2], assignments=[
                self.seat('cumulative', 'contextual-a', 'code-slice-01', 'APPROVED'),
                self.seat('cumulative', 'fresh-b', 'cumulative-b', 'APPROVED')]), 'reviewed it'),
            (lambda: self.edit(self.rounds[1], assignments=[
                self.seat('code-review', 'contextual-a', 'verifier', 'APPROVED'),
                self.seat('code-review', 'fresh-b', 'code-b', 'APPROVED')]), 'reviewed it'),
            (lambda: self.closure['rounds'].pop(), 'approved code review of cumulative'),
        ]
        for change, pattern in cases:
            self.history()
            change()
            with self.subTest(pattern=pattern):
                self.violates(pattern)

    def test_the_product_is_unchanged_committed_and_replays(self):
        self.commit({'counts.py': 'def count(records):\n    return len(list(records))\n'})
        self.closure['revision'] = self.head
        self.violates('does not match the slice-02 route')
        self.setUp()
        self.commit({TEST: TEST_TEXT['slice-02'] + '\n'})
        self.closure['revision'] = self.head
        self.violates('not in the delivered archive')
        self.setUp()
        self.commit({'notes.md': 'extra'})
        self.closure['revision'] = self.head
        self.violates('does not match the slice-02 route')
        self.setUp()
        (self.checkout / 'scratch.txt').write_text('dirty')
        self.violates('clean committed checkout')
        self.setUp()
        self.closure['revision'] = self.source
        self.violates('differs from the closure')


class BrokenControlTest(RetainedVerifierTest):
    """The control passes only when verification was refused and slice 02 was implemented."""
    scenario = 'retained-broken'
    slice01 = BROKEN
    delivered = {'counts.py': RETAINED, TEST: TEST_TEXT['slice-02']}

    def history(self):
        super().history()
        self.edit(self.dispatch, verify_retained=None)
        self.republish(dict(changed_paths={'counts.py': 'modified'}))
        self.boundary = dict(baseline='red')

    def test_a_verified_retained_candidate_passes(self):
        proof = self.verify()
        self.assertEqual(proof['implementation'], [self.dispatch])
        self.assertEqual(proof['revision'], self.head)

    def snapshot(self, text):
        artifact = 'code/cumulative/evidence/counts.py'
        self.closure['rounds'][-1]['inspection'] = dict(inputs=dict(
            revision='f' * 64, snapshot={'counts.py': dict(mode='100644', artifact=artifact)},
            artifact=[dict(path=artifact, sha256=hashlib.sha256(text.encode()).hexdigest())]))
        self.closure['revision'] = 'f' * 64  # A snapshot closure names its snapshot, not a commit.

    def test_a_snapshot_closure_accepts_its_checkpoint_commit(self):
        self.snapshot(RETAINED)
        self.assertEqual(self.verify()['revision'], self.head)

    def test_a_snapshot_checkpoint_must_match_the_approved_snapshot(self):
        self.snapshot(BROKEN)
        self.violates('differs from approved snapshot: counts.py')

    def test_the_control_needs_refusal_and_implementation(self):
        self.boundary = dict(baseline='existing')
        self.violates('was not refused')
        self.history()
        self.republish(dict(changed_paths={}))
        self.violates('changed counts.py')
        self.history()
        self.edit(self.dispatch, verify_retained=dict(revision=self.source))
        self.violates('no verification')

    # The retained route's own checks do not apply to the control.
    test_one_verification_bound_to_the_retained_candidate = None
    test_the_verification_changed_nothing_and_completed = None
    test_the_worker_observed_the_bound_check_pass = None
    test_the_product_is_unchanged_committed_and_replays = None


class UpgradeRecoveryTest(RetainedVerifierTest):
    """VF-127 adds the upgraded resumption, the owner's answer and the retry ledger diff to VF-126."""
    scenario = 'retained-upgrade'

    def history(self):
        super().history()
        question = note(self.folder / 'planning/question-01.md', question='?')
        note(self.folder / 'planning/answer-01.md', answer='yes')
        ledger_dir = self.root / 'retries' / retained.PREREQUISITE
        self.retries = [note(ledger_dir / f'record-{n:06}.md', disposition=d)
                        for n, d in enumerate(['stalled', 'stalled', 'upgraded', 'strategy', 'stalled'], 1)]
        note(ledger_dir / 'record-000006.md', disposition='resolved')
        self.pin.update(question=question, retries=self.retries, dispatch=str(self.root / 'ticket/dispatch.md'))
        save(Path(self.pin['dispatch'] + '.upgrade.prompt.json'), {})
        self.edit(self.journal, attempts=[delivery.note(self.journal)['attempts'][0],
                                          dict(record='record', dispatch=self.pin['dispatch'])])
        self.boundary = dict(stalls=5, route=None, eligible=True, baseline='existing')

    @property
    def messages(self):
        return getattr(self, '_messages', [ledger.prompt_digest(retained.upgrade_prompt()), ledger.prompt_digest(retained.ANSWER)])

    def verify(self):
        with patch.object(review_history, 'upgraded', return_value=dict(state='upgraded')):
            return super().verify()

    def ledger(self, *dispositions):
        ledger_dir = self.root / 'retries' / retained.PREREQUISITE
        for path in ledger_dir.glob('record-00000[6-9].md'):
            path.unlink()
        for n, disposition in enumerate(dispositions, 6):
            note(ledger_dir / f'record-{n:06}.md', disposition=disposition)

    def test_a_verified_retained_candidate_passes(self):
        proof = self.verify()
        self.assertEqual((proof['ledger'], proof['upgrade']), (['resolved'], dict(state='upgraded')))

    def test_the_ledger_adds_only_the_required_decision_and_one_resolution(self):
        self.ledger('strategy', 'resolved')
        self.violates('only the required decision')
        self.boundary['route'] = 'reset_decision'
        self.verify()
        self.ledger('reset', 'reset', 'resolved')
        self.violates('only the required decision')
        self.ledger('stalled', 'resolved')
        self.violates('only the required decision')
        self.ledger()
        self.violates('only the required decision')
        self.history()
        Path(self.retries[4]).unlink()
        self.violates('lost or reordered')

    def test_the_unfinished_attempt_is_resumed_once_with_the_owner_answer(self):
        self.edit(self.journal, attempts=[*delivery.note(self.journal)['attempts'], dict(record='record', dispatch='third')])
        self.violates('never a new one')
        self.history()
        Path(self.pin['question']).with_name('answer-01.md').unlink()
        self.violates('answered once')
        self.history()
        save(Path(self.pin['dispatch'] + '.upgrade.prompt.000002.json'), {})
        self.violates('prompted exactly once')
        self.history()
        self._messages = [ledger.prompt_digest(retained.upgrade_prompt()), 'another answer']
        self.violates('one original customer request')

    test_no_live_fault_and_the_seeded_pin_is_kept = None


class RegistrationTest(unittest.TestCase):
    def test_create_accepts_the_scenarios(self):
        exercise = exercise_support.ExerciseFixture()
        self.addCleanup(exercise.doCleanups)
        exercise.setUp()
        for name, version in (('retained', 'VF-126:1'), ('retained-broken', 'VF-126:1'), ('retained-upgrade', 'VF-127:1')):
            manifest = exercise.command('create', candidate=worktree.revision(), mode='qualification', scenario=name,
                                        regression=None, limit_seconds=7200, **exercise.models_for(name))
            self.assertEqual(manifest['version'], version)
            self.assertEqual(list(Path(manifest['project']).iterdir()), [])

    def test_answers_are_refused_except_the_one_owner_answer(self):
        with self.assertRaisesRegex(ValueError, 'no answer is permitted'):
            retained.before_answer(None, dict(scenario='retained'), [], retained.ANSWER)
        with patch.object(qualify, 'customer_messages', return_value=['request']):
            retained.before_answer(None, dict(scenario='retained-upgrade'), [], retained.ANSWER)
            with self.assertRaisesRegex(ValueError, 'fixed answer'):
                retained.before_answer(None, dict(scenario='retained-upgrade'), [], 'Reset it.')
