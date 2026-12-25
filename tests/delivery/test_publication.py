import json
from pathlib import Path

from support.handoff import HandoffFixture, digest, metadata


class PublicationTest(HandoffFixture):
    initial_gate = 'final'

    def worker(self, *, reserve=False):
        self.evidence = self.capture_evidence(self.round)
        self.outcome = self.publish(self.round, 'author', self.evidence, accept=False, reserve=reserve)
        self.receipt = Path(str(self.outcome) + '.receipt.json')
        self.dispatch = self.outcome.with_name('dispatch.md')
        self.retry = ('artifact', 'publish', self.record, self.outcome.relative_to(self.delivery),
                      '--fields', self.root / 'fields.json', '--body', self.root / 'body.md')
        self.accept = ('handoff', 'accept', self.round, 'author-1', '1', '--writer', metadata(self.dispatch)['writer'],
                       '--digest', digest(self.outcome))
        self.settle = ('dispatch', 'settle', self.dispatch, '--authorized', '--reason', 'Writer exited')

    def test_receipt_first_retry_only_completes_identical_publication(self):
        self.worker()
        original = self.outcome.read_bytes()
        receipt = json.loads(self.receipt.read_bytes())
        self.assertEqual(receipt['dispatch_sha256'], digest(self.dispatch))
        self.assertEqual(receipt['outcome_sha256'], digest(self.outcome))
        self.assertEqual(receipt['identity']['assignment'], 'author-1')
        self.assertEqual(receipt['producer']['factoryBuild'], metadata(self.outcome)['factoryBuild'])
        self.assertEqual(receipt['operation'], 'outcome')
        self.assertEqual(receipt['evidence'], [self.evidence])
        # Resume the canonical receipt left by a prior build, regardless of JSON insertion order.
        self.receipt.write_text(json.dumps(receipt, sort_keys=True) + '\n')
        inode = self.receipt.stat().st_ino
        self.outcome.unlink()  # Interruption after the first atomic publish.
        self.factory('run', 'resume-check', self.record, status=1)
        self.factory(*self.settle, '--never-launched', status=1)
        body = self.root / 'body.md'
        saved = body.read_bytes()
        body.write_text('Different body')
        self.factory(*self.retry, status=1, violation='invalid_receipt')
        self.assertFalse(self.outcome.exists())
        body.write_bytes(saved)
        self.factory(*self.retry)
        self.assertEqual(self.outcome.read_bytes(), original)
        self.assertEqual(self.receipt.stat().st_ino, inode)
        self.factory(*self.settle, '--writer-inactive', '--digest', digest(self.outcome), status=1)
        self.factory(*self.accept)
        self.outcome.unlink()
        self.factory(*self.retry, status=1)
        self.assertFalse(self.outcome.exists())

    def test_unsupported_original_requires_explicit_retirement_and_remains_pinned(self):
        self.worker(reserve=True)
        original = self.outcome.read_bytes()
        self.receipt.unlink()
        self.factory(*self.retry, status=1)
        self.assertFalse(self.receipt.exists())
        self.factory('handoff', 'validate', self.round, 'author-1', '1', status=1, violation='missing_receipt')
        self.factory(*self.accept, status=1, violation='missing_receipt')
        row = self.factory('assignment', 'reconcile', self.round, status=1)['assignments'][0]
        self.assertTrue(row['held'])
        for options in ((), ('--digest', digest(self.outcome)), ('--writer-inactive', '--digest', '0' * 64)):
            self.factory(*self.settle, *options, status=1)
        result = self.factory(*self.settle, '--writer-inactive', '--digest', digest(self.outcome))
        self.assertEqual(metadata(Path(result['settlement']))['rejected_sha256'], digest(self.outcome))
        self.assertEqual(self.outcome.read_bytes(), original)
        self.factory(*self.accept, status=1, violation='launch_conflict')
        self.publish(self.round, 'author', self.evidence, attempt=2, reserve=True)
        self.factory('run', 'resume-check', self.record)
        self.receipt.write_text('{}')
        self.factory('run', 'resume-check', self.record, status=1)

    def test_unclaimed_tampered_receipt_and_invalid_outcome_precedence(self):
        self.worker()
        self.receipt.write_text('{}')
        self.factory(*self.accept, status=1, violation='invalid_receipt')
        self.factory(*self.retry, status=1)
        self.outcome.write_bytes(self.outcome.read_bytes().replace(b'status: COMPLETE', b'status: INVALID'))
        self.factory('handoff', 'validate', self.round, 'author-1', '1', status=1, violation='invalid_outcome')
        self.factory('run', 'resume-check', self.record, status=1, violation='outcome_invalid')
        row = self.factory('assignment', 'reconcile', self.round, status=1)['assignments'][0]
        self.assertEqual(row['status'], 'invalid_outcome')
        self.factory(*self.settle, '--never-launched', status=1)
        self.factory(*self.settle, '--writer-inactive', '--digest', digest(self.outcome))
        self.factory('run', 'resume-check', self.record)
        self.receipt.write_text('{"changed": true}')
        self.factory('run', 'resume-check', self.record, status=1)

    def test_interrupted_receipt_can_be_retired_only_by_digest(self):
        self.worker()
        self.outcome.unlink()
        self.factory(*self.settle, '--writer-inactive', '--digest', '0' * 64, status=1)
        self.factory(*self.settle, '--writer-inactive', '--digest', digest(self.receipt))
        self.factory(*self.retry, status=1, violation='launch_conflict')
        self.factory('run', 'resume-check', self.record)
        self.receipt.unlink()
        self.factory('run', 'resume-check', self.record, status=1)

    def test_reviewer_retry_and_downstream_recheck_both_originals(self):
        review = self.review_round()
        verdict = self.publish(review, 'independent', self.evidence, accept=False)
        receipt = Path(str(verdict) + '.receipt.json')
        self.assertEqual(json.loads(receipt.read_bytes())['operation'], 'verdict')
        retry = ('artifact', 'verdict', verdict.with_name('dispatch.md'), '--body', self.root / 'body.md',
                 '--verdict', 'APPROVED', '--evidence', self.root / 'fields.json')
        inode = verdict.stat().st_ino
        self.factory(*retry)
        self.assertEqual(verdict.stat().st_ino, inode)
        accept = ('handoff', 'accept', review, 'independent-1', '1', '--writer', metadata(verdict)['writer'],
                  '--digest', digest(verdict))
        self.factory(*accept)
        gate = ('gate', 'check', review, '--binding', metadata(review)['binding'])
        self.factory(*gate)
        worker = self.delivery / 'final/round-02/author/attempt-01/outcome.md.receipt.json'
        for path in (worker, receipt):
            saved = path.rename(path.with_suffix('.saved'))
            self.factory(*gate, status=1)
            self.factory('run', 'resume-check', self.record, status=1)
            if path == receipt:
                self.factory(*accept, status=1, violation='missing_receipt')
                self.factory(*retry, status=1)
                self.factory('dispatch', 'settle', verdict.with_name('dispatch.md'), '--authorized',
                             '--writer-inactive', '--digest', digest(verdict), '--reason', 'Exited', status=1)
            path.symlink_to(saved)
            self.factory(*gate, status=1)
            path.unlink()
            saved.rename(path)
        self.factory(*gate)
