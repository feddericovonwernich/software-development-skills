"""VF-122: a check counts only when the factory observed it run (ADR-023, #71 EP-046)."""
import json
import os
from pathlib import Path
import shutil
import sys
from unittest.mock import patch

from support.execution import authority
from support.handoff import metadata
from support.observed_check import JUNIT, ObservedCheckFixture


class ObservedCheckTest(ObservedCheckFixture):
    def receipt(self, sequence=1):
        return Path(f'{self.dispatch}.check.{sequence:06d}.json')

    def test_observed_pass_completes_and_identical_output_stays_eligible(self):
        self.storage()
        fields = metadata(Path(self.dispatch))
        self.assertEqual(fields['check']['test'][2:4], ['junit.py', 'test_summary.py'])
        self.assertIn('Run the bound check with `factory_run_check`', Path(self.dispatch).read_text())
        first = self.run_check()
        self.assertEqual((first['passed'], first['summary']), (True, dict(tests=2, failures=0, errors=0, skipped=0)))
        self.assertFalse((self.f.root / 'report.xml').exists())
        # A genuinely new run with byte-identical output is a new receipt, and it is the one that counts.
        second = self.run_check()
        self.assertTrue(second['passed'])
        self.assertEqual([p['output'] for p in first['phases']], [p['output'] for p in second['phases']])
        self.assertNotEqual(first['sha256'], second['sha256'])
        original = self.complete()
        outcome = metadata(original)
        proof = outcome['progress']['execution_proof']
        self.assertEqual(outcome['progress']['check_receipt']['path'], str(self.receipt(2)))
        self.assertIn(second['sha256'], proof)
        self.assertNotIn(first['sha256'], proof)
        self.assertTrue({e['sha256'] for e in second['evidence']} <= {e['sha256'] for e in outcome['evidence']})

    def test_a_managed_worker_runs_its_check_inside_its_own_fence(self):
        # The command is fenced on the worker's dispatch; publishing the receipt fences it again, never waiting on itself.
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1', SOFTWARE_FACTORY_COMPONENT='factory_orchestrator'):
            launch = self.prepare(1, '--steps', self.plan(), '--check', self.check())
        self.product.write_text('def count(runs): return len(runs)\n')
        worker = dict(authority(launch), SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1', SOFTWARE_FACTORY_COMPONENT='worker',
                      SOFTWARE_FACTORY_ASSIGNMENT_ID=self.assignment, SOFTWARE_FACTORY_WORKER_NAME=self.writer)
        with patch.dict(os.environ, worker):
            self.call('execution', 'activate', self.dispatch)
            self.assertTrue(self.run_check()['passed'])
            self.call('assignment', 'complete', self.dispatch, '--body', self.body, '--evidence', self.log)
        self.assertEqual(metadata(self.original)['disposition'], 'COMPLETE')

    def test_authored_copied_and_renamed_evidence_never_proves(self):
        self.storage()
        self.refused('No observed run of the bound check')
        passed = self.run_check()
        self.assertTrue(passed['passed'])
        self.product.write_text('def count(runs): return sum(1 for _ in runs)\n')
        # The retained report of the earlier run, renamed and submitted, does not prove the changed candidate.
        report = next(e for e in passed['evidence'] if e['path'].endswith('report.xml'))
        renamed = self.f.delivery / 'renamed.xml'
        shutil.copyfile(self.f.delivery / report['path'], renamed)
        self.refused('The product changed after the observed run', renamed)
        self.assertTrue(self.run_check()['passed'])
        self.complete()

    def test_the_paths_a_passing_run_returns_complete_the_task(self):
        """What the task sheet tells the worker to submit, and nothing else."""
        self.storage()
        refs = [part for item in self.run_check()['evidence'] for part in ('--evidence-ref', item['path'])]
        passing = self.product.read_bytes()
        self.product.write_text('def count(runs): return 1 + len(runs) - 1\n')
        with self.assertRaises(AssertionError):
            self.submit('complete', *refs)
        self.assertFalse(self.original.exists())
        self.product.write_bytes(passing)
        self.assertEqual(self.submit('complete', *refs), 'COMPLETE')

    def test_replayed_and_cross_attempt_receipts_are_refused(self):
        self.storage()
        self.assertTrue(self.run_check()['passed'])
        shutil.copyfile(self.receipt(1), self.receipt(2))
        self.refused('repeats an earlier run')
        self.receipt(2).unlink()
        self.complete()
        first = Path(self.dispatch)
        self.prepare(2, '--check', self.check())
        (self.f.root / 'cli.py').write_text('from counts import count\nprint(count([]))\n')
        shutil.copyfile(Path(f'{first}.check.000001.json'), self.receipt(1))
        self.refused('belongs to another dispatch or attempt')

    def test_wrong_invocation_is_refused(self):
        self.storage()
        self.assertTrue(self.run_check()['passed'])
        receipt = json.loads(self.receipt(1).read_text())
        receipt['check']['test'][-1] = 'other.xml'
        self.receipt(1).write_text(json.dumps(receipt, sort_keys=True) + '\n')
        self.refused('ran a different command than the dispatch binds')

    def test_build_only_and_zero_or_skipped_tests_are_refused(self):
        for mode, reason in [('build', 'wrote no readable JUnit report'), ('empty', 'shows no test case'),
                             ('skip', 'Every test case was skipped')]:
            with self.subTest(mode=mode):
                self.setUp()
                self.storage(mode)
                result = self.run_check()
                self.assertEqual((result['passed'], result['action']), (False, 'repair_setup'))
                self.refused(reason)

    def test_failing_test_or_wrapper_routes_to_implementation(self):
        self.storage()
        self.product.write_text('def count(runs): return 0\n')
        result = self.run_check()
        self.assertEqual((result['cause'], result['action']), ('tests_failed', 'implement'))
        self.assertEqual(result['summary']['failures'], 1)
        self.refused('The report shows failures or errors')
        # The diagnostics are retained, so an explicit unsuccessful attempt can cite them.
        log = next(p['output'] for p in result['phases'] if p['name'] == 'test')
        self.assertIn(b'FAIL', (self.f.delivery / log['path']).read_bytes())
        self.assertEqual(self.submit('block', '--disposition', 'NO_PROGRESS', '--evidence-ref', log['path']),
                         'NO_PROGRESS')

        self.setUp()
        self.storage('exit')
        result = self.run_check()
        self.assertEqual((result['cause'], result['summary']['failures']), ('test_failed', 0))
        self.refused('The test command failed or timed out')

    def test_setup_failure_and_ambiguous_effects_are_refused(self):
        self.storage(setup=[sys.executable, '-c', 'raise SystemExit(3)'])
        result = self.run_check()
        self.assertEqual((result['cause'], result['action']), ('setup_failed', 'repair_setup'))
        self.assertEqual([(p['name'], p['exit_code']) for p in result['phases']], [('setup', 3)])
        self.refused('The setup command failed')

        self.setUp()
        self.storage('touch')
        result = self.run_check()
        self.assertEqual((result['cause'], result['action']), ('effects', 'restore'))
        self.refused('its effects are ambiguous')

    def test_changed_approved_test_is_refused_and_binding_is_validated(self):
        self.prepare(1, '--steps', self.plan(), '--check', self.check(test=[sys.executable, '-B', 'other.py']),
                     violation='invalid_check')
        bad = self.check()
        raw = json.loads(bad.read_text())
        raw['report']['format'] = 'tap'
        bad.write_text(json.dumps(raw))
        self.prepare(1, '--steps', self.plan(), '--check', bad, violation='unsupported_runner')
        self.storage()
        test = self.f.root / 'test_summary.py'
        approved = test.read_bytes()
        test.write_bytes(approved + b'\n# weakened\n')
        self.assertEqual(self.run_check()['cause'], 'tests_changed')
        test.write_bytes(approved)
        self.refused('The approved tests differ')

    def test_unbound_dispatch_cannot_run_a_check(self):
        self.prepare(1, '--steps', self.plan())
        self.run_check(violation='no_check')
        self.assertNotIn('check', metadata(Path(self.dispatch)))
        self.product.write_text('def count(runs): return len(runs)\n')
        self.log.write_text(JUNIT)
        # Without a bound check the checkpoint keeps its execution-evidence contract.
        self.assertNotIn('check_receipt', metadata(self.complete())['progress'])
