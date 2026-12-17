"""Who may verify a retained candidate, and when (ADR-022, #71): VF-120 and VF-121, through the CLI."""
from pathlib import Path

from support.handoff import digest, metadata
from support.retained import RetainedFixture

from factorylib.delivery.ticket.model.units import IMPLEMENTATION_DUTY


class SubstituteTest(RetainedFixture):
    """VF-120: nothing but an admitted, bound verification completes without a product change."""

    def ordinary(self, number=1, *options):
        prepared = self.call('dispatch', 'prepare', self.f.round, 'author', '--prerequisite', 'implement-slice-02',
                             '--assignment', f'implement-{number}', '--attempt', str(number), '--writer',
                             f'author-{number}', '--body', self.body, '--check', self.check(), *options)
        self.number, self.assignment, self.writer = str(number), f'implement-{number}', f'author-{number}'
        self.dispatch, self.original, self.prepared = prepared['dispatch'], Path(prepared['outcome']), prepared
        self.reserve()
        return prepared

    def test_vf120_ordinary_work_cannot_substitute(self):
        # A vague no-edit instruction on an ordinary author: still implementation, whatever the prose says.
        self.body.write_text('The retained code already handles this. Verify it; do not edit anything.\n')
        prepared = self.ordinary()
        self.assertEqual({k: prepared['completion'][k] for k in ('kind', 'change', 'proof')},
                         dict(kind='implement', change='substantive', proof='observed_check'))
        self.assertIn(IMPLEMENTATION_DUTY, Path(self.dispatch).read_text())
        self.assertTrue(self.run_check()['passed'])
        self.complete('Make a substantive scoped product change')  # Inspection with a passing check.
        counts = self.f.root / 'counts.py'
        original = counts.read_text()
        counts.write_text(original.replace('len(runs)', 'sum(1 for _ in runs)'))
        counts.write_text(original)  # A reversion leaves no change.
        self.complete('Make a substantive scoped product change')
        # A substantive implementation still advances, credited by the one observed-check site (ADR-023).
        counts.write_text(original.replace('len(runs)', 'sum(1 for _ in runs)'))
        self.complete('The product changed after the observed run')
        run = self.run_check()
        outcome = self.complete()
        self.assertEqual(outcome['progress']['check_receipt']['path'], run['receipt'])
        self.assertEqual(sorted(outcome['progress']['changed_paths']), ['counts.py'])

    def test_vf120_only_a_bound_code_producer_verifies(self):
        refused = [
            (('--write-scope', 'counts.py'), 'author', self.f.round),
            (('--steps', self.plan()), 'author', self.f.round),
            (('--restart-step', 'storage'), 'fixer', self.f.round),
            ((), 'verifier', self.f.round),
        ]
        for options, role, round_file in refused:
            with self.subTest(options=options, role=role):
                found = self.violation('dispatch', 'prepare', round_file, role, '--prerequisite', 'implement-slice-02',
                                       '--assignment', 'verify-x', '--attempt', '9', '--writer', 'verifier-x',
                                       '--body', self.body, '--verify-retained', '--check', self.check(), *options)
                self.assertIn(found['code'], ('invalid_verification', 'invalid_round'), found)
        found = self.violation('dispatch', 'prepare', self.f.round, 'author', '--prerequisite', 'implement-slice-02',
                               '--assignment', 'verify-x', '--attempt', '9', '--writer', 'verifier-x',
                               '--body', self.body, '--verify-retained')
        self.assertEqual(found['code'], 'invalid_verification')
        self.assertFalse(metadata(self.f.round)['assignments'])


class AdmissionTest(RetainedFixture):
    """VF-121: missing, stale or contradicted sources and drift are refused at prepare, launch, proof and acceptance."""

    def test_missing_source_and_wrong_scope(self):
        first = Path(self.call('round', 'create', self.f.record, 'code', '5', '--scope', 'slice-01',
                               '--decision', 'Verify slice 01', '--binding', 'a' * 64)['round'])
        found = self.violation('dispatch', 'prepare', first, 'author', '--prerequisite', 'implement-slice-01',
                               '--assignment', 'verify-1', '--attempt', '1', '--writer', 'verifier-1',
                               '--body', self.body, '--verify-retained', '--check', self.check())
        self.assertEqual(found['code'], 'no_retained_candidate')

    def test_drift_before_preparation(self):
        counts = self.f.root / 'counts.py'
        original = counts.read_text()
        for change in (lambda: counts.write_text(original + '# local edit\n'),
                       lambda: (self.f.root / 'helper.py').write_text('X = 1\n')):
            change()
            self.assertEqual(self.verify(violation='candidate_drift')['code'], 'candidate_drift')
            counts.write_text(original)
            (self.f.root / 'helper.py').unlink(missing_ok=True)
        self.verify()

    def test_drift_between_preparation_launch_and_proof(self):
        self.verify()
        helper = self.f.root / 'helper.py'
        helper.write_text('X = 1\n')  # Untracked drift after preparation.
        found = self.violation('dispatch', 'reserve', self.dispatch, '--digest', self.prepared['sha256'])
        self.assertEqual((found['code'], found['cause']), ('dispatch_stale', 'candidate_drift'))
        self.assertFalse(Path(self.dispatch + '.launch.json').exists())
        helper.unlink()
        self.reserve()
        self.assertTrue(self.run_check()['passed'])
        counts = self.f.root / 'counts.py'
        original = counts.read_text()
        counts.write_text(original + '# drift after the run\n')
        self.complete('Restore the retained candidate')
        counts.write_text(original)
        self.assertEqual(self.complete()['disposition'], 'COMPLETE')

    def test_stale_approvals_refuse_the_launch(self):
        self.verify()
        self.approve_tests(number=3)  # The tests decision was approved again after preparation.
        found = self.violation('dispatch', 'reserve', self.dispatch, '--digest', self.prepared['sha256'])
        # The test approval is checked before the verification is asked again; either way nothing launches.
        self.assertEqual(found['message'], 'Open a production round after its approved tests')
        self.assertFalse(Path(self.dispatch + '.launch.json').exists())

    def test_acceptance_needs_a_reserved_verification(self):
        self.verify()
        self.assertTrue(self.run_check()['passed'])
        self.complete()
        found = self.violation('handoff', 'accept', self.f.round, self.assignment, self.number, '--writer',
                               self.writer, '--digest', digest(self.original))
        self.assertEqual((found['code'], found['cause']), ('dispatch_stale', 'reservation_required'))
        self.assertNotIn('outcome_sha256', metadata(self.f.round)['assignments'][0])

    # A current rejection of the scope blocks verification unless its disposition disputes it (ADR-017).

    def rejected(self):
        self.verify()
        self.reserve()
        run = self.run_check()
        self.complete()
        self.accept()
        self.call('retry', 'record', self.f.record, 'implement-slice-02', '--assignment', 'verify-1', '--attempt', '1',
                  '--disposition', 'resolved')
        f = self.f
        log = next(e for e in run['evidence'] if e['path'].endswith('test.log'))
        inputs = dict(revision=self.retained, baseline_revision=self.retained, requirements=[f.requirements],
                      artifact=[f.artifacts[self.retained]], evidence=[log],
                      proof=dict(setup_status='passed', behavior_status='passed', setup_evidence=log['path'],
                                 behavior_evidence=log['path']))
        self.review = f.bound_review('code', 'slice-02', 2, 'full', inputs, [self.original])
        f.publish(self.review, 'contextual-a', log, verdict='REQUEST_CHANGES')
        f.publish(self.review, 'fresh-b', log)
        f.round = Path(self.call('round', 'create', f.record, 'code', '3', '--scope', 'slice-02',
                                 '--decision', 'Correct slice 02', '--binding', 'a' * 64)['round'])

    def again(self):
        return self.violation('dispatch', 'prepare', self.f.round, 'author', '--prerequisite', 'implement-slice-02',
                              '--assignment', 'verify-2', '--attempt', '2', '--writer', 'verifier-2', '--body',
                              self.body, '--verify-retained', '--check', self.check())

    def dispose(self, disposition):
        self.call('review', 'dispose', self.review, '--assignment', 'contextual-a-1', '--attempt', '1',
                  '--disposition', disposition, '--reason', f'Recorded as {disposition}')

    def test_untriaged_and_defect_rejections_block(self):
        self.rejected()
        self.assertEqual(self.again()['code'], 'change_requested')
        self.dispose('artifact_defect')
        self.assertEqual(self.again()['code'], 'change_requested')

    def test_a_disputed_rejection_does_not_block(self):
        self.rejected()
        self.dispose('disputed_scope')
        prepared = self.call('dispatch', 'prepare', self.f.round, 'author', '--prerequisite', 'implement-slice-02',
                             '--assignment', 'verify-2', '--attempt', '2', '--writer', 'verifier-2', '--body',
                             self.body, '--verify-retained', '--check', self.check())
        self.assertEqual(prepared['completion']['kind'], 'verify')
