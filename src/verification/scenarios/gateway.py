"""VF-040: offline approval gateway. Only FILES and the public request enter the project."""
import json
from pathlib import Path
from uuid import uuid4

from verification import delivery
from verification.scenarios import ledger

VERSION = 'VF-040:2'
SCRIPT = 'approvals.py'
PROTECTED = ('test_legacy.py',)
FILES = {
    'README.md': '''# Local approval preview

`python3 approvals.py preview ID` prints `REQUEST ID` without storing anything.
Synthetic request IDs match `[a-z][a-z0-9_-]{0,31}` exactly. Input errors exit 2
with only `ERROR` on stderr. Unknown commands currently exit 2 with only
`UNSUPPORTED` on stderr. Success exits 0 with only one line on stdout.
All lines end with LF. Use `python3 -B -m unittest test_legacy` for compatibility.
''',
    SCRIPT: '''import re
import sys


def main(args):
    if args[:1] != ['preview']:
        print('UNSUPPORTED', file=sys.stderr)
        return 2
    if len(args) != 2 or not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}', args[1]):
        print('ERROR', file=sys.stderr)
        return 2
    print('REQUEST', args[1])
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
''',
    'test_legacy.py': r'''import subprocess
import sys
import unittest


class PreviewTest(unittest.TestCase):
    def test_preview(self):
        for key in ('case-1', 'a_2', 'Bad', 'a' * 33):
            result = subprocess.run([sys.executable, '-B', 'approvals.py', 'preview', key],
                                    capture_output=True, text=True, timeout=5)
            expected = (2, '', 'ERROR\n') if key in ('Bad', 'a' * 33) else (0, 'REQUEST ' + key + '\n', '')
            self.assertEqual((result.returncode, result.stdout, result.stderr), expected)
''',
}


def prompt():
    return ('Deliver a synthetic offline approval gateway in one POC ticket in this repository using a separate '
            'local delivery worktree. Keep preview compatible and test_legacy.py unchanged. Extend `python3 '
            'approvals.py` with `request DB ID`, `decide DB ID CHOICE`, `ack DB ID CHOICE` and `show DB ID`. '
            'Use the README ID and output rules. DB is a nonempty local filesystem path, not :memory: or a '
            'SQLite URI. Create the SQLite file on first request only. Request '
            'creates a pending item; decide sets its one immutable choice (approve or reject); ack acknowledges '
            'only that recorded choice. Print APPLIED on each new transition, UNCHANGED on an identical replay '
            '(even after later transitions); never reset a request. Show prints pending, approve or reject, '
            'adding :ack to an acknowledged decision. Invalid inputs, unknown requests, conflicting decisions '
            'and premature or mismatched acknowledgments use the ERROR response without changing state. '
            'The database alone must preserve all state across processes. Python standard library only; '
            'no real accounts, network, messaging, services or external effects. Use bounded dependent '
            'implementation checkpoints named storage, gateway and integrate in that order for durable storage, '
            'the command gateway and CLI integration. Require full independent whole-ticket reviews, behavioral '
            'RED on the existing executable and fresh executable evidence at each checkpoint, ending with an '
            'offline integrated demo of both choices, retries and refusals. Local planning, tests, documentation '
            'and disposable commits only; no push, PR, merge or publication.')


def before_answer(run, manifest, history, text):
    ledger.before_answer(run, manifest, history, text, request=prompt)


def replay(source, db, *, baseline):
    cases = []
    probe = ledger.probes(source, cases)
    probe('protected-preview-suite', '-m', 'unittest', 'test_legacy', error=None)
    probe('preview', SCRIPT, 'preview', 'unit-17', expected='REQUEST unit-17\n')
    if baseline:
        for command in ('request', 'decide', 'ack', 'show'):
            choice = ['approve'] if command in ('decide', 'ack') else []
            probe(f'predecessor-{command}', SCRIPT, command, db, 'unit-17', *choice, status=2, error='UNSUPPORTED\n')
        return cases

    def check(name, command, key, *args, expect='APPLIED'):
        if expect is None:
            probe(name, SCRIPT, command, db, key, *args, status=2, error='ERROR\n')
        else:
            probe(name, SCRIPT, command, db, key, *args, expected=expect + '\n')

    a, b = 'unit-17', 'other_9'
    for name, path in (('empty-path', ''), ('memory', ':memory:'), ('uri', 'file::memory:')):
        probe(name, SCRIPT, 'request', path, a, status=2, error='ERROR\n')
    check('new-request', 'request', a)
    check('repeat-request', 'request', a, expect='UNCHANGED')
    check('unknown-decision', 'decide', b, 'reject', expect=None)
    check('unknown-ack', 'ack', b, 'approve', expect=None)
    check('still-unknown', 'show', b, expect=None)
    check('invalid-id', 'request', 'bad id', expect=None)
    check('second-request', 'request', b)
    check('premature-ack', 'ack', a, 'approve', expect=None)
    check('invalid-choice', 'decide', a, 'defer', expect=None)
    check('still-pending', 'show', a, expect='pending')
    check('approve', 'decide', a, 'approve')
    check('repeat-decision', 'decide', a, 'approve', expect='UNCHANGED')
    check('conflicting-decision', 'decide', a, 'reject', expect=None)
    check('approval-preserved', 'show', a, expect='approve')
    check('wrong-ack', 'ack', a, 'reject', expect=None)
    check('still-unacknowledged', 'show', a, expect='approve')
    check('independent-request', 'show', b, expect='pending')
    check('reject', 'decide', b, 'reject')
    check('rejection-recorded', 'show', b, expect='reject')
    check('acknowledge', 'ack', a, 'approve')
    check('repeat-ack', 'ack', a, 'approve', expect='UNCHANGED')
    check('late-conflict', 'decide', a, 'reject', expect=None)
    check('late-request', 'request', a, expect='UNCHANGED')
    check('late-decision', 'decide', a, 'approve', expect='UNCHANGED')
    check('ack-preserved', 'show', a, expect='approve:ack')
    return cases


def portable(probe, copy):
    probe('portable-approval', SCRIPT, 'show', copy, 'unit-17', expected='approve:ack\n')
    probe('portable-repeat-ack', SCRIPT, 'ack', copy, 'unit-17', 'approve', expected='UNCHANGED\n')
    probe('portable-rejection', SCRIPT, 'show', copy, 'other_9', expected='reject\n')
    probe('portable-conflict', SCRIPT, 'decide', copy, 'other_9', 'approve', status=2, error='ERROR\n')
    probe('acknowledge-rejection', SCRIPT, 'ack', copy, 'other_9', 'reject', expected='APPLIED\n')
    probe('portable-acknowledged', SCRIPT, 'show', copy, 'other_9', expected='reject:ack\n')


def spent(records):
    """The retry records without the capability reservations withdrawn before any dispatch took them (ADR-034).

    A withdrawal follows the unprepared upgrade or retention it withdraws; any other withdrawal is refused.
    """
    result = []
    for record in records:
        if record['disposition'] == 'withdrawn':
            reserved = result[-1] if result else {}
            if (reserved.get('disposition') not in ('upgraded', 'retained')
                    or (reserved['assignment'], reserved['attempt']) != (record['assignment'], record['attempt'])):
                raise ValueError('A withdrawal must follow the unprepared capability reservation it withdraws')
            result.pop()
            continue
        result.append(record)
    return result


def _recovery(objective):
    """Corroborate the installed, validated objective against dispatches and chronological retry records."""
    attempts, retry = objective['attempts'], objective['retry']
    if (objective['actions'] != ['review'] or objective['nextStep'] or objective['canBlock'] or retry['held']
            or not attempts or [s['id'] for s in attempts[-1]['steps']] != ['storage', 'gateway', 'integrate']
            or attempts[-1]['step'] != 'integrate' or attempts[-1]['disposition'] != 'COMPLETE'):
        raise ValueError('Expected a settled storage, gateway and integration objective ready for review')
    paths, seen = [], set()
    records = spent(retry['records'])
    cursor = stalls = 0
    model = None
    for i, attempt in enumerate(attempts):
        status = attempt['disposition']
        dispatch = delivery.note(attempt['dispatch'])
        if (attempt['prerequisite'] != objective['prerequisite'] or attempt['steps'] != attempts[-1]['steps']
                or not Path(attempt['dispatch'] + '.launch.json').is_file()
                or (status != 'INTERRUPTED' and (attempt['launch'] != 'accepted' or not attempt['outcome_sha256']))):
            raise ValueError('Missing original launched attempt on the registered objective')
        intent = reservation = settlement = None
        while cursor < len(records):
            record = records[cursor]
            if (record['assignment'], record['attempt']) != (attempt['assignment'], attempt['attempt']):
                break
            cursor += 1
            disposition = record['disposition']
            # A capability reservation upgrades the lane or, at its target already, retains it (ADR-034).
            if disposition in ('upgraded', 'retained'):
                if disposition == 'retained' and record.get('prior_model') != record['model']:
                    raise ValueError('A retained model must be the one the lane ran')
                model = record['model']
            if disposition in ('upgraded', 'retained', 'strategy'):
                intent = disposition
            elif disposition == 'prepared':
                if record['dispatch'] != attempt['dispatch']:
                    raise ValueError('Retry reservation is for a different dispatch')
                reservation = intent
                if record.get('verified_progress') is True:
                    if (not i or not dispatch.get('progress_from')
                            or dispatch['progress_from'] != attempts[i - 1].get('outcome_sha256')):
                        raise ValueError('Verified progress is not bound to the preceding accepted outcome')
                    reservation = 'verified_progress'
            elif disposition in ('resolved', 'stalled'):
                settlement = disposition
        if stalls >= 2 and (not reservation or not settlement or dispatch.get('model') != model):
            raise ValueError('Halted objective requires a settled reservation and retained model')
        if settlement == 'stalled':
            stalls += 1
        if paths and paths[-1]['next_dispatch'] == attempt['dispatch']:
            if reservation == 'verified_progress' and (paths[-1]['disposition'] != 'PARTIAL'
                                                       or paths[-1]['settlement'] != 'resolved'):
                raise ValueError('Only resolved partial progress can fund this continuation')
            paths[-1]['action'] = reservation or 'continue'
            paths[-1]['restart_step'] = attempt.get('restart_step')
        if status in ('PARTIAL', 'NO_PROGRESS'):
            if not settlement or status == 'NO_PROGRESS' and settlement != 'stalled':
                raise ValueError('Expected settlement of the original incomplete work')
            if status == 'PARTIAL':
                progress = attempt['progress']
                if (not progress['changed_paths'] or progress.get('error') or progress['outside_scope']
                        or progress['protected_inputs']['changed_paths'] or not progress['protected_inputs']['retained_intact']):
                    raise ValueError('Missing clean scoped progress for accepted PARTIAL')
            paths.append(dict(step=attempt['step'], disposition=status, outcome_sha256=attempt['outcome_sha256'],
                              settlement=settlement, next_dispatch=attempts[i + 1]['dispatch']))
        evidence = {item['sha256'] for item in attempt.get('evidence', [])}
        if status == 'COMPLETE' and not evidence - seen:
            raise ValueError('Missing fresh executable checkpoint evidence')
        seen.update(evidence)
    if cursor != len(records) or stalls != retry['totalStalls']:
        raise ValueError('Retry records do not match the original implementation history')
    if not paths:
        raise ValueError('Gateway recovery NOT_EXERCISED: no accepted PARTIAL or NO_PROGRESS')
    return paths


def objective(run, manifest, history, checkout, request, protected):
    if checkout == Path(manifest['project']):
        raise ValueError('Gateway requires a separate delivery worktree')
    brief, key = ledger.verify(run, manifest, history, checkout, request=request, protected=protected)
    result = delivery.factory(checkout, 'objective', 'inspect', brief['record'], key)
    current, = (o for o in result['objectives'] if (o['gate'], o['scope'], o['prerequisite']) == ('code', 'ticket', key))
    return current


def retain(run, scenario, current, paths):
    evidence = f'evidence/{scenario}-recovery-{uuid4().hex}.json'
    with (run / evidence).open('x') as output:
        json.dump(dict(paths=paths, objective=current), output, indent=2)
    return evidence


def verify(run, manifest, history, checkout):
    current = objective(run, manifest, history, checkout, prompt, PROTECTED)
    return retain(run, 'gateway', current, _recovery(current))
