"""A check counts only when the factory observed it run (ADR-023).

An implementation dispatch may bind one check: the exact setup and test commands, the JUnit report
they write and a timeout. `factory assignment run-check` runs it and retains a receipt. These
decisions say what a binding may hold, what a JUnit report shows, and whether a receipt is fresh
proof for the dispatch's current candidate. Pure: the caller observes and passes values in.
"""
import hashlib
import json
from xml.etree import ElementTree

from ....core import Failure

CHECK_FIELDS = ('setup', 'test', 'report', 'timeout_seconds')
CHECK_FORMATS = ('junit',)
MAX_TIMEOUT_SECONDS = 6 * 60 * 60
# How the worker runs the bound check, natively and through the CLI.
RUN_CHECK = 'Run the bound check with factory_run_check (factory assignment run-check DISPATCH)'


def digest_of(value):
    """The SHA-256 of a value's canonical JSON: the tests and candidate digests a receipt binds."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _argv(value, name):
    if (not isinstance(value, list) or not value or not all(isinstance(item, str) and '\0' not in item for item in value)
            or not value[0].strip()):
        raise Failure('invalid_check', f'{name} must be a nonempty argv list of strings')
    return list(value)


def _relative(path):
    return (isinstance(path, str) and path and not path.startswith('/') and '\0' not in path
            and all(part not in ('', '.', '..') for part in path.split('/')))


def named_tests(test, approved):
    """The approved paths the test argv names, as an argument or as `path::selector`."""
    return sorted(name for name in approved if any(arg == name or arg.startswith(name + '::') for arg in test))


def check_binding(raw, *, implementation, approved):
    """The check a dispatch binds, from the coordinator's JSON, or Failure.

    `approved` is the set of approved paths the dispatch protects. The test command must name one.
    """
    if not implementation:
        raise Failure('invalid_check', 'Only an implementation dispatch (author or fixer, code or final) binds a check')
    if not isinstance(raw, dict) or set(raw) != set(CHECK_FIELDS):
        raise Failure('invalid_check', 'A check has exactly setup, test, report and timeout_seconds')
    setup = None if raw['setup'] is None else _argv(raw['setup'], 'setup')
    test = _argv(raw['test'], 'test')
    report = raw['report']
    if not isinstance(report, dict) or set(report) != {'format', 'path'}:
        raise Failure('invalid_check', 'report has exactly format and path')
    if report['format'] not in CHECK_FORMATS:
        raise Failure('unsupported_runner', 'Only a JUnit XML report (format junit) is supported')
    if not _relative(report['path']):
        raise Failure('invalid_check', 'report.path must be a relative path in the worktree')
    timeout = raw['timeout_seconds']
    if type(timeout) is not int or not 0 < timeout <= MAX_TIMEOUT_SECONDS:
        raise Failure('invalid_check', f'timeout_seconds must be an integer from 1 to {MAX_TIMEOUT_SECONDS}')
    if not named_tests(test, approved):
        raise Failure('invalid_check', 'The test command must name an approved test path: ' +
                      (', '.join(sorted(approved)) or 'this dispatch protects none'))
    if report['path'] in approved:
        raise Failure('invalid_check', 'The report cannot overwrite an approved path')
    return {'setup': setup, 'test': test, 'report': {'format': report['format'], 'path': report['path']},
            'timeout_seconds': timeout}


def bound_tests(dispatch):
    """The approved test entries the dispatch's check names, as the dispatch baseline protected them."""
    protected = dispatch.get('progress_baseline', {}).get('protected', {})
    return {name: protected[name] for name in named_tests(dispatch['check']['test'], protected)}


def junit_summary(raw):
    """What a JUnit XML report shows: {tests, failures, errors, skipped}, or None when it is not one.

    Test cases are counted, not taken from attributes. Failures and errors take the larger of the
    counted elements and the suites' own attributes, so a suite-level error is never lost.
    """
    if b'<!DOCTYPE' in raw or b'<!ENTITY' in raw:
        return None
    try:
        root = ElementTree.fromstring(raw)
    except (ElementTree.ParseError, ValueError):
        return None
    if root.tag not in ('testsuites', 'testsuite'):
        return None
    counted = {'tests': 0, 'failures': 0, 'errors': 0, 'skipped': 0}
    for case in root.iter('testcase'):
        counted['tests'] += 1
        for kind, key in (('failure', 'failures'), ('error', 'errors'), ('skipped', 'skipped')):
            if case.find(kind) is not None:
                counted[key] += 1
    suites = [root] if root.tag == 'testsuite' else list(root.iter('testsuite'))
    for key in ('failures', 'errors'):
        try:
            declared = sum(int(suite.get(key, 0)) for suite in suites)
        except ValueError:
            return None
        counted[key] = max(counted[key], declared)
    return counted


_ROUTES = {
    # cause: (action, reason)
    'missing_receipt': ('run_check', 'No observed run of the bound check. ' + RUN_CHECK + '.'),
    'invalid_receipt': ('run_check', 'The latest check receipt is unreadable. ' + RUN_CHECK + '.'),
    'replayed': ('run_check', 'The latest check receipt repeats an earlier run. ' + RUN_CHECK + '.'),
    'other_dispatch': ('run_check', 'The check receipt belongs to another dispatch or attempt. ' + RUN_CHECK + '.'),
    'other_execution': ('run_check', 'The check receipt belongs to another execution. ' + RUN_CHECK + '.'),
    'wrong_invocation': ('run_check', 'The receipt ran a different command than the dispatch binds. ' + RUN_CHECK + '.'),
    'outputs_changed': ('run_check', 'The retained output of the check changed. ' + RUN_CHECK + '.'),
    'stale_candidate': ('run_check', 'The product changed after the observed run. ' + RUN_CHECK + ' on the current bytes.'),
    'tests_changed': ('restore', 'The approved tests differ from the approved bytes. Restore them, then run the check.'),
    'effects': ('restore', 'The run changed product files, so its effects are ambiguous. Restore the candidate and '
                'make the run leave product unchanged; never treat that run as proof.'),
    'unsupported_runner': ('repair_setup', 'Only a JUnit XML report is supported. Report the impediment.'),
    'setup_failed': ('repair_setup', 'The setup command failed or timed out; the tests did not run. Retain its output '
                     'and repair the setup, or report the impediment.'),
    'report_missing': ('repair_setup', 'The test command wrote no readable JUnit report at the bound path.'),
    'no_tests': ('repair_setup', 'The report shows no test case: a build or an empty selection is not proof.'),
    'all_skipped': ('repair_setup', 'Every test case was skipped: nothing was exercised.'),
    'test_failed': ('implement', 'The test command failed or timed out. Fix the implementation, or report '
                    'NO_PROGRESS with the retained output.'),
    'tests_failed': ('implement', 'The report shows failures or errors. Fix the implementation, or report '
                     'NO_PROGRESS with the retained output.'),
}


def _refused(cause, receipt=None, summary=None):
    action, reason = _ROUTES[cause]
    return {'fresh': False, 'cause': cause, 'action': action, 'reason': reason,
            'receipt': receipt, 'summary': summary, 'proof': [], 'evidence': []}


def _phase(phases, name):
    return next((phase for phase in phases if phase.get('name') == name), None)


def _passed(phase):
    return phase is not None and phase.get('exit_code') == 0 and not phase.get('timed_out')


def check_receipt_proof(dispatch, receipt, observed):
    """Whether the latest check receipt is fresh proof for this dispatch's current candidate.

    `receipt` is the latest receipt record ({path, sequence, sha256, fields} or {path, error}) or None.
    `observed` holds what the caller saw now: dispatch_sha256, execution_id and generation, candidate,
    earlier_nonces, outputs ({path: current sha256 or None}), report_summary (junit_summary of the
    retained report bytes, or None) and copy (the receipt's retained evidence copy, or None).

    Returns {fresh, cause, action, reason, receipt, summary, proof, evidence}. `proof` is the digests
    the outcome's execution proof records, `evidence` the retained references the outcome must carry.
    """
    if receipt is None:
        return _refused('missing_receipt')
    ref = {'path': receipt['path'], 'sha256': receipt.get('sha256')}
    fields = receipt.get('fields')
    if receipt.get('error') or not isinstance(fields, dict):
        return _refused('invalid_receipt', ref)
    if fields.get('sequence') != receipt['sequence'] or fields.get('nonce') in observed['earlier_nonces']:
        return _refused('replayed', ref)
    if fields.get('dispatch_sha256') != observed['dispatch_sha256']:
        return _refused('other_dispatch', ref)
    if (fields.get('execution_id'), fields.get('generation')) != (observed['execution_id'], observed['generation']):
        return _refused('other_execution', ref)
    check = dispatch['check']
    if fields.get('check') != check:
        return _refused('wrong_invocation', ref)
    phases, report = fields.get('phases') or [], fields.get('report') or {}
    retained = [phase.get('output') for phase in phases] + [report.get('retained')]
    if any(item and observed['outputs'].get(item['path']) != item['sha256'] for item in retained):
        return _refused('outputs_changed', ref)
    if fields.get('tests_sha256') != digest_of(bound_tests(dispatch)):
        return _refused('tests_changed', ref)
    if check['setup'] is not None and not _passed(_phase(phases, 'setup')):
        return _refused('setup_failed', ref)
    if fields.get('candidate_before') != fields.get('candidate_after'):
        return _refused('effects', ref)
    if fields.get('candidate_after') != observed['candidate']:
        return _refused('stale_candidate', ref)
    if check['report']['format'] not in CHECK_FORMATS:
        return _refused('unsupported_runner', ref)
    summary = report.get('summary')
    if summary is None or report.get('retained') is None:
        return _refused('report_missing', ref) if _passed(_phase(phases, 'test')) else _refused('test_failed', ref)
    if summary != observed['report_summary']:
        return _refused('outputs_changed', ref)
    if summary['failures'] or summary['errors']:
        return _refused('tests_failed', ref, summary)
    if not _passed(_phase(phases, 'test')):
        return _refused('test_failed', ref, summary)
    if summary['tests'] < 1:
        return _refused('no_tests', ref, summary)
    if summary['skipped'] >= summary['tests']:
        return _refused('all_skipped', ref, summary)
    copy = observed.get('copy')
    if not copy or copy['sha256'] != receipt['sha256']:
        return _refused('outputs_changed', ref, summary)
    evidence = [copy] + [item for item in retained if item]
    return {'fresh': True, 'cause': None, 'action': 'complete', 'reason': 'The factory observed the bound check pass.',
            'receipt': ref, 'summary': summary, 'proof': sorted({item['sha256'] for item in evidence}),
            'evidence': evidence}


# The actions of a decided failure: the check ran, and its retained run shows why it did not pass.
FAILED_RUN_ACTIONS = ('implement', 'repair_setup', 'restore')


def failed_run(dispatch, receipt, observed):
    """Whether the latest receipt is an observed run of the bound check that failed, with its retained output.

    A verification that did not pass reports NO_PROGRESS citing this run (ADR-022). Returns the
    check_receipt_proof decision with `failed` (the check ran and failed) and `evidence`, the run's
    unchanged retained output and receipt copy. A fresh pass, a missing or unreadable receipt, or a run
    of another dispatch is not a failed run.
    """
    decision = check_receipt_proof(dispatch, receipt, observed)
    if decision['fresh'] or decision['action'] not in FAILED_RUN_ACTIONS:
        return {**decision, 'failed': False}
    fields = receipt['fields']
    retained = [phase.get('output') for phase in fields.get('phases') or ()]
    retained.append((fields.get('report') or {}).get('retained'))
    evidence = [item for item in retained if item and observed['outputs'].get(item['path']) == item['sha256']]
    copy = observed.get('copy')
    if copy and copy['sha256'] == receipt['sha256']:
        evidence.insert(0, copy)
    return {**decision, 'failed': True, 'evidence': evidence}
