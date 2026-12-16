"""Does a submission count as progress? (#71)

Three surfaces answer it for an implementation assignment: publication of an
ordinary dispatch, publication of a persistent checkpoint, and validation of
the retained original. Today they answer the same input three ways.
"""
import sys

from support.cli import FACTORY
from support.handoff import HandoffFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.recovery import _progress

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
        ordinary, fields = self.publish(self.dispatch(**extra))
        persistent, _ = self.publish(self.dispatch(persistence=True, **extra))
        recorded = dict(fields, disposition='COMPLETE', status='COMPLETE')
        return dict(ordinary=ordinary, persistent=persistent,
                    original=self.validate(self.dispatch(**extra), recorded))

    def test_verified_existing_behaviour_without_a_product_edit(self):
        # The #71 incident: the check passes, nothing needed changing. Nothing bound the
        # assignment as a check before it ran, so each surface decides alone.
        self.assertEqual(self.answers(), dict(
            ordinary='NO_PROGRESS',  # silently recorded as a failed attempt
            persistent='refused: continuation_required',  # told to keep editing
            original='refused: invalid_progress'))  # a COMPLETE original fails validation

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
