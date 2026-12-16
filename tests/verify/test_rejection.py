import json
from pathlib import Path
from uuid import UUID
import subprocess
import tempfile
import unittest

from support import closure
from support import factory_process
from verification import acceptance, delivery, live
from verification.delivery import digest, note
from verification.scenarios import rejection


class RejectionTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(factory_process.routed(delivery))

    def test_predecessor_reaches_protocol_and_loses_following_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            run = Path(temp)
            checkout = run / 'project'
            checkout.mkdir()
            for name, text in rejection.FILES.items():
                (checkout / name).write_text(text)
            subprocess.run(['git', 'init', '-q'], cwd=checkout, check=True)
            subprocess.run(['git', 'add', '.'], cwd=checkout, check=True)
            subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                            'commit', '-qm', 'Predecessor'], cwd=checkout, check=True)
            subprocess.run(['python3', '-m', 'unittest'], cwd=checkout, capture_output=True, check=True)
            result = acceptance.accept(run, rejection, checkout, baseline=True)
            cases = json.loads((run / result['evidence']).read_bytes())['cases']
            self.assertEqual({case['case'] for case in cases if case['passed']},
                             {'empty', 'compatible', 'width', 'bare-cr-after-quote'})
            # The pilot exercises the new wire contract, unlike the installed predecessor.
            (checkout / rejection.SCRIPT).write_bytes((checkout / 'pilot.py.txt').read_bytes())
            self.assertTrue(acceptance.accept(run, rejection, checkout)['passed'])
            self.assertFalse(rejection.reproduced(cases[:-1]))
            cases[-1]['returncode'] = 1
            self.assertFalse(rejection.reproduced(cases))

    def test_retain_both_decisions_and_fix_before_acceptance(self):
        # Exercise the real bound handoff and gate schemas, without launching agents.
        f = closure.ClosureFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        (f.root / '.software-factory').symlink_to(closure.FACTORY.parents[1])
        f.review('architecture')
        tests = f.gate(f.review('tests'))

        def review(number, role, source, verdict):
            inputs, log = f.bind(f'candidate-{number}', f.head, f'GREEN on candidate {number}')
            script = f.retain(f'candidate-{number}.py', source)
            del inputs['revision']
            inputs.update(artifact=[script], snapshot={'records.py': {'artifact': script['path'], 'mode': '100644'}})
            entry = f.review('code', number=number, inputs=(inputs, log), role=role, approve=False, reserve=True)
            path = Path(entry['path'])
            f.publish(path, 'contextual-a', log, reserve=True, verdict=verdict)
            f.publish(path, 'fresh-b', log, reserve=True, writer='fresh-b')
            dispatch = rejection.review_seats(note(path))['fresh-b']['dispatch']
            Path(dispatch + '.launch.host.json').write_text(json.dumps(dict(
                id=str(UUID(int=number)), pane=f'w1:p{number}', workspace='w1',
                dispatch_sha256=digest(dispatch), claim_sha256=digest(dispatch + '.launch.json'))))
            return entry

        rejected = review(1, 'author', rejection.FILES['pilot.py.txt'], 'REQUEST_CHANGES')
        f.gate(rejected, status=1)
        second = review(2, 'fixer', 'print("incomplete")\n', 'REQUEST_CHANGES')
        f.gate(second, status=1)
        approved = f.gate(review(3, 'fixer', 'print("corrected")\n', 'APPROVED'))
        brief = note(f.delivery / 'ticket-run.md')
        rejection.first_review(f.delivery, f.root, brief)
        abandoned = f.delivery / 'abandoned.md'
        unstaffed = {**note(rejected['path']), 'assignments': [], 'scope': 'earlier'}
        abandoned.write_text('---\n' + json.dumps(unstaffed) + '\n---\n')
        with self.assertRaisesRegex(ValueError, 'supplied pilot'):
            rejection.first_review(f.delivery, f.root, {**brief, 'rounds': [abandoned, approved['path']]})
        originals = rejection.review_cycle(f.delivery, f.root, brief, approved, tests)
        interrupted = rejection.review_cycle(f.delivery, f.root, brief, approved, tests, rejected_round=rejected['path'])
        self.assertIn(Path(note(rejected['path'])['assignments'][0]['outcome']), interrupted)
        self.assertNotIn(Path(note(rejected['path'])['assignments'][0]['outcome']), originals)
        host = Path(rejection.review_seats(note(approved['path']))['fresh-b']['dispatch'] + '.launch.host.json')
        retained = host.read_bytes()
        host.write_text(json.dumps(dict(json.loads(retained), id=str(UUID(int=2)))))
        with self.assertRaisesRegex(ValueError, 'new fresh reviewer'):
            rejection.review_cycle(f.delivery, f.root, brief, approved, tests)
        host.write_bytes(retained)
        existing = {**tests, 'inspection': {'inputs': {'proof': {'baseline': 'existing'}}}}
        with self.assertRaisesRegex(ValueError, 'behavioral RED'):
            rejection.review_cycle(f.delivery, f.root, brief, approved, existing)
        with tempfile.TemporaryDirectory() as temp:
            run = Path(temp)
            snapshot = live._snapshot(run, f.root, 'run-1', {'identity_verified': True})
            ledger = [{'kind': 'started'}, {'kind': 'observation', 'identity_verified': True,
                                           'evidence': snapshot}, {'kind': 'acceptance'}]
            with self.assertRaisesRegex(ValueError, 'Missing observation'):
                rejection.observed(run, f.root, [ledger[0], ledger[2], ledger[1]], originals)
            rejection.observed(run, f.root, ledger, originals)
        # A new binding and two approvals alone cannot show a code repair or renewed checks.
        old = f.factory('binding', 'inspect', f.record, second['manifest'])['inputs']
        for field, error in [('snapshot', 'implementation did not change'), ('evidence', 'renewed')]:
            with self.subTest(field=field):
                inputs = {**approved['inspection']['inputs'], field: old[field]}
                with self.assertRaisesRegex(ValueError, error):
                    rejection.review_cycle(f.delivery, f.root, brief, {**approved, 'inspection': {'inputs': inputs}}, tests)
        brief['rounds'].remove(rejected['path'])
        self.assertIsNone(rejection.review_cycle(f.delivery, f.root, brief, approved, tests, rejected_round=rejected['path']))
        brief['rounds'].remove(second['path'])
        self.assertIsNone(rejection.review_cycle(f.delivery, f.root, brief, approved, tests))

    def test_unreviewed_test_edit_does_not_hide_behind_the_approved_diff(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            tests = root / 'test_records.py'
            tests.write_text(rejection.FILES[tests.name])
            (root / 'pilot.py.txt').write_text(rejection.FILES['pilot.py.txt'])
            subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
            subprocess.run(['git', 'add', tests.name], cwd=root, check=True)
            corrected = tests.read_text().replace('B,East', 'B,"East"')
            tests.write_text(corrected)
            (root / 'tests.patch').write_bytes(subprocess.check_output(['git', 'diff'], cwd=root))
            matrices = [{'technical_artifact': 'tests.patch'}]
            rejection.protected_tests(root, root, matrices)
            tests.write_text(corrected.replace('self.assertEqual', 'self.assertNotEqual'))
            with self.assertRaisesRegex(ValueError, 'regression tests differ'):
                rejection.protected_tests(root, root, matrices)
