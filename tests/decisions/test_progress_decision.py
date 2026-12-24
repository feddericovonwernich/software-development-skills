"""Does a submission count as progress? (#71)

Three surfaces answer it for an implementation assignment: publication of an
ordinary dispatch, publication of a persistent checkpoint, and validation of
the retained original. All of them ask the Assignment aggregate
(delivery/assignment/model/progress.py). ADR-003 settled how they answer an
unqualified completion: refuse it before anything is published.

ADR-021 gives the question one owner: `completion_requirement(dispatch)` says
what completing a dispatch requires, its kind, the product change and the
proof, and every surface that prepares, publishes, validates or continues an
assignment asks it. An ordinary recheck is met only by fresh execution output,
and verifying a retained candidate (ADR-022) completes only on a passing run of
its bound check that the factory observed on the unchanged candidate.
"""
import sys
import unittest
from unittest.mock import patch

from support.cli import FACTORY
from support.handoff import HandoffFixture
from support.receipts import CHECK, PROTECTED, run

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.cli import _progress
from factorylib.delivery.assignment import (
    completion_requirement, progress_decision, publication_inputs, remaining_checks, validate_progress,
)
from factorylib.delivery.ticket import assignment_brief, check_continuation, dispatch_body

PROOF = [{'path': 'proof.log', 'sha256': 'b' * 64}]
OUTPUT = 'c' * 64
STEPS = [{'id': 'storage', 'writes': ['product.py'], 'check': 'Empty count is zero'},
         {'id': 'integrate', 'writes': ['product.py'], 'check': 'CLI prints the count'}]

# One dispatch per kind of work, as `dispatch prepare` writes them.
DISPATCHES = {
    'review': dict(gate='code', role='independent'),
    'tests author': dict(gate='tests', role='author'),
    'ordinary fixer': dict(gate='code', role='fixer'),
    'checkpoint author': dict(gate='code', role='author', persistence=True, steps=STEPS, step='storage'),
    'checkpoint recheck': dict(gate='code', role='author', persistence=True, steps=STEPS, step='storage',
                               recheck={'after': 'd' * 64}),
    'legacy ordinary recheck': dict(gate='final', role='fixer', recheck={'exclude': []}),
    'retained verification': dict(gate='code', role='author', verify_retained={'candidate': 'c' * 64}, check=CHECK,
                                  progress_baseline={'protected': PROTECTED}),
}


def progress(changed):
    """A clean worktree observation, with one substantive scoped change or none."""
    observed = {'changed_paths': {'product.py': {'sha256': 'e' * 64}} if changed else {}, 'outside_scope': [],
                'protected_inputs': {'changed_paths': [], 'retained_intact': True}}
    observed['fingerprints'] = {'product.py': {'before': 'x', 'after': 'y'}} if changed else {}
    return observed


def published(dispatch, *, changed, executed, requested='COMPLETE', receipt=None, **extra):
    """The disposition publication records, and the original validation then reads.

    `receipt` is the latest observed run of a bound check (support.receipts.run), passing by default.
    """
    dispatch = {'progress_baseline': {}, **dispatch}
    observed = progress(changed)
    fields = {'status': 'COMPLETE' if requested == 'COMPLETE' else 'BLOCKED', 'disposition': requested,
              'evidence': list(PROOF), **extra}
    try:
        disposition = progress_decision(dispatch, fields, (requested, None), observed, PROOF, PROOF,
                                        lambda fresh: [OUTPUT] if executed else [], receipt or run())
    except Failure as exc:
        return f'refused: {exc.code}', None
    original = dict(fields, disposition=disposition, status=fields['status'], progress=observed)
    try:
        validate_progress(dispatch, original)
    except Failure as exc:
        return disposition, f'refused: {exc.code}'
    return disposition, 'valid'


class CompletionRequirementTest(unittest.TestCase):
    def test_each_kind_of_work_has_one_requirement(self):
        answers = {name: (r['kind'], r['change'], r['proof'])
                   for name, r in ((n, completion_requirement(d)) for n, d in DISPATCHES.items())}
        self.assertEqual(answers, {
            'review': ('other', 'n/a', 'evidence'),
            'tests author': ('other', 'n/a', 'evidence'),
            'ordinary fixer': ('implement', 'substantive', 'evidence'),
            'checkpoint author': ('implement', 'substantive', 'execution'),
            'checkpoint recheck': ('recheck', 'none_required', 'execution'),
            'legacy ordinary recheck': ('recheck', 'none_required', 'execution'),
            'retained verification': ('verify', 'forbidden', 'observed_check'),
        })
        self.assertTrue(all(completion_requirement(d)['reason'] for d in DISPATCHES.values()))

    def test_publication_and_validation_follow_the_requirement(self):
        # (dispatch, product changed, fresh execution output retained) -> (published, validation of that original)
        matrix = {
            ('tests author', False, False): ('COMPLETE', 'valid'),
            ('ordinary fixer', False, True): ('refused: continuation_required', None),
            ('ordinary fixer', True, False): ('COMPLETE', 'valid'),
            ('checkpoint author', False, True): ('refused: continuation_required', None),
            ('checkpoint author', True, False): ('refused: continuation_required', None),
            ('checkpoint author', True, True): ('COMPLETE', 'valid'),
            ('checkpoint recheck', False, False): ('refused: continuation_required', None),
            ('checkpoint recheck', False, True): ('COMPLETE', 'valid'),
            # ADR-021 closes the weak branch: evidence alone, without fresh execution output, no longer completes.
            ('legacy ordinary recheck', False, False): ('refused: continuation_required', None),
            ('legacy ordinary recheck', False, True): ('COMPLETE', 'valid'),
            ('legacy ordinary recheck', True, False): ('COMPLETE', 'valid'),
            # ADR-022: an observed pass of the unchanged retained candidate completes it; any change refuses it.
            ('retained verification', False, True): ('COMPLETE', 'valid'),
            ('retained verification', True, True): ('refused: continuation_required', None),
        }
        answers = {key: published(DISPATCHES[key[0]], changed=key[1], executed=key[2]) for key in matrix}
        self.assertEqual(answers, matrix)

    def test_the_sheet_asks_for_a_passing_check_where_publication_does(self):
        """PARTIAL with a real change: a checkpoint needs an observed pass, other work with a bound check does not."""
        bound = dict(check=CHECK, progress_baseline={'protected': PROTECTED}, decision='Count the runs')
        for name, needed in (('checkpoint author', True), ('ordinary fixer', False)):
            dispatch = {**DISPATCHES[name], **bound}
            for kind, credited in (('passed', True), ('failed', not needed)):
                answer = published(dispatch, changed=True, executed=True, requested='PARTIAL', receipt=run(kind),
                                   handoff=dict(category='dependency_repair', reason='Repair the shared schema'))[0]
                self.assertEqual(answer, 'PARTIAL' if credited else 'refused: continuation_required', (name, kind))
            self.assertEqual('the bound check passes on it, and the rest waits' in dispatch_body(dispatch, 'Do it.\n')[1], needed)

    def test_a_retained_verification_completes_or_cites_its_failed_run(self):
        verify = DISPATCHES['retained verification']
        refused = ('refused: continuation_required', None)
        self.assertEqual(published(verify, changed=False, executed=True, requested='PARTIAL'), refused)
        # NO_PROGRESS cites a failed observed run; a pass is not a stall, and no run is nothing to cite.
        self.assertEqual(published(verify, changed=False, executed=False, requested='NO_PROGRESS',
                                   receipt=run('failed'))[0], 'NO_PROGRESS')
        for kind in ('passed', 'missing'):
            self.assertEqual(published(verify, changed=False, executed=False, requested='NO_PROGRESS',
                                       receipt=run(kind)), refused)
        # A fresh run of a candidate other than the one bound at preparation never proves it.
        self.assertEqual(published(verify, changed=False, executed=True, receipt=run(candidate='1' * 64)), refused)
        with self.assertRaises(Failure) as invalid:
            validate_progress(verify, dict(status='COMPLETE', disposition='COMPLETE', evidence=[],
                                           progress=progress(False)))
        self.assertEqual(invalid.exception.code, 'invalid_progress')

    def test_a_partial_recheck_without_a_change_needs_execution_output(self):
        recheck = DISPATCHES['legacy ordinary recheck']
        self.assertEqual(published(recheck, changed=False, executed=False, requested='PARTIAL')[0], 'NO_PROGRESS')
        self.assertEqual(published(recheck, changed=False, executed=True, requested='PARTIAL')[0], 'PARTIAL')

    def test_a_legacy_recheck_original_replays_under_its_evidence_rule(self):
        # Originals published before ADR-021 recorded no execution output for an ordinary recheck.
        dispatch = {**DISPATCHES['legacy ordinary recheck'], 'progress_baseline': {}}
        original = dict(status='COMPLETE', disposition='COMPLETE', evidence=list(PROOF), progress=progress(False))
        self.assertTrue(validate_progress(dispatch, original))
        excluded = {**dispatch, 'recheck': {'exclude': [PROOF[0]['sha256']]}}
        with self.assertRaises(Failure):
            validate_progress(excluded, original)

    def test_preparation_continuation_and_refusal_read_the_same_kind(self):
        recheck, author = DISPATCHES['checkpoint recheck'], DISPATCHES['checkpoint author']
        self.assertEqual((assignment_brief(recheck)['kind'], assignment_brief(recheck)['recheck']), ('recheck', True))
        self.assertEqual((assignment_brief(author)['kind'], assignment_brief(author)['recheck']), ('implement', False))
        self.assertEqual(remaining_checks(recheck), ['Empty count is zero'])
        self.assertEqual(remaining_checks({**recheck, 'verify_retained': {}}), [])
        # Only implementation work measures its own deliverable against its write scope.
        refs, captured = [{'path': 'a', 'sha256': 'f' * 64}], ['product.py']
        for name, expected in (('legacy ordinary recheck', set()), ('ordinary fixer', set()),
                               ('tests author', {'product.py'})):
            dispatch = {**DISPATCHES[name], 'progress_baseline': {'writes': ['product.py']}}
            self.assertEqual(publication_inputs(dispatch, refs + [{'path': 'b', 'sha256': '1' * 64}],
                                                captured + [None], [None, None]), expected)
        # A recheck's product is checked again before launch; another kind of work has nothing to recheck.
        seen = []
        observe = dict(recheck_after=lambda attempts: seen.append('recheck') or recheck['recheck']['after'],
                       current_children=None, rejections=None, current_partial=None)
        check_continuation(recheck, [], lambda: [], **observe)
        check_continuation({**recheck, 'verify_retained': {}}, [], lambda: [], **observe)
        self.assertEqual(seen, ['recheck'])


class ProgressDecisionTest(HandoffFixture):
    def setUp(self):
        super().setUp()
        self.product = self.root / 'product.py'
        self.product.write_text('def count(runs): return len(runs)\n')

    def dispatch(self, **extra):
        dispatch = {'gate': 'code', 'role': 'fixer', **extra}
        _progress.baseline(self.root, dispatch, ['product.py'])
        return dispatch

    def publish(self, dispatch):
        fields = {'status': 'COMPLETE', 'evidence': list(PROOF)}
        try:
            _progress.publish_fields(self.root, dispatch, fields)
        except Failure as exc:
            return f'refused: {exc.code}', None
        return fields['disposition'], fields

    def validate(self, dispatch, fields):
        try:
            _progress.validate(self.root, dispatch, fields, accepted=True)
        except Failure as exc:
            return f'refused: {exc.code}'
        return 'valid'

    def answers(self, **extra):
        ordinary, _ = self.publish(self.dispatch(**extra))
        persistent, _ = self.publish(self.dispatch(persistence=True, **extra))
        # The COMPLETE original an earlier release could have recorded for the same work.
        dispatch = self.dispatch(**extra)
        recorded = dict(status='COMPLETE', disposition='COMPLETE', evidence=list(PROOF),
                        progress=_progress.observe(self.root, dispatch, PROOF))
        return dict(ordinary=ordinary, persistent=persistent, original=self.validate(dispatch, recorded))

    def test_verified_existing_behaviour_without_a_product_edit(self):
        # The #71 incident: the check passes and nothing needed changing, but nothing bound the assignment as a
        # check before it ran. Publication refuses on every path (ADR-003) instead of recording NO_PROGRESS,
        # so no such original can exist; validation would reject one.
        self.assertEqual(self.answers(), dict(
            ordinary='refused: continuation_required',
            persistent='refused: continuation_required',
            original='refused: invalid_progress'))

    def test_a_recheck_bound_at_dispatch_needs_fresh_execution_output(self):
        # ADR-021: a submitted evidence reference alone no longer completes an ordinary recheck; the execution
        # output retained for this assignment does, and the original records it.
        dispatch = self.dispatch(recheck={'exclude': []})
        with patch('factorylib.cli._publication.execution_proof', return_value=[]):
            self.assertEqual(self.publish(dispatch)[0], 'refused: continuation_required')
        with patch('factorylib.cli._publication.execution_proof', return_value=[OUTPUT]):
            disposition, fields = self.publish(dispatch)
        self.assertEqual((disposition, fields['progress']['execution_proof']), ('COMPLETE', [OUTPUT]))
        self.assertEqual(self.validate(dispatch, fields), 'valid')

    def test_a_scoped_product_edit_with_proof_completes(self):
        dispatch = self.dispatch()
        self.product.write_text('def count(runs): return sum(1 for _ in runs)\n')
        disposition, fields = self.publish(dispatch)
        self.assertEqual(disposition, 'COMPLETE')
        self.assertEqual(self.validate(dispatch, fields), 'valid')
