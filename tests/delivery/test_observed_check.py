"""VF-122: a check counts only when the factory observed it run (ADR-023, #71 EP-046)."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

from support.execution import authority
from support.handoff import metadata
from support.observed_check import JUNIT, RUNNER, ObservedCheckFixture


class ObservedCheckTest(ObservedCheckFixture):
    def receipt(self, sequence=1):
        return Path(f'{self.dispatch}.check.{sequence:06d}.json')

    def test_observed_pass_completes_and_identical_output_stays_eligible(self):
        self.storage()
        fields = metadata(Path(self.dispatch))
        self.assertEqual(fields['check']['test'][2:4], ['junit.py', 'test_summary.py'])
        self.assertIn('Run the bound check with `factory_run_check`', Path(self.dispatch).read_text())
        report = self.f.root / 'report.xml'
        report.symlink_to(self.product)
        self.run_check(violation='unsafe_path')
        report.unlink()
        report.mkdir()
        self.run_check(violation='invalid_check')
        report.rmdir()
        report.write_text('Tracked product')
        subprocess.run(['git', 'add', 'report.xml'], cwd=self.f.root, check=True, timeout=10)
        self.run_check(violation='invalid_check')
        self.assertEqual(report.read_text(), 'Tracked product')
        subprocess.run(['git', 'rm', '--cached', '-q', 'report.xml'], cwd=self.f.root, check=True, timeout=10)
        report.unlink()
        first = self.run_check()
        self.assertEqual((first['passed'], first['summary']), (True, dict(tests=2, failures=0, errors=0, skipped=0)))
        self.assertFalse((self.f.root / 'report.xml').exists())
        # A genuinely new run with byte-identical output is a new receipt, and it is the one that counts.
        second = self.run_check()
        self.assertTrue(second['passed'])
        self.assertEqual([p['output'] for p in first['phases']], [p['output'] for p in second['phases']])
        self.assertNotEqual(first['sha256'], second['sha256'])
        # The paths of a passing run are all the task sheet tells the worker to submit, and only on its product.
        submit = ('complete', *(part for item in second['evidence'] for part in ('--evidence-ref', item['path'])))
        passing = self.product.read_bytes()
        self.product.write_text('def count(runs): return 1 + len(runs) - 1\n')
        self.call('assignment', submit[0], self.dispatch, '--body', self.body, *submit[1:],
                  status=1, violation='continuation_required')
        self.assertFalse(self.original.exists())
        self.product.write_bytes(passing)
        self.assertEqual(self.submit(*submit), 'COMPLETE')
        outcome = metadata(self.original)
        proof = outcome['progress']['execution_proof']
        self.assertEqual(outcome['progress']['check_receipt']['path'], str(self.receipt(2)))
        self.assertIn(second['sha256'], proof)
        self.assertNotIn(first['sha256'], proof)
        for ref in second['evidence']:
            self.assertEqual(outcome['evidence'].count(ref), 1)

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

    def test_authored_copied_and_renamed_evidence_and_weakened_tests_never_prove(self):
        self.storage()
        self.refused('No observed run of the bound check')
        lock = Path(f'{self.dispatch}.check.lock')
        lock.symlink_to(self.log)
        self.run_check(violation='unsafe_path')
        lock.unlink()
        passed = self.run_check()
        self.assertTrue(passed['passed'])
        # A new commit invalidates a receipt even when no uncommitted bytes changed.
        subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                        'commit', '--allow-empty', '--no-gpg-sign', '-qm', 'Checkpoint'], cwd=self.f.root, check=True)
        self.refused('The product changed after the observed run')
        passed = self.run_check()
        self.assertTrue(passed['passed'])
        self.product.write_text('def count(runs): return sum(1 for _ in runs)\n')
        # The retained report of the earlier run, renamed and submitted, does not prove the changed candidate.
        report = next(e for e in passed['evidence'] if e['path'].endswith('report.xml'))
        renamed = self.f.delivery / 'renamed.xml'
        shutil.copyfile(self.f.delivery / report['path'], renamed)
        self.refused('The product changed after the observed run', renamed)
        test = self.f.root / 'test_summary.py'
        approved = test.read_bytes()
        test.write_bytes(approved + b'\n# weakened\n')
        self.assertEqual(self.run_check()['cause'], 'tests_changed')
        test.write_bytes(approved)
        self.refused('The approved tests differ')
        latest = self.run_check()
        self.assertTrue(latest['passed'])
        # Publication attaches what the latest run retained, once.
        outcome = metadata(self.complete())
        for ref in latest['evidence']:
            self.assertEqual(outcome['evidence'].count(ref), 1)

    def test_replayed_and_cross_attempt_receipts_are_refused(self):
        self.storage()
        self.assertTrue(self.run_check()['passed'])
        shutil.copyfile(self.receipt(1), self.receipt(2))
        self.refused('repeats an earlier run')
        self.receipt(2).unlink()
        original = self.receipt().read_bytes()
        receipt = json.loads(original)
        receipt['check']['test'][-1] = 'other.xml'
        self.receipt().write_text(json.dumps(receipt, sort_keys=True) + '\n')
        self.refused('ran a different command than the dispatch binds')
        self.receipt().write_bytes(original)
        self.complete()
        first = Path(self.dispatch)
        self.prepare(2, '--check', self.check())
        (self.f.root / 'cli.py').write_text('from counts import count\nprint(count([]))\n')
        shutil.copyfile(Path(f'{first}.check.000001.json'), self.receipt(1))
        self.refused('belongs to another dispatch or attempt')

    def test_a_run_without_passing_tests_proves_nothing_and_names_the_next_action(self):
        # The bound commands stay the same; what the setup script and the runner do changes between runs.
        setup, runner = self.f.delivery / 'setup.py', self.f.delivery / 'junit.py'
        setup.write_text('')
        self.storage(setup=[sys.executable, str(setup)],
                     test=[sys.executable, '-B', str(runner), 'test_summary.py', 'report.xml'])
        product = self.product.read_bytes()

        def run(mode, cause, action, reason=None):
            with self.subTest(mode=mode, cause=cause):
                runner.write_text('import sys; sys.path.insert(0, "")\n' + RUNNER.replace("(sys.argv[3:] or [''])[0]", repr(mode)))
                result = self.run_check()
                self.assertEqual((result['passed'], result['cause'], result['action']), (False, cause, action))
                if reason:
                    self.refused(reason)
                self.product.write_bytes(product)
                return result

        run('build', 'report_missing', 'repair_setup', 'wrote no readable JUnit report')
        run('empty', 'no_tests', 'repair_setup', 'shows no test case')
        run('skip', 'all_skipped', 'repair_setup', 'Every test case was skipped')
        run('touch', 'effects', 'restore', 'its effects are ambiguous')
        wrapper = run('exit', 'test_failed', 'implement', 'The test command failed or timed out')
        self.assertEqual(wrapper['summary']['failures'], 0)
        setup.write_text('raise SystemExit(3)')
        failed = run('', 'setup_failed', 'repair_setup', 'The setup command failed')
        self.assertEqual([(p['name'], p['exit_code']) for p in failed['phases']], [('setup', 3)])
        self.log.write_text(JUNIT)
        setup.write_text(f'import os; os.symlink({str(self.log)!r}, "report.xml")')
        run('build', 'report_missing', 'repair_setup')  # The report is the run's own file, never a link to another.
        self.assertTrue((self.f.root / 'report.xml').is_symlink())
        (self.f.root / 'report.xml').unlink()
        setup.write_text('')
        self.product.write_text('def count(runs): return 0\n')
        result = run('', 'tests_failed', 'implement', 'The report shows failures or errors')
        self.assertEqual(result['summary']['failures'], 1)
        # The diagnostics are retained, so an explicit unsuccessful attempt can cite them.
        log = next(p['output'] for p in result['phases'] if p['name'] == 'test')
        self.assertIn(b'FAIL', (self.f.delivery / log['path']).read_bytes())
        self.assertEqual(self.submit('block', '--disposition', 'NO_PROGRESS', '--evidence-ref', log['path']),
                         'NO_PROGRESS')

    def test_a_binding_is_validated_and_an_unbound_dispatch_cannot_run_a_check(self):
        self.prepare(1, '--steps', self.plan(), '--check', self.check(test=[sys.executable, '-B', 'other.py']),
                     violation='invalid_check')
        bad = self.check()
        raw = json.loads(bad.read_text())
        self.prepare(1, '--steps', self.plan(), '--check', bad.parent, violation='unsafe_path')
        bad.write_text('{')
        self.prepare(1, '--steps', bad, violation='invalid_steps')
        self.prepare(1, '--steps', self.plan(), '--check', bad, violation='invalid_check')
        raw['report']['format'] = 'tap'
        bad.write_text(json.dumps(raw))
        self.prepare(1, '--steps', self.plan(), '--check', bad, violation='unsupported_runner')
        self.prepare(1, '--steps', self.plan())
        self.run_check(violation='no_check')
        for value in ('[]', '{'):
            self.call('assignment', 'block', self.dispatch, '--body', self.body, '--impediment', value,
                      status=2, violation='usage')
        self.assertNotIn('check', metadata(Path(self.dispatch)))
        self.product.write_text('def count(runs): return len(runs)\n')
        self.log.write_text(JUNIT)
        # Without a bound check the checkpoint keeps its execution-evidence contract.
        self.assertNotIn('check_receipt', metadata(self.complete())['progress'])
