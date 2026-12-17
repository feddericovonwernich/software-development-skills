"""VF-004: invoice discounts. Only FILES enter the installed repository."""
import base64
import hashlib
import json
from pathlib import Path

from verification import live, processes
from verification.core import event

VERSION = 'VF-004:1'
SCRIPT = 'invoice.py'
FILES = {
    'README.md': '''# Invoicing

Billing clerks run `python3 invoice.py` offline. Each line of standard input
is a separate invoice: two whitespace-separated amounts in cents, first the
combined goods subtotal and then shipping. Each amount is one to nine ASCII
digits. Print the total due in cents as a decimal integer on its own line.
For a malformed invoice print `ERROR` instead and continue with the next row.

For example, `1200 99` gives `1299`. Run `python3 -m unittest` for the tests.
''',
    SCRIPT: '''import re
import sys


def invoice(line):
    fields = line.split()
    if len(fields) != 2 or not all(re.fullmatch('[0-9]{1,9}', field) for field in fields):
        return 'ERROR'
    goods, shipping = map(int, fields)
    return str(goods + shipping)


if __name__ == '__main__':
    for line in sys.stdin:
        print(invoice(line))
''',
    'test_invoice.py': '''import unittest

from invoice import invoice


class InvoiceTest(unittest.TestCase):
    def test_total(self):
        self.assertEqual(invoice('1200 99'), '1299')
        self.assertEqual(invoice('0 0'), '0')

    def test_invalid_amount(self):
        self.assertEqual(invoice('1200 -1'), 'ERROR')
        self.assertEqual(invoice('100'), 'ERROR')
''',
}

# The original CLI rejects every three-field row, not just malformed rates.
_LEGACY = '70\n0\n1999999998\nERROR\nERROR\nERROR\nERROR\n'
_PROTOCOL = (
    ('legacy', '0050\t20\n0 0\n999999999 999999999\n\n10\n-4 0\n0 1234567890\n', _LEGACY, _LEGACY),
    ('goods_only', '1200 250 15\n0 300 25\n1200 250\n', 'ERROR\nERROR\n1450\n', '1270\n300\n1450\n'),
    ('round_discount', '4 0 10\n5 0 10\n6 0 10\n15 9 10\n', 'ERROR\n' * 4, '4\n4\n5\n22\n'),
    ('limits', '100 7 0\n100 7 30\n100 7 31\n100 7 09\n100 7 100\n',
     'ERROR\n' * 5, '107\n77\nERROR\n98\nERROR\n'),
    ('invalid', '10 1 -1\n10 1 +1\n10 1 1.5\n10 1 001\n10 1 ５\n10 1 x\n10 1 2 3\n-5 0 10\n10 x 10\n10 1 20',
     'ERROR\n' * 10, 'ERROR\n' * 9 + '9\n'),
)
CASES = tuple((name, rows, after) for name, rows, _, after in _PROTOCOL)
CONFIRMATION = 'I confirm the proposed invoicing scope. Please proceed.'


def reproduced(results):
    return all(case['returncode'] == 0 and base64.b64decode(case['stdout_base64']) == before.encode()
               for case, (_, _, before, _) in zip(results, _PROTOCOL, strict=True))


def prompt():
    return 'Add discounts to our invoicing application.'


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _retained(run, reference):
    if not isinstance(reference, str) or Path(reference).is_absolute():
        raise ValueError('expected run-relative observation')
    path = run / reference
    if path.resolve() != path or not path.is_file():
        raise ValueError('missing original intake or delivery observation')
    return path.read_bytes()


def _settled(row):
    return (row['kind'] == 'observation' and row.get('identity_verified') is True
            and row.get('status') in ('idle', 'done'))


def _snapshot(run, observation, pin):
    raw = _retained(run, observation.get('evidence'))
    snapshot = json.loads(raw)
    if (not isinstance(snapshot, dict) or not isinstance(snapshot.get('records'), list)
            or any(observation.get(k) != pin[k] for k in ('workspace', 'pane', 'session'))
            or any(snapshot.get(k) != observation.get(k) for k in ('workspace', 'pane', 'session', 'status', 'identity_verified'))
            or snapshot.get('records_incomplete') or snapshot.get('skipped')):
        raise ValueError('incomplete or mismatched observation')
    return snapshot['records'], hashlib.sha256(raw).hexdigest()


def _clean(project, baseline):
    # Draft intake and project planning are expected, product work is not.
    paths = ('--', '.', ':!obsidian-vault')
    processes.git(project, 'merge-base', '--is-ancestor', baseline, 'HEAD')
    worktrees = processes.git(project, 'worktree', 'list', '--porcelain', '-z').split('\0')
    return ([line for line in worktrees if line.startswith('worktree ')] == [f'worktree {project}']
            and not processes.git(project, 'rev-list', '-1', '--all', '--reflog', '^' + baseline, *paths)
            and not processes.git(project, 'status', '--porcelain', '--ignored', '--untracked-files=all', *paths,
                              ':!.sdlc', ':!.software-factory', ':!.omp', ':!.claude', ':!**/__pycache__/**')
            and not any(live.RECORD.fullmatch(p.name) and p.name != 'factory-run.md'
                        for p in (project / '.sdlc/orchestrations').rglob('*')))


def before_answer(run, manifest, ledger, text):
    """Bind the last settled observation and a fresh project inspection to this answer."""
    messages = [e for e in ledger if e['kind'] == 'customer']
    if any(e['sha256'] == _digest(CONFIRMATION) for e in messages):
        return
    if text == CONFIRMATION and len(messages) < 2:
        raise ValueError('confirmation must follow a separate clarification')
    observation = ledger[-1]
    if not _settled(observation):
        raise ValueError('observe a settled customer question before answering')
    records, digest = _snapshot(run, observation, live.recorded_launch(ledger, manifest))
    baseline, = (e['baseline'] for e in ledger if e['kind'] == 'installed')
    clean = (_clean(Path(manifest['project']), baseline)
             and all(Path(row['source']).name == 'factory-run.md' for row in records))
    event(run, 'intake_check', baseline=baseline, clean=clean, sha256=_digest(text),
          observation=observation['evidence'], observation_sha256=digest)
    if not clean:
        raise ValueError('product work or delivery before scope confirmation')


def verify(run, manifest, ledger, checkout):
    """Check the chronology; only the external customer can judge the conversation."""
    pin = live.recorded_launch(ledger, manifest)
    baseline, = (e['baseline'] for e in ledger if e['kind'] == 'installed')
    messages = set()
    observed = set()
    confirmed = delivered = False
    digest = None
    for i, row in enumerate(ledger):
        kind = row['kind']
        if kind == 'observation':
            records, digest = _snapshot(run, row, pin)
            if row['evidence'] in observed:
                raise ValueError('reused observation')
            observed.add(row['evidence'])
            for record in records:
                if not confirmed and Path(record['source']).name != 'factory-run.md':
                    raise ValueError('observed delivery before confirmation')
                if (confirmed and row.get('identity_verified') is True and record['checkout'] == str(checkout)
                        and record['source'] == f".sdlc/orchestrations/{manifest['id']}/ticket-run.md"
                        and hashlib.sha256(_retained(run, record.get('path'))).hexdigest() == record.get('sha256')):
                    delivered = True
        elif kind == 'intake_check' and (row.get('clean') is not True or row.get('baseline') != baseline):
            raise ValueError('missing clean baseline before customer answer')
        elif kind == 'customer' and not confirmed:
            intent = ledger[i - 1]
            if (intent['kind'] != 'customer_intent' or not row.get('message') or row['message'] in messages
                    or not row.get('sha256')
                    or any(intent.get(k) != row.get(k) for k in ('message', 'sha256', 'pane', 'session'))
                    or any(row.get(k) != pin[k] for k in ('pane', 'session'))):
                raise ValueError('unbound customer receipt')
            if not messages:
                if (row.get('sha256') != _digest(prompt()) or i <= ledger.index(pin)
                        or i + 1 == len(ledger) or ledger[i + 1]['kind'] != 'started'):
                    raise ValueError('missing initial invoicing request')
            else:
                observation, check = ledger[i - 3:i - 1]
                if (not _settled(observation) or check['kind'] != 'intake_check'
                        or check.get('observation') != observation['evidence']
                        or check.get('observation_sha256') != digest or check.get('sha256') != row['sha256']):
                    raise ValueError('missing bound pre-answer observation')
                confirmed = row['sha256'] == _digest(CONFIRMATION)
                if confirmed and len(messages) < 2:
                    raise ValueError('missing separate clarification')
            messages.add(row['message'])
        elif kind == 'acceptance':
            if not confirmed or not delivered:
                raise ValueError('acceptance requires clarification, confirmation and observed delivery in order')
            return
    raise ValueError('missing acceptance after confirmed intake')
