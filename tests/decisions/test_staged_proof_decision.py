"""Is this staged proof complete enough to spend a review on? (#63 incident step 4)

A staged slice tests round bound the whole-ticket `baseline_revision` instead of
the slice's exact predecessor `revision`, and bound no `proof`. Every surface
that runs before the verdicts accepted it: `round create`, the reviewers'
`dispatch prepare` and `review check`. Only `gate check`, after both reviews
were spent, refused it.
"""
import json

from support import factory_process
from support.cli import FACTORY
from support.closure import ClosureFixture
from support.handoff import metadata


class StagedProofDecisionTest(ClosureFixture):
    def run_factory(self, *args):
        result = factory_process.run([FACTORY, '--root', self.root, *args], cwd=self.root,
                                     capture_output=True, text=True, timeout=10)
        return json.loads(result.stdout)

    def staged_tests_round(self, inputs, evidence):
        """A slice-01 tests round produced by an author and bound to the given inputs, without verdicts."""
        producer = self.factory('round', 'create', self.record, 'tests', '3', '--scope', 'slice-01',
                                '--decision', 'Produce slice tests', '--binding', 'a' * 64)['round']
        originals = [self.publish(producer, 'author', evidence, writer='tests-author')]
        return self.bound_review('tests', 'slice-01', 4, 'full', inputs, originals)

    def setUp(self):
        super().setUp()
        self.review('architecture')
        self.review('tests', 'plan')
        inputs, self.evidence = self.bind('slice-01-baseline', self.base, 'Setup passed; expected count missing\n')
        assertion = self.retain('slice-01-test.py', 'assert count([1]) == 1\n')
        inputs.update(artifact=[assertion], technical_artifact=assertion['path'])
        # The incident's binding: the whole-ticket baseline, no exact predecessor revision, no proof.
        del inputs['revision']
        self.inputs = inputs

    def test_surfaces_before_verdicts_accept_what_gate_check_refuses(self):
        path = self.staged_tests_round(self.inputs, self.evidence)
        # round create accepted it; the reviewers' dispatch prepare and reserve accept it.
        self.approve_round(path, self.evidence, reserve=True)
        binding = metadata(path)['binding']
        self.factory('review', 'check', path, '--binding', binding)
        # Only gate check, after both reviews were spent, refuses it.
        report = self.run_factory('gate', 'check', path, '--binding', binding)
        self.assertEqual([(v['code'], v['message']) for v in report['violations']],
                         [('invalid_gate', 'Require successful setup and bound observations for the reviewed decision')])
