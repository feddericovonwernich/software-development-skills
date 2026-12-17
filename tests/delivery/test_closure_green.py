"""GREEN tracking: the candidate, its baseline and replay, not filenames or the latest binding."""
import json
from pathlib import Path

from support.closure import ClosureFixture
from support.handoff import metadata


class ClosureGreenTest(ClosureFixture):
    def test_reviewer_context_separates_copied_red_from_candidate_by_binding(self):
        self.review('architecture')
        before = self.bind('green', self.base, 'Original fails new assertion')
        setup = self.retain('setup.log', 'Predecessor ready')
        before[0]['evidence'].extend([self.retain('copy.log', 'Original fails new assertion'), setup])
        before[0]['proof'] = {**self.baseline_proof(before[1]), 'baseline_setup_evidence': setup['path']}
        tests = self.review('tests', inputs=self.with_test_file(before))
        copied = self.retain('current.log', 'Original fails new assertion')
        inputs, log = self.bind('red', self.head, 'Candidate checks passed')
        inputs['proof'] = dict(setup_evidence=log['path'], behavior_evidence=copied['path'],
                               setup_status='passed', behavior_status='passed')
        extra = self.retain('baseline.log', 'Candidate checks passed')
        inputs['evidence'].extend([copied, extra])
        code = self.review('code', inputs=(inputs, log))
        for decision in (tests, code):
            for seat in metadata(Path(decision['path']))['assignments']:
                context = self.factory('assignment', 'context', seat['dispatch'])
                roles = {Path(s['path']).name: s['purpose'] for s in context['review_sources']
                         if s['kind'] == 'current_evidence'}
                name = 'green.log' if decision == tests else 'current.log'
                self.assertIn(f'Predecessor {self.base} (red)', roles[name])
                if decision == tests:
                    self.assertEqual(roles[name], roles['copy.log'])
                    self.assertIn('(setup only)', roles['setup.log'])
                    self.assertNotIn('(red)', roles['setup.log'])
                if decision == code:
                    self.assertIn(f'Candidate {self.head}', roles['red.log'])
                    self.assertIn(f'Eligible for replay on {self.head}', roles['baseline.log'])
                    self.assertNotIn('Candidate', roles['baseline.log'])
                    self.assertNotIn('Candidate', roles[name])
                    self.assertNotIn(tests['path'], json.dumps(context))

    def test_light_candidate_without_explicit_proof_has_a_review_role(self):
        self.factory('run', 'route', self.record, '--mode', 'light', '--reason', 'Verify summary')
        prior = self.retain('observed.log', 'Missing summary')
        shared = self.retain('shared.log', 'Original missing summary; candidate displays zero')
        self.report(status='BLOCKED', evidence=[prior, shared],
                    checks=[dict(name='baseline', revision=self.base, status='passed', evidence=prior['path']),
                            dict(name='baseline', revision=self.base, status='passed', evidence=shared['path']),
                            dict(name='replay', revision=self.head, status='passed', evidence=shared['path'])])
        self.final[0]['evidence'].extend([prior, shared])
        self.final[0].update(proof=self.baseline_proof(prior), baseline_revision=self.first)
        final = self.review('final', mode='light')
        seat = metadata(Path(final['path']))['assignments'][0]
        context = self.factory('assignment', 'context', seat['dispatch'])
        roles = {Path(s['path']).name: s['purpose'] for s in context['review_sources']
                 if s['kind'] == 'current_evidence'}
        self.assertIn(f'Eligible for setup or behavior on {self.head}', roles['final.log'])
        self.assertEqual(roles['observed.log'], f'Predecessor {self.base} (recorded baseline check)')
        self.assertIn(f'Predecessor {self.base}', roles['shared.log'])
        self.assertIn(f'Eligible for replay on {self.head}', roles['shared.log'])

    def test_full_replay_excludes_preimplementation_baseline(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-001')
        self.base = self.head
        before = self.bind('before', self.base, 'Pre-change count missing')
        rounds = [self.review('architecture', inputs=before), self.review('tests', inputs=self.with_test_file(before))]
        self.head = self.commit_summary('Display zero for empty runs\n')
        inputs, log = self.bind('offline', self.head, 'Setup and count passed')
        replay = self.retain('demo.log', f'{self.head}: displayed zero')
        inputs['evidence'].extend([before[1], replay])
        rounds.append(self.review('code', inputs=(inputs, log)))
        self.gate(rounds[-1])
        self.factory('run', 'resume-check', self.record)
        checks = [dict(name='baseline', revision=self.base, status='passed', evidence=before[1]['path'])]
        checks.extend(dict(name=name, revision=self.head, status='passed', evidence=log['path'])
                      for name in ('setup', 'behavior'))
        for observation, status in ((before[1], 1), (replay, 0)):
            demo = dict(name='replay', revision=self.head, status='passed', evidence=observation['path'])
            self.check('full', rounds, checks=[*checks, demo], status=status)
            self.done(ticket, status)

    def test_light_green_tracks_candidate_not_filename_or_latest_binding(self):
        self.replacement_green('light')

    def test_full_green_tracks_candidate_not_filename_or_latest_binding(self):
        self.replacement_green('full')

    def test_split_verdict_attempts_do_not_approve_tests(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        route = ('run', 'route', self.record, '--mode', 'full', '--predecessor', 'present', '--reason', 'Review count contract')
        self.factory(*route)
        architecture = self.review('architecture')
        rejected = self.review('tests', approve=False)
        path = Path(rejected['path'])
        for attempt, approving in [(1, 'contextual-a'), (2, 'fresh-b')]:
            for role in ('contextual-a', 'fresh-b'):
                self.publish(path, role, self.final[1], attempt=attempt, reserve=True,
                             verdict='APPROVED' if role == approving else 'REQUEST_CHANGES')
            self.factory('gate', 'check', path, '--binding', rejected['binding'],
                         status=1, violation='review_not_approved')
        self.factory(*route, '--test-correction', status=1, violation='invalid_gate')
        fixed = self.review('tests', role='fixer', number=3, inputs=self.corrected('matrix'), reserve=True)
        self.gate(fixed)
        self.rerun('after-split')
        code = self.review('code', reserve=True)
        self.factory('run', 'resume-check', self.record)
        self.check('full', [architecture, fixed, code], replay_required=False)
        self.done(ticket, 0)
