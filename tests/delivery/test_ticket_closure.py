"""TicketDelivery's closure rules (delivery/ticket/model/closure.py), asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule on its own.
"""
import sys
import unittest

from support.cli import FACTORY
from support.ticket import DIGEST, refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket as model


class ClosureTest(unittest.TestCase):
    ROUTE = dict(mode='light', checklist=False, staged=False, docs_required=False, replay_required=False)
    DATA = dict(mode='light', replay_required=False, staged=False, architecture_drift=False, test_correction=False,
                baseline='red')

    def test_route_and_requirements(self):
        self.assertEqual(model.closure_route_mode(dict(self.ROUTE, checklist=True)), 'checklist')
        self.assertEqual(model.final_decisions('full', True, False), (('code', 'cumulative'),) * 2)
        self.assertEqual(model.final_decisions('light', False, True), (('final', 'ticket'), ('documentation', 'ticket')))
        self.assertEqual(model.closure_requirements(self.DATA, [self.ROUTE]), 'light')
        refuses(self, 'invalid_closure', model.closure_requirements, dict(self.DATA, staged=True), [self.ROUTE])
        refuses(self, 'invalid_closure', model.closure_requirements, dict(self.DATA, mode='checklist'), [self.ROUTE])
        refuses(self, 'invalid_closure', model.closure_requirements, dict(self.DATA, replay_required=True), [self.ROUTE])
        self.assertEqual(model.required_checks(self.DATA), {'setup', 'behavior', 'baseline'})
        self.assertEqual(model.required_checks(dict(self.DATA, mode='checklist', replay_required=True)),
                         {'setup', 'behavior', 'replay'})
        model.require_baseline_classification(self.DATA)
        refuses(self, 'invalid_closure', model.require_baseline_classification, dict(self.DATA, baseline='not_applicable'))

    def current(self):
        inputs = dict(revision='r1', baseline_revision='b0', evidence=[dict(path='log', sha256='e')], proof={})
        return {('final', 'ticket'): dict(path='/round', manifest='m', binding='x', test_boundary=False,
                                          inspection=dict(inputs=inputs), green=['log'], candidate_evidence=['log'])}

    def test_rounds_and_checks(self):
        current = self.current()
        final = ('final', 'ticket')
        selected = {final: dict(path='/round', manifest='m', binding='x', revision='r1')}
        self.assertEqual(model.verified_rounds(selected, current, final)[0]['gate'], 'final')
        refuses(self, 'invalid_closure', model.verified_rounds, {final: dict(selected[final], revision='r2')}, current, final)
        self.assertIsNone(model.approved_matrix(self.DATA, current, final, 'b0'))
        refuses(self, 'invalid_closure', model.approved_matrix, self.DATA, current, final, 'b1')
        checks = [dict(name=name, status='passed', evidence='log', revision='b0' if name == 'baseline' else 'r1')
                  for name in ('setup', 'behavior', 'baseline')]
        options = dict(baseline='b0', revision='r1', evidence={'log': 'e'}, final=final, current=current, matrix=None,
                       required={'setup', 'behavior', 'baseline'}, matches_baseline=lambda digest: digest == 'e')
        model.check_closure_checks(checks, **options)
        refuses(self, 'invalid_closure', model.check_closure_checks, checks[:2], **options)
        refuses(self, 'invalid_closure', model.check_closure_checks, checks, **dict(options, matches_baseline=lambda d: False))
        refuses(self, 'invalid_closure', model.check_closure_checks, [dict(checks[0], status='failed')], **options)

    def test_slices_and_renewals(self):
        current = {('tests', 'plan'): dict(inspection=dict(inputs=dict(slices=['s1']))),
                   ('tests', 's1'): dict(inspection=dict(inputs=dict(revision='b0', proof=dict(red='x')))),
                   ('code', 's1'): dict(inspection=dict(inputs=dict(revision='c1', proof=dict(green='y'))))}
        proof = dict(red='x', green='y', baseline_revision='b0', revision='c1')
        model.check_slice_proofs(dict(slices=['s1'], slice_proofs={'s1': proof}), current, 'b0')
        refuses(self, 'invalid_closure', model.check_slice_proofs, dict(slices=['s1'], slice_proofs={'s1': {}}), current, 'b0')
        model.check_renewal_flags(dict(architecture_drift=True, test_correction=False),
                                  [dict(architecture_drift=True, test_correction=False)])
        refuses(self, 'invalid_closure', model.check_renewal_flags, dict(architecture_drift=False, test_correction=False),
                [dict(architecture_drift=True, test_correction=False)])

    def test_manifest_and_report(self):
        data = model.closure_manifest('/rec', 'T', self.ROUTE, [], self.current(), [('setup', 'log')], 'red')
        self.assertEqual((data['revision'], data['baseline'], data['baseline_revision']), ('r1', 'red', 'b0'))
        self.assertEqual(data['checks'], [dict(name='setup', evidence='log', status='passed', revision='r1')])
        self.assertEqual(data['rounds'], [dict(path='/round', manifest='m', binding='x', revision='r1')])
        report = dict(status='COMPLETE', revision='r1', checks=[], closure_sha256=DIGEST)
        model.require_closure_report(report, 'r1', [], DIGEST)
        refuses(self, 'invalid_closure', model.require_closure_report, report, 'r2', [], DIGEST)
        model.require_narrative('Verified.')
        refuses(self, 'invalid_closure', model.require_narrative, '---\nx')
        # ADR-014: the narrative follows the one note body rule, control characters included.
        model.require_narrative('Verified.')
        refuses(self, 'invalid_closure', model.require_narrative, 'Verified \x1b[31mred\x1b[0m')
        owner = dict(owner='o', after_reports=0)
        previous = dict(closure_sha256=DIGEST, writer='o', status='COMPLETE')
        self.assertTrue(model.reuses_report(previous, DIGEST, owner, [dict(after_rounds=2)], 2))
        self.assertFalse(model.reuses_report(previous, DIGEST, owner, [dict(after_rounds=1)], 2))
        self.assertFalse(model.reuses_report(None, DIGEST, owner, [], 0))


if __name__ == '__main__':
    unittest.main()
