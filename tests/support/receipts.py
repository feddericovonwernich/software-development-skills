"""Check receipts and observations as `factory assignment run-check` and publication see them (ADR-023)."""
import copy
import sys

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery.assignment import digest_of  # noqa: E402

TEST = 'tests/test_counts.py'
CHECK = {'setup': None, 'test': ['python3', '-m', 'pytest', TEST, '--junitxml', 'report.xml'],
         'report': {'format': 'junit', 'path': 'report.xml'}, 'timeout_seconds': 60}
ENTRY = {'mode': '100644', 'sha256': 'e' * 64}
PROTECTED = {TEST: ENTRY}
SUMMARY = {'tests': 2, 'failures': 0, 'errors': 0, 'skipped': 0}
OUTPUT = {'path': 'evidence/' + 'a' * 64 + '/test.log', 'sha256': 'a' * 64}
REPORT = {'path': 'evidence/' + 'b' * 64 + '/report.xml', 'sha256': 'b' * 64}
COPY = {'path': 'evidence/' + 'f' * 64 + '/receipt.json', 'sha256': 'f' * 64}
CANDIDATE = 'c' * 64


def receipt(candidate=CANDIDATE, **summary):
    """The latest receipt of a passing run on `candidate`; summary values change what the report shows."""
    fields = {'dispatch_sha256': 'd' * 64, 'execution_id': 'run-1', 'generation': 1, 'sequence': 2, 'nonce': 'n2',
              'check': copy.deepcopy(CHECK), 'candidate_before': candidate, 'candidate_after': candidate,
              'tests_sha256': digest_of(PROTECTED),
              'phases': [{'name': 'test', 'argv': CHECK['test'], 'exit_code': 0, 'timed_out': False, 'output': OUTPUT}],
              'report': {'format': 'junit', 'path': 'report.xml', 'retained': REPORT, 'summary': {**SUMMARY, **summary}}}
    return {'path': '/round/dispatch.md.check.000002.json', 'sequence': 2, 'sha256': COPY['sha256'], 'fields': fields}


def observed(candidate=CANDIDATE, **summary):
    """What publication observes now: the same dispatch, execution and candidate, and unchanged outputs."""
    return {'dispatch_sha256': 'd' * 64, 'execution_id': 'run-1', 'generation': 1, 'candidate': candidate,
            'earlier_nonces': ['n1'], 'outputs': {OUTPUT['path']: OUTPUT['sha256'], REPORT['path']: REPORT['sha256']},
            'report_summary': {**SUMMARY, **summary}, 'copy': dict(COPY)}


def run(kind='passed', candidate=CANDIDATE):
    """receipt() for progress_decision: a passing run, a failed one, or none."""
    if kind == 'missing':
        return lambda: (None, observed(candidate))
    summary = {'failures': 1} if kind == 'failed' else {}
    return lambda: (receipt(candidate, **summary), observed(candidate, **summary))
