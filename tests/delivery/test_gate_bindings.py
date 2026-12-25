"""The GateRound model decides review bindings: digests, manifests, entries, snapshots and drift."""
import hashlib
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
        canonical = '{"a":"é","b":1}'.encode()
        self.assertEqual(gate.binding_digest({'b': 1, 'a': 'é'}), hashlib.sha256(canonical).hexdigest())
        self.assertTrue(gate.valid_revision('a' * 64))
        for value in ('a' * 41, None):
            self.assertFalse(gate.valid_revision(value), value)

    def test_manifest_shape(self):
        manifest = {'requirements': [], 'artifact': [], 'evidence': []}
        self.assertTrue(gate.manifest_shape_valid(manifest))
        for invalid in ({**manifest, 'other': 1}, {'requirements': [], 'artifact': []}, list(manifest)):
            self.assertFalse(gate.manifest_shape_valid(invalid), invalid)
        self.assertEqual(gate.bound_categories(manifest), ('requirements', 'artifact', 'evidence'))
        self.assertEqual(gate.bound_categories({**manifest, 'producers': []})[-1], 'producers')
        self.refuses('invalid_manifest', gate.check_draft_manifest, {**manifest, 'producers': []}, True)
        gate.check_draft_manifest({**manifest, 'producers': []}, False)
        for draft in (manifest, None):
            gate.check_draft_manifest(draft, True)

    def test_binding_entries(self):
        self.assertEqual(gate.binding_entry('evidence', 'log', draft=True), ({'path': 'log', 'sha256': None}, None))
        captured = {'path': 'p', 'sha256': A, 'factoryBuild': 'unknown', 'factorySourceRevision': 'unknown'}
        self.assertEqual(gate.binding_entry('evidence', captured, draft=False), ({'path': 'p', 'sha256': A}, None))
        for category, item, draft, code in (
                ('producers', captured, False, 'invalid_manifest'),
                ('evidence', {**captured, 'factoryBuild': None}, False, 'invalid_manifest'),
                ('evidence', {**captured, 'factoryBuild': 'v1'}, False, 'invalid_manifest'),
                ('evidence', {**captured, 'factorySourceRevision': None}, False, 'invalid_manifest'),
                ('evidence', {**captured, 'factorySourceRevision': 'main'}, False, 'invalid_manifest'),
                ('evidence', 'log', False, 'invalid_manifest'),
                ('evidence', ['path', 'sha256'], False, 'invalid_manifest'),
                ('evidence', ['path', 'sha256'], True, 'invalid_manifest'),
                ('artifact', {'path': 1, 'sha256': A}, False, 'invalid_path'),
                ('artifact', {'path': 'p', 'sha256': None}, False, 'invalid_digest'),
                ('artifact', {'path': 'p', 'sha256': 'x'}, True, 'invalid_digest')):
            with self.subTest(category=category, item=item, draft=draft):
                bound, violation = gate.binding_entry(category, item, draft=draft)
                self.assertEqual((bound, violation['code']), (None, code))
                if code == 'invalid_digest':
                    self.assertIn(f"{category} digest for {item['path']!r}", violation['message'])

    def test_safe_relative(self):
        self.assertTrue(gate.safe_relative('evidence/log.txt'))
        for unsafe in ('', '/abs', 'a/../b', 'a//b', './a', 'a/', 'a\\b', 'a\x00b', 5):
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
        self.assertEqual(gate.snapshot_revision(dict(reversed(snapshot.items())), inputs), revision)
        for scope in ({}, ['src/x.py']):
            self.assertIn('nonempty', str(self.refuses('invalid_snapshot', gate.snapshot_revision, scope, inputs)))
        for path in ('.', '/a', '.git/config', '.sdlc/x', 'a//b', 'a/../b', 'a\\b', 'a\x00b'):
            with self.subTest(path=path):
                refused = self.refuses('invalid_snapshot', gate.snapshot_revision, {path: None}, inputs)
                self.assertIn('Unsafe', str(refused))
        mapped = snapshot['src/x.py']
        for entry in (5, {**mapped, 'extra': 1}, {**mapped, 'mode': '100600'}, {**mapped, 'artifact': ['artifact/x']},
                      {**mapped, 'artifact': 'missing'}):
            with self.subTest(entry=entry):
                refused = self.refuses('invalid_snapshot', gate.snapshot_revision, {'x': entry}, inputs)
                self.assertIn('Map each file', str(refused))

    def test_draft_snapshot_is_completed_from_the_checkout(self):
        inputs = {'artifact': [{'path': 'artifact/x', 'sha256': A}]}
        draft = {'src/x.py': 'artifact/x'}
        gate.snapshot_revision(draft, inputs, observe=lambda name: ('100755', A))
        completed = {'src/x.py': {'artifact': 'artifact/x', 'mode': '100755'}}
        self.assertEqual(draft, completed)
        gate.snapshot_revision(draft, inputs, observe=lambda name: ('100755', A))
        self.assertEqual(draft, completed)
        for actual, message in ((('100644', B), 'Checkout differs from selected snapshot: src/x.py'),
                                (None, 'Map each file')):
            refused = self.refuses('invalid_snapshot', gate.snapshot_revision, {'src/x.py': 'artifact/x'}, inputs,
                                   observe=lambda name: actual)
            self.assertIn(message, str(refused))

    def test_binding_reference_drift_and_impact(self):
        fields = {'record': 'r', 'run': 'run', 'ticket': 't', 'binding': A, 'assignments': []}
        self.false_each(lambda item: gate.binding_reference(item, 'r', 'run', 't'), fields, {'record': 'x'}, {'run': 'x'},
                        {'ticket': 'x'}, {'binding': None}, {'assignments': None})
        self.assertFalse(gate.binding_drift({'binding': A, 'changes': [{'status': 'verified'}]}))
        self.assertTrue(gate.binding_drift({'binding': A, 'changes': [{'status': 'missing'}]}))
        self.assertTrue(gate.binding_drift({'binding': None, 'changes': []}))
        review = {'role': 'fresh-b', 'assignment': 'r1', 'attempt': 1}
        for previous, binding, drift in ((A, B, False), (A, A, True), (None, None, False)):
            with self.subTest(previous=previous, binding=binding, drift=drift):
                changed, affected = gate.binding_impact(previous, [review, {'role': 'author'}, 'x'], binding, drift)
                self.assertEqual((changed, [item['assignment'] for item in affected]), (True, ['r1']))
        self.assertEqual(gate.binding_impact(A, [review], A, False), (False, []))

    def test_technical_digest(self):
        inputs = {'artifact': [{'path': 'p', 'sha256': A}], 'technical_artifact': 'p'}
        self.assertEqual(gate.technical_digest(inputs), A)
        self.assertIsNone(gate.technical_digest({'artifact': []}))


if __name__ == '__main__':
    unittest.main()
