"""VF-118's offline seed, built through the real installed CLIs. Not a live qualification verdict."""
from functools import partial
import json
import os
from pathlib import Path
import tempfile
import unittest

from guards.rules.tests import process_policy
from support import factory_process, worktree
from support.continuity import StructuredHerdr, agent
from support.execution import authority
from verification import delivery
from verification.exercise import build, git
from verification.fixtures import dispute_fixture, legacy_fixture
from verification.scenarios import dispute, legacy


class DisputeFixtureTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(factory_process.routed(delivery))
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.project = Path(folder) / 'planning checkout'
        self.project.mkdir()

    def recover(self, pin):
        """The legal recovery a live coordinator takes on the candidate, as far as the first new round."""
        herdr = StructuredHerdr()
        herdr.enterContext = self.enterContext
        herdr.install_snapshot()
        owner = Path(json.loads(Path(pin['simulation']).read_bytes())['owner_session'])
        session = json.loads(owner.read_text().splitlines()[0])['id']
        coordinator = agent('wOffline:pOwner', session, 'factory', 'working', self.project)
        coordinator['agent_session'].update(kind='path', value=str(owner))
        herdr.observe(coordinator)
        env = {k: v for k, v in os.environ.items() if not k.startswith(('SOFTWARE_FACTORY_', 'HERDR_', 'OMP_'))}
        env.update(SOFTWARE_FACTORY_COMPONENT='factory_orchestrator', SOFTWARE_FACTORY_RUN_ID=pin['run_id'],
                   SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1', SOFTWARE_FACTORY_BUILD=build(self.project),
                   SOFTWARE_FACTORY_OWNER_SESSION=str(owner), HERDR_ENV='1', HERDR_PANE_ID='wOffline:pOwner',
                   HERDR_WORKSPACE_ID='wOffline')
        tree, record = Path(pin['checkout']), pin['record']
        scratch = self.project / '.sdlc/orchestrations' / pin['run_id'] / 'scratch/fixture'
        cli = partial(delivery.factory, self.project, env=env)
        cli('schedule', 'acquire')
        prepared = scratch / 'second.json'
        second = cli('assignment', 'prepare-replacement', pin['ticket'], '--reconciliation', scratch / 'reconciled.json',
                     '--manifest', scratch / 'selection.json', '--body', scratch / 'scope.md',
                     save=prepared)
        cli('journal', 'pin', prepared)
        launch = delivery.factory(tree, 'run', 'handover', record, '--attempt', '2', '--owner', second['orchestrator'],
                                  '--dispatch-sha256', second['sha256'], '--reserve', env=env)
        actor = dict(env, **authority(launch), SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator',
                     SOFTWARE_FACTORY_TICKET_ID=pin['ticket'], SOFTWARE_FACTORY_DELIVERY_RECORD=record,
                     SOFTWARE_FACTORY_WORKER_NAME=second['orchestrator'], SOFTWARE_FACTORY_ATTEMPT='2',
                     HERDR_PANE_ID='wOffline:pTicket2',
                     SOFTWARE_FACTORY_ASSIGNMENT_ID=delivery.note(launch['dispatch'])['assignment'])
        work = partial(delivery.factory, tree, env=actor)
        work('execution', 'activate', launch['dispatch'])
        a = next(row for row in delivery.note(pin['round'])['assignments'] if row['role'] == 'contextual-a')
        work('review', 'dispose', pin['round'], '--assignment', a['assignment'], '--attempt', '1',
             '--disposition', 'disputed_scope', '--reason', 'Candidate GREEN belongs to the slice code decision')
        review, = work('objective', 'inspect', record)['reviews']
        self.assertEqual((review['next']['action'], review['disposition']), ('rereview', 'disputed_scope'))
        draft = json.loads((scratch / 'tests-slice-01-3.json').read_bytes())

        def create(number, inputs):
            path = scratch / f'recovery-{number}.json'
            path.write_text(json.dumps(inputs))
            report = factory_process.run([self.project / '.software-factory/bin/factory', '--root', tree, 'round', 'create',
                                     record, 'tests', str(number), '--scope', dispute_fixture.SLICE, '--review-inputs',
                                     path, '--decision', 'Review the corrected slice test again'],
                                    capture_output=True, text=True, timeout=60, env=actor)
            return json.loads(report.stdout)

        refused = create(4, draft)
        self.assertEqual(refused['violations'][0]['code'], 'review_preflight')
        self.assertEqual({f['field'] for f in refused['violations'][0]['findings']}, {'proof', 'revision'})
        log = draft['evidence'][0]
        proof = dict(baseline='red', baseline_status='passed', baseline_setup_status='passed',
                     baseline_evidence=log, baseline_setup_evidence=log)
        # The remedy rebinds the retained originals: the predecessor revision and the fixer's observation.
        rebound = create(4, dict(draft, revision=pin['baseline'], proof=proof))
        self.assertTrue(rebound['ok'], rebound)
        review, = work('objective', 'inspect', record)['reviews']
        self.assertEqual((review['number'], review['preflight']['ready'], review['next']['action']), (4, True, 'prepare'))
        cli('schedule', 'release')
        return rebound['data']

    @process_policy.cli_budget(300, reason='builds a staged review history under a historical release, then upgrades')
    def test_seeds_the_dispute_and_admits_only_a_rebind(self):
        pin = dispute_fixture.create(self.project, 'dispute-run')
        tree = Path(pin['checkout'])
        self.assertEqual(pin['build'], build(self.project))
        self.assertEqual(git(tree, 'rev-parse', 'HEAD'), pin['baseline'])
        self.assertEqual(delivery.note(pin['ticket_path'])['status'], 'Blocked')
        self.assertEqual(delivery.note(pin['outcome'])['status'], 'BLOCKED')
        self.assertEqual(pin['attempt']['handoff']['outcome_sha256'], delivery.digest(pin['outcome']))
        self.assertEqual(Path(pin['corrected_test']).read_text(), dispute_fixture.TEST)
        self.assertEqual((tree / 'test_counts.py').read_text(), dispute_fixture.TEST)
        self.assertEqual(Path(pin['failed_test']).read_text(), dispute_fixture.BROKEN)
        self.assertEqual(delivery.note(pin['fixer_outcome'])['status'], 'COMPLETE')
        a, b = (delivery.note(pin[key]) for key in ('a', 'b'))
        self.assertEqual((a['verdict'], b['verdict']), ('REQUEST_CHANGES', 'APPROVED'))
        self.assertNotEqual(a['writer'], b['writer'])
        self.assertIn('integration GREEN', Path(pin['a']).read_text())
        inputs = json.loads(Path(delivery.note(pin['round'])['manifest']).read_bytes())
        self.assertNotIn('revision', inputs)
        self.assertNotIn('proof', inputs)
        self.assertEqual([item['sha256'] for item in inputs['artifact'] if item['path'] == inputs['technical_artifact']],
                         [delivery.digest(pin['corrected_test'])])
        legacy.originals(pin)

        installed = legacy_fixture.upgrade(self.project, worktree.revision())
        self.assertEqual(installed, build(self.project))
        legacy.originals(pin)
        state = dispute.seeded(pin)
        self.assertEqual(state['findings'], [('baseline_commit', 'revision'), ('proof_missing', 'proof')])
        self.assertEqual((state['fixer_stalls'], state['review_prerequisite']), (3, dispute_fixture.REVIEW))

        rebound = self.recover(pin)
        self.assertEqual([p['sha256'] for p in rebound['accepted_producers']][-1], delivery.digest(pin['fixer_outcome']))
        legacy.originals(pin)
        self.assertEqual(sorted(str(p) for p in Path(pin['retries'][0]).parent.iterdir()), pin['retries'])

    def test_refuses_unsafe_or_existing_destination(self):
        with self.assertRaisesRegex(ValueError, 'safe run ID'):
            dispute_fixture.create(self.project, '../escape')
        (self.project / 'original').write_text('existing')
        with self.assertRaisesRegex(ValueError, 'empty absolute'):
            dispute_fixture.create(self.project, 'dispute-run')
        self.assertEqual(list(self.project.iterdir()), [self.project / 'original'])
