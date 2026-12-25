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


FINAL, CODE, TESTS = ('final', 'ticket'), ('code', 'ticket'), ('tests', 'ticket')


def decision(path, **inputs):
    return dict(path=path, manifest='m', binding='x', test_boundary=False, inspection=dict(inputs=inputs),
                green=['green.log'], candidate_evidence=['replay.log'])


class ClosureTest(unittest.TestCase):
    ROUTE = dict(mode='light', checklist=False, staged=False, docs_required=False, replay_required=False)
    DATA = dict(mode='light', replay_required=False, staged=False, architecture_drift=False, test_correction=False,
                baseline='red')
    FULL_ROUTE = dict(ROUTE, mode='full', staged=True, docs_required=True, replay_required=True)
    FULL = dict(DATA, mode='full', staged=True, docs_required=True, replay_required=True, architecture_drift=True)

    def refused(self, message, rule, *args, **kwargs):
        self.assertIn(message, str(refuses(self, 'invalid_closure', rule, *args, **kwargs)))

    def test_route_and_requirements(self):
        self.assertEqual(model.closure_route_mode(dict(self.ROUTE, checklist=True)), 'checklist')
        self.assertEqual(model.final_decisions('full', True, False), (('code', 'cumulative'),) * 2)
        self.assertEqual(model.final_decisions('light', False, True), (FINAL, ('documentation', 'ticket')))
        self.assertEqual(model.required_checks(self.DATA), {'setup', 'behavior', 'baseline'})
        self.assertEqual(model.required_checks(dict(self.DATA, mode='checklist', replay_required=True)),
                         {'setup', 'behavior', 'replay'})
        rule = model.closure_requirements
        self.assertEqual(rule(self.DATA, [self.ROUTE]), 'light')
        self.assertEqual(rule(self.FULL, [self.ROUTE, self.FULL_ROUTE]), 'full')
        self.refused('Expected light, full or checklist', rule, dict(self.DATA, mode='checklist'), [self.ROUTE])
        for flag in ('replay_required', 'staged', 'architecture_drift', 'test_correction'):
            with self.subTest(flag=flag):
                self.refused('must be explicitly true or false', rule, dict(self.DATA, **{flag: None}), [self.ROUTE])
        self.refused('require full delivery', rule, dict(self.FULL, docs_required='yes'), [self.FULL_ROUTE])
        for name in ('docs_required', 'staged', 'architecture_drift'):
            with self.subTest(light=name):
                self.refused('require full delivery', rule, dict(self.DATA, **{name: True}), [dict(self.ROUTE, **{name: True})])
        for name in ('docs_required', 'staged', 'replay_required'):
            with self.subTest(route=name):
                self.refused('differ from the active route', rule, self.FULL, [dict(self.FULL_ROUTE, **{name: False})])
        for staged, baseline, accepted in ((False, 'red', True), (False, 'existing', True), (True, 'not_applicable', True),
                                           (False, 'not_applicable', False), (True, 'unknown', False)):
            data = dict(self.DATA, staged=staged, baseline=baseline)
            with self.subTest(staged=staged, baseline=baseline):
                if accepted:
                    model.require_baseline_classification(data)
                else:
                    refuses(self, 'invalid_closure', model.require_baseline_classification, data)

    def test_rounds_and_their_baseline(self):
        current = {CODE: decision('/code', revision='r1'), TESTS: decision('/tests', revision='b0')}
        selected = {CODE: dict(path='/code', manifest='m', binding='x', revision='r1'),
                    TESTS: dict(path='/tests', manifest='m', binding='x')}  # Only a reviewed revision is selected by it.
        verified = model.verified_rounds(selected, current, CODE)
        self.assertEqual([(entry['gate'], entry['scope']) for entry in verified], [CODE, TESTS])
        for change in (dict(path='/old'), dict(manifest='n'), dict(binding='y'), dict(revision='r2')):
            with self.subTest(change=change):
                refuses(self, 'invalid_closure', model.verified_rounds, selected | {CODE: selected[CODE] | change},
                        current, CODE)
        refuses(self, 'invalid_closure', model.verified_rounds, selected | {FINAL: selected[CODE]}, current, CODE)
        refuses(self, 'invalid_closure', model.verified_rounds, selected, current, FINAL)
        matrix = dict(baseline_revision='b0', proof=dict(baseline='red'))
        final = {CODE: decision('/code', baseline_revision='b0')}
        current = final | {TESTS: decision('/tests', **matrix)}
        full = dict(self.DATA, mode='full')
        self.assertEqual(model.approved_matrix(full, current, CODE, 'b0'), matrix)
        self.assertIsNone(model.approved_matrix(self.DATA, final, CODE, 'b0'))
        self.assertIsNone(model.approved_matrix(dict(full, staged=True), final, CODE, 'b0'))
        self.assertIsNone(model.approved_matrix(dict(self.DATA, mode='checklist'), final, CODE, None))
        refuses(self, 'invalid_closure', model.approved_matrix, self.DATA, final, CODE, 'b1')
        for change in (dict(baseline_revision='b1'), dict(proof=dict(baseline='existing'))):
            with self.subTest(change=change):
                refuses(self, 'invalid_closure', model.approved_matrix, full,
                        final | {TESTS: decision('/tests', **matrix | change)}, CODE, 'b0')

    def test_each_check_passed_on_its_revision_with_the_candidates_evidence(self):
        baseline, behavior, setup, replay = checks = [
            dict(name=name, status='passed', evidence=evidence, revision=revision) for name, evidence, revision in (
                ('baseline', 'baseline.log', 'b0'), ('behavior', 'green.log', 'r1'), ('setup', 'green.log', 'r1'),
                ('replay', 'replay.log', 'r1'))]
        options = dict(baseline='b0', revision='r1', evidence={'baseline.log': 'b', 'green.log': 'g', 'replay.log': 'p'},
                       final=FINAL, current={FINAL: decision('/final')}, matrix=None, matches_baseline='b'.__eq__,
                       required={'setup', 'behavior', 'baseline', 'replay'})
        model.check_closure_checks(checks, **options)
        self.refused('Missing required', model.check_closure_checks, checks[1:], **options)
        for broken in (None, ['setup'], *([check] for check in (
                dict(replay, name=None), dict(replay, name=' '), dict(replay, status='failed'), dict(replay, revision='b0'),
                dict(baseline, revision='r1'), dict(replay, evidence=['replay.log']), dict(replay, evidence='other.log')))):
            with self.subTest(broken=broken):
                self.refused('Each check must pass' if broken else 'Expected final verification checks',
                             model.check_closure_checks, broken, **options)
        self.refused('different revision', model.check_closure_checks, [dict(baseline, evidence='green.log')], **options)
        for check, evidence in ((behavior, 'replay.log'), (setup, 'replay.log'), (replay, 'green.log')):
            with self.subTest(check=check['name']):
                self.refused('must cite the current candidate', model.check_closure_checks, [dict(check, evidence=evidence)],
                             **options)

    def test_a_corrected_test_boundary_restricts_the_baseline_evidence(self):
        evidence = dict.fromkeys(('matrix.log', 'green.log', 'old.log', 'replay.log'), 'e')
        for final, boundary, cited, accepted in ((CODE, True, 'matrix.log', True), (CODE, True, 'green.log', True),
                                                 (CODE, True, 'old.log', False), (CODE, False, 'old.log', True),
                                                 (FINAL, True, 'old.log', True)):
            current = {final: dict(decision('/final'), test_boundary=boundary)}
            checks = [dict(name='baseline', status='passed', evidence=cited, revision='b0'),
                      dict(name='replay', status='passed', evidence='replay.log', revision='r1')]
            options = dict(baseline='b0', revision='r1', evidence=evidence, final=final, current=current,
                           matrix=dict(proof=dict(baseline_evidence='matrix.log')), required=set(),
                           matches_baseline=lambda digest: True)
            with self.subTest(final=final, boundary=boundary, cited=cited):
                if accepted:
                    model.check_closure_checks(checks, **options)
                else:
                    refuses(self, 'invalid_closure', model.check_closure_checks, checks, **options)

    def staged(self):
        def slice_(scope, before, after, baseline):
            return {('tests', scope): decision(scope, revision=before, proof=dict(baseline=baseline, red=scope)),
                    ('code', scope): decision(scope, revision=after, proof=dict(green=scope))}
        return {('tests', 'plan'): decision('plan', slices=['s1', 's2']), **slice_('s1', 'b0', 'c1', 'red'),
                **slice_('s2', 'c1', 'c2', 'existing'),
                ('code', 'cumulative'): decision('cumulative', revision='c2', baseline_revision='b0')}

    def test_slices_and_renewals(self):
        current = self.staged()
        data = model.closure_manifest('/rec', 'T', dict(self.FULL_ROUTE, docs_required=False), [], current, [], 'red')
        self.assertEqual((data['baseline'], data['slices']), ('red', ['s1', 's2']))
        model.check_slice_proofs(data, current, 'b0')
        proofs = data['slice_proofs']
        rebased = {scope: dict(proof, baseline_revision='b1') if scope == 's1' else proof for scope, proof in proofs.items()}
        for change, baseline in ((dict(slices=['s1']), 'b0'), (dict(slice_proofs=None), 'b0'), (dict(slice_proofs=['s1', 's2']), 'b0'),
                                 (dict(slice_proofs=proofs | {'s3': {}}), 'b0'), (dict(slice_proofs=proofs | {'s1': {}}), 'b0'),
                                 (dict(slice_proofs=rebased), 'b1')):
            with self.subTest(change=change):
                refuses(self, 'invalid_closure', model.check_slice_proofs, data | change, current, baseline)
        renewals = [dict(architecture_drift=True, test_correction=False)]
        model.check_renewal_flags(dict(architecture_drift=True, test_correction=False), renewals)
        refuses(self, 'invalid_closure', model.check_renewal_flags, dict(architecture_drift=False, test_correction=False), renewals)

    def test_the_manifest_binds_the_reviewed_revision_and_baseline(self):
        def manifest(baseline=None, head=None, route=self.ROUTE, renewals=(), final=FINAL, others={}, **inputs):
            current = {final: decision('/round', **dict(revision='r1', baseline_revision='b0') | inputs), **others}
            return model.closure_manifest('/rec', 'T', route, renewals, current, [('baseline', 'b.log'), ('setup', 's.log')],
                                          baseline, head)
        data = manifest('red')
        self.assertEqual((data['revision'], data['baseline'], data['baseline_revision']), ('r1', 'red', 'b0'))
        self.assertEqual([(check['name'], check['revision']) for check in data['checks']], [('baseline', 'b0'), ('setup', 'r1')])
        self.assertEqual(data['rounds'], [dict(path='/round', manifest='m', binding='x', revision='r1')])
        self.assertEqual(manifest(head='head')['revision'], 'head')
        self.assertEqual(manifest(head='head', snapshot={})['revision'], 'r1')
        self.assertEqual(manifest(proof=dict(baseline='existing'))['baseline'], 'existing')
        refuses(self, 'invalid_closure', manifest, 'red', proof=dict(baseline='existing'))
        full, checklist = dict(self.ROUTE, mode='full'), dict(self.ROUTE, checklist=True)
        renewal = dict(architecture_drift=True, test_correction=True, decisions=[dict(path='/old', binding='y', gate='code')])
        data = manifest(route=full, renewals=[renewal], final=CODE, others={TESTS: decision('/tests', proof=dict(baseline='red'))})
        self.assertEqual((data['baseline'], data['superseded_rounds']), ('red', [dict(path='/old', binding='y')]))
        self.assertEqual(model.closure_requirements(data, [full]), 'full')
        model.check_renewal_flags(data, [renewal])
        self.assertEqual(model.closure_requirements(manifest(route=checklist), [checklist]), 'light')

    def test_report(self):
        report = dict(status='COMPLETE', revision='r1', checks=[], closure_sha256=DIGEST)
        model.require_closure_report(report, 'r1', [], DIGEST)
        for broken in (None, *(dict(report, **change) for change in (dict(status='BLOCKED'), dict(revision='r2'),
                                                                     dict(checks=['setup']), dict(closure_sha256='b')))):
            with self.subTest(report=broken):
                refuses(self, 'invalid_closure', model.require_closure_report, broken, 'r1', [], DIGEST)
        # ADR-014: the narrative follows the one note body rule, control characters included.
        model.require_narrative('Verified.')
        for body in ('---\nx', 'Verified \x1b[31mred\x1b[0m'):
            refuses(self, 'invalid_closure', model.require_narrative, body)
        previous, owner = dict(closure_sha256=DIGEST, writer='o', status='COMPLETE'), dict(owner='o', after_reports=0)
        links = [dict(after_rounds=2)]
        self.assertTrue(model.reuses_report(previous, DIGEST, owner, links, 2))
        for changed in (dict(previous=None), dict(digest='b'), dict(rounds=3), dict(owner=dict(owner, owner='p')),
                        dict(owner=dict(owner, after_reports=1)), dict(previous=dict(previous, status='BLOCKED'))):
            with self.subTest(changed=changed):
                self.assertFalse(model.reuses_report(**dict(previous=previous, digest=DIGEST, owner=owner, links=links,
                                                            rounds=2) | changed))


if __name__ == '__main__':
    unittest.main()
