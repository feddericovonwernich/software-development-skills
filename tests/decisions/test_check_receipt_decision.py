"""Is this check receipt fresh proof for this dispatch's current candidate? (#71 EP-046, ADR-023)

In the #71 incident a worker reported a passing check, and nothing the factory retained could tell an
observed run from an authored log, a copied report or a replay. The Assignment now answers one
question for every surface: `check_receipt_proof`. `factory assignment run-check` reports its answer
for the run it just observed, and checkpoint publication asks it before crediting the run. Holding
the receipt fixed and varying one decisive fact changes only that answer, on both surfaces.
"""
import copy
import sys
import unittest

from support.cli import FACTORY
from support.observed_check import ObservedCheckFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.assignment import check_binding, check_receipt_proof, digest_of, junit_summary

TEST = 'tests/test_counts.py'
CHECK = {'setup': None, 'test': ['python3', '-m', 'pytest', TEST, '--junitxml', 'report.xml'],
         'report': {'format': 'junit', 'path': 'report.xml'}, 'timeout_seconds': 60}
ENTRY = {'mode': '100644', 'sha256': 'e' * 64}
DISPATCH = {'role': 'author', 'gate': 'code', 'check': CHECK,
            'progress_baseline': {'protected': {TEST: ENTRY, 'summary': ENTRY}}}
SUMMARY = {'tests': 2, 'failures': 0, 'errors': 0, 'skipped': 0}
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


class CheckReceiptDecisionTest(unittest.TestCase):
    def decide(self, change=None):
        record, now = receipt(), observed()
        if change:
            change(record, record['fields'], now)
        return check_receipt_proof(DISPATCH, record, now)

    def test_a_fresh_observed_pass_is_proof(self):
        decision = self.decide()
        self.assertEqual((decision['fresh'], decision['action']), (True, 'complete'))
        self.assertEqual(decision['proof'], sorted({'a' * 64, 'b' * 64, 'f' * 64}))
        self.assertEqual([e['sha256'] for e in decision['evidence']], ['f' * 64, 'a' * 64, 'b' * 64])

    def test_one_decisive_fact_changes_the_answer(self):
        def phase(**values):
            return lambda r, f, o: f['phases'][0].update(values)

        def summary(**values):
            def change(r, f, o):
                f['report']['summary'].update(values)
                o['report_summary'].update(values)
            return change

        cases = {
            'missing_receipt': ('run_check', None),
            'invalid_receipt': ('run_check', lambda r, f, o: r.update(error='invalid_check_receipt', fields=None)),
            'replayed': ('run_check', lambda r, f, o: o['earlier_nonces'].append('n2')),
            'other_dispatch': ('run_check', lambda r, f, o: f.update(dispatch_sha256='0' * 64)),
            'other_execution': ('run_check', lambda r, f, o: f.update(execution_id='run-0')),
            'wrong_invocation': ('run_check', lambda r, f, o: f['check']['test'].append('-k')),
            'outputs_changed': ('run_check', lambda r, f, o: o['outputs'].update({OUTPUT['path']: None})),
            'tests_changed': ('restore', lambda r, f, o: f.update(tests_sha256='0' * 64)),
            'effects': ('restore', lambda r, f, o: f.update(candidate_after='1' * 64)),
            'stale_candidate': ('run_check', lambda r, f, o: o.update(candidate='1' * 64)),
            'report_missing': ('repair_setup', lambda r, f, o: f['report'].update(retained=None, summary=None)),
            'no_tests': ('repair_setup', summary(tests=0)),
            'all_skipped': ('repair_setup', summary(skipped=2)),
            'tests_failed': ('implement', summary(failures=1)),
            'test_failed': ('implement', phase(exit_code=1)),
        }
        for cause, (action, change) in cases.items():
            with self.subTest(cause=cause):
                decision = (check_receipt_proof(DISPATCH, None, observed()) if change is None
                            else self.decide(change))
                self.assertEqual((decision['fresh'], decision['cause'], decision['action']), (False, cause, action))
                self.assertEqual((decision['proof'], decision['evidence']), ([], []))
        with self.subTest(cause='timeout'):
            self.assertEqual(self.decide(phase(exit_code=None, timed_out=True))['cause'], 'test_failed')
        with self.subTest(cause='sequence'):
            self.assertEqual(self.decide(lambda r, f, o: r.update(sequence=3))['cause'], 'replayed')

    def test_setup_failure_precedes_the_report(self):
        dispatch = dict(DISPATCH, check=dict(CHECK, setup=['make', 'deps']))

        def failed(r, f, o):
            f['check'] = copy.deepcopy(dispatch['check'])
            f['phases'] = [{'name': 'setup', 'argv': ['make', 'deps'], 'exit_code': 2, 'timed_out': False,
                            'output': OUTPUT}]
            f['report'].update(retained=None, summary=None)
        record, now = receipt(), observed()
        failed(record, record['fields'], now)
        decision = check_receipt_proof(dispatch, record, now)
        self.assertEqual((decision['cause'], decision['action']), ('setup_failed', 'repair_setup'))

    def test_junit_summary_counts_cases_and_keeps_suite_errors(self):
        self.assertEqual(junit_summary(b'<testsuites><testsuite><testcase/><testcase><skipped/></testcase>'
                                       b'</testsuite></testsuites>'),
                         {'tests': 2, 'failures': 0, 'errors': 0, 'skipped': 1})
        self.assertEqual(junit_summary(b'<testsuite tests="9" errors="1"><testcase/></testsuite>'),
                         {'tests': 1, 'failures': 0, 'errors': 1, 'skipped': 0})
        for raw in (b'not xml', b'<html/>', b'<!DOCTYPE x [<!ENTITY a "b">]><testsuite/>',
                    b'<testsuite failures="many"/>'):
            with self.subTest(raw=raw):
                self.assertIsNone(junit_summary(raw))

    def test_binding_names_an_approved_test_and_only_junit(self):
        approved = {TEST}
        self.assertEqual(check_binding(CHECK, implementation=True, approved=approved), CHECK)
        selector = dict(CHECK, test=['pytest', TEST + '::test_empty'])
        self.assertEqual(check_binding(selector, implementation=True, approved=approved)['test'], selector['test'])
        refused = {
            'invalid_check': [dict(CHECK, test=['pytest', 'tests/other.py']), dict(CHECK, timeout_seconds=True),
                              dict(CHECK, report={'format': 'junit', 'path': '../report.xml'}),
                              dict(CHECK, report={'format': 'junit', 'path': TEST}), dict(CHECK, extra=1),
                              dict(CHECK, setup=[])],
            'unsupported_runner': [dict(CHECK, report={'format': 'tap', 'path': 'report.tap'})],
        }
        for code, values in refused.items():
            for value in values:
                with self.subTest(code=code, value=value), self.assertRaises(Failure) as raised:
                    check_binding(value, implementation=True, approved=approved)
                self.assertEqual(raised.exception.code, code)
        with self.assertRaises(Failure):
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
