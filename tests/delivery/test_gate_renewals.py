"""GateRound decides whether a later round renews a superseded approval, or the first reason it does not."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import gate
from support.gate import A, B, C, REV, proof, FailureCase

D, OLD, NEW = 'd' * 64, 'e' * 64, 'f' * 64
OTHER = '2' * 40
SETUP, LOG = {'path': 'baseline_setup.log', 'sha256': A}, {'path': 'baseline.log', 'sha256': B}


def approval(name='tests', scope='ticket', **inputs):
    """An approved round 3 of a decision, starting from REV."""
    field = gate.predecessor_field(name, scope)
    return {'gate': name, 'scope': scope, 'round': 3, 'binding': C, 'inspection': {'inputs': {
        'artifact': [{'path': 'old.py', 'sha256': OLD}], 'technical_artifact': 'old.py', field: REV, **inputs}}}


def correction(name='tests', scope='ticket', **inputs):
    """Round 5 of the same decision, corrected by a fixer whose proof was observed after the renewal at round 4."""
    field = gate.predecessor_field(name, scope)
    return {'round': 5, 'binding': D, 'green': [], 'baselines': {}, 'revisions': {A: [REV], B: [REV]},
            'first_seen': {A: (4, 1), B: (4, 1)}, 'production_evidence': [(4, 'fixer', [SETUP, LOG])],
            'inspection': {'inputs': {'artifact': [{'path': 'new.py', 'sha256': NEW}], 'technical_artifact': 'new.py',
                                      field: REV, 'evidence': [SETUP, LOG], 'proof': proof(), **inputs}}}


class RenewalTest(FailureCase):
    def found(self, old, replacement, scope='ticket', checks=(), **event):
        findings = gate.renewal_findings(old, replacement, {'correction_scope': scope, 'after_rounds': 4, **event}, checks)
        return [(finding['code'], finding['field'], finding['remedy']) for finding in findings]

    def test_a_correction_renews_only_with_a_new_artifact_on_the_same_baseline(self):
        unchanged, artifact = ('renewal_unchanged', 'artifact', 'fix'), ('renewal_unchanged', 'technical_artifact', 'fix')
        undesignated = ('renewal_artifact', 'technical_artifact')
        baseline = ('renewal_baseline', 'baseline_revision', 'rebind')
        kept = [{'path': 'new.py', 'sha256': NEW}, {'path': 'old.py', 'sha256': OLD}]
        without = {'technical_artifact': None}
        for name, old, replacement, event, expected in (
                ('corrected', approval(), correction(), {}, []),
                ('its first baseline', approval(baseline_revision=REV, artifact=[]), correction(), {}, []),
                ('an earlier or same round', approval(), {**correction(), 'round': 3}, {}, ('renewal_order', 'round', 'order')),
                ('no artifact designated', approval(), correction(**without), {}, (*undesignated, 'rebind')),
                ('no approved artifact to correct', approval(**without), correction(), {'decisions': []},
                 (*undesignated, 'fix')),
                ('a rejection that designated none', approval(**without), correction(), {}, []),
                ('the approved artifact kept', approval(), correction(artifact=kept), {}, unchanged),
                ('an artifact bound before', approval(evidence=[{'path': 'x', 'sha256': NEW}]), correction(), {}, artifact),
                ('another baseline', approval(), correction(baseline_revision=OTHER), {}, baseline),
                ('no baseline', approval(), correction(baseline_revision=None), {}, baseline)):
            with self.subTest(name):
                self.assertEqual(self.found(old, replacement, **event), [expected] if expected else [])
        unbound = approval()
        del unbound['inspection']['inputs']['baseline_revision']
        self.assertEqual(self.found(unbound, correction()), [])
        self.assertEqual(self.found(unbound, correction(baseline_revision=None)), [baseline])

    def test_which_decisions_need_a_corrected_artifact(self):
        """The corrected decision, architecture and final do; what follows them is only produced and observed again."""
        same = {'artifact': [{'path': 'old.py', 'sha256': OLD}], 'technical_artifact': 'old.py'}
        author = [(4, 'author', [SETUP, LOG])]
        unchanged = [('renewal_unchanged', 'artifact', 'fix')]
        for name, scope, corrected, expected in (
                ('architecture', 'ticket', 'ticket', unchanged), ('final', 'ticket', 'ticket', unchanged),
                ('tests', 'ticket', 'ticket', unchanged), ('tests', 'plan', 'plan', unchanged),
                ('tests', 'plan', 'ticket', []), ('tests', 'slice-02', 'slice-01', []), ('code', 'ticket', 'ticket', [])):
            with self.subTest(gate=name, scope=scope, corrected=corrected):
                replacement = {**correction(name, scope, **same), 'production_evidence': author,
                               'green': [SETUP['path']]}
                self.assertEqual(self.found(approval(name, scope), replacement, corrected), expected)
        self.assertEqual(self.found(approval('documentation'), correction('documentation', **same)), [])
        self.assertEqual(self.found(approval('tests', 'plan'), {**correction('tests', 'plan', **same), 'binding': C}, 'plan'),
                         [])
        # A corrected plan or architecture has no proof, evidence or baseline.
        nothing = {'proof': None, 'evidence': [], 'baseline_revision': None}
        for name, scope in (('tests', 'plan'), ('architecture', 'ticket')):
            self.assertEqual(self.found(approval(name, scope), correction(name, scope, **nothing), scope), [])

    def test_a_correction_needs_its_fixer_after_the_renewal(self):
        producer = [('renewal_producer', 'producers', 'fix')]
        for name, production, expected in (
                ('before the renewal', [(3, 'fixer', [SETUP, LOG])], producer),
                ('by an author', [(4, 'author', [SETUP, LOG])], producer),
                ('by the latest fixer', [(4, 'fixer', []), (5, 'fixer', [SETUP, LOG])], [])):
            with self.subTest(name):
                self.assertEqual(self.found(approval(), {**correction(), 'production_evidence': production}), expected)
        stale = {**correction(), 'production_evidence': [(4, 'fixer', [SETUP, LOG]), (5, 'fixer', [SETUP])]}
        self.assertEqual(self.found(approval(), stale), [('renewal_stale_evidence', 'proof.baseline_evidence', 'rebind')])

    def test_its_proof_is_observed_after_the_renewal(self):
        rerun = {'path': 'rerun.log', 'sha256': D}
        production = [(4, 'fixer', [SETUP, LOG, rerun])]

        def candidates(**changes):
            replacement = {**correction(), 'production_evidence': production, 'revisions': {A: [REV], B: [REV], D: [REV]},
                           **changes}
            finding, = gate.renewal_findings(approval(), replacement, {'correction_scope': 'ticket', 'after_rounds': 4})
            self.assertEqual((finding['code'], finding['field']), ('renewal_stale_evidence', 'proof.baseline_evidence'))
            self.assertEqual(finding['remedy'], 'rebind' if finding['candidates'] else 'new_proof')
            return finding['candidates']
        early = {A: (4, 1), B: (4, 0)}
        self.assertEqual(candidates(first_seen=early), [SETUP, rerun])
        self.assertEqual(candidates(first_seen={**early, D: (4, 1)}), [SETUP, rerun])
        self.assertEqual(candidates(first_seen={**early, D: (4, 0)}), [SETUP])
        self.assertEqual(candidates(first_seen=early, revisions={A: [REV], B: [REV], D: [OTHER]}), [SETUP])
        self.assertEqual(candidates(revisions={A: [REV], B: [OTHER]}), [SETUP])
        self.assertEqual(candidates(production_evidence=[(4, 'fixer', [SETUP, {**LOG, 'sha256': D}])]),
                         [SETUP, {**LOG, 'sha256': D}])
        both = {**correction(), 'first_seen': {A: (4, 0), B: (4, 0)}}
        self.assertEqual(self.found(approval(), both), [
            ('renewal_stale_evidence', f'proof.{name}_evidence', 'new_proof') for name in ('baseline_setup', 'baseline')])
        incomplete = correction(proof={**proof(), 'baseline_status': 'failed'})
        self.assertEqual(self.found(approval(), incomplete), [('proof_status', 'proof.baseline_status', 'new_proof')])
        # An incomplete proof refuses; any other reason is only not a renewal.
        event = {'correction_scope': 'ticket', 'after_rounds': 4}
        self.assertTrue(gate.renewed(approval(), correction(), event))
        self.assertFalse(gate.renewed(approval(), {**correction(), 'round': 3}, event))
        self.refuses('invalid_gate', gate.renewed, approval(), incomplete, event)

    def test_code_is_renewed_by_its_current_green(self):
        setup, behavior = {'path': 'setup.log', 'sha256': A}, {'path': 'behavior.log', 'sha256': B}
        both = [setup['path'], behavior['path']]
        checks = [{'name': 'setup', 'evidence': 'setup.log'}, {'name': 'behavior', 'evidence': 'behavior.log'},
                  {'name': 'baseline', 'evidence': 'old.log'}]

        def code(scope, green, **changes):
            inputs = {'evidence': [setup, behavior], 'proof': proof(names=('setup', 'behavior')) if scope != 'ticket' else None}
            return {**correction('code', scope, **inputs), 'green': green, 'revisions': {A: [OTHER], B: [OTHER]},
                    'production_evidence': [(4, 'author', [])], **changes}
        stale = ('renewal_stale_evidence', 'proof.behavior_evidence', 'rebind')
        unobserved = ('renewal_fresh_evidence', 'evidence', 'new_proof')
        for scope, green, cited, expected in (
                ('ticket', both, (), []), ('ticket', both[:1], (), []), ('ticket', [], (), [unobserved]),
                ('ticket', both, checks, []), ('ticket', both[:1], checks, [('renewal_checks', 'checks', 'new_proof')]),
                ('slice-01', both, (), []), ('slice-01', both[:1], (), [stale])):
            with self.subTest(scope=scope, green=green, checks=bool(cited)):
                self.assertEqual(self.found(approval('code', scope), code(scope, green), checks=cited), expected)
        # The producer's own run may be cited, whatever revision it names.
        unbound = code('slice-01', [], production_evidence=[(4, 'author', [setup, behavior])])
        self.assertEqual(gate.renewal_findings(approval('code', 'slice-01'), unbound, {
            'correction_scope': 'ticket', 'after_rounds': 4})[0]['candidates'], [setup, behavior])
        # The cumulative review has no producer of its own.
        cumulative = code('cumulative', both, production_evidence=[])
        self.assertEqual(self.found(approval('code', 'cumulative'), cumulative), [])
        self.assertEqual(self.found(approval('code'), code('ticket', both, production_evidence=[])),
                         [('renewal_producer', 'producers', 'fix')])

    def test_a_light_correction_keeps_its_baseline_producer_and_closure_cites_it(self):
        light = {'light_correction': {'baseline_count': 1}}
        production = [(4, 'fixer', [SETUP, LOG]), (5, 'fixer', [])]
        final = {**correction('final'), 'production_evidence': production}
        self.assertEqual(self.found(approval('final'), {**final, **light}), [])
        self.assertEqual(self.found(approval('final'), final),
                         [('renewal_stale_evidence', f'proof.{name}_evidence', 'new_proof')
                          for name in ('baseline_setup', 'baseline')])
        checks = [{'name': 'behavior', 'evidence': 'later.log'}, {'name': 'baseline', 'evidence': LOG['path']}]
        refused = [('renewal_checks', 'checks', 'new_proof')]
        self.assertEqual(self.found(approval('final'), {**final, **light}, checks=checks), [])
        self.assertEqual(self.found(approval('final'), {**final, **light}, checks=[
            {'name': 'baseline', 'evidence': 'later.log'}]), refused)
        self.assertEqual(self.found(approval('final'), correction('final'), checks=checks), refused)


if __name__ == '__main__':
    unittest.main()
