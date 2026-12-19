"""Does this bound proof cite execution output? (VF-118 live run, #71 EP-046)

The code/slice-01 binding's GREEN proof cited an authored capture: text the
worker typed through the evidence tool, with literal "\\n" sequences. The real
run output existed only in a coordinator note. Progress never credits typed
text as execution proof, but the staged proof accepted any bound path:
`round create`, the reviewers' `dispatch prepare` and `reserve`, `review check`
and `gate check` all accepted the binding.

ADR-025: a round created by this release (stamped `proof_rule: 2`) asks the
Assignment's execution_output for each proof field, and every surface refuses
it with `evidence_authored`. A round created before the rule is unstamped and
keeps its answer.
"""
import json
from pathlib import Path

import yaml

from support import factory_process
from support.cli import FACTORY
from support.closure import ClosureFixture
from support.handoff import digest, metadata
from support.rounds import default_prerequisite

TYPED = ('Actual check output:\\ntest_one_shot ... ok\\n\\n'
         '----------------------------------------------------------------------\\nRan 3 tests in 0.000s\\n\\nOK\\n')
FINDINGS = [('evidence_authored', 'proof.setup_evidence', 'new_proof'),
            ('evidence_authored', 'proof.behavior_evidence', 'new_proof')]


class ProofEvidenceDecisionTest(ClosureFixture):
    def run_factory(self, *args):
        result = factory_process.run([FACTORY, '--root', self.root, *args], cwd=self.root,
                                     capture_output=True, text=True, timeout=10)
        return json.loads(result.stdout)

    def refusal(self, *args):
        """The review preflight's findings in a refusal by any surface."""
        violation, = self.run_factory(*args)['violations']
        self.assertEqual(violation['code'], 'review_preflight', violation)
        return [(f['code'], f['field'], f['remedy']) for f in violation['findings']]

    def capture(self, name, text, dest):
        source = self.root / name
        source.write_text(text)
        entry = self.factory('evidence', 'capture', self.record, source,
                             (self.round.parent / 'evidence' / dest.format(digest=digest(source))).relative_to(
                                 self.delivery))
        return {'path': entry['path'], 'sha256': entry['sha256']}

    def manifest(self, name, inputs, original):
        manifest = self.delivery / name
        manifest.write_text(json.dumps({**inputs, 'producers': [
            {'path': original.relative_to(self.delivery).as_posix(), 'sha256': digest(original)}]}))
        return manifest, self.factory('binding', 'inspect', self.record, manifest)['binding']

    def stamp(self, path, **fields):
        """Rewrite a round's frontmatter fields, as a round of another release would hold them."""
        current = metadata(path)
        for key, value in fields.items():
            if value is None:
                current.pop(key, None)
            else:
                current[key] = value
        path.write_text('---\n' + yaml.safe_dump(current, sort_keys=False) + '---\n# Gate round\n')

    def slice_tests(self):
        self.review('architecture')
        self.review('tests', 'plan')
        before = self.bind('slice-01-baseline', self.base, f'{self.base} setup passed; expected count missing\n')
        assertion = self.retain('slice-01-test.py', 'assert count([1]) == 1\n')
        before[0].update(artifact=[assertion], technical_artifact=assertion['path'])
        return before

    def test_authored_green_is_refused_by_every_surface_and_a_historical_round_keeps_its_answer(self):
        self.review('tests', 'slice-01', inputs=self.slice_tests())
        # The author retains both its typed summary, through the authored tool's directory, and the run's output file.
        log = self.retain('slice-01-green.log', f'{self.first} setup and behavior passed\nRan 3 tests\n\nOK\n')
        typed = self.capture('evidence.md', TYPED, 'authored/{digest}/evidence.md')
        producer = Path(self.factory('round', 'create', self.record, 'code', '1', '--scope', 'slice-01',
                                     '--decision', 'Implement slice', '--binding', 'a' * 64)['round'])
        original = self.publish(producer, 'author', [log, typed], prerequisite='implement-slice-01')
        inputs = {'revision': self.first, 'baseline_revision': self.base, 'requirements': [self.requirements],
                  'artifact': [self.artifacts[self.first]], 'evidence': [log, typed]}
        green = dict(setup_status='passed', behavior_status='passed')
        incident = {**inputs, 'proof': {**green, 'setup_evidence': typed['path'], 'behavior_evidence': typed['path']}}
        valid = {**inputs, 'proof': {**green, 'setup_evidence': log['path'], 'behavior_evidence': log['path']}}
        manifest, binding = self.manifest('code-slice-01-incident.json', incident, original)
        create = ('round', 'create', self.record, 'code', '2', '--scope', 'slice-01', '--mode', 'full',
                  '--decision', 'Approve slice-01 code?')

        brief = self.delivery / 'ticket-run.md'
        unchanged = brief.read_bytes()
        self.assertEqual(self.refusal(*create, '--binding', binding, '--manifest', manifest), FINDINGS)
        self.assertEqual(brief.read_bytes(), unchanged)

        # The same binding in a round the previous release created: unstamped, so it keeps its answer.
        good, good_binding = self.manifest('code-slice-01-valid.json', valid, original)
        path = Path(self.factory(*create, '--binding', good_binding, '--manifest', good)['round'])
        self.assertEqual(metadata(path)['proof_rule'], 2)
        self.stamp(path, binding=binding, manifest=str(manifest), proof_rule=None)
        prepare = ('dispatch', 'prepare', path, 'fresh-b', '--writer', 'another', '--body', self.root / 'body.md',
                   '--prerequisite', default_prerequisite(path, 'fresh-b'))
        pending = self.factory(*prepare, '--assignment', 'pending', '--attempt', '1')
        self.approve_round(path, log, attempt=2)
        self.factory('review', 'check', path, '--binding', binding)
        self.factory('gate', 'check', path, '--binding', binding)

        # Stamped as this release creates it, every surface gives round create's answer.
        self.stamp(path, proof_rule=2)
        for surface in ((*prepare, '--assignment', 'late', '--attempt', '3'),
                        ('dispatch', 'reserve', pending['dispatch'], '--digest', pending['sha256']),
                        ('review', 'check', path, '--binding', binding),
                        ('gate', 'check', path, '--binding', binding)):
            with self.subTest(surface=surface[:2]):
                self.assertEqual(self.refusal(*surface), FINDINGS)
        self.assertFalse(Path(pending['dispatch'] + '.launch.json').exists())

    def test_a_coordinator_replay_counts_when_captured_from_its_output_file(self):
        """VF-001: the coordinator saved its replay output at a chosen name. Retained into the evidence
        directory, the same output file is filed under its digest and counts."""
        inputs, _ = self.slice_tests()
        output = f'{self.base} setup passed; expected count missing\nFAILED (failures=1)\n'
        named = self.capture('predecessor.txt', output, 'predecessor.txt')
        proof = self.baseline_proof(named)
        refused = {**inputs, 'evidence': [named], 'proof': proof}
        self.review('tests', 'slice-01', inputs=(refused, named), approve=False, violation='review_preflight')
        manifest = self.delivery / 'tests-slice-01-4.json'
        binding = self.factory('binding', 'inspect', self.record, manifest)['binding']
        self.assertEqual(self.refusal('round', 'create', self.record, 'tests', '4', '--scope', 'slice-01', '--mode',
                                      'full', '--decision', 'Again', '--binding', binding, '--manifest', manifest),
                         [('evidence_authored', 'proof.baseline_setup_evidence', 'new_proof'),
                          ('evidence_authored', 'proof.baseline_evidence', 'new_proof')])
        replay = self.capture('predecessor.txt', output, '')
        self.assertEqual(replay['path'], named['path'].replace('predecessor.txt', f'{named["sha256"]}/predecessor.txt'))
        path = self.review('tests', 'slice-01', number=3, inputs=({**inputs, 'evidence': [replay]}, replay))['path']
        binding = metadata(Path(path))['binding']
        self.factory('gate', 'check', path, '--binding', binding)
