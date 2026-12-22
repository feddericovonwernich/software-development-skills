"""Verifying a retained candidate (ADR-022, #71 EP-045/EP-047): VF-119 and VF-123, through the CLI."""
from pathlib import Path

from support.handoff import metadata
from support.retained import RetainedFixture

from factorylib.delivery.ticket.model.units import IMPLEMENTATION_DUTY, VERIFY_DUTY


class RetainedVerificationTest(RetainedFixture):
    """VF-119: the next slice's approved test passes on unchanged bytes; the verification completes and closes."""

    def test_vf119(self):
        prepared = self.verify()
        self.assertEqual({k: prepared['completion'][k] for k in ('kind', 'change', 'proof')},
                         dict(kind='verify', change='forbidden', proof='observed_check'))
        self.assertEqual((prepared['assignment']['kind'], prepared['assignment']['writes']), ('verify', []))
        dispatch = metadata(Path(self.dispatch))
        bound = dispatch['verify_retained']
        self.assertEqual((bound['revision'], bound['source']['scope'], bound['source']['writers']),
                         (self.retained, 'slice-01', [self.slice_01_writer]))
        self.assertEqual(bound['tests']['path'], self.tests['path'])
        self.assertEqual(dispatch['progress_baseline']['writes'], [])
        text = Path(self.dispatch).read_text()
        self.assertIn(VERIFY_DUTY, text)
        self.assertNotIn(IMPLEMENTATION_DUTY, text)
        self.reserve()
        run = self.run_check()
        self.assertTrue(run['passed'])
        outcome = self.complete()
        self.assertEqual((outcome['disposition'], outcome['progress']['changed_paths']), ('COMPLETE', {}))
        self.assertEqual(outcome['progress']['check_receipt']['path'], run['receipt'])
        self.accept()
        self.call('retry', 'record', self.f.record, 'implement-slice-02', '--assignment', 'verify-1', '--attempt', '1',
                  '--disposition', 'resolved')
        objective = self.objective()
        self.assertEqual((objective['actions'], objective['retry']['totalStalls']), (['review'], 0))

        # Independent review: the writers of the retained candidate are excluded like the verifier.
        f = self.f
        log = next(e for e in run['evidence'] if e['path'].endswith('test.log'))
        report = next(e for e in run['evidence'] if e['path'].endswith('report.xml'))
        inputs = dict(revision=self.retained, baseline_revision=self.retained, requirements=[f.requirements],
                      artifact=[f.artifacts[self.retained]], evidence=[log, report],
                      proof=dict(setup_status='passed', behavior_status='passed', setup_evidence=log['path'],
                                 behavior_evidence=log['path']))
        review = f.bound_review('code', 'slice-02', 2, 'full', inputs, [self.original])
        entry = {'path': str(review), 'binding': metadata(review)['binding']}
        # The factory never names a reviewer after the retained candidate's writer (ADR-044); review checks refuse
        # one an earlier release named so.
        f.publish(review, 'contextual-a', log, legacy_writer=self.slice_01_writer)
        f.publish(review, 'fresh-b', log)
        for command in ('review', 'gate'):
            violation = self.violation(command, 'check', entry['path'], '--binding', entry['binding'])
            self.assertEqual(violation['code'], 'review_independence')
        f.publish(review, 'contextual-a', log, attempt=2)
        f.gate(entry)
        # The receipt's run is the slice's GREEN, and the cumulative review approves the same candidate.
        f.rerun('cumulative')
        cumulative = dict(revision=self.retained, baseline_revision=f.base, requirements=[f.requirements],
                          artifact=[f.artifacts[self.retained]], evidence=[f.final[1]])
        f.gate(f.review('code', 'cumulative', inputs=(cumulative, f.final[1]), revision=self.retained))


class NoEditContractTest(RetainedFixture):
    """VF-123: the no-edit contract, and a failed run's route back to separately authorized implementation."""

    def test_edits_partial_and_uncited_stops_are_refused(self):
        self.verify()
        self.reserve()
        self.complete('No observed run of the bound check')
        self.assertTrue(self.run_check()['passed'])
        # A passing verification is not a stall, and has no partial result.
        found = self.violation('assignment', 'block', self.dispatch, '--body', self.body, '--disposition',
                               'NO_PROGRESS', '--evidence', self.log)
        self.assertIn('Submit COMPLETE', found['message'])
        handoff = '{"category": "resource_limit", "reason": "Need a fresh context"}'
        found = self.violation('assignment', 'block', self.dispatch, '--body', self.body, '--disposition', 'PARTIAL',
                               '--handoff', handoff, '--evidence', self.log)
        self.assertIn('no partial result', found['message'])
        counts = self.f.root / 'counts.py'
        original = counts.read_text()
        counts.write_text(original + '# cosmetic\n')
        self.complete('Restore the retained candidate')
        counts.write_text(original)
        test = self.f.root / 'test_counts.py'
        approved = test.read_text()
        test.write_text(approved + '\n# weakened\n')
        self.complete('Restore the retained candidate')
        test.write_text(approved)
        self.assertEqual(self.complete()['disposition'], 'COMPLETE')

    def test_a_failed_run_routes_to_implementation(self):
        self.verify(mode='exit')
        self.reserve()
        run = self.run_check()
        self.assertEqual((run['passed'], run['action']), (False, 'implement'))
        self.assertEqual(self.submit('block', '--disposition', 'NO_PROGRESS', '--evidence', self.log), 'NO_PROGRESS')
        outcome = metadata(self.original)
        cited = outcome['progress']['check_receipt']
        self.assertEqual((cited['path'], cited['cause']), (run['receipt'], 'test_failed'))
        self.assertTrue({e['sha256'] for e in cited['evidence']} <= {e['sha256'] for e in outcome['evidence']})
        self.call('retry', 'record', self.f.record, 'implement-slice-02', '--assignment', 'verify-1', '--attempt', '1',
                  '--disposition', 'stalled')
        objective = self.objective()
        self.assertEqual((objective['actions'], objective['cause']), (['implement'], 'verification_refuted'))
        self.assertFalse(objective['canBlock'])
        # The same verification is refused; implementation is a separate, ordinary assignment with writes.
        found = self.verify(2, violation='verification_refuted')
        self.assertEqual((found['code'], found['action']), ('verification_refuted', 'implement'))
        prepared = self.call('dispatch', 'prepare', self.f.round, 'author', '--prerequisite', 'implement-slice-02',
                             '--assignment', 'implement-2', '--attempt', '2', '--body',
                             self.body)
        self.assertEqual(prepared['completion']['kind'], 'implement')
        self.assertIn(IMPLEMENTATION_DUTY, Path(prepared['dispatch']).read_text())
