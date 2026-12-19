"""Is this staged proof complete enough to spend a review on? (#63 incident step 4)

A staged slice tests round bound the whole-ticket `baseline_revision` instead of
the slice's exact predecessor `revision`, and bound no `proof`. Every surface
that ran before the verdicts accepted it: `round create`, the reviewers'
`dispatch prepare` and `reserve`, and `review check`. Only `gate check`, after
both reviews were spent, refused it.

GateRound's review_preflight now answers for all of them (ADR-018): each
refuses with `review_preflight` and the same findings, before a review is spent.
"""
import json
from pathlib import Path

import yaml

from support import factory_process
from support.cli import FACTORY
from support.closure import ClosureFixture
from support.handoff import digest, metadata
from support.rounds import default_prerequisite


class StagedProofDecisionTest(ClosureFixture):
    def run_factory(self, *args):
        result = factory_process.run([FACTORY, '--root', self.root, *args], cwd=self.root,
                                     capture_output=True, text=True, timeout=10)
        return json.loads(result.stdout)

    def refusal(self, *args):
        """The review preflight's findings in a refusal by any surface."""
        violation, = self.run_factory(*args)['violations']
        self.assertEqual(violation['code'], 'review_preflight', violation)
        return violation['findings']

    def slice_review(self, inputs, original, number):
        """The round create call for a slice-01 tests review of an author's production, bound to inputs."""
        manifest = self.delivery / f'slice-01-{number}.json'
        manifest.write_text(json.dumps({**inputs, 'producers': [
            {'path': original.relative_to(self.delivery).as_posix(), 'sha256': digest(original)}]}))
        binding = self.factory('binding', 'inspect', self.record, manifest)['binding']
        return ('round', 'create', self.record, 'tests', str(number), '--scope', 'slice-01', '--mode', 'full',
                '--decision', 'Approve slice-01 tests?', '--binding', binding, '--manifest', manifest)

    def test_the_incident_binding_is_refused_before_review(self):
        self.review('architecture')
        self.review('tests', 'plan')
        inputs, evidence = self.bind('slice-01-baseline', self.base, 'Setup passed; expected count missing\n')
        assertion = self.retain('slice-01-test.py', 'assert count([1]) == 1\n')
        inputs.update(artifact=[assertion], technical_artifact=assertion['path'])
        # The whole-ticket baseline, no exact predecessor revision, no proof.
        incident = {key: value for key, value in inputs.items() if key != 'revision'}
        producer = self.factory('round', 'create', self.record, 'tests', '3', '--scope', 'slice-01',
                                '--decision', 'Produce slice tests', '--binding', 'a' * 64)['round']
        original = self.publish(producer, 'author', evidence, writer='tests-author')
        create = self.slice_review(incident, original, 4)
        brief = self.delivery / 'ticket-run.md'
        before = brief.read_bytes()
        findings = self.refusal(*create)
        self.assertEqual([(f['code'], f['field'], f['remedy']) for f in findings],
                         [('proof_missing', 'proof', 'rebind'), ('baseline_commit', 'revision', 'rebind')])
        self.assertEqual(brief.read_bytes(), before)
        # Bound to its exact revision with its proof, every surface accepts it.
        bound = {**inputs, 'proof': self.baseline_proof(evidence)}
        path = Path(self.factory(*self.slice_review(bound, original, 4))['round'])
        self.approve_round(path, evidence, reserve=True)
        binding = metadata(path)['binding']
        self.factory('review', 'check', path, '--binding', binding)
        self.factory('gate', 'check', path, '--binding', binding)

    def test_every_surface_refuses_a_binding_the_renewal_does_not_cover(self):
        self.review('architecture')
        old = self.review('tests')
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Bad assertion', '--test-correction')
        inputs = json.loads(Path(old['manifest']).read_text())
        # A round, dispatches and verdicts on the unchanged tests, as a CLI that did not check renewals
        # before review left them: hide the renewal while they are made.
        brief = self.delivery / 'ticket-run.md'
        fields = metadata(brief)
        renewals = fields.pop('renewals')
        brief.write_text('---\n' + yaml.safe_dump({**fields, 'renewals': []}) + '---\n')
        path = self.bound_review('tests', 'ticket', 5, 'full', inputs, self.originals['tests', 'ticket'])
        prepare = ('dispatch', 'prepare', path, 'fresh-b', '--writer', 'another', '--body', self.root / 'body.md',
                   '--prerequisite', default_prerequisite(path, 'fresh-b'))
        pending = self.factory(*prepare, '--assignment', 'pending', '--attempt', '1')
        self.approve_round(path, self.final[1], attempt=2)
        brief.write_text('---\n' + yaml.safe_dump({**metadata(brief), 'renewals': renewals}) + '---\n')

        binding = metadata(path)['binding']
        create = self.refusal('round', 'create', self.record, 'tests', '7', '--mode', 'full', '--decision', 'Again',
                              '--binding', binding, '--manifest', metadata(path)['manifest'])
        self.assertEqual([(f['code'], f['field'], f['remedy']) for f in create],
                         [('renewal_unchanged', 'artifact', 'fix')])
        for surface in ((*prepare, '--assignment', 'late', '--attempt', '3'),
                        ('dispatch', 'reserve', pending['dispatch'], '--digest', pending['sha256']),
                        ('review', 'check', path, '--binding', binding),
                        ('gate', 'check', path, '--binding', binding)):
            with self.subTest(surface=surface[:2]):
                self.assertEqual(self.refusal(*surface), create)
        self.assertFalse(Path(pending['dispatch'] + '.launch.json').exists())
