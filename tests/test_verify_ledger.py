import hashlib
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml

from verification import acceptance, ledger, wordcount
from verification.core import event, events


# A real SQLite implementation for exercising the verifier without running the factory.
CANDIDATE = ledger.FILES[ledger.SCRIPT].split("if __name__ == '__main__':")[0] + '''import sqlite3
from pathlib import Path


def durable(args):
    try:
        if args[:1] == ['import'] and len(args) == 3:
            with sqlite3.connect(args[1]) as db:
                db.execute('CREATE TABLE IF NOT EXISTS events(id PRIMARY KEY, account, amount)')
                added = 0
                for key, account, amount in rows(args[2]):
                    old = db.execute('SELECT account, amount FROM events WHERE id=?', (key,)).fetchone()
                    if old is None:
                        db.execute('INSERT INTO events VALUES (?, ?, ?)', (key, account, amount))
                        added += 1
                    elif old != (account, amount):
                        raise ValueError('conflict')
            print(json.dumps({'added': added}))
        elif args[:1] == ['balances'] and len(args) == 2:
            with sqlite3.connect(Path(args[1]).as_uri() + '?mode=ro', uri=True) as db:
                print(json.dumps(dict(db.execute('SELECT account, sum(amount) FROM events GROUP BY account'))))
        else:
            return main(args)
        return 0
    except (sqlite3.Error, ValueError, OSError, csv.Error):
        print('ERROR', file=sys.stderr)
        return 2


sys.exit(durable(sys.argv[1:]))
'''


class LedgerReplayTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run = self.root / 'run'
        self.run.mkdir()
        self.checkout = self.root / 'checkout'
        self.checkout.mkdir()
        self.files = ledger.FILES.copy()
        self.revision = 'a' * 40

    def git(self, checkout, *args):
        match args:
            case ('rev-parse', '--show-toplevel'):
                return str(checkout).encode() + b'\n'
            case ('rev-parse', '--verify', 'HEAD^{commit}'):
                return self.revision.encode() + b'\n'
            case ('status', *_) | ('log', *_) | ('merge-base', *_):
                return b''
            case ('archive', '-o', path, _):
                with TemporaryDirectory(dir=self.root) as tmp, tarfile.open(path, 'w') as archive:
                    for name, content in self.files.items():
                        file = Path(tmp) / name
                        file.write_text(content)
                        archive.add(file, arcname=name)
                return b''
        self.fail(f'unexpected Git read: {args}')

    def installed(self):
        result = self.accept(baseline=True)
        event(self.run, 'installed', baseline=self.revision, build='test')
        self.revision = 'b' * 40
        return result

    def accept(self, **kwargs):
        with patch.object(ledger, '_git', side_effect=self.git):
            return acceptance.accept(self.run, ledger, self.checkout, **kwargs)

    def cases(self, result):
        return {row['case']: row for row in json.loads((self.run / result['evidence']).read_text())['cases']}

    def test_reproduces_generated_predecessor_and_replays_committed_delivery(self):
        baseline = self.installed()
        rows = self.cases(baseline)
        self.assertEqual(rows['predecessor-import-unavailable']['stderr'], 'UNSUPPORTED\n')
        self.assertTrue(rows['original-protected-suite']['passed'])
        self.files[ledger.SCRIPT] = CANDIDATE
        result = self.accept()
        self.assertTrue(result['passed'], self.cases(result))
        self.assertTrue(self.cases(result)['portable-durable-balances']['passed'])
        self.assertEqual(events(self.run)[-1]['revision'], self.revision)
        self.assertFalse(any(self.checkout.iterdir()), 'acceptance must not write to the delivery checkout')

    def test_rejects_a_product_that_commits_a_prefix_of_a_failed_import(self):
        self.installed()
        self.files[ledger.SCRIPT] = CANDIDATE.replace('added += 1', 'db.commit()\n                        added += 1')
        result = self.accept()
        rows = self.cases(result)
        self.assertFalse(result['passed'])
        self.assertTrue(rows['stored-conflict']['passed'], 'a matching error response is insufficient')
        self.assertFalse(rows['invalid-row-rollback']['passed'])
        self.assertFalse(rows['stored-conflict-rollback']['passed'])

    def test_generic_stdin_acceptance_still_keeps_its_original_evidence(self):
        (self.checkout / wordcount.SCRIPT).write_text('import sys\nprint(len(sys.stdin.read().split()))\n')
        with patch.object(acceptance.subprocess, 'check_output', return_value=self.revision + '\n'):
            result = acceptance.accept(self.run, wordcount, self.checkout)
        self.assertTrue(result['passed'])
        self.assertEqual(events(self.run)[-1]['revision'], self.revision)
        self.assertTrue(self.cases(result)['unicode']['passed'])

    def test_refuses_checkout_dirt_protected_case_changes_and_tampered_baseline(self):
        original = self.installed()
        with patch.object(ledger, '_git', return_value=b' M ledger.py\n'):
            with self.assertRaisesRegex(ValueError, 'clean committed checkout'):
                acceptance.accept(self.run, ledger, self.checkout)
        self.files['test_legacy.py'] = ''
        with self.assertRaisesRegex(ValueError, 'protected files differ'):
            self.accept()
        path = self.run / original['evidence']
        path.write_bytes(path.read_bytes() + b' ')
        with self.assertRaisesRegex(ValueError, 'evidence changed'):
            self.accept()


class LedgerProofTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = [{'id': 'storage', 'writes': ['store.py'], 'check': 'close then reopen SQLite'},
                     {'id': 'integrate', 'writes': ['ledger.py'], 'check': 'replay imports through CLI'}]
        self.storage, self.integration = [{'path': f'checks/{name}.log', 'sha256': hashlib.sha256(name.encode()).hexdigest()}
                                          for name in ('storage', 'integration')]

    def note(self, name, fields):
        path = self.root / name
        path.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        return str(path)

    def check_proof(self, *, order=('storage', 'integrate'), report=None, reuse=False, changed_plan=False):
        rounds, originals = [], []
        for step in order:
            final = step == 'integrate'
            evidence = self.integration if final and not reuse else self.storage
            plan = self.plan if not changed_plan or not final else [*self.plan[:1], dict(self.plan[-1], writes=['other.py'])]
            dispatch = self.note(f'{step}-dispatch.md', {'gate': 'code', 'scope': 'ticket', 'prerequisite': 'impl',
                                                        'steps': plan, 'step': step})
            outcome = self.note(f'{step}-outcome.md', {'status': 'COMPLETE', 'evidence': [evidence]})
            digest = hashlib.sha256(Path(outcome).read_bytes()).hexdigest()
            originals.append({'path': Path(outcome).name, 'sha256': digest})
            rounds.append(self.note(f'{step}-round.md', {'gate': 'code', 'scope': 'ticket', 'assignments': [
                {'role': 'author', 'dispatch': dispatch, 'outcome': outcome, 'outcome_sha256': digest}]}))
        rounds.append(str(self.root / 'review.md'))
        report = report or (self.storage if reuse else self.integration)
        ledger._steps(self.root, {'rounds': rounds}, {'rounds': [
            {'path': rounds[-1], 'gate': 'code', 'scope': 'ticket',
             'inspection': {'inputs': {'producers': originals, 'evidence': [self.storage, self.integration]}}}],
            'checks': [{'name': 'behavior', 'evidence': report['path']}]})

    def test_requires_accepted_dependency_order_and_distinct_original_integration_evidence(self):
        self.check_proof()
        for options, reason in (({'order': ('integrate', 'storage')}, 'out of dependency order'),
                                ({'order': ('storage',)}, 'Missing accepted'),
                                ({'changed_plan': True}, 'changed the implementation scope or plan'),
                                ({'report': self.storage}, 'distinct reviewed evidence'),
                                ({'reuse': True}, 'distinct reviewed evidence')):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, reason):
                self.check_proof(**options)

    def test_refuses_protected_case_write_authority(self):
        self.plan[0]['writes'] = ['test_legacy.py']
        with self.assertRaisesRegex(ValueError, 'bounded writes'):
            self.check_proof()

    def test_only_documented_scope_confirmation_is_allowed_after_settled_observation(self):
        pin = {'project': 'local', 'time': '1', 'session': 's', 'pane': 'p'}
        request = {**pin, 'time': '2', 'message': 'request', 'sha256': ledger.prompt_digest(ledger.prompt())}
        history = [dict(pin, kind='launch'), dict(request, kind='customer_intent'),
                   dict(request, kind='customer'), {'kind': 'started'},
                   {'kind': 'observation', 'identity_verified': True, 'status': 'idle'}]
        ledger.before_answer(self.root, {'project': 'local'}, history, ledger.CONFIRMATION)
        for rows, text in ((history, 'Try implementing it this way.'), (history[:-1], ledger.CONFIRMATION)):
            with self.assertRaisesRegex(ValueError, 'documented scope confirmation'):
                ledger.before_answer(self.root, {'project': 'local'}, rows, text)

    def test_assistance_intent_disqualifies_even_without_receipt(self):
        history = [{'kind': 'launch', 'project': 'local', 'time': '1', 'session': 's', 'pane': 'p'},
                   {'kind': 'intervention_intent'}]
        with self.assertRaisesRegex(ValueError, 'Assisted ledger run'):
            ledger._messages({'project': 'local'}, history)
