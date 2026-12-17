"""Does a submission count as progress? (#71)

Three surfaces answer it for an implementation assignment: publication of an
ordinary dispatch, publication of a persistent checkpoint, and validation of
the retained original. All of them ask the Assignment aggregate
(delivery/assignment/model/progress.py). ADR-003 settled how they answer an
unqualified completion: refuse it before anything is published.
"""
import sys

from support.cli import FACTORY
from support.handoff import HandoffFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.cli import _progress

PROOF = [{'path': 'proof.log', 'sha256': 'b' * 64}]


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

    def test_a_recheck_bound_at_dispatch_accepts_fresh_proof(self):
        # Binding the check before execution (#71 EP-045) is what the ordinary path honours.
        dispatch = self.dispatch(recheck={'exclude': []})
        disposition, fields = self.publish(dispatch)
        self.assertEqual((disposition, self.validate(dispatch, fields)), ('COMPLETE', 'valid'))

    def test_a_scoped_product_edit_with_proof_completes(self):
        dispatch = self.dispatch()
        self.product.write_text('def count(runs): return sum(1 for _ in runs)\n')
        disposition, fields = self.publish(dispatch)
        self.assertEqual(disposition, 'COMPLETE')
        self.assertEqual(self.validate(dispatch, fields), 'valid')
