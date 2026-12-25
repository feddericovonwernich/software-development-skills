import hashlib
import json
import sys
import unittest

from support import factory_process
from support import rounds as rounds_support
from support.cli import FACTORY
from support.ticket import refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli.binding import checkout_entry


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
        mismatch = self.inspect('--expected', digest, status=1)
        self.assertEqual(mismatch['violations'][0]['code'], 'binding_mismatch')

    def test_binding_includes_optional_source_revision_and_slice_order(self):
        self.inputs['revision'] = 'a' * 40
        self.manifest.write_text(json.dumps(self.inputs))
        first_report = self.inspect()['data']
        first = first_report['binding']
        self.assertEqual(first_report['inputs']['revision'], 'a' * 40)

        self.inputs['revision'] = 'b' * 40
        self.manifest.write_text(json.dumps(self.inputs))
        second = self.inspect()['data']['binding']

        self.assertNotEqual(first, second)
        self.inputs['slices'] = ['slice-01', 'slice-02']
        self.manifest.write_text(json.dumps(self.inputs))
        staged = self.inspect()['data']['binding']
        self.inputs['slices'].reverse()
        self.manifest.write_text(json.dumps(self.inputs))
        self.assertNotEqual(self.inspect()['data']['binding'], staged)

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
        self.assertEqual([(row['round'], row['previous_binding'], row['status']) for row in report['data']['round_changes']],
                         [(str(path.relative_to(self.delivery)), digest, 'changed') for path in rounds])
        wrong = rounds[0].with_name('copy.md')
        wrong.write_bytes(rounds[0].read_bytes())
        foreign = self.delivery / 'other' / 'round.md'
        foreign.parent.mkdir()
        foreign.write_text(rounds[0].read_text().replace('DEM-T-001', 'DEM-T-002'))
        invalid = self.inspect('--round', wrong, '--round', foreign, status=1)['data']['round_changes']
        self.assertEqual(invalid, [dict(round=str(path), status='invalid', changed=None, affected_review_refs=[])
                                   for path in (wrong, foreign)])
        self.assertEqual([path.read_bytes() for path in files], before)
        requirement['sha256'] = hashlib.sha256(original.read_bytes()).hexdigest()
        self.manifest.write_text(json.dumps(self.inputs))
        self.assertNotEqual(self.inspect()['data']['binding'], digest)
        self.inspect('--expected', digest, status=1)

    def test_missing_or_redirected_evidence_is_not_replaced_by_recorded_digest(self):
        external = self.root / 'proof'
        entry = self.inputs['evidence'][0]
        (self.delivery / entry['path']).unlink()
        self.assertIn(entry['path'], json.dumps(self.inspect(status=1)))
        link = self.round.parent / 'evidence/link'
        link.symlink_to(external)
        refuses(self, 'invalid_snapshot', checkout_entry, self.root, self.delivery.relative_to(self.root))
        refuses(self, 'invalid_snapshot', checkout_entry, self.root, link.relative_to(self.root))
        for path in (str(external), '../../../proof', str(link.relative_to(self.delivery))):
            with self.subTest(path=path):
                entry['path'] = path
                self.manifest.write_text(json.dumps(self.inputs))
                self.inspect(status=1)

    def test_invalid_manifest_fails_closed(self):
        for raw in ('{', '[]', json.dumps({'artifact': self.inputs['artifact']}),
                    json.dumps({**self.inputs, 'artifact': self.inputs['artifact'] * 2}),
                    json.dumps({**self.inputs, 'requirements': 'ac1'}),
                    json.dumps({**self.inputs, 'evidence': [{'path': self.inputs['evidence'][0]['path']}]}),
                    json.dumps({**self.inputs, 'revision': 'A' * 40})):
            with self.subTest(raw=raw):
                self.manifest.write_text(raw)
                report = self.inspect(status=1)
                self.assertIsNone(report['data']['binding'])
                for violation in report['violations']:
                    self.assertTrue(violation['message'])
                    self.assertEqual(violation['code'], 'invalid_revision' if '"revision"' in raw else 'invalid_manifest')
