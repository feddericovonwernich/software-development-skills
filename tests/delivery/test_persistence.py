import json
from pathlib import Path
import subprocess

from support.handoff import HandoffFixture, digest, metadata


class PersistenceTest(HandoffFixture):
    initial_gate = 'final'

    def setUp(self):
        super().setUp()
        (self.root / 'src').mkdir()
        self.product = self.root / 'src/decision-barrier.ts'
        self.body = self.delivery / 'assignment.md'
        self.body.write_text('Implement the decision barrier and check conflicting decisions.')
        self.plan = self.delivery / 'steps.json'
        self.plan.write_text(json.dumps([
            dict(id='gateway', writes=['src'], check='Conflicting decisions are rejected'),
            dict(id='integrate', writes=['cli'], check='CLI propagates the decision'),
        ]))

    def prepare(self):
        prepared = self.factory('dispatch', 'prepare', self.round, 'author', '--assignment', 'gateway',
                                '--attempt', '1', '--steps', self.plan, '--body', self.body)
        self.dispatch, self.writer = prepared['dispatch'], prepared['writer']
        self.original = Path(prepared['outcome'])
        self.factory('dispatch', 'reserve', self.dispatch, '--digest', prepared['sha256'])
        scratch = Path(prepared['scratch_dir'])
        scratch.mkdir(parents=True, exist_ok=True)
        self.log = scratch / 'check.log'

    def check_barrier(self):
        self.product.write_text('export const decide = (a: string, b: string) => a === b;\n')
        check = 'import {decide} from "./src/decision-barrier.ts"; console.log(decide("yes", "no"))'
        output = subprocess.check_output(['bun', '-e', check], cwd=self.root)
        self.assertEqual(output, b'false\n')
        self.log.write_bytes(output)

    def reject(self, operation, *args):
        data = self.factory('assignment', operation, self.dispatch, '--body', self.body, *args,
                            status=1, violation='continuation_required')
        self.assertEqual(data['action'], 'continue_current_assignment')
        self.assertEqual(data['remaining'], ['Conflicting decisions are rejected'])
        self.assertFalse(self.original.exists())
        self.assertFalse(Path(str(self.original) + '.receipt.json').exists())

    def submit(self, operation, *args):
        self.factory('assignment', operation, self.dispatch, '--body', self.body, *args)
        self.factory('handoff', 'accept', self.round, 'gateway', '1', '--writer', self.writer,
                     '--digest', digest(self.original))
        return metadata(self.original)

    def test_source_capture_preserves_progress(self):
        self.prepare()
        self.check_barrier()
        source = self.factory('assignment', 'capture', self.dispatch, '--evidence', self.product)
        self.reject('complete', '--evidence-ref', source['path'])
        copy = self.log.with_name('copy.log')
        copy.write_bytes(self.product.read_bytes())
        self.reject('complete', '--evidence', copy)
        outcome = self.submit('complete', '--evidence-ref', source['path'], '--evidence', self.log)
        self.assertEqual(outcome['disposition'], 'COMPLETE')
        progress = outcome['progress']
        self.assertEqual(progress['changed_paths'], {'src/decision-barrier.ts': {
            'mode': '100644', 'sha256': digest(self.product)}})
        self.assertEqual(progress['execution_proof'], [digest(self.log)])
        self.assertIn(source['path'], progress['evidence'])

    def test_evidence_only_never_completes(self):
        self.product.write_text('export const decide = () => true;\n')
        self.prepare()
        self.log.write_text('Conflicting decisions still accepted')
        self.body = self.root / 'src/findings.md'
        self.body.write_text('No product edits made.')
        self.reject('complete', '--evidence', self.product, '--evidence', self.log)
        captured = self.factory('assignment', 'capture', self.dispatch, '--evidence', self.log)
        fields = self.root / 'src/fields.json'
        fields.write_text(json.dumps(dict(writer=self.writer, status='COMPLETE', evidence=[captured],
                                          progress={'changed_paths': {'src/fake': True}})))
        self.factory('artifact', 'publish', self.record, self.original.relative_to(self.delivery),
                     '--fields', fields, '--body', self.body, status=1, violation='continuation_required')
        fields.unlink()
        self.reject('block', '--disposition', 'NO_PROGRESS')
        self.reject('block', '--disposition', 'NO_PROGRESS', '--evidence', self.product)
        outcome = self.submit('block', '--disposition', 'NO_PROGRESS', '--evidence-ref', captured['path'])
        self.assertEqual(outcome['disposition'], 'NO_PROGRESS')
        self.assertEqual(outcome['progress']['changed_paths'], {})

    def test_actionable_partial_must_continue(self):
        self.prepare()
        self.check_barrier()
        partial = ('--disposition', 'PARTIAL', '--evidence', self.log)
        self.reject('block', *partial)
        for handoff in (dict(category='voluntary', reason='Prefer another worker'),
                        dict(category='resource_limit', reason='  ')):
            self.reject('block', *partial, '--handoff', json.dumps(handoff))
        outcome = self.submit('complete', '--evidence', self.product, '--evidence', self.log)
        self.assertEqual((outcome['assignment'], outcome['disposition']), ('gateway', 'COMPLETE'))

    def test_justified_partial_handoff(self):
        self.prepare()
        handoff = dict(category='dependency_repair', reason='Restore the missing storage adapter outside src')
        partial = ('--disposition', 'PARTIAL', '--handoff', json.dumps(handoff))
        failure = subprocess.run(['bun', '-e', 'import \"./storage/adapter.ts\"'], cwd=self.root, capture_output=True)
        self.assertNotEqual(failure.returncode, 0)
        self.assertIn(b'storage/adapter.ts', failure.stderr)
        self.log.write_bytes(failure.stderr)
        self.reject('block', *partial, '--evidence', self.log)
        self.check_barrier()
        self.reject('block', *partial, '--evidence', self.product)
        with self.log.open('ab') as stream:
            stream.write(failure.stderr)
        outcome = self.submit('block', *partial, '--evidence', self.log)
        self.assertEqual((outcome['status'], outcome['disposition']), ('BLOCKED', 'PARTIAL'))
        self.assertEqual(outcome['handoff'], handoff)
        self.assertEqual(outcome['progress']['execution_proof'], [digest(self.log)])

    def test_authored_captures_cannot_substitute_for_integrated_execution(self):
        self.prepare()
        self.check_barrier()
        note = self.log.with_name('notes.md')
        note.write_text('I inspected the decision barrier and the integrated CLI looks correct.')
        self.reject('complete', '--authored-evidence', note)
        self.reject('block', '--disposition', 'NO_PROGRESS', '--authored-evidence', note)
        self.submit('complete', '--evidence', self.log)
        prepared = self.factory('dispatch', 'prepare', self.round, 'author', '--assignment', 'integrate',
                                '--attempt', '2', '--body', self.body)
        dispatch = prepared['dispatch']
        self.factory('dispatch', 'reserve', dispatch, '--digest', prepared['sha256'])
        cli = self.root / 'cli/run.ts'
        cli.parent.mkdir()
        cli.write_text('import {decide} from "../src/decision-barrier.ts"; console.log(decide("yes", "yes"));\n')
        captured = self.factory('assignment', 'capture', dispatch, '--authored-evidence', note)
        recaptured = self.factory('assignment', 'capture', dispatch, '--evidence', self.delivery / captured['path'])
        self.assertEqual(recaptured['path'], captured['path'])
        complete = ('assignment', 'complete', dispatch, '--body', self.body)
        for flag, value in (('--evidence-ref', captured['path']), ('--evidence', self.delivery / captured['path']),
                            ('--evidence', note)):
            self.factory(*complete, flag, value, status=1, violation='continuation_required')
        self.log.write_bytes(subprocess.check_output(['bun', cli], cwd=self.root))
        self.assertEqual(self.log.read_bytes(), b'true\n')
        result = self.factory(*complete, '--evidence-ref', captured['path'], '--evidence', self.log)
        self.assertEqual(result['progress']['execution_proof'], [digest(self.log)])
        integrated = Path(prepared['outcome'])
        self.factory('handoff', 'accept', self.round, 'integrate', '2', '--writer', prepared['writer'],
                     '--digest', digest(integrated))
        inputs = self.design_inputs(self.round, captured)
        originals = [self.original, integrated]
        self.bound_review('final', 'ticket', 2, 'light', inputs, originals, violation='integration_required')
        inputs['evidence'] = metadata(integrated)['evidence']
        self.bound_review('final', 'ticket', 2, 'light', inputs, originals)

    def test_safety_stop_needs_no_execution(self):
        self.prepare()
        impediment = dict(category='uncertain_effects', operation='Retry write', observation='Timeout after send',
                          impact='Could duplicate a write', resolution='Reconcile the result first')
        outcome = self.submit('block', '--impediment', json.dumps(impediment))
        self.assertEqual(outcome['disposition'], 'IMPEDIMENT')
        self.assertEqual(outcome['impediment'], impediment)
