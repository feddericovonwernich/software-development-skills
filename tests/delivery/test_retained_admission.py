"""Who may verify a retained candidate, and when (ADR-022, #71): VF-120 and VF-121, through the CLI."""
from pathlib import Path

from support.handoff import digest, metadata
from support.retained import RetainedFixture

from factorylib.delivery.ticket.model.units import IMPLEMENTATION_DUTY


class SubstituteTest(RetainedFixture):
    """VF-120: nothing but an admitted, bound verification completes without a product change."""

    def ordinary(self, number=1, *options):
        prepared = self.call('dispatch', 'prepare', self.f.round, 'author', '--prerequisite', 'implement-slice-02',
                             '--assignment', f'implement-{number}', '--attempt', str(number), '--body', self.body, '--check', self.check(), *options)
        self.number, self.assignment, self.writer = str(number), f'implement-{number}', f'author-{number}'
        self.dispatch, self.original, self.prepared = prepared['dispatch'], Path(prepared['outcome']), prepared
        self.reserve()
        return prepared

    def refused(self, code, *options, round_file=None, role='author', prerequisite='implement-slice-02'):
        found = self.violation('dispatch', 'prepare', round_file or self.f.round, role, '--prerequisite', prerequisite,
                               '--assignment', 'verify-x', '--attempt', '9', '--body', self.body, '--verify-retained', *options)
        self.assertEqual(found['code'], code, found)

    def test_vf120_only_an_admitted_bound_verification_completes_without_a_change(self):
        # Only a code producer with a bound check, no writes and no steps of its own is admitted.
        for role, *options in (('author', '--write-scope', 'counts.py'), ('author', '--steps', self.plan()),
                               ('fixer', '--restart-step', 'storage'), ('verifier',)):
            with self.subTest(options=options, role=role):
                self.refused('invalid_verification', '--check', self.check(), *options, role=role)
        self.refused('invalid_verification')
        self.assertFalse(metadata(self.f.round)['assignments'])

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


class AdmissionTest(RetainedFixture):
    """VF-121: missing, stale or contradicted sources and drift are refused at prepare, launch, proof and acceptance."""

    def refused_launch(self, field, expected):
        found = self.violation('dispatch', 'reserve', self.dispatch, '--digest', self.prepared['sha256'])
        self.assertEqual(found[field], expected, found)
        self.assertFalse(Path(self.dispatch + '.launch.json').exists())
        return found

    def test_the_source_is_checked_at_preparation_launch_and_acceptance(self):
        counts, helper = self.f.root / 'counts.py', self.f.root / 'helper.py'
        original = counts.read_text()
        for path, text in ((counts, original + '# local edit\n'), (helper, 'X = 1\n')):
            with self.subTest(drift=path.name):
                path.write_text(text)
                self.verify(violation='candidate_drift')
            counts.write_text(original)
            helper.unlink(missing_ok=True)
        self.verify()
        helper.write_text('X = 1\n')  # Untracked drift after preparation.
        self.assertEqual(self.refused_launch('cause', 'candidate_drift')['code'], 'dispatch_stale')
        helper.unlink()

        # Completed without the reservation that binds it: never accepted.
        self.assertTrue(self.run_check()['passed'])
        self.complete()
        found = self.violation('handoff', 'accept', self.f.round, self.assignment, self.number, '--writer',
                               self.writer, '--digest', digest(self.original))
        self.assertEqual((found['code'], found['cause']), ('dispatch_stale', 'reservation_required'))
        self.assertNotIn('outcome_sha256', metadata(self.f.round)['assignments'][0])

        self.approve_tests(number=3)  # The tests decision was approved again after preparation.
        # The test approval is checked before the verification is asked again; either way nothing launches.
        self.refused_launch('message', 'Open a production round after its approved tests')

        first = Path(self.call('round', 'create', self.f.record, 'code', '5', '--scope', 'slice-01',
                               '--decision', 'Verify slice 01', '--binding', 'a' * 64)['round'])
        found = self.violation('dispatch', 'prepare', first, 'author', '--prerequisite', 'implement-slice-01',
                               '--assignment', 'verify-1', '--attempt', '1', '--body', self.body, '--verify-retained', '--check', self.check())
        self.assertEqual(found['code'], 'no_retained_candidate')

    # A current rejection of the scope blocks verification unless its disposition disputes it (ADR-017).

    def rejected(self):
        self.verify()
        self.reserve()
        run = self.run_check()
        counts = self.f.root / 'counts.py'
        original = counts.read_text()
        counts.write_text(original + '# drift after the run\n')
        self.complete('Restore the retained candidate')
        counts.write_text(original)
        self.assertEqual(self.complete()['disposition'], 'COMPLETE')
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
                              '--assignment', 'verify-2', '--attempt', '2', '--body',
                              self.body, '--verify-retained', '--check', self.check())

    def dispose(self, disposition):
        return self.call('review', 'dispose', self.review, '--assignment', 'contextual-a-1', '--attempt', '1',
                         '--disposition', disposition, '--reason', f'Recorded as {disposition}')

    def test_a_rejection_blocks_until_its_disposition_disputes_it(self):
        self.rejected()
        self.assertEqual(self.again()['code'], 'change_requested')
        defect = self.dispose('artifact_defect')
        self.assertEqual(self.again()['code'], 'change_requested')
        Path(defect['path']).unlink()  # A recorded disposition stands: dispute the same rejection as if undecided.
        self.dispose('disputed_scope')
        prepared = self.call('dispatch', 'prepare', self.f.round, 'author', '--prerequisite', 'implement-slice-02',
                             '--assignment', 'verify-2', '--attempt', '2', '--body',
                             self.body, '--verify-retained', '--check', self.check())
        self.assertEqual(prepared['completion']['kind'], 'verify')
