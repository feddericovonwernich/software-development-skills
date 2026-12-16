import hashlib
import json
import unittest

from support import factory_process
from support import rounds as rounds_support
from support.cli import FACTORY


class FactoryBindingTest(unittest.TestCase):
    factory = rounds_support.RoundFixture.factory

    def setUp(self):
        rounds_support.RoundFixture.setUp(self)
        self.manifest = self.root / 'inputs.json'
        self.inputs = {
            'requirements': [self.capture('ac1', b'Keep originals')],
            'artifact': [self.capture('patch', b'change')],
            'evidence': [self.capture('proof', b'passed\x00\xff')],
        }
        self.manifest.write_text(json.dumps(self.inputs))

    def capture(self, name, raw):
        source = self.root / name
        source.write_bytes(raw)
        path = f'code/round-01/evidence/{name}'
        self.factory('evidence', 'capture', self.record, source, path)
        return {'path': path, 'sha256': hashlib.sha256(raw).hexdigest()}

    def inspect(self, *args, status=0):
        result = factory_process.run(
            [FACTORY, '--root', self.root, 'binding', 'inspect', self.record, self.manifest, *args],
            cwd=self.root, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertIs(report['ok'], status == 0, report)
        self.assertEqual(bool(report['violations']), status != 0, report)
        return report

    def test_binding_is_canonical_but_preserves_review_order(self):
        self.inputs['requirements'].append(self.capture('ac2', b'Check digests'))
        self.manifest.write_text(json.dumps(self.inputs))
        digest = self.inspect()['data']['binding']
        self.assertRegex(digest, r'^[0-9a-f]{64}$')
        self.manifest.write_text(json.dumps(self.inputs, sort_keys=True, indent=2))
        self.assertEqual(self.inspect('--expected', digest)['data']['binding'], digest)
        self.inspect('--expected', digest[:-1], status=1)
        self.inputs['requirements'].reverse()
        self.manifest.write_text(json.dumps(self.inputs))
        self.assertNotEqual(self.inspect()['data']['binding'], digest)
        self.inspect('--expected', digest, status=1)

    def test_binding_includes_optional_source_revision(self):
        self.inputs['revision'] = 'a' * 40
        self.manifest.write_text(json.dumps(self.inputs))
        first_report = self.inspect()['data']
        first = first_report['binding']
        self.assertEqual(first_report['inputs']['revision'], 'a' * 40)

        self.inputs['revision'] = 'b' * 40
        self.manifest.write_text(json.dumps(self.inputs))
        second = self.inspect()['data']['binding']

        self.assertNotEqual(first, second)

    def test_changed_requirements_report_affected_rounds_without_rewriting(self):
        digest = self.inspect()['data']['binding']
        rounds = []
        for number in (2, 3):
            self.factory('round', 'create', self.record, 'code', str(number), '--mode', 'full',
                         '--decision', 'Does the change satisfy AC1?', '--binding', digest)
            rounds.append(self.delivery / f'code/round-{number:02}/round.md')
        requirement = self.inputs['requirements'][0]
        original = self.delivery / requirement['path']
        original.unlink()
        original.write_bytes(b'Changed requirement')
        files = [*rounds, original, self.manifest]
        before = [path.read_bytes() for path in files]
        report = self.inspect('--expected', digest, '--round', rounds[0], '--round', rounds[1], status=1)
        details = json.dumps(report)
        self.assertIn(requirement['path'], details)
        self.assertIn(hashlib.sha256(original.read_bytes()).hexdigest(), details)
        for path in rounds:
            self.assertIn(str(path.relative_to(self.delivery)), details)
        self.assertEqual([path.read_bytes() for path in files], before)
        requirement['sha256'] = hashlib.sha256(original.read_bytes()).hexdigest()
        self.manifest.write_text(json.dumps(self.inputs))
        self.assertNotEqual(self.inspect()['data']['binding'], digest)
        self.inspect('--expected', digest, status=1)

    def test_missing_evidence_is_not_replaced_by_recorded_digest(self):
        path = self.inputs['evidence'][0]['path']
        (self.delivery / path).unlink()
        self.assertIn(path, json.dumps(self.inspect(status=1)))

    def test_matching_bytes_cannot_escape_delivery(self):
        external = self.root / 'proof'
        entry = self.inputs['evidence'][0]
        link = self.round.parent / 'evidence/link'
        link.symlink_to(external)
        for path in (str(external), '../../../proof', str(link.relative_to(self.delivery))):
            with self.subTest(path=path):
                entry['path'] = path
                self.manifest.write_text(json.dumps(self.inputs))
                self.inspect(status=1)

    def test_invalid_manifest_fails_closed(self):
        for raw in ('{', '[]', json.dumps({'artifact': self.inputs['artifact']}),
                    json.dumps({**self.inputs, 'requirements': 'ac1'}),
                    json.dumps({**self.inputs, 'evidence': [{'path': self.inputs['evidence'][0]['path']}]}),
                    json.dumps({**self.inputs, 'revision': 'A' * 40})):
            with self.subTest(raw=raw):
                self.manifest.write_text(raw)
                self.inspect(status=1)
