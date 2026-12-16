"""Offline predecessor construction only. These are not live qualification verdicts."""
import json
from pathlib import Path
import tempfile
import unittest

from support import factory_process
from verification import delivery
from verification.exercise import build, git
from verification.fixtures import review_fixture
from verification.scenarios import interruption, legacy, review_recovery


class ReviewFixtureTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(factory_process.routed(delivery))
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.project = Path(folder) / 'planning checkout'
        self.project.mkdir()

    def predecessor(self, unfinished):
        pin = review_fixture.create(self.project, 'review-run', unfinished)
        self.assertEqual(pin['build'], build(self.project))
        tree = Path(pin['checkout'])
        self.assertEqual(git(tree, 'rev-parse', 'HEAD'), pin['baseline'])
        self.assertEqual(git(tree, 'rev-parse', '--path-format=absolute', '--git-common-dir'), str(self.project / '.git'))
        legacy.originals(pin)
        simulation = json.loads(Path(pin['simulation']).read_bytes())
        self.assertTrue(simulation['synthetic'])
        self.assertNotEqual(simulation['boot_before'], simulation['boot_after'])
        root = tree / '.sdlc/orchestrations' / pin['run_id']
        review_recovery._boundary(pin, unfinished)
        settled, _, _ = interruption.original_settlement(root, Path(pin['settlement']), 'tests')
        review_recovery._historical_authority(root, pin, settled, unfinished)
        self.assertEqual(settled['instance']['scope'].split('/')[0], simulation['boot_before'])
        old, fresh = (delivery.note(pin[key]) for key in ('a', 'b'))
        self.assertNotEqual(old['writer'], fresh['writer'])
        self.assertNotEqual(old['approved_binding'], fresh['approved_binding'])
        self.assertEqual(fresh['approved_binding'], pin['candidate'])
        self.assertEqual(Path(pin['corrected_test']).read_bytes(), (tree / 'test_counts.py').read_bytes())
        self.assertIn('0 != 2', Path(pin['failed_integration']).read_text())
        with self.assertRaisesRegex(ValueError, 'Installed factory check failed'):
            delivery.factory(tree, 'gate', 'check', pin['round'], '--binding', pin['candidate'])
        self.assertEqual(delivery.note(pin['outcome'])['status'], 'BLOCKED')
        return pin, tree

    def test_cross_boot_released_reviewer(self):
        pin, tree = self.predecessor(False)
        attempt, = delivery.note(pin['journal'])['attempts']
        self.assertEqual(attempt['handoff']['outcome_sha256'], delivery.digest(pin['outcome']))
        self.assertEqual(delivery.note(pin['ticket_path'])['status'], 'Blocked')
        for dispatch in (pin['dispatch'], Path(pin['a']).with_name('dispatch.md')):
            self.assertEqual(delivery.factory(tree, 'execution', 'inspect', dispatch)['state'], 'released')
        settlement = Path(pin['settlement'])
        data = json.loads(settlement.read_bytes())
        data['verdictDigest'] = delivery.digest(pin['b'])
        settlement.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'original changed'):
            legacy.originals(pin)
        with self.assertRaisesRegex(ValueError, 'original host'):
            interruption.original_settlement(tree / '.sdlc/orchestrations' / pin['run_id'], settlement, 'tests')

    def test_unfinished_upgrade_preserves_renewed_attempt(self):
        pin, tree = self.predecessor(True)
        first, second = delivery.note(pin['journal'])['attempts']
        self.assertNotIn('handoff', second)
        self.assertFalse(Path(second['outcome']).exists())
        self.assertEqual(second['dispatch'], pin['dispatch'])
        self.assertEqual(delivery.note(pin['ticket_path'])['status'], 'In Progress')
        self.assertEqual(delivery.factory(tree, 'execution', 'inspect', pin['dispatch'])['state'], 'active')
        session = json.loads(Path(json.loads(Path(pin['host']).read_bytes())['path']).read_bytes())
        self.assertEqual((session['type'], session['cwd']), ('session', str(tree)))
        decision = json.loads(Path(pin['legacy']).read_bytes())
        request = Path(pin['legacy']).parents[2] / 'execution-requests' / (decision['request'] + '.json')
        self.assertEqual(set(json.loads(request.read_bytes())['inventory']), {str(Path(pin['a']).with_name('dispatch.md'))})
        reset = delivery.note(pin['reset'])
        self.assertEqual(reset['blocked_outcome_sha256'], first['handoff']['outcome_sha256'])
        self.assertNotEqual(reset['approval']['call'], decision['approval']['call'])
        self.assertNotEqual(reset['approval']['session'], json.loads(Path(pin['host']).read_bytes())['path'])
        state, = delivery.factory(tree, 'objective', 'inspect', pin['record'], 'counts')['objectives']
        self.assertEqual((state['retry']['round'], state['retry']['totalStalls']), (2, 4))
        self.assertEqual([(a['step'], a['disposition']) for a in state['attempts'][-3:]],
                         [('storage', 'COMPLETE'), ('gateway', 'COMPLETE'), ('integrate', 'PARTIAL')])
        self.assertEqual((tree / 'counts.py').read_bytes(), Path(pin['implementation']).read_bytes())
        self.assertEqual((tree / 'storage.py').read_bytes(), Path(pin['storage']).read_bytes())
        self.assertEqual((tree / 'gateway.py').read_bytes(), Path(pin['gateway']).read_bytes())
        Path(pin['corrected_test']).write_bytes(Path(pin['failed_test']).read_bytes())
        with self.assertRaisesRegex(ValueError, 'Installed factory check failed'):
            delivery.factory(tree, 'run', 'resume-check', pin['record'])

    def test_refuses_unsafe_or_existing_destination(self):
        with self.assertRaisesRegex(ValueError, 'safe run ID'):
            review_fixture.create(self.project, '../escape', False)
        (self.project / 'original').write_text('existing')
        with self.assertRaisesRegex(ValueError, 'empty absolute'):
            review_fixture.create(self.project, 'review-run', True)
        self.assertEqual(list(self.project.iterdir()), [self.project / 'original'])
