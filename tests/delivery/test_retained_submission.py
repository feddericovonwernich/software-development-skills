"""Submitting a verification of a retained candidate (#71 EP-048): VF-124, through the CLI and the native tools.

The CLI and the native worker tools reach the same decision; a duplicate identical submission is accepted
once; a conflicting retry fails on the publication receipt; concurrent runs of the bound check get distinct
receipt sequences; and an interruption between the receipt and the original resumes to exactly one original.
"""
import json
import os
from pathlib import Path
import subprocess
import select
import sys

from guards.rules.tests import process_policy
from support import ROOT, cli
from support.handoff import digest, metadata
from support.retained import RetainedFixture

EXTENSION = ROOT / 'src/extensions/factory-trace'
# Stop a submission right after its publication receipt is linked, before the original is.
INTERRUPT = '''import os, runpy, sys
sys.argv.pop(0)
sys.path.insert(0, os.path.dirname(sys.argv[0]))
link = os.link
def interrupt(src, name, **kwargs):
    link(src, name, **kwargs)
    if str(name).endswith('outcome.md.receipt.json'): os._exit(17)
os.link = interrupt
runpy.run_path(sys.argv[0], run_name='__main__')'''


class RetainedSubmissionTest(RetainedFixture):
    def decision(self, run):
        """What both paths must agree on: the accepted result, its proof and the retry it settles."""
        outcome = metadata(self.original)
        self.accept()
        self.call('retry', 'record', self.f.record, 'implement-slice-02', '--assignment', self.assignment,
                  '--attempt', self.number, '--disposition', 'resolved')
        objective = self.objective()
        receipt = outcome['progress']['check_receipt']
        return dict(passed=run['passed'], disposition=outcome['disposition'],
                    changed=outcome['progress']['changed_paths'], receipt=receipt['path'] == run['receipt'],
                    actions=objective['actions'], stalls=objective['retry']['totalStalls'],
                    verify=objective['verifyRetained']['eligible'])

    EXPECTED = dict(passed=True, disposition='COMPLETE', changed={}, receipt=True, actions=['review'], stalls=0,
                    verify=True)

    def test_vf124_cli(self):
        self.verify()
        self.reserve()
        run = self.run_check()
        self.complete()
        self.assertEqual(self.decision(run), self.EXPECTED)

    @process_policy.real_processes('equivalence')
    def test_vf124_native_tools(self):
        self.verify()
        self.reserve()
        self.log.write_text('Observed by the factory.\n')
        result = self.f.delivery / 'native.json'
        env = {**os.environ, 'FACTORY_VF124_DISPATCH': self.dispatch, 'FACTORY_VF124_ROOT': str(self.f.root),
               'FACTORY_VF124_EVIDENCE': str(self.log), 'FACTORY_VF124_RESULT': str(result)}
        proc = subprocess.run(['bun', 'test', 'worker-tools.test.ts', '-t', 'vf124'], cwd=EXTENSION, env=env,
                              capture_output=True, text=True, timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        native = json.loads(result.read_text())
        self.assertEqual(native['submitted']['sha256'], digest(self.original))
        self.assertEqual(self.decision(native['run']), self.EXPECTED)

    def test_vf124_a_duplicate_is_accepted_once(self):
        self.verify()
        self.reserve()
        self.run_check()
        first = self.call('assignment', 'complete', self.dispatch, '--body', self.body, '--evidence', self.log)
        inode = self.original.stat().st_ino
        again = self.call('assignment', 'complete', self.dispatch, '--body', self.body, '--evidence', self.log)
        self.assertEqual((again['sha256'], self.original.stat().st_ino), (first['sha256'], inode))
        accepted = self.accept()
        self.assertEqual(self.accept(), accepted)  # Accepting it again changes nothing.
        self.assertEqual([a['disposition'] for a in self.objective()['attempts']], ['COMPLETE'])

    @process_policy.real_processes('concurrency')
    def test_vf124_concurrent_checks_take_distinct_sequences(self):
        self.verify()
        self.reserve()
        argv = [sys.executable, '-B', cli.FACTORY, '--root', self.f.root, 'assignment', 'run-check', self.dispatch]
        runs = [subprocess.Popen(argv, cwd=self.f.root, stdout=subprocess.PIPE, text=True) for _ in range(2)]
        reports = [json.loads(run.communicate(timeout=120)[0]) for run in runs]
        self.assertTrue(all(report['ok'] for report in reports), reports)
        self.assertEqual(sorted(report['data']['sequence'] for report in reports), [1, 2])
        # The runs shared one report path, so neither need be proof; publication cites only the latest run.
        latest = self.run_check()
        self.assertEqual((latest['sequence'], latest['passed']), (3, True))
        self.assertEqual(self.complete()['progress']['check_receipt']['path'], latest['receipt'])

    @process_policy.real_processes('concurrency')
    def test_vf124_a_run_keeps_its_report_while_another_waits(self):
        # The first run holds its report; the second starts meanwhile. Sharing the report path, the second
        # must wait for the first to finish rather than remove the report it has not yet retained.
        self.verify(mode='hold')
        self.reserve()
        argv = [sys.executable, '-B', cli.FACTORY, '--root', self.f.root, 'assignment', 'run-check', self.dispatch]
        held = self.f.root / 'held.txt'
        os.mkfifo(held)
        signal = os.open(held, os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, signal)
        first = subprocess.Popen(argv, cwd=self.f.root, stdout=subprocess.PIPE, text=True)
        self.assertTrue(select.select([signal], [], [], 120)[0], 'The first run never held its report')
        self.assertEqual(os.read(signal, 64), b'held\n')
        held.unlink()  # Only the first run holds.
        second = subprocess.Popen(argv, cwd=self.f.root, stdout=subprocess.PIPE, text=True)
        reports = [json.loads(run.communicate(timeout=120)[0]) for run in (first, second)]
        self.assertTrue(all(report['ok'] for report in reports), reports)
        runs = [report['data'] for report in reports]
        self.assertEqual([run['sequence'] for run in runs], [1, 2])
        self.assertNotEqual(runs[0]['receipt'], runs[1]['receipt'])
        self.assertEqual([run['summary'] and run['summary']['tests'] for run in runs], [2, 2])

    @process_policy.real_processes('crash-injection')
    def test_vf124_an_interrupted_submission_resumes_to_one_original(self):
        self.verify()
        self.reserve()
        self.run_check()
        self.log.write_text('Observed by the factory.\n')
        submit = ('assignment', 'complete', self.dispatch, '--body', self.body, '--evidence', self.log)
        proc = subprocess.run([sys.executable, '-B', '-c', INTERRUPT, cli.FACTORY, '--root', self.f.root, *submit],
                              cwd=self.f.root, capture_output=True, timeout=120)
        self.assertEqual(proc.returncode, 17, proc.stdout + proc.stderr)
        receipt = Path(str(self.original) + '.receipt.json')
        self.assertTrue(receipt.is_file())
        self.assertFalse(self.original.exists())
        # A conflicting retry fails on the receipt and publishes nothing.
        saved = self.body.read_bytes()
        self.body.write_text('A different account of the same run.\n')
        found = self.violation(*submit)
        self.assertEqual(found['code'], 'invalid_receipt', found)
        self.assertFalse(self.original.exists())
        self.body.write_bytes(saved)
        resumed = self.call(*submit)
        self.assertEqual(resumed['sha256'], digest(self.original))
        self.assertEqual(json.loads(receipt.read_bytes())['outcome_sha256'], digest(self.original))
        self.accept()
        self.assertEqual([a['disposition'] for a in self.objective()['attempts']], ['COMPLETE'])
