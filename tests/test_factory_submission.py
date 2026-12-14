import json
import os
from pathlib import Path
from unittest.mock import patch

from test_factory_handoff import HandoffFixture, digest, metadata


class FactorySubmissionTest(HandoffFixture):
    initial_gate = 'final'

    def prepare(self, role='author', review=None, *options):
        self.body = self.delivery / 'findings.md'
        self.body.write_text('Inspect AC1.\n')
        prepared = self.factory('dispatch', 'prepare', review or self.round, role, '--assignment', 'inspect',
                                '--attempt', '1', '--writer', 'inspector', '--body', self.body, *options)
        self.outcome = Path(prepared['outcome'])
        self.body.write_text('AC1 observations.\n')
        return prepared['dispatch']

    def test_complete_captures_files_and_reuses_retained_originals(self):
        dispatch = self.prepare()
        context = self.factory('assignment', 'context', dispatch)
        self.assertEqual((context['writer'], context['outcome']),
                         ('inspector', str(self.outcome)))
        self.assertTrue(context['body'].startswith('Inspect AC1.\n'))
        (self.root / 'summary.py').write_text('def summary(): return 0\n')
        log = self.delivery / 'check.log'
        log.write_bytes(b'first\x00')
        capture = ('assignment', 'capture', dispatch, '--evidence', log)
        first = self.factory(*capture)
        self.assertEqual(self.factory(*capture), first)
        log.write_bytes(b'second')
        second = self.factory(*capture)
        self.assertEqual((self.delivery / first['path']).read_bytes(), b'first\x00')
        log.write_bytes(b'third')
        args = ('assignment', 'complete', dispatch, '--body', self.body, '--evidence', log,
                '--evidence', self.body, '--evidence-ref', first['path'], '--evidence-ref', second['path'])
        result = self.factory(*args)
        self.assertEqual((result['outcome'], result['status'], result['sha256']),
                         (str(self.outcome), 'COMPLETE', digest(self.outcome)))
        self.assertEqual(self.factory(*args), result)
        checked = self.factory('handoff', 'validate', self.round, 'inspect', '1')['outcome']
        self.assertCountEqual([e['sha256'] for e in checked['evidence']],
                              [first['sha256'], second['sha256'], digest(log), digest(self.body)])
        self.body.write_text('Different result')
        self.factory(*args, status=1)
        self.assertEqual(digest(self.outcome), result['sha256'])

    def test_block_without_evidence_and_worker_identity(self):
        dispatch = self.prepare()
        args = ('assignment', 'block', dispatch, '--body', self.body)
        for key in ('RUN_ID', 'WORKER_NAME', 'ASSIGNMENT_ID', 'DISPATCH'):
            with self.subTest(key=key), patch.dict(os.environ, {'SOFTWARE_FACTORY_' + key: 'wrong'}):
                self.factory(*args, status=1, violation='worker_mismatch')
        self.assertFalse(self.outcome.exists())
        with patch.dict(os.environ, SOFTWARE_FACTORY_RUN_ID='run-1', SOFTWARE_FACTORY_WORKER_NAME='inspector',
                        SOFTWARE_FACTORY_ASSIGNMENT_ID='inspect'):
            result = self.factory(*args)
            self.assertEqual(self.factory(*args), result)
        self.assertEqual((result['status'], result['disposition'], metadata(self.outcome)['evidence']),
                         ('BLOCKED', 'NO_PROGRESS', []))

    def test_scoped_evidence_alone_is_not_implementation(self):
        dispatch = self.prepare('author', None, '--write-scope', 'src')
        (self.root / 'src').mkdir()
        log = self.root / 'src/check.log'
        log.write_text('Checks passed\n')
        result = self.factory('assignment', 'complete', dispatch, '--body', self.body, '--evidence', log)
        self.assertEqual((result['disposition'], result['progress']['changed_paths']), ('NO_PROGRESS', {}))

    def test_untrusted_completion_cannot_use_alternate_publication(self):
        dispatch = self.prepare('author', None, '--write-scope', 'src')
        (self.root / 'src').mkdir()
        log = self.root / 'src/report.log'
        log.write_text('Command completed without producing the required behavior\n')
        proof = self.factory('assignment', 'capture', dispatch, '--evidence', log)
        fields = self.root / 'src/fields.json'
        fields.write_text(json.dumps(dict(writer='inspector', status='COMPLETE', disposition='COMPLETE',
                                          evidence=[proof], progress={'changed_paths': {'invented.py': 'fake'}})))
        result = self.factory('artifact', 'publish', self.record, self.outcome.relative_to(self.delivery),
                              '--fields', fields, '--body', self.body)
        self.assertEqual((result['status'], result['disposition'], result['progress']['changed_paths']),
                         ('BLOCKED', 'NO_PROGRESS', {}))
        self.assertEqual(self.factory('handoff', 'validate', self.round, 'inspect', '1')['outcome']['disposition'],
                         'NO_PROGRESS')

    def test_unbounded_handoff_rejects_new_product_paths(self):
        dispatch = self.prepare()
        (self.root / 'result.py').write_text('result = 0\n')
        self.factory('assignment', 'complete', dispatch, '--body', self.body, '--evidence', self.body)
        (self.root / 'later.py').write_text('result = 1\n')
        self.factory('handoff', 'validate', self.round, 'inspect', '1', status=1, violation='progress_mismatch')

    def test_bounded_completion_rejects_outside_changes_and_rechecks_handoff(self):
        dispatch = self.prepare('author', None, '--write-scope', 'src/')
        self.factory('dispatch', 'reserve', dispatch, '--digest', digest(Path(dispatch)))
        (self.root / 'src').mkdir()
        product = self.root / 'src/result.py'
        product.write_text('def result(): return 0\n')
        other = self.root / 'unrelated.py'
        other.write_text('unrelated = True\n')
        args = ('assignment', 'complete', dispatch, '--body', self.body, '--evidence', self.body)
        self.factory(*args, status=1, violation='outside_scope')
        self.assertFalse(self.outcome.exists())
        other.unlink()
        result = self.factory(*args)
        self.assertEqual((result['disposition'], list(result['progress']['changed_paths'])),
                         ('COMPLETE', ['src/result.py']))
        product.write_text('def result(): return None\n')
        self.factory('handoff', 'validate', self.round, 'inspect', '1', status=1, violation='progress_mismatch')
        product.unlink()
        sha = result['sha256']
        receipt = Path(str(self.outcome) + '.receipt.json')
        receipt_sha = digest(receipt)
        self.factory('handoff', 'accept', self.round, 'inspect', '1', '--writer', 'inspector',
                     '--digest', sha, status=1, violation='progress_mismatch')
        settle = ('dispatch', 'settle', dispatch, '--authorized', '--reason', 'Submitted product disappeared')
        for extra in ((), ('--digest', sha), ('--writer-inactive',), ('--writer-inactive', '--digest', '0' * 64)):
            self.factory(*settle, *extra, status=1, violation='launch_conflict')
        retired = self.factory(*settle, '--writer-inactive', '--digest', sha)
        record = metadata(Path(retired['settlement']))
        self.assertEqual((record['violation'], record['rejected_sha256'], record['receipt_sha256']),
                         ('progress_mismatch', sha, receipt_sha))
        self.factory('dispatch', 'prepare', self.round, 'author', '--assignment', 'replace', '--attempt', '2',
                     '--writer', 'replacement', '--body', self.body, '--write-scope', 'src')
        self.assertEqual((digest(self.outcome), digest(receipt)), (sha, receipt_sha))

    def test_structured_safety_stop_without_evidence(self):
        dispatch = self.prepare()
        args = ('assignment', 'block', dispatch, '--body', self.body, '--impediment')
        impediment = dict(category='uncertain_effects', operation='Replay send', observation='No acknowledgement',
                          impact='A second request could duplicate a send', resolution='Reconcile with the owner')
        self.factory(*args, json.dumps({**impediment, 'impact': ''}), status=1, violation='invalid_impediment')
        result = self.factory(*args, json.dumps(impediment))
        self.assertEqual((result['status'], result['disposition'], result['impediment']),
                         ('BLOCKED', 'IMPEDIMENT', impediment))
        self.assertEqual(self.factory('handoff', 'validate', self.round, 'inspect', '1')['outcome']['impediment'],
                         impediment)

    def test_rejects_invalid_inputs_and_changed_capture(self):
        dispatch = self.prepare()
        args = ('assignment', 'complete', dispatch, '--body', self.body)
        self.factory(*args, status=1, violation='invalid_evidence')
        self.factory('artifact', 'verdict', dispatch, '--verdict', 'BLOCKED', '--body', self.body,
                     status=1, violation='invalid_dispatch')
        link = self.delivery / 'linked'
        link.symlink_to(self.body)
        for ref in ('../outside', str(self.body), 'linked', 'missing', 'ticket-run.md', 'layout.json'):
            self.factory(*args, '--evidence-ref', ref, status=1, violation='invalid_evidence')
        self.factory(*args, '--evidence', link, status=1, violation='unsafe_path')
        captured = self.factory('assignment', 'capture', dispatch, '--evidence', self.body)
        (self.delivery / captured['path']).write_text('changed')
        self.factory(*args, '--evidence-ref', captured['path'], status=1, violation='digest_mismatch')
        self.factory(*args, '--evidence', self.body, status=1, violation='digest_mismatch')
        self.body.write_text('  \n')
        self.factory('assignment', 'block', dispatch, '--body', self.body, status=1, violation='invalid_source')
        self.assertFalse(self.outcome.exists())

    def test_block_with_partial_evidence(self):
        dispatch = self.prepare()
        prior = self.capture_evidence(self.round)
        self.factory('assignment', 'block', dispatch, '--body', self.body, '--evidence', self.body,
                     '--evidence-ref', prior['path'])
        self.assertCountEqual([e['sha256'] for e in metadata(self.outcome)['evidence']],
                              [prior['sha256'], digest(self.body)])

    def test_approval_can_cite_bound_proof_outside_round_captures(self):
        evidence = self.capture_evidence(self.round)
        original = self.publish(self.round, 'author', evidence)
        inputs = self.design_inputs(self.round, evidence)
        proof = self.delivery / 'proof/check.log'
        proof.parent.mkdir()
        proof.write_text('Replay passed\n')
        item = {'path': 'proof/check.log', 'sha256': digest(proof)}
        inputs['evidence'].append(item)
        inputs['snapshot'] = {'design.md': {'mode': '100644', 'artifact': inputs['technical_artifact']}}
        review = self.bound_review('final', 'ticket', 2, 'light', inputs, [original])
        dispatch = self.prepare('independent', review)
        self.assertIn(item, self.factory('assignment', 'context', dispatch)['bound_evidence'])
        args = ('artifact', 'verdict', dispatch, '--verdict', 'APPROVED', '--body', self.body, '--evidence-ref')
        self.factory(*args, 'ticket-run.md', status=1, violation='invalid_evidence')
        self.factory(*args, item['path'])
        self.assertEqual(metadata(self.outcome)['evidence'], [item])

    def test_fresh_rejection_cannot_import_unbound_evidence(self):
        review = self.review_round('architecture', 'full')
        dispatch = self.prepare('fresh-b', review)
        args = ('artifact', 'verdict', dispatch, '--verdict', 'REQUEST_CHANGES', '--body', self.body, '--evidence-ref')
        self.factory(*args, self.capture_evidence(review)['path'], status=1, violation='invalid_evidence')
        self.assertFalse(self.outcome.exists())
        self.assertEqual(self.factory(*args, self.evidence['path'])['verdict'], 'REQUEST_CHANGES')

    def test_reviewer_uses_verdict_with_retained_and_raw_evidence(self):
        review = self.review_round()
        dispatch = self.prepare('independent', review)
        for action in ('block', 'complete'):
            self.factory('assignment', action, dispatch, '--body', self.body, '--evidence', self.body,
                         status=1, violation='invalid_dispatch')
        prior = self.capture_evidence(review)
        log = self.root / 'observations'
        log.write_text('AC1 passed independently')
        args = ('artifact', 'verdict', dispatch, '--verdict', 'APPROVED', '--body', self.body,
                '--evidence-ref', self.evidence['path'], '--evidence-ref', prior['path'],
                '--evidence-file', self.body, '--evidence-file', log)
        self.factory(*args, status=1, violation='invalid_evidence')
        self.assertFalse(self.outcome.exists())
        context = self.factory('assignment', 'context', dispatch)
        self.assertEqual([item['path'] for item in context['bound_evidence']], [self.evidence['path']])
        args = (*args[:4], 'REQUEST_CHANGES', *args[5:])
        result = self.factory(*args)
        self.assertEqual(result['verdict'], 'REQUEST_CHANGES')
        self.assertEqual(self.factory(*args), result)
        checked = self.factory('handoff', 'validate', review, 'inspect', '1')['outcome']
        self.assertCountEqual([e['sha256'] for e in checked['evidence']],
                              [self.evidence['sha256'], prior['sha256'], digest(self.body), digest(log)])
