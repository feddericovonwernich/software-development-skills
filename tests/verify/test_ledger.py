import hashlib
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml

from verification import acceptance, processes, qualify
from verification.core import event, events
from verification.scenarios import ledger, wordcount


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
        with patch.object(processes, 'git_output', side_effect=self.git):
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
        self.assertTrue(self.cases(result)['portable-reimport-baseline']['passed'])
        self.assertEqual(events(self.run)[-1]['revision'], self.revision)
        self.assertFalse(any(self.checkout.iterdir()), 'acceptance must not write to the delivery checkout')

    def test_portability_requires_the_supplied_database_and_its_original_ids(self):
        self.installed()
        self.files[ledger.SCRIPT] = CANDIDATE.replace(
            'with sqlite3.connect(args[1]) as db:', """Path('last-db').write_text(args[1])
            with sqlite3.connect(args[1]) as db:""").replace(
            'with sqlite3.connect(Path(args[1]).as_uri()', """Path(args[1]).stat()
            with sqlite3.connect(Path(Path('last-db').read_text()).as_uri()""")
        result = self.accept()
        self.assertFalse(result['passed'])
        self.assertTrue(self.cases(result)['batch-conflict-rollback']['passed'])
        self.assertFalse(self.cases(result)['portable-durable-balances']['passed'])

        self.files[ledger.SCRIPT] = CANDIDATE.replace('old = db.execute', """index = Path(args[1] + '.index')
                    if not index.exists():
                        index.write_text(str(db.execute('SELECT count(*) FROM events').fetchone()[0]))
                    key = index.read_text() + key
                    old = db.execute""")
        result = self.accept()
        self.assertFalse(result['passed'])
        self.assertTrue(self.cases(result)['portable-durable-balances']['passed'])
        self.assertFalse(self.cases(result)['portable-reimport-baseline']['passed'])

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
        with patch.object(processes, 'git_output', return_value=b' M ledger.py\n'):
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

    def check_proof(self, *, order=('storage', 'integrate'), report=None, reuse=False, changed_plan=False,
                    correction=None, restart=None, partial=None, interrupted=None, never=False, baseline='red', child=None):
        rounds, originals = [], []
        for index, step in enumerate(order):
            final = step == 'integrate'
            evidence = self.integration if final and not reuse else self.storage
            plan = self.plan if not changed_plan or not final else [*self.plan[:1], dict(self.plan[-1], writes=['other.py'])]
            generation = 'b' if correction is not None and index >= correction else 'a'
            approved = {'path': str(self.root / f'tests-{generation}.md'), 'binding': generation * 64,
                        'verdicts': ['c' * 64, 'd' * 64]}
            fields = {'gate': 'code', 'scope': 'ticket', 'prerequisite': 'impl', 'approved_tests': approved,
                      'steps': plan, 'step': step}
            if index == restart:
                fields['restart_step'] = step
            if index == child:
                fields['milestone'] = dict(plan[-1], id='cli-only')
            if final and index != len(order) - 1:
                evidence = {'path': f'checks/{index}.log', 'sha256': hashlib.sha256(str(index).encode()).hexdigest()}
            dispatch = self.note(f'{index}-dispatch.md', fields)
            result = {'status': 'COMPLETE', 'evidence': [evidence]}
            if index == partial:
                result.update(status='BLOCKED', disposition='PARTIAL')
            outcome = self.note(f'{index}-outcome.md', result)
            digest = hashlib.sha256(Path(outcome).read_bytes()).hexdigest()
            assignment = {'role': 'fixer' if index == restart else 'author', 'dispatch': dispatch, 'outcome': outcome}
            if index == interrupted:
                Path(outcome).unlink()
                self.note(f'{index}-dispatch.md.settled.md', {'never_launched': never})
            else:
                assignment['outcome_sha256'] = digest
                if index != partial:
                    originals.append({'path': Path(outcome).name, 'sha256': digest})
            rounds.append(self.note(f'{index}-round.md', {'gate': 'code', 'scope': 'ticket', 'assignments': [assignment]}))
        rounds.append(str(self.root / 'review.md'))
        report = report or (self.storage if reuse else self.integration)
        self.note('ticket-run.md', {'rounds': rounds, 'routes': [{'predecessor': 'present'}]})
        closure = {'mode': 'full', 'revision': 'candidate', 'rounds': [
            {'gate': 'tests', 'scope': 'ticket', 'path': approved['path'], 'binding': approved['binding'],
             'inspection': {'inputs': {'baseline_revision': 'original', 'proof': {'baseline': baseline}}}},
            {'path': rounds[-1], 'gate': 'code', 'scope': 'ticket',
             'inspection': {'inputs': {'baseline_revision': 'original', 'producers': originals,
                                       'evidence': [self.storage, self.integration]}}}],
            'checks': [{'name': 'behavior', 'evidence': report['path']}]}
        history = [{'kind': 'launch'}, {'kind': 'customer'}, {'kind': 'started'},
                   {'kind': 'observation', 'identity_verified': True, 'status': 'idle'},
                   {'kind': 'acceptance', 'revision': 'candidate'}]
        with (patch.object(qualify, 'customer_messages', return_value=[ledger.prompt_digest(ledger.prompt())]),
              patch.object(qualify, 'baseline', return_value='original'),
              patch.object(qualify, 'retained', return_value={'original': 'original'}),
              patch.object(qualify, 'clean_head', return_value='candidate'),
              patch.object(processes, 'git_output', return_value=b''),
              patch.object(ledger.delivery, 'current', return_value=(self.root, closure))):
            ledger.verify(self.root, {}, history, self.root)

    def test_reviewed_snapshot_must_match_exported_commit(self):
        inputs = {'baseline_revision': 'base', 'revision': 'snapshot',
                  'snapshot': {'ledger.py': {'mode': '100644', 'artifact': 'saved'}},
                  'artifact': [{'path': 'saved', 'sha256': hashlib.sha256(b'reviewed').hexdigest()}]}
        for paths, content, error in ((b'ledger.py\0', b'reviewed', None),
                                      (b'ledger.py\0extra\0', b'reviewed', 'Unreviewed'),
                                      (b'ledger.py\0', b'different', 'differs from approved')):
            with self.subTest(paths=paths, content=content), patch.object(
                    processes, 'git_output', side_effect=[paths, b'100644 blob oid\tledger.py\0', content]):
                if error:
                    with self.assertRaisesRegex(ValueError, error):
                        qualify.reviewed_commit(self.root, 'commit', 'snapshot', inputs, {})
                else:
                    qualify.reviewed_commit(self.root, 'commit', 'snapshot', inputs, {})

    def test_head_form_snapshot_excludes_only_regular_closure_log(self):
        inputs = {'baseline_revision': 'base', 'revision': 'snapshot', 'snapshot': {}, 'artifact': []}
        with patch.object(processes, 'git_output', side_effect=[b'DEVELOPMENT-LOG.md\0', b'100644 blob oid\tDEVELOPMENT-LOG.md']):
            qualify.reviewed_commit(self.root, 'commit', 'commit', inputs, {})
        for reads in ([b'extra.py\0', b'100644 blob oid\textra.py'],
                      [b'DEVELOPMENT-LOG.md\0', b'120000 blob oid\tDEVELOPMENT-LOG.md']):
            with patch.object(processes, 'git_output', side_effect=reads), self.assertRaisesRegex(ValueError, 'Unreviewed'):
                qualify.reviewed_commit(self.root, 'commit', 'commit', inputs, {})

    def test_separate_documentation_gate_must_bind_the_committed_bytes(self):
        inputs = {'baseline_revision': 'base', 'revision': 'snapshot', 'snapshot': {}, 'artifact': []}
        docs = {'snapshot': {'docs/guide.md': {'artifact': 'guide', 'mode': '100644'}},
                'artifact': [{'path': 'guide', 'sha256': hashlib.sha256(b'approved').hexdigest()}]}
        for content in (b'approved', b'drift'):
            with patch.object(processes, 'git_output', side_effect=[b'docs/guide.md\0', b'100644 blob oid', content]):
                if content == b'approved':
                    qualify.reviewed_commit(self.root, 'commit', 'snapshot', inputs, {}, [docs])
                else:
                    with self.assertRaisesRegex(ValueError, 'differs from approved'):
                        qualify.reviewed_commit(self.root, 'commit', 'snapshot', inputs, {}, [docs])

    def test_separate_test_source_must_match_both_approvals(self):
        artifact = {'path': 'tests/evidence/test_cli.py', 'sha256': hashlib.sha256(b'approved').hexdigest()}
        inputs = {'baseline_revision': 'base', 'revision': 'snapshot', 'snapshot': {}, 'artifact': [artifact]}
        for source, tests in ((b'approved', [artifact]), (b'drift', [artifact]), (b'approved', [])):
            with patch.object(processes, 'git_output', side_effect=[b'tests/test_cli.py\0', b'100644 blob oid', source]):
                if source == b'approved' and tests:
                    qualify.reviewed_commit(self.root, 'commit', 'snapshot', inputs, {'artifact': tests})
                else:
                    with self.assertRaisesRegex(ValueError, 'Unreviewed'):
                        qualify.reviewed_commit(self.root, 'commit', 'snapshot', inputs, {'artifact': tests})

    def test_shared_patch_must_reconstruct_exact_committed_test(self):
        patch = self.root / 'test.patch'
        patch.write_text('diff --git a/test_cli.py b/test_cli.py\nnew file mode 100644\n'
                         '--- /dev/null\n+++ b/test_cli.py\n@@ -0,0 +1 @@\n+assert True\n')
        inputs = {'technical_artifact': patch.name,
                  'artifact': [{'path': patch.name, 'sha256': ledger.delivery.digest(patch)}]}
        digest = hashlib.sha256(b'assert True\n').hexdigest()
        self.assertTrue(qualify._approved_patch(self.root, 'test_cli.py', digest, inputs, inputs))
        self.assertFalse(qualify._approved_patch(self.root, 'other.py', digest, inputs, inputs))
        self.assertFalse(qualify._approved_patch(self.root, 'test_cli.py', '0' * 64, inputs, inputs))
        self.assertFalse(qualify._approved_patch(self.root, 'test_cli.py', digest, dict(inputs, artifact=[]), inputs))

    def test_report_requires_candidate_test_red_not_just_existing_baseline(self):
        self.check_proof(baseline='red')
        with self.assertRaisesRegex(ValueError, 'behavioral RED'):
            self.check_proof(baseline='existing')

    def test_corrected_approval_and_partial_restart_each_require_fresh_integration(self):
        first = ('storage', 'integrate')
        for options, recovery in (({'correction': 2}, ('storage', 'integrate')),
                                  ({'restart': 2, 'interrupted': 2}, ('storage', 'storage', 'integrate')),
                                  ({'restart': 2, 'partial': 2}, ('storage', 'storage', 'integrate'))):
            with self.subTest(options=options):
                self.check_proof(order=first + recovery, **options)
                with self.assertRaisesRegex(ValueError, 'Missing accepted'):
                    self.check_proof(order=first + recovery[:-1], **options)
                with self.assertRaisesRegex(ValueError, 'out of dependency order'):
                    self.check_proof(order=first + recovery[1:], **options)

    def test_unlaunched_restart_does_not_rewind_storage(self):
        with self.assertRaisesRegex(ValueError, 'out of dependency order'):
            self.check_proof(order=('storage', 'integrate', 'storage', 'storage', 'integrate'),
                             restart=2, interrupted=2, never=True)

    def test_requires_accepted_dependency_order_and_distinct_original_integration_evidence(self):
        self.check_proof()
        for options, reason in (({'order': ('integrate', 'storage')}, 'out of dependency order'),
                                ({'order': ('storage',)}, 'Missing accepted'),
                                ({'changed_plan': True}, 'changed the implementation scope or plan'),
                                ({'report': self.storage}, 'distinct reviewed evidence'),
                                ({'reuse': True}, 'distinct reviewed evidence')):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, reason):
                self.check_proof(**options)

    def test_integration_child_cannot_close_the_ticket(self):
        with self.assertRaisesRegex(ValueError, 'Missing accepted integration'):
            self.check_proof(child=1)
        self.check_proof(order=('storage', 'integrate', 'integrate'), child=1)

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
        with self.assertRaisesRegex(ValueError, 'Assisted run'):
            qualify.customer_messages({'project': 'local'}, history)
