"""May this objective verify a retained candidate, and what does that verification publish? (#71, ADR-022)

In the #71 incident the next slice's approved test already passed on the candidate the earlier slice
left. An ordinary author had to manufacture a diff or stall. Verification is now bound at preparation:
GateRound says which candidate a staged slice's tests found already implemented (`retained_candidate`),
TicketDelivery decides whether the objective may verify it now (`admit_verification`), and the
Assignment's progress decision credits only an observed pass of that unchanged candidate. Preparation,
reservation and acceptance ask the same admission; holding the inputs fixed and varying one decisive
fact changes only that answer.
"""
import sys
import unittest

from support.cli import FACTORY
from support.receipts import CHECK, PROTECTED, run

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.assignment import completion_requirement, progress_decision, validate_progress
from factorylib.delivery.gate import retained_candidate, retained_writers
from factorylib.delivery.ticket import (
    VERIFICATION_CAUSES, admit_verification, blockage_rows, check_blockable, check_verification_request,
    objective_decision, require_verification, verification_route,
)

R, BASE = '1' * 40, '0' * 40


def rounds(baseline='existing', tests_revision=R, code=None, slices=('slice-01', 'slice-02')):
    """The verified approved rounds up to tests/slice-02, as gate verification returns them."""
    def decision(gate, scope, inputs, writers=()):
        return {'gate': gate, 'scope': scope, 'path': f'/run/{gate}/{scope}/round.md', 'binding': f'{gate}-{scope}',
                'inspection': {'inputs': inputs}, 'producer_writers': list(writers)}
    return {('tests', 'plan'): decision('tests', 'plan', {'slices': list(slices)}),
            ('code', 'slice-01'): decision('code', 'slice-01', code or {'revision': R, 'baseline_revision': BASE},
                                           ['slice-01-author']),
            ('tests', 'slice-02'): decision('tests', 'slice-02', {'revision': tests_revision,
                                                                  'proof': {'baseline': baseline}})}


class RetainedCandidateTest(unittest.TestCase):
    """GateRound's fact: the only legal origin is an existing baseline on the exact approved predecessor."""

    def test_one_fact_at_a_time(self):
        cases = {
            'eligible': ('slice-02', rounds(), None),
            'ticket scope': ('ticket', None, 'no_retained_candidate'),
            'first slice': ('slice-01', rounds(), 'no_retained_candidate'),
            'red baseline': ('slice-02', rounds(baseline='red'), 'no_retained_candidate'),
            'snapshot candidate': ('slice-02', rounds(code={'revision': R, 'snapshot': {}}), 'no_retained_candidate'),
            'other revision': ('slice-02', rounds(tests_revision='2' * 40), 'contradictory_source'),
            'unplanned slice': ('slice-02', rounds(slices=('slice-01',)), 'no_retained_candidate'),
        }
        for name, (scope, verified, cause) in cases.items():
            with self.subTest(name):
                asked = []
                fact = retained_candidate(scope, lambda: asked.append(1) or verified)
                self.assertEqual((fact['eligible'], fact['cause']), (cause is None, cause))
                self.assertTrue(fact['reason'])
                self.assertEqual(bool(asked), scope.startswith('slice-'))  # Rounds are verified only for a slice.
        fact = retained_candidate('slice-02', rounds)
        self.assertEqual((fact['revision'], fact['source']['scope'], fact['source']['writers']),
                         (R, 'slice-01', ['slice-01-author']))
        self.assertEqual(retained_writers([{'verify_retained': fact}, {'role': 'author'}]), {'slice-01-author'})


SOURCE = retained_candidate('slice-02', rounds)
BINDING = {key: SOURCE[key] for key in ('revision', 'tests', 'source')}
EFFECT_HOLD = [{'state': 'unknown'}]


class AdmissionTest(unittest.TestCase):
    """TicketDelivery's decision, asked identically at preparation, reservation and acceptance."""

    def admit(self, source=SOURCE, **changes):
        facts = dict(drift=[], rejection=None, holds=[], attempts=[], decision=None, bound=None, reserved=True)
        return admit_verification(source, **{**facts, **changes})

    def test_each_cause(self):
        refuted = {'disposition': 'NO_PROGRESS', 'verify_retained': {**BINDING, 'candidate': 'c' * 64}}
        held = {'canBlock': False, 'actions': ['settle']}
        cases = {
            None: {},
            'no_retained_candidate': dict(source=retained_candidate('slice-01', rounds)),
            'contradictory_source': dict(source=retained_candidate('slice-02', lambda: rounds(tests_revision='2' * 40))),
            'stale_source': dict(bound={**BINDING, 'tests': {'path': '/run/tests/slice-02/round.md', 'binding': 'x'}}),
            'change_requested': dict(rejection={'disputed': False, 'disposition': None}),
            'objective_held': dict(decision=held),
            'verification_refuted': dict(attempts=[refuted]),
            'candidate_drift': dict(drift=['helper.py']),
            'reservation_required': dict(reserved=False),
        }
        for cause, changes in cases.items():
            with self.subTest(cause=cause):
                decision = self.admit(**changes)
                self.assertEqual((decision['eligible'], decision['cause']), (cause is None, cause))
                if cause:
                    self.assertEqual(decision['action'], VERIFICATION_CAUSES[cause][0])
        self.assertEqual(self.admit()['binding'], BINDING)
        self.assertEqual(self.admit(holds=EFFECT_HOLD)['cause'], 'objective_held')
        # ADR-017: a rejection disputed on timing or scope does not block; untriaged or any other does.
        for disposition, cause in (('disputed_timing', None), ('disputed_scope', None),
                                   ('artifact_defect', 'change_requested'), (None, 'change_requested')):
            rejection = {'disputed': disposition in ('disputed_timing', 'disputed_scope'), 'disposition': disposition}
            self.assertEqual(self.admit(rejection=rejection)['cause'], cause)

    def test_surfaces_refuse_with_one_cause(self):
        refused = self.admit(drift=['counts.py'])
        for stale, code in ((False, 'candidate_drift'), (True, 'dispatch_stale')):
            with self.subTest(stale=stale), self.assertRaises(Failure) as raised:
                require_verification(refused, stale=stale)
            self.assertEqual((raised.exception.code, raised.exception.details['cause']), (code, 'candidate_drift'))
        require_verification(self.admit())

    def test_the_request_binds_nothing_it_cannot_verify(self):
        author = dict(gate='code', role='author')
        options = dict(check='check.json', steps=None, milestones=None, restart_step=None, write_scope=[],
                       planned=False)
        check_verification_request(author, **options)
        for metadata, change in ((dict(gate='tests', role='author'), {}), (dict(gate='code', role='verifier'), {}),
                                 (dict(gate='final', role='fixer'), {}), (author, dict(check=None)),
                                 (author, dict(steps='steps.json')), (author, dict(milestones='m.json')),
                                 (author, dict(restart_step='storage')), (author, dict(write_scope=['a.py'])),
                                 (author, dict(planned=True))):
            with self.subTest(metadata=metadata, change=change), self.assertRaises(Failure) as raised:
                check_verification_request(metadata, **{**options, **change})
            self.assertEqual(raised.exception.code, 'invalid_verification')


VERIFY = dict(gate='code', role='author', check=CHECK, progress_baseline={'protected': PROTECTED},
              verify_retained={**BINDING, 'candidate': 'c' * 64})


def clean(changed=False):
    return {'changed_paths': {'counts.py': {'sha256': 'e' * 64}} if changed else {}, 'outside_scope': [],
            'protected_inputs': {'changed_paths': [], 'retained_intact': True}}


def publish(requested, receipt, changed=False):
    fields = {'status': 'COMPLETE' if requested == 'COMPLETE' else 'BLOCKED', 'disposition': requested,
              'evidence': []}
    observed = clean(changed)
    try:
        disposition = progress_decision(VERIFY, fields, (requested, None), observed, [], [], lambda fresh: [], receipt)
    except Failure as exc:
        return f'refused: {exc.code}', observed
    return disposition, observed


class VerificationProgressTest(unittest.TestCase):
    """The Assignment publishes a verification only as an observed pass or a cited failure (ADR-022, ADR-023)."""

    def test_publication_matrix(self):
        matrix = {
            ('COMPLETE', 'passed', False): 'COMPLETE',
            ('COMPLETE', 'passed', True): 'refused: continuation_required',
            ('COMPLETE', 'failed', False): 'refused: continuation_required',
            ('COMPLETE', 'missing', False): 'refused: continuation_required',
            ('PARTIAL', 'passed', False): 'refused: continuation_required',
            ('NO_PROGRESS', 'failed', False): 'NO_PROGRESS',
            ('NO_PROGRESS', 'passed', False): 'refused: continuation_required',
            ('NO_PROGRESS', 'missing', False): 'refused: continuation_required',
        }
        answers = {key: publish(key[0], run(key[1]), key[2])[0] for key in matrix}
        self.assertEqual(answers, matrix)
        # A fresh pass of another candidate than the one bound at preparation is drift, not proof.
        self.assertEqual(publish('COMPLETE', run(candidate='2' * 64))[0], 'refused: continuation_required')
        disposition, observed = publish('NO_PROGRESS', run('failed'))
        self.assertEqual(observed['check_receipt']['cause'], 'tests_failed')
        self.assertTrue(observed['check_receipt']['evidence'])

    def test_validation_and_requirement_agree(self):
        self.assertEqual(completion_requirement(VERIFY)['kind'], 'verify')
        _, observed = publish('COMPLETE', run())
        original = dict(status='COMPLETE', disposition='COMPLETE', evidence=[], progress=observed)
        self.assertTrue(validate_progress(VERIFY, original))
        for broken in (dict(observed, check_receipt=None), dict(observed, changed_paths={'counts.py': {}})):
            with self.subTest(broken=broken), self.assertRaises(Failure):
                validate_progress(VERIFY, dict(original, progress=broken))
        # Every implementation dispatch that binds a check needs the observed run, whatever its gate or kind.
        for dispatch in (dict(gate='code', role='author', check=CHECK), dict(gate='final', role='fixer', check=CHECK),
                         dict(gate='code', role='fixer', check=CHECK, recheck={'after': 'a' * 64}),
                         dict(gate='code', role='author', check=CHECK, persistence=True)):
            with self.subTest(dispatch=dispatch):
                self.assertEqual(completion_requirement(dispatch)['proof'], 'observed_check')
        self.assertEqual(completion_requirement(dict(gate='code', role='author'))['proof'], 'evidence')

    def test_a_failed_verification_routes_to_implementation(self):
        attempt = dict(assignment='verify-1', attempt=1, gate='code', disposition='NO_PROGRESS', verify_retained=BINDING)
        stalled = dict(disposition='stalled', assignment='verify-1', attempt=1)
        state = dict(records=[stalled], pending=None, unknown=False, exhausted=False, haltEquivalent=False,
                     actions=['repair', 'continue'])
        decision = objective_decision([attempt], state, holds=lambda: [], current_children=None, current_partial=None,
                                      rejection=None)
        self.assertEqual((decision['actions'], decision['cause'], decision['canBlock']),
                         (['implement'], 'verification_refuted', False))
        implemented = {key: value for key, value in attempt.items() if key != 'verify_retained'}
        ordinary = objective_decision([dict(implemented, role='author')], state, holds=lambda: [],
                                      current_children=None, current_partial=None, rejection=None)
        self.assertNotIn('cause', ordinary)


if __name__ == '__main__':
    unittest.main()


class RouteTest(unittest.TestCase):
    """#71 EP-048: objective inspect's verifyRetained is the same admission, routed by the retry budget, and
    blocking names that route. A historical false NO_PROGRESS recovers as a genuine one does."""

    def route(self, budget=None, decision=None, **facts):
        state = {'haltEquivalent': False, 'pending': None, 'strategiesUsed': 0, **(budget or {})}
        facts = {**dict(drift=[], rejection=None, holds=[], attempts=[]), **facts}
        return verification_route(SOURCE, decision=decision, budget=state, **facts)

    def test_the_budget_names_what_comes_first(self):
        halted = {'haltEquivalent': True}
        exhausted = {'canBlock': True, 'actions': ['exhausted'], 'resetAvailable': True}
        cases = {
            'not halted': (dict(), (True, None, None)),
            'halted': (dict(budget=halted), (True, None, 'strategy')),
            'reserved': (dict(budget={**halted, 'pending': {'disposition': 'strategy'}}), (True, None, None)),
            'strategy spent': (dict(budget={**halted, 'strategiesUsed': 1}), (False, 'objective_held', None)),
            'exhausted': (dict(budget=halted, decision=exhausted), (False, 'objective_held', 'reset_decision')),
            # A prerequisite shared with another lane: the objective offers no reset, so neither does verification
            # (Astra review of #186).
            'exhausted, no reset renews it': (dict(budget=halted, decision={**exhausted, 'resetAvailable': False}),
                                              (False, 'objective_held', None)),
            'exhausted and drifted': (dict(budget=halted, decision=exhausted, drift=['counts.py']),
                                      (False, 'objective_held', None)),
            'settle first': (dict(decision={'canBlock': False, 'actions': ['settle']}), (False, 'objective_held', None)),
            'drifted': (dict(drift=['counts.py']), (False, 'candidate_drift', None)),
        }
        for name, (changes, expected) in cases.items():
            with self.subTest(name):
                route = self.route(**changes)
                self.assertEqual((route['eligible'], route['cause'], route['requires']), expected)
                self.assertEqual((route['revision'], route['source']), (SOURCE['revision'], SOURCE['source']))
                self.assertTrue(route['reason'])
                # The admission preparation asks agrees, whatever the budget adds.
                admitted = admit_verification(SOURCE, bound=None, reserved=True, **{
                    k: v for k, v in {**dict(drift=[], rejection=None, holds=[], attempts=[], decision=None),
                                      **changes}.items() if k != 'budget'})
                if expected[2] != 'reset_decision' and name != 'strategy spent':
                    self.assertEqual((admitted['eligible'], admitted['cause']), expected[:2])

    def test_blocking_names_the_route(self):
        objective = {'prerequisite': 'implement-slice-02', 'actions': ['repair', 'ask'], 'canBlock': False}
        for budget, action, command in (({}, 'verify_retained', 'dispatch'),
                                        ({'haltEquivalent': True}, 'strategy, verify_retained', 'retry')):
            with self.subTest(action):
                rows = blockage_rows([{**objective, 'verifyRetained': self.route(budget)}], ())
                self.assertEqual([(r['action'], r['canBlock'], r['command'][0]) for r in rows],
                                 [(action, False, command)])
                with self.assertRaises(Failure) as raised:
                    check_blockable([{**objective, 'verifyRetained': self.route(budget)}], [], lambda: [])
                self.assertEqual(raised.exception.code, 'recovery_required')
                self.assertIn(f'objective implement-slice-02: {action}', str(raised.exception))
        # Without an eligible verification the objective's own row decides, as before.
        rows = blockage_rows([{**objective, 'verifyRetained': self.route(drift=['counts.py'])}], ())
        self.assertEqual(rows[0]['action'], 'repair, ask')
        exhausted = {**objective, 'actions': ['exhausted'], 'canBlock': True}
        held = self.route({'haltEquivalent': True}, decision=exhausted)
        self.assertEqual(blockage_rows([{**exhausted, 'verifyRetained': held}], ())[0]['canBlock'], True)
