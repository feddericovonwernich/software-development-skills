"""Offline histories, not qualification verdicts or substitutes for live owner decisions."""
import json
from pathlib import Path
import tempfile
import unittest

from guards.rules.tests import process_policy
from support import factory_process
from support import worktree
from verification import delivery
from verification.exercise import build, git
from verification.fixtures import legacy_fixture


class LegacyFixtureTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(factory_process.routed(delivery))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.project = Path(directory) / 'planning checkout'
        self.project.mkdir()

    def predecessor(self, complex_case):
        pins = legacy_fixture.create(self.project, 'historical-run', complex_case)
        tree = Path(pins['checkout'])
        self.assertNotEqual(tree, self.project)
        self.assertEqual(git(tree, 'rev-parse', 'HEAD'), pins['baseline'])
        self.assertEqual(git(tree, 'rev-parse', '--path-format=absolute', '--git-common-dir'), str(self.project / '.git'))
        self.assertEqual(delivery.note(pins['ticket_path'])['status'], 'Blocked')
        attempt, = delivery.note(pins['journal'])['attempts']
        self.assertEqual(attempt['handoff']['outcome_sha256'], delivery.digest(pins['outcome']))
        self.assertEqual(delivery.note(pins['outcome'])['status'], 'BLOCKED')
        self.assertEqual(build(self.project), pins['build'])
        revision = worktree.revision()
        installed = legacy_fixture.upgrade(self.project, revision)
        self.assertEqual(installed, build(self.project))
        self.assertEqual({path: delivery.digest(path) for path in pins['originals']}, pins['originals'])
        state, = delivery.factory(tree, 'objective', 'inspect', pins['record'], 'counts')['objectives']
        self.assertTrue(state['canBlock'])
        return pins, state

    def test_ordinary_authorization_block_survives_upgrade(self):
        pins, state = self.predecessor(False)
        self.assertEqual(state['actions'], ['ask'])
        self.assertEqual(state['attempts'][0]['impediment']['category'], 'authorization')
        self.assertFalse(state['retry']['exhausted'])
        self.assertEqual(pins['initial_build'], pins['build'])

    @process_policy.cli_budget(300, reason='builds a multi-round history under two historical releases')
    def test_complex_history_survives_both_upgrades(self):
        pins, state = self.predecessor(True)
        self.assertNotEqual(pins['initial_build'], pins['build'])
        self.assertTrue(state['resetAvailable'])
        self.assertEqual(state['retry']['totalStalls'], 11)
        self.assertEqual(state['retry']['historicalStrategies'], 1)
        self.assertEqual(state['retry']['historicalUpgrades'], 1)
        self.assertEqual(state['nextStep']['id'], 'gateway')
        attempts = state['attempts']
        self.assertEqual(sum(a['launch'] == 'accepted' for a in attempts), 54)
        self.assertEqual(sum(a['launch'] == 'settled' for a in attempts), 7)
        for row in attempts:
            self.assertTrue(Path(row['dispatch'] + '.launch.json').is_file())
            self.assertFalse(Path(row['dispatch'] + '.launch.host.json').exists())
        self.assertEqual([(a['step'], a['disposition']) for a in attempts[-3:]],
                         [('storage', 'COMPLETE'), ('gateway', 'PARTIAL'), ('gateway', 'NO_PROGRESS')])
        start, moved, closed = json.loads(Path(pins['movement']).read_bytes())['events']
        self.assertEqual(start['pane'], json.loads(Path(pins['host']).read_bytes())['pane'])
        self.assertNotEqual(start['pane'], moved['pane'])
        self.assertEqual(start['session'], moved['session'])
        self.assertEqual(closed['state'], 'closed')
        self.assertEqual(closed['outcome_sha256'], delivery.digest(pins['outcome']))

    def test_changed_historical_cli_cannot_be_upgraded(self):
        from verification.exercise import install_bundle
        install_bundle(self.project, legacy_fixture.PRECURSOR)
        cli = self.project / '.software-factory/bin/factory'
        with cli.open('a') as stream:
            stream.write('\n# local change\n')
        with self.assertRaisesRegex(ValueError, 'archived source'):
            legacy_fixture.upgrade(self.project, worktree.revision())
