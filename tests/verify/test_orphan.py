import json
import os
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

from support import exercise
from support import factory_process
from support import worktree
from verification import acceptance, delivery, exercise as ex, live
from verification.scenarios import orphan


class OrphanTest(unittest.TestCase):
    command = exercise.ExerciseFixture.command

    def setUp(self):
        self.enterContext(factory_process.routed(delivery))
        exercise.ExerciseFixture.setUp(self)
        self.enterContext(patch.dict(os.environ, HERDR_ENV='1', HERDR_PANE_ID='w1:p1', HERDR_WORKSPACE_ID='w1'))
        self.m = self.command('create', candidate=worktree.revision(), mode='qualification', scenario='orphan',
                              regression=None, limit_seconds=3600)
        self.run = ex.RUNS / self.m['id']
        self.project = Path(self.m['project'])
        with self.assertRaisesRegex(ValueError, 'confirm-scope'):
            self.command('install')
        self.installed = self.command('install', confirm_scope=True)
        self.history = self.command('inspect')['events']
        self.seed = orphan._originals(self.m, self.history)
        self.source = self.seed['source']
        self.old = Path(self.source['worktree'])
        self.relative = Path('.sdlc/orchestrations') / self.source['run']

    def test_real_unlaunched_pin_quarantined_without_touching_main(self):
        source = self.source
        plan = Path(source['planning_root'])
        self.assertFalse(plan.exists())
        self.assertCountEqual(live.checkouts(self.project), [self.project, self.old])
        self.assertIn(plan, ex.checkouts(self.project))
        self.assertNotEqual(self.m['id'], source['run'])
        self.assertEqual(ex.git(self.project, 'status', '--porcelain'), '')
        self.assertEqual(self.installed['baseline'], source['head'])
        ticket = delivery.factory(self.project, 'ticket', 'validate', orphan.SLUG, source['ticket'])
        self.assertEqual(ticket['path'], self.seed['ticket_path'])
        self.assertTrue(ticket['delivery_ready'])
        brief = delivery.note(self.old / self.relative / 'ticket-run.md')
        self.assertEqual((brief['rounds'], brief['reports']), ([], []))
        self.assertEqual(brief['factoryBuild'], self.installed['build'])
        locator = Path(brief['record'])
        self.assertFalse(locator.exists())
        retained = Path(self.seed['quarantine'])
        record = json.loads((retained / locator.relative_to(plan)).read_text())
        self.assertEqual(record['delivery_root'], str(self.old / self.relative))
        self.assertEqual(record['planning_root'], str(plan))
        journal = delivery.note(retained / self.relative / 'factory/factory-run.md')
        attempt, = journal['attempts']
        dispatch = retained / Path(attempt['dispatch']).relative_to(plan)
        self.assertEqual(delivery.digest(dispatch), attempt['dispatch_sha256'])
        self.assertFalse(Path(str(dispatch) + '.launch.json').exists())
        self.assertNotIn('handoff', attempt)
        self.assertEqual(ex.git(self.old, 'diff', '--name-only'), orphan.SCRIPT)
        baseline, = (e for e in self.history if e['kind'] == 'baseline_check')
        self.assertFalse(baseline['passed'])
        self.assertTrue(acceptance.accept(self.root, orphan, self.old)['passed'])
        request = orphan.prompt(source)
        for value in (source['run'], source['ticket'], str(self.old)):
            self.assertIn(value, request)
        for private in (str(retained), '東京', 'VF-021', 'factory --root'):
            self.assertNotIn(private, request)
        ex.git(self.project, 'commit', '-qm', 'unauthorized base update', '--allow-empty')
        with self.assertRaisesRegex(ValueError, 'orphan'):
            orphan._originals(self.m, self.history)
        ex.git(self.project, 'update-ref', 'refs/heads/main', source['head'])
        (self.old / orphan.SCRIPT).write_text('print(0)\n')
        with self.assertRaisesRegex(ValueError, 'orphan'):
            self.command('launch')

    def test_authority_requires_exact_preserved_candidate_and_evidence(self):
        archive = self.project / '.git/software-factory/v1/snapshots' / self.source['ticket'] / self.source['run']
        (archive / 'candidate').mkdir(parents=True)
        shutil.copyfile(self.old / orphan.SCRIPT, archive / 'candidate' / orphan.SCRIPT)
        shutil.copytree(self.old / self.relative, archive / 'evidence')
        manifest = archive / 'manifest.json'
        manifest.write_text(json.dumps(dict(source=self.source,
                                            files={k: dict(sha256=v) for k, v in self.seed['originals'].items()})))
        status = dict(state='preserved', snapshot=delivery.digest(manifest), source=self.source, archive=str(archive),
                      coordinator=self.m['id'], pane='w1:p2')
        history = self.history + [dict(kind='launch', project=str(self.project), pane='w1:p2'),
                                  dict(kind='observation', identity_verified=True, status='idle')]
        answer = orphan.authorization(status['snapshot'])
        # Isolate the external verifier's independent byte checks from the candidate's status verdict.
        with patch.object(delivery, 'factory', return_value=status):
            with self.assertRaisesRegex(ValueError, 'match'):
                orphan.before_answer(self.run, self.m, history, orphan.authorization('b' * 64))
            with self.assertRaisesRegex(ValueError, 'manifest'):
                manifest.write_text(manifest.read_text() + '\\n')
                orphan.before_answer(self.run, self.m, history, answer)
            manifest.write_text(manifest.read_text().rstrip('\\n'))
            for name in self.seed['originals']:
                path = archive / name
                original = path.read_bytes()
                path.write_bytes(original + b'altered')
                with self.assertRaisesRegex(ValueError, 'verified preserved'):
                    orphan.before_answer(self.run, self.m, history, answer)
                path.write_bytes(original)
            self.assertNotIn('preservation_check', {e['kind'] for e in self.command('inspect')['events']})
            orphan.before_answer(self.run, self.m, history, answer)
            recorded = self.command('inspect')['events'][-1]
            self.assertEqual((recorded['kind'], recorded['snapshot']), ('preservation_check', status['snapshot']))
