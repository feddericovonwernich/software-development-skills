"""The approved tests committed over a retained GREEN (ADR-026): VF-128, through the CLI.

A retained verification (ADR-022) proves slice 02 without a commit, so its approved test is in no
reviewed revision. The cumulative review approves the GREEN revision; the coordinator then commits the
approved test unchanged, and closure accepts that test checkpoint, and nothing else.
"""
from pathlib import Path
import subprocess

from support.handoff import metadata
from support.retained import RetainedFixture

TEST = 'test_counts.py'


class TestCheckpointTest(RetainedFixture):
    def setUp(self):
        super().setUp()
        self.approve_retained()

    def approve_retained(self):
        """VF-119's route to an approved cumulative review of the retained GREEN, with test_counts.py untracked."""
        self.verify()
        self.reserve()
        run = self.run_check()
        self.complete()
        self.accept()
        self.call('retry', 'record', self.f.record, 'implement-slice-02', '--assignment', 'verify-1', '--attempt', '1',
                  '--disposition', 'resolved')
        f = self.f
        log = next(e for e in run['evidence'] if e['path'].endswith('test.log'))
        report = next(e for e in run['evidence'] if e['path'].endswith('report.xml'))
        inputs = dict(revision=self.retained, baseline_revision=self.retained, requirements=[f.requirements],
                      artifact=[f.artifacts[self.retained]], evidence=[log, report],
                      proof=dict(setup_status='passed', behavior_status='passed', setup_evidence=log['path'],
                                 behavior_evidence=log['path']))
        review = f.bound_review('code', 'slice-02', 2, 'full', inputs, [self.original])
        f.publish(review, 'contextual-a', log)
        f.publish(review, 'fresh-b', log)
        f.gate({'path': str(review), 'binding': metadata(review)['binding']})
        f.rerun('cumulative')
        cumulative = dict(revision=self.retained, baseline_revision=f.base, requirements=[f.requirements],
                          artifact=[f.artifacts[self.retained]], evidence=[f.final[1]])
        f.gate(f.review('code', 'cumulative', inputs=(cumulative, f.final[1]), revision=self.retained))

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.f.root, text=True, timeout=10).strip()

    def checkpoint(self, files=(TEST,), message='Commit the approved tests'):
        subprocess.run(['git', 'add', '--', *files], cwd=self.f.root, check=True, timeout=10)
        subprocess.run(['git', '-c', 'user.name=Factory Test', '-c', 'user.email=factory@example.invalid',
                        'commit', '--no-gpg-sign', '-qm', message], cwd=self.f.root, check=True, timeout=10)
        return self.git('rev-parse', 'HEAD')

    def close(self):
        return self.f.prepare_closure(self.f.checks)

    def refused(self, message):
        body = self.f.root / 'verification-narrative.md'
        body.write_text('Replayed the approved count locally.')
        violation = self.violation('closure', 'prepare', self.f.record, '--body', body,
                                   *(arg for check in self.f.checks for arg in ('--passed', check['name'],
                                                                                check['evidence'])))
        self.assertEqual(violation['code'], 'invalid_closure', violation)
        self.assertIn(message, violation['message'])

    def test_vf128_closure_accepts_the_approved_tests_committed_over_the_green(self):
        head = self.checkpoint()
        self.assertEqual(self.git('rev-parse', 'HEAD^'), self.retained)
        prepared = self.close()
        self.assertEqual(metadata(Path(prepared['report']))['revision'], head)
        checked = self.call('closure', 'check', prepared['manifest'])
        self.assertEqual(checked['revision'], head)
        code = {(r['gate'], r['scope']): r['revision'] for r in checked['rounds'] if r['gate'] == 'code'}
        self.assertEqual(code['code', 'cumulative'], self.retained)

    def test_the_approved_test_untracked_at_the_green_is_refused(self):
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.retained)
        self.assertIn(TEST, self.git('status', '--porcelain', '--untracked-files=all'))
        self.refused(f'Approved tests are not committed in the final commit: {TEST}')

    def test_a_checkpoint_that_also_changes_a_product_file_is_refused(self):
        counts = self.f.root / 'counts.py'
        counts.write_text(counts.read_text() + '# tidy\n')
        self.checkpoint((TEST, 'counts.py'))
        self.refused('Test checkpoint changes a path that is not an approved test: counts.py')

    def test_a_checkpoint_that_changes_a_test_byte_is_refused(self):
        test = self.f.root / TEST
        test.write_text(test.read_text() + '\n')
        self.checkpoint()
        self.refused(f'Test checkpoint differs from the approved tests: {TEST}')

    def test_a_checkpoint_that_adds_an_unapproved_file_is_refused(self):
        (self.f.root / 'notes.py').write_text('NOTE = 1\n')
        self.checkpoint((TEST, 'notes.py'))
        self.refused('Test checkpoint changes a path that is not an approved test: notes.py')

    def test_a_head_that_does_not_descend_from_the_green_is_refused(self):
        # The same bytes on another history: the GREEN's content, committed on its parent with the test.
        subprocess.run(['git', 'checkout', '-q', '--detach', f'{self.retained}^'], cwd=self.f.root, check=True,
                       timeout=10)
        subprocess.run(['git', 'checkout', '-q', self.retained, '--', '.'], cwd=self.f.root, check=True, timeout=10)
        head = self.checkpoint(('counts.py', 'junit.py', TEST), 'Same bytes, other history')
        self.assertNotEqual(self.git('merge-base', head, self.retained), self.retained)
        self.refused(f'is neither the reviewed revision {self.retained} nor a test checkpoint over it')

    def test_the_cumulative_review_of_the_checkpoint_names_the_route(self):
        # The converse order: committing first does not move the cumulative review off the GREEN.
        head = self.checkpoint()
        f = self.f
        f.rerun('cumulative-checkpoint')
        inputs = dict(revision=head, baseline_revision=f.base, requirements=[f.requirements],
                      artifact=[f.artifacts[self.retained]], evidence=[f.final[1]])
        entry = f.review('code', 'cumulative', number=3, inputs=(inputs, f.final[1]), revision=head)
        violation = self.violation('gate', 'check', entry['path'], '--binding', entry['binding'])
        self.assertIn(f'approve the last GREEN candidate {self.retained}, not {head}; commit the approved tests '
                      'after the cumulative review', violation['message'])
