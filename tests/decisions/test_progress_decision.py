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
CHECKED = {'check': CHECK, 'progress_baseline': {'protected': PROTECTED}}

# One dispatch per kind of work, as `dispatch prepare` writes them.
DISPATCHES = {
    'review': dict(gate='code', role='independent'),
    'tests author': dict(gate='tests', role='author'),
    'ordinary fixer': dict(gate='code', role='fixer'),
    'checkpoint author': dict(gate='code', role='author', persistence=True, steps=STEPS, step='storage'),
    'checkpoint recheck': dict(gate='code', role='author', persistence=True, steps=STEPS, step='storage',
                               recheck={'after': 'd' * 64}),
    'legacy ordinary recheck': dict(gate='final', role='fixer', recheck={'exclude': []}),
    'checked fixer': dict(gate='code', role='fixer', **CHECKED),
    'checked checkpoint': dict(gate='code', role='author', persistence=True, steps=STEPS, step='storage', **CHECKED),
    'checked recheck': dict(gate='final', role='fixer', recheck={'exclude': []}, **CHECKED),
    'retained verification': dict(gate='code', role='author', verify_retained={'candidate': 'c' * 64}, **CHECKED),
}


def progress(changed):
    """A clean worktree observation, with one substantive scoped change or none."""
    observed = {'changed_paths': {'product.py': {'sha256': 'e' * 64}} if changed else {}, 'outside_scope': [],
                'protected_inputs': {'changed_paths': [], 'retained_intact': True}}
    observed['fingerprints'] = {'product.py': {'before': 'x', 'after': 'y'}} if changed else {}
    return observed


def decided(dispatch, observed, requested, *, executed=True, receipt=None, **extra):
    """The disposition publication records, and the submission it answers.

    `executed` is whether execution output was retained, 'stale' when none of it is fresh, and `receipt` the latest
    observed run of a bound check (support.receipts.run), passing by default.
    """
    fields = {'status': 'COMPLETE' if requested == 'COMPLETE' else 'BLOCKED', 'evidence': list(PROOF), **extra}

    def proof(fresh):
        return [OUTPUT] if executed and not (fresh and executed == 'stale') else []
    return progress_decision(dispatch, fields, (requested, fields.get('impediment')), observed, fields['evidence'],
                             fields['evidence'], proof, receipt or run()), fields


def published(dispatch, *, changed, executed, requested='COMPLETE', **options):
    """The disposition publication records, and the original validation then reads."""
    dispatch = {'progress_baseline': {}, **dispatch}
    observed = progress(changed)
    try:
        disposition, fields = decided(dispatch, observed, requested, executed=executed, disposition=requested, **options)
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
            'checked fixer': ('implement', 'substantive', 'observed_check'),
            'checked checkpoint': ('implement', 'substantive', 'observed_check'),
            'checked recheck': ('recheck', 'none_required', 'observed_check'),
            'retained verification': ('verify', 'forbidden', 'observed_check'),
        })
        # The reason asks for the proof that publication credits.
        for name, requirement in ((n, completion_requirement(d)) for n, d in DISPATCHES.items()):
            for proof, words in (('observed_check', 'the factory observed'), ('execution', 'fresh execution output')):
                self.assertEqual(words in requirement['reason'], requirement['proof'] == proof, (name, proof))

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
            ('legacy ordinary recheck', False, 'stale'): ('refused: continuation_required', None),
            ('legacy ordinary recheck', False, True): ('COMPLETE', 'valid'),
            ('legacy ordinary recheck', True, False): ('COMPLETE', 'valid'),
            ('checked recheck', False, False): ('COMPLETE', 'valid'),
            # ADR-022: an observed pass of the unchanged retained candidate completes it; any change refuses it.
            ('retained verification', False, True): ('COMPLETE', 'valid'),
            ('retained verification', True, True): ('refused: continuation_required', None),
        }
        answers = {key: published(DISPATCHES[key[0]], changed=key[1], executed=key[2]) for key in matrix}
        self.assertEqual(answers, matrix)

    def test_the_sheet_asks_for_a_passing_check_where_publication_does(self):
        """PARTIAL with a real change: a checkpoint needs an observed pass, other work with a bound check does not."""
        bound = dict(CHECKED, decision='Count the runs')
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
        # Neither does a run that failed, nor a fresh pass of a candidate other than the one bound at preparation.
        for receipt in (run('failed'), run('missing'), run(candidate='1' * 64)):
            self.assertEqual(published(verify, changed=False, executed=True, receipt=receipt), refused)
        observed = progress(False)
        decided(verify, observed, 'NO_PROGRESS', receipt=run('failed'))
        self.assertEqual(observed['check_receipt']['cause'], 'tests_failed')
        self.assertTrue(observed['check_receipt']['evidence'])

    def test_what_a_submission_publishes_and_what_it_still_needs(self):
        changed, unchanged = progress(True), progress(False)
        cosmetic = {**changed, 'fingerprints': {'product.py': {'before': 'x', 'after': 'x'}}}
        outside, inputs = {**changed, 'outside_scope': ['cli.py']}, changed['protected_inputs']
        unobserved = {**changed, 'error': 'missing_baseline'}
        dispatches = {**DISPATCHES, 'pinned fixer': {**DISPATCHES['ordinary fixer'], 'progress_baseline': {}}}
        partial = dict(handoff=dict(category='resource_limit', reason='Quota spent'))
        for name, observed, requested, options in (
                ('checkpoint author', changed, 'COMPLETE', {}), ('checkpoint author', changed, 'PARTIAL', partial),
                # A failure cites diagnostics: neither a passing check nor fresh output.
                ('checked checkpoint', unchanged, 'NO_PROGRESS',
                 dict(disposition='NO_PROGRESS', receipt=run('missing'), executed='stale')),
                ('ordinary fixer', outside, 'PARTIAL', {}), ('tests author', unchanged, 'PARTIAL', {}),
                ('legacy ordinary recheck', unchanged, 'PARTIAL', {}),
                ('tests author', unobserved, 'COMPLETE', {})):
            with self.subTest(name, requested=requested):
                self.assertEqual(decided(dispatches[name], observed, requested, **options)[0], requested)
        for name, options in (('tests author', dict(evidence=[])), ('legacy ordinary recheck', dict(executed=False))):
            self.assertEqual(decided(DISPATCHES[name], unchanged, 'PARTIAL', **options)[0], 'NO_PROGRESS')
        restore, product = 'Restore approved inputs', 'Make a substantive scoped product change'
        for name, observed, requested, options, needed in (
                ('ordinary fixer', outside, 'COMPLETE', {}, 'outside the assigned write scope'),
                ('pinned fixer', unobserved, 'COMPLETE', {}, restore),
                ('checked checkpoint', changed, 'COMPLETE', dict(receipt=run('failed')), 'The report shows failures'),
                ('checkpoint author', changed, 'COMPLETE', dict(executed='stale'), 'Retain fresh execution output'),
                ('checkpoint author', cosmetic, 'COMPLETE', {}, product), ('checkpoint recheck', cosmetic, 'COMPLETE', {}, product),
                ('checkpoint recheck', unchanged, 'PARTIAL', partial, product),
                *(('checkpoint author', {**changed, **broken}, 'PARTIAL', partial, restore) for broken in (
                    dict(error='observation_failed'), dict(outside_scope=['cli.py']),
                    dict(protected_inputs={**inputs, 'changed_paths': ['tests/t.py']}),
                    dict(protected_inputs={**inputs, 'retained_intact': False}))),
                *(('checkpoint author', changed, 'PARTIAL', dict(handoff=handoff), 'a concrete handoff') for handoff in (
                    None, *({**partial['handoff'], **broken} for broken in (
                        dict(next='Resume'), dict(category='other'), dict(reason=1), dict(reason='quota'))))),
                ('checkpoint author', unchanged, 'NO_PROGRESS', {}, 'Report NO_PROGRESS explicitly'),
                ('checkpoint author', unchanged, 'NO_PROGRESS', dict(disposition='NO_PROGRESS', executed=False),
                 'Retain diagnostic evidence')):
            with self.subTest(name, needed=needed, observed=observed, options=options), self.assertRaisesRegex(Failure, needed):
                decided(dispatches[name], observed, requested, **options)

    def test_an_impediment_stands_only_when_substantiated(self):
        for category, evidence, stands in ((None, PROOF, False), ('environment', PROOF, True), ('environment', [], False),
                                           ('access', [], True), ('unknown', PROOF, False), ('missing_deliverable', PROOF, False)):
            submitted = {'evidence': list(evidence)}
            if category:
                submitted['impediment'] = dict(category=category, operation='Run', observation='Refused', impact='No check',
                                               resolution='Grant it')
            for name, unsupported in (('ordinary fixer', 'NO_PROGRESS'), ('checkpoint author', 'refused: continuation_required'),
                                      ('retained verification', 'refused: continuation_required')):
                with self.subTest(name, category=category, evidence=evidence):
                    self.assertEqual(published(DISPATCHES[name], changed=False, executed=bool(evidence), requested='IMPEDIMENT',
                                               **submitted)[0], 'IMPEDIMENT' if stands else unsupported)
            if not stands:
                with self.subTest(category=category), self.assertRaisesRegex(Failure, 'Impediment is not substantiated'):
                    validate_progress(DISPATCHES['ordinary fixer'], dict(submitted, status='BLOCKED', disposition='IMPEDIMENT'))

    def test_a_published_original_is_held_to_the_same_rules(self):
        def original(disposition='COMPLETE', **changed):
            return {'status': 'COMPLETE' if disposition == 'COMPLETE' else 'BLOCKED', 'disposition': disposition,
                    'evidence': list(PROOF), 'progress': progress(True), **changed}

        fixer, checkpoint = ({**DISPATCHES[name], 'progress_baseline': {}} for name in ('ordinary fixer', 'checkpoint author'))
        recheck, unchanged = {**DISPATCHES['legacy ordinary recheck'], 'progress_baseline': {}}, original(progress=progress(False))
        verify, outside = DISPATCHES['retained verification'], {**progress(True), 'outside_scope': ['cli.py']}
        passed = {**progress(False), 'check_receipt': {'path': 'r.json'}, 'execution_proof': [OUTPUT]}
        for dispatch, outcome, measured in (
                (fixer, original(), True), (checkpoint, original('PARTIAL'), True), (verify, original(progress=passed), True),
                # Originals published before ADR-021 recorded no execution output: they replay under their evidence rule.
                (recheck, unchanged, True),
                # Only a completion, or what a checkpoint credits, is measured; the oldest originals recorded no progress.
                (fixer, original('PARTIAL', progress=outside), False), (checkpoint, original('NO_PROGRESS', progress=outside), False),
                (DISPATCHES['tests author'], original(), False),
                (DISPATCHES['ordinary fixer'], {'status': 'COMPLETE', 'evidence': []}, False)):
            with self.subTest(dispatch=dispatch, outcome=outcome):
                self.assertEqual(bool(validate_progress(dispatch, outcome)), measured)
        conflict, unclean, unverified = 'disposition conflict', 'lacks clean scoped progress', 'only on an observed pass'
        for dispatch, outcome, reason in (
                (fixer, original(None), conflict), (fixer, original('STALLED'), conflict),
                (fixer, original('PARTIAL', status='COMPLETE'), conflict),
                (DISPATCHES['ordinary fixer'], original(), 'no dispatch baseline'), (fixer, original(progress=outside), unclean),
                ({**fixer, 'fresh_after_repair': [PROOF[0]['sha256']]}, original(), unclean),
                (checkpoint, original('PARTIAL', progress=outside), unclean),
                ({**recheck, 'recheck': {'exclude': [PROOF[0]['sha256']]}}, unchanged, unclean),
                *((verify, original(progress={**passed, **broken}), unverified) for broken in (
                    dict(check_receipt=None), dict(execution_proof=[]), dict(changed_paths={'product.py': None}),
                    dict(outside_scope=['cli.py']))),
                ({k: v for k, v in verify.items() if k != 'progress_baseline'}, original(progress=passed), unverified)):
            with self.subTest(dispatch=dispatch, outcome=outcome), self.assertRaisesRegex(Failure, reason):
                validate_progress(dispatch, outcome)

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
