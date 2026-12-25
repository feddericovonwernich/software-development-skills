"""Is this check receipt fresh proof for this dispatch's current candidate? (#71 EP-046, ADR-023)

In the #71 incident a worker reported a passing check, and nothing the factory retained could tell an
observed run from an authored log, a copied report or a replay. The Assignment now answers one
question for every surface: `check_receipt_proof`. `factory assignment run-check` reports its answer
for the run it just observed, and checkpoint publication asks it before crediting the run. Holding
the receipt fixed and varying one decisive fact changes only that answer, on both surfaces.
"""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

from support.cli import FACTORY
from support.observed_check import ObservedCheckFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.assignment import check_binding, check_receipt_proof, digest_of, junit_summary
from factorylib.delivery.assignment.model.checks import failed_run
from factorylib.delivery.assignment.records import check_receipt_path, check_receipt_text, read_check_receipt

TEST = 'tests/test_counts.py'
CHECK = {'setup': None, 'test': ['python3', '-m', 'pytest', TEST, '--junitxml', 'report.xml'],
         'report': {'format': 'junit', 'path': 'report.xml'}, 'timeout_seconds': 60}
ENTRY = {'mode': '100644', 'sha256': 'e' * 64}
DISPATCH = {'role': 'author', 'gate': 'code', 'check': CHECK,
            'progress_baseline': {'protected': {TEST: ENTRY, 'summary': ENTRY}}}
SUMMARY = {'tests': 2, 'failures': 0, 'errors': 0, 'skipped': 0}
SETUP = dict(DISPATCH, check=dict(CHECK, setup=['make', 'deps']))
OUTPUT = {'path': 'evidence/' + 'a' * 64 + '/test.log', 'sha256': 'a' * 64}
REPORT = {'path': 'evidence/' + 'b' * 64 + '/report.xml', 'sha256': 'b' * 64}


def receipt():
    fields = {'dispatch_sha256': 'd' * 64, 'execution_id': 'run-1', 'generation': 1, 'sequence': 2, 'nonce': 'n2',
              'check': copy.deepcopy(CHECK), 'candidate_before': 'c' * 64, 'candidate_after': 'c' * 64,
              'tests_sha256': digest_of({TEST: ENTRY}),
              'phases': [{'name': 'test', 'argv': CHECK['test'], 'exit_code': 0, 'timed_out': False, 'output': OUTPUT}],
              'report': {'format': 'junit', 'path': 'report.xml', 'retained': REPORT, 'summary': dict(SUMMARY)}}
    return {'path': '/round/dispatch.md.check.000002.json', 'sequence': 2, 'sha256': 'f' * 64, 'fields': fields}


def observed():
    return {'dispatch_sha256': 'd' * 64, 'execution_id': 'run-1', 'generation': 1, 'candidate': 'c' * 64,
            'earlier_nonces': ['n1'], 'outputs': {OUTPUT['path']: OUTPUT['sha256'], REPORT['path']: REPORT['sha256']},
            'report_summary': dict(SUMMARY), 'copy': {'path': 'evidence/' + 'f' * 64 + '/receipt.json', 'sha256': 'f' * 64}}


def phase(**values):
    return lambda r, f, o: f['phases'][0].update(values)


def summary(**values):
    def change(r, f, o):
        f['report']['summary'].update(values)
        o['report_summary'].update(values)
    return change


def failed_setup(r, f, o):
    f.update(check=copy.deepcopy(SETUP['check']),
             phases=[{'name': 'setup', 'argv': ['make', 'deps'], 'exit_code': 2, 'timed_out': False, 'output': OUTPUT}])
    f['report'].update(retained=None, summary=None)


class CheckReceiptDecisionTest(unittest.TestCase):
    def decide(self, change=None, dispatch=DISPATCH, decision=check_receipt_proof):
        record, now = receipt(), observed()
        if change:
            change(record, record['fields'], now)
        return decision(dispatch, record, now)

    def test_a_fresh_observed_pass_is_proof(self):
        decision = self.decide()
        self.assertEqual((decision['fresh'], decision['action']), (True, 'complete'))
        self.assertEqual(decision['proof'], sorted({'a' * 64, 'b' * 64, 'f' * 64}))
        self.assertEqual([e['sha256'] for e in decision['evidence']], ['f' * 64, 'a' * 64, 'b' * 64])
        self.assertTrue(self.decide(summary(tests=1))['fresh'])
        self.assertEqual(digest_of({'a.py': ENTRY, 'b.py': None}), digest_of({'b.py': None, 'a.py': ENTRY}))

    def test_one_decisive_fact_changes_the_answer(self):
        self.assertEqual(check_receipt_proof(DISPATCH, None, observed())['cause'], 'missing_receipt')
        for cause, action, change in (
                ('invalid_receipt', 'run_check', lambda r, f, o: r.update(error='invalid_check_receipt')),
                ('invalid_receipt', 'run_check', lambda r, f, o: r.update(fields=None)),
                ('replayed', 'run_check', lambda r, f, o: o['earlier_nonces'].append('n2')),
                ('replayed', 'run_check', lambda r, f, o: r.update(sequence=3)),
                ('other_dispatch', 'run_check', lambda r, f, o: f.update(dispatch_sha256='0' * 64)),
                ('other_execution', 'run_check', lambda r, f, o: f.update(execution_id='run-0')),
                ('wrong_invocation', 'run_check', lambda r, f, o: f['check']['test'].append('-k')),
                ('outputs_changed', 'run_check', lambda r, f, o: o['outputs'].update({OUTPUT['path']: None})),
                ('outputs_changed', 'run_check', lambda r, f, o: f['report']['summary'].update(tests=3)),
                ('outputs_changed', 'run_check', lambda r, f, o: o.update(copy=None)),
                ('outputs_changed', 'run_check', lambda r, f, o: o['copy'].update(sha256='0' * 64)),
                ('tests_changed', 'restore', lambda r, f, o: f.update(tests_sha256='0' * 64)),
                ('effects', 'restore', lambda r, f, o: f.update(candidate_after='1' * 64)),
                ('stale_candidate', 'run_check', lambda r, f, o: o.update(candidate='1' * 64)),
                ('report_missing', 'repair_setup', lambda r, f, o: f['report'].update(retained=None)),
                ('report_missing', 'repair_setup', lambda r, f, o: f['report'].update(summary=None)),
                ('report_missing', 'repair_setup', lambda r, f, o: f.pop('report')),
                ('no_tests', 'repair_setup', summary(tests=0)), ('all_skipped', 'repair_setup', summary(skipped=2)),
                ('tests_failed', 'implement', summary(failures=1)), ('tests_failed', 'implement', summary(errors=1)),
                ('test_failed', 'implement', phase(exit_code=1)), ('test_failed', 'implement', phase(timed_out=True)),
                ('test_failed', 'implement', lambda r, f, o: f.pop('phases'))):
            with self.subTest(cause=cause):
                decision = self.decide(change)
                self.assertEqual((decision['fresh'], decision['cause'], decision['action']), (False, cause, action))
                self.assertEqual((decision['proof'], decision['evidence']), ([], []))
        # A failed setup is the cause, whatever the report it kept the tests from writing.
        decision = self.decide(failed_setup, SETUP)
        self.assertEqual((decision['cause'], decision['action']), ('setup_failed', 'repair_setup'))

    def test_a_failed_run_is_cited_with_the_output_it_retained(self):
        def both(first, second):
            return lambda *facts: (first(*facts), second(*facts))

        copied, failure = observed()['copy'], phase(exit_code=1)
        for name, dispatch, change, evidence in (
                ('tests', DISPATCH, failure, [copied, OUTPUT, REPORT]), ('setup', SETUP, failed_setup, [copied, OUTPUT]),
                ('no phases', DISPATCH, lambda r, f, o: f.pop('phases'), [copied, REPORT]),
                ('no report', DISPATCH, both(failure, lambda r, f, o: f.pop('report')), [copied, OUTPUT]),
                ('no copy', DISPATCH, both(failure, lambda r, f, o: o.update(copy=None)), [OUTPUT, REPORT]),
                ('another copy', DISPATCH, both(failure, lambda r, f, o: o['copy'].update(sha256='0' * 64)), [OUTPUT, REPORT])):
            with self.subTest(name):
                run = self.decide(change, dispatch, failed_run)
                self.assertEqual((run['failed'], run['evidence']), (True, evidence))
        self.assertFalse(self.decide(decision=failed_run)['failed'])
        self.assertFalse(self.decide(lambda r, f, o: o.update(candidate='1' * 64), decision=failed_run)['failed'])

    def test_a_receipt_is_read_only_as_the_factory_wrote_it(self):
        text = check_receipt_text(receipt()['fields'])
        self.assertEqual(check_receipt_text(dict(reversed(receipt()['fields'].items()))), text)
        with self.assertRaisesRegex(Failure, 'exactly its fields'):
            check_receipt_text({'nonce': 'n2'})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            dispatch = root / 'dispatch.md'
            path = check_receipt_path(dispatch, 1)
            path.write_text(text)
            self.assertEqual(read_check_receipt(dispatch, 1)['fields'], receipt()['fields'])
            unreadable = {'path': str(path), 'sequence': 1, 'error': 'invalid_check_receipt'}
            for raw in ('not json', json.dumps(list(receipt()['fields'])), '{}'):
                path.write_text(raw)
                with self.subTest(raw=raw):
                    self.assertEqual(read_check_receipt(dispatch, 1), unreadable)
            path.write_text(text)
            (root / 'link').symlink_to(root, target_is_directory=True)
            self.assertEqual(read_check_receipt(root / 'link/dispatch.md', 1)['error'], 'invalid_check_receipt')
            path.unlink()
            (root / 'copy.json').write_text(text)
            path.symlink_to(root / 'copy.json')
            self.assertEqual(read_check_receipt(dispatch, 1), unreadable)

    def test_junit_summary_counts_cases_and_keeps_suite_errors(self):
        self.assertEqual(junit_summary(b'<testsuites><testsuite><testcase/><testcase><skipped/></testcase>'
                                       b'</testsuite></testsuites>'),
                         {'tests': 2, 'failures': 0, 'errors': 0, 'skipped': 1})
        self.assertEqual(junit_summary(b'<testsuite tests="9" errors="1"><testcase/></testsuite>'),
                         {'tests': 1, 'failures': 0, 'errors': 1, 'skipped': 0})
        self.assertEqual(junit_summary(b'<testsuites><testsuite errors="2"/><testsuite errors="1"/></testsuites>')['errors'], 3)
        for raw in (b'not xml', b'<html/>', b'<!DOCTYPE testsuite><testsuite/>',
                    b'<testsuite failures="many"/>'):
            with self.subTest(raw=raw):
                self.assertIsNone(junit_summary(raw))

    def test_binding_names_an_approved_test_and_only_junit(self):
        approved = {TEST}
        self.assertEqual(check_binding(CHECK, implementation=True, approved=approved), CHECK)
        selector = dict(CHECK, test=['pytest', TEST + '::test_empty'])
        self.assertEqual(check_binding(selector, implementation=True, approved=approved)['test'], selector['test'])
        for changed in ({'setup': ['make']}, {'timeout_seconds': 1}, {'timeout_seconds': 6 * 60 * 60}):
            self.assertEqual(check_binding({**CHECK, **changed}, implementation=True, approved=approved), {**CHECK, **changed})
        argv, path = 'test must be a nonempty argv list', 'must be a relative path'
        report = {'format': 'junit', 'path': 'report.xml'}
        for code, message, value in (
                ('invalid_check', 'exactly setup', list(CHECK)), ('invalid_check', 'exactly setup', dict(CHECK, extra=1)),
                ('invalid_check', 'setup must be', dict(CHECK, setup=[])),
                *(('invalid_check', argv, dict(CHECK, test=test))
                  for test in (f'pytest {TEST}', [], ['pytest', TEST, 1], ['pytest', TEST, 'a\0b'], [' ', TEST])),
                ('invalid_check', 'exactly format and path', dict(CHECK, report=list(report))),
                ('invalid_check', 'exactly format and path', dict(CHECK, report={**report, 'extra': 1})),
                ('unsupported_runner', 'JUnit', dict(CHECK, report={'format': 'tap', 'path': 'report.tap'})),
                *(('invalid_check', path, dict(CHECK, report={**report, 'path': name}))
                  for name in (5, '', '/report.xml', '../report.xml', 'a\0b')),
                *(('invalid_check', 'timeout_seconds must be', dict(CHECK, timeout_seconds=seconds))
                  for seconds in (True, 0, 6 * 60 * 60 + 1)),
                ('invalid_check', TEST, dict(CHECK, test=['pytest', 'tests/other.py'])),
                ('invalid_check', 'cannot overwrite', dict(CHECK, report={**report, 'path': TEST}))):
            with self.subTest(value=value), self.assertRaisesRegex(Failure, message) as raised:
                check_binding(value, implementation=True, approved=approved)
            self.assertEqual(raised.exception.code, code)
        with self.assertRaisesRegex(Failure, 'Only an implementation dispatch'):
            check_binding(CHECK, implementation=False, approved=approved)


class CheckReceiptSurfacesTest(ObservedCheckFixture):
    """run-check and checkpoint publication give the same answer for the same receipt."""

    def test_run_check_and_publication_agree(self):
        self.storage(setup=[sys.executable, '-c', 'pass'])
        self.product.write_text('def count(runs): return 0\n')
        failed = self.run_check()
        self.assertEqual((failed['passed'], failed['cause']), (False, 'tests_failed'))
        self.refused('The report shows failures or errors')
        self.product.write_text('def count(runs): return len(runs)\n')
        passed = self.run_check()
        self.assertEqual((passed['passed'], passed['cause']), (True, None))
        self.assertEqual(self.complete().exists(), True)


if __name__ == '__main__':
    unittest.main()
