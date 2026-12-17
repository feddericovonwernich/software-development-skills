"""The GateRound model decides review bindings: digests, manifests, entries, snapshots and drift."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import gate
from support.gate import A, B, FailureCase


class BindingTest(FailureCase):
    def test_digests(self):
        self.assertTrue(gate.is_digest(A))
        self.assertFalse(gate.is_digest('A' * 64))
        self.assertEqual(gate.binding_digest({'b': 1, 'a': 'é'}), gate.binding_digest({'a': 'é', 'b': 1}))
        self.assertTrue(gate.valid_revision('a' * 64))
        self.assertFalse(gate.valid_revision('a' * 41))

    def test_manifest_shape(self):
        manifest = {'requirements': [], 'artifact': [], 'evidence': []}
        self.assertTrue(gate.manifest_shape_valid(manifest))
        self.assertFalse(gate.manifest_shape_valid({**manifest, 'other': 1}))
        self.assertFalse(gate.manifest_shape_valid([]))
        self.assertEqual(gate.bound_categories(manifest), ('requirements', 'artifact', 'evidence'))
        self.assertEqual(gate.bound_categories({**manifest, 'producers': []})[-1], 'producers')
        self.refuses('invalid_manifest', gate.check_draft_manifest, {**manifest, 'producers': []}, True)
        gate.check_draft_manifest({**manifest, 'producers': []}, False)

    def test_binding_entries(self):
        self.assertEqual(gate.binding_entry('evidence', 'log', draft=True), ({'path': 'log', 'sha256': None}, None))
        captured = {'path': 'p', 'sha256': A, 'factoryBuild': 'unknown', 'factorySourceRevision': 'unknown'}
        self.assertEqual(gate.binding_entry('evidence', captured, draft=False), ({'path': 'p', 'sha256': A}, None))
        self.assertEqual(gate.binding_entry('producers', captured, draft=False)[1]['code'], 'invalid_manifest')
        self.assertEqual(gate.binding_entry('artifact', {'path': 1, 'sha256': A}, draft=False)[1]['code'], 'invalid_path')
        self.assertEqual(gate.binding_entry('artifact', {'path': 'p', 'sha256': None}, draft=False)[1],
                         {'code': 'invalid_digest', 'message': "Invalid artifact digest for 'p'"})

    def test_safe_relative(self):
        self.assertTrue(gate.safe_relative('evidence/log.txt'))
        for unsafe in ('', '/abs', 'a/../b', 'a//b', './a', 'a/', 'a\\b', None):
            self.assertFalse(gate.safe_relative(unsafe), unsafe)

    def test_technical_artifact(self):
        inputs = {'artifact': [{'path': 'plan', 'sha256': A}], 'evidence': [{'path': 'log', 'sha256': B}]}
        self.assertEqual(gate.technical_artifact('plan', inputs), 'plan')
        self.refuses('invalid_manifest', gate.technical_artifact, 'other', inputs)
        self.refuses('invalid_manifest', gate.technical_artifact, 'plan', {**inputs, 'requirements': [{'sha256': A}]})

    def test_snapshot_revision(self):
        inputs = {'artifact': [{'path': 'artifact/x', 'sha256': A}]}
        snapshot = {'src/x.py': {'artifact': 'artifact/x', 'mode': '100644'}, 'old.py': None}
        revision = gate.snapshot_revision(dict(snapshot), inputs)
        self.assertEqual(gate.snapshot_revision(dict(snapshot), {**inputs, 'revision': revision}), revision)
        self.refuses('invalid_snapshot', gate.snapshot_revision, dict(snapshot), {**inputs, 'revision': B})
        self.refuses('invalid_snapshot', gate.snapshot_revision, {'.git/config': None}, inputs)
        self.refuses('invalid_snapshot', gate.snapshot_revision, {}, inputs)
        self.refuses('invalid_snapshot', gate.snapshot_revision, {'x': {'artifact': 'missing', 'mode': '100644'}}, inputs)

    def test_draft_snapshot_is_completed_from_the_checkout(self):
        inputs = {'artifact': [{'path': 'artifact/x', 'sha256': A}]}
        draft = {'src/x.py': 'artifact/x'}
        gate.snapshot_revision(draft, inputs, observe=lambda name: ('100755', A))
        self.assertEqual(draft, {'src/x.py': {'artifact': 'artifact/x', 'mode': '100755'}})
        error = self.refuses('invalid_snapshot', gate.snapshot_revision, {'src/x.py': 'artifact/x'}, inputs,
                             observe=lambda name: ('100644', B))
        self.assertIn('src/x.py', str(error))

    def test_binding_reference_drift_and_impact(self):
        fields = {'record': 'r', 'run': 'run', 'ticket': 't', 'binding': A, 'assignments': []}
        self.assertTrue(gate.binding_reference(fields, 'r', 'run', 't'))
        self.assertFalse(gate.binding_reference({**fields, 'binding': None}, 'r', 'run', 't'))
        self.assertFalse(gate.binding_drift({'binding': A, 'changes': [{'status': 'verified'}]}))
        self.assertTrue(gate.binding_drift({'binding': A, 'changes': [{'status': 'missing'}]}))
        review = {'role': 'fresh-b', 'assignment': 'r1', 'attempt': 1}
        changed, affected = gate.binding_impact(A, [review, {'role': 'author'}], B, False)
        self.assertTrue(changed)
        self.assertEqual([item['assignment'] for item in affected], ['r1'])
        self.assertEqual(gate.binding_impact(A, [review], A, False), (False, []))

    def test_technical_digest(self):
        inputs = {'artifact': [{'path': 'p', 'sha256': A}], 'technical_artifact': 'p'}
        self.assertEqual(gate.technical_digest(inputs), A)
        self.assertIsNone(gate.technical_digest({'artifact': []}))


if __name__ == '__main__':
    unittest.main()
