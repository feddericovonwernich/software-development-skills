import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

from guards.rules.tests import process_policy
import test_factory_round
from test_factory_cli import FACTORY


class FactoryOwnershipTest(unittest.TestCase):
    factory = test_factory_round.FactoryRoundTest.factory

    def setUp(self):
        test_factory_round.FactoryRoundTest.setUp(self)
        self.run = 'a' * 32
        self.directory = self.delivery.parent / self.run / 'factory'
        self.lock = self.directory / 'owner.lock'
        self.metadata = self.lock / 'owner.json'
        self.brief = self.directory / 'factory-run.md'
        self.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='factory_orchestrator',
                                    SOFTWARE_FACTORY_RUN_ID=self.run, SOFTWARE_FACTORY_WORKER_NAME='',
                                    SOFTWARE_FACTORY_TICKET_ID='', HERDR_ENV='1',
                                    HERDR_WORKSPACE_ID='w7', HERDR_PANE_ID='w7:p1'))

    def test_lifecycle_and_owner_check(self):
        with patch.object(sys, 'path', [str(FACTORY.parent), *sys.path]):
            from factorylib.delivery.schedule import require_owner, Failure
        owner = self.factory('schedule', 'acquire')
        self.assertEqual(owner, {'run': self.run, 'pane': 'w7:p1', 'factory_run': str(self.brief)})
        self.assertEqual(json.loads(self.metadata.read_bytes()), owner)
        self.assertEqual(require_owner(self.root), self.brief)
        self.brief.write_text('retained')
        with patch.dict(os.environ, HERDR_PANE_ID='w7:p2'):
            with self.assertRaises(Failure):
                require_owner(self.root)
            self.factory('schedule', 'release', status=1, violation='schedule_owner')
        self.assertEqual(self.factory('schedule', 'release'), owner)
        self.assertFalse(self.lock.exists())
        self.assertEqual(self.brief.read_text(), 'retained')
        with self.assertRaises(Failure):
            require_owner(self.root)
        self.factory('schedule', 'release', status=1)
        self.factory('schedule', 'acquire')

    def test_failed_publication_leaves_no_partial_lock(self):
        with patch.object(sys, 'path', [str(FACTORY.parent), *sys.path]):
            from factorylib.delivery import schedule
        with patch.object(schedule, '_publish_lock', side_effect=OSError('publication failed')):
            with self.assertRaisesRegex(OSError, 'publication failed'):
                schedule.acquire(self)
        self.assertEqual(list(self.directory.iterdir()), [])
        self.factory('schedule', 'acquire')

    @process_policy.real_processes('concurrency')
    def test_concurrent_acquisition_and_same_pane_retry(self):
        processes = [subprocess.Popen([FACTORY, '--root', self.root, 'schedule', 'acquire'],
                                      env=dict(os.environ, HERDR_PANE_ID=pane),
                                      stdout=subprocess.PIPE, text=True) for pane in ('w7:p1', 'w7:p2')]
        reports = [json.loads(process.communicate(timeout=10)[0]) for process in processes]
        self.assertCountEqual([p.returncode for p in processes], [0, 1])
        winner, = [report['data'] for report in reports if report['ok']]
        original = self.metadata.read_bytes()
        self.assertEqual(json.loads(original), winner)
        with patch.dict(os.environ, HERDR_PANE_ID=winner['pane']):
            self.factory('schedule', 'acquire', status=1, violation='schedule_locked')
        self.assertEqual(self.metadata.read_bytes(), original)

    def test_reject_untrusted_identity_and_unignored_storage(self):
        for values in ({'SOFTWARE_FACTORY_COMPONENT': 'ticket_orchestrator'},
                       {'SOFTWARE_FACTORY_COMPONENT': ''}, {'SOFTWARE_FACTORY_RUN_ID': '../other'},
                       {'HERDR_ENV': ''}, {'HERDR_PANE_ID': ''}, {'HERDR_PANE_ID': 'w8:p1'},
                       {'SOFTWARE_FACTORY_WORKER_NAME': 'worker'}):
            with self.subTest(values=values), patch.dict(os.environ, values):
                self.factory('schedule', 'acquire', status=1)
        (self.root / '.gitignore').unlink()
        self.factory('schedule', 'acquire', status=1, violation='invalid_layout')
        self.assertFalse(self.directory.exists())

    def test_preserve_unknown_and_incompatible_locks(self):
        self.lock.mkdir(parents=True)
        self.factory('schedule', 'acquire', status=1, violation='schedule_locked')
        self.metadata.write_text('{"pane":"w7:p1"}')
        self.factory('schedule', 'release', status=1)
        self.assertEqual(self.metadata.read_text(), '{"pane":"w7:p1"}')
        self.metadata.unlink()
        self.lock.rmdir()
        self.factory('schedule', 'acquire')
        original = self.metadata.read_bytes()
        extra = self.lock / 'notes'
        extra.write_text('keep')
        self.factory('schedule', 'release', status=1)
        self.assertEqual(extra.read_text(), 'keep')
        self.assertEqual(self.metadata.read_bytes(), original)

    def test_reject_symlinked_run_factory_brief_lock_and_metadata(self):
        self.factory('schedule', 'acquire')
        original = self.metadata.read_bytes()
        self.brief.touch()
        for path in (self.directory.parent, self.directory, self.brief, self.lock, self.metadata):
            with self.subTest(path=path):
                saved = path.rename(self.root / 'saved')
                path.symlink_to(saved)
                self.factory('schedule', 'release', status=1)
                self.assertTrue(path.is_symlink())
                path.unlink()
                saved.rename(path)
                self.assertEqual(self.metadata.read_bytes(), original)
        self.factory('schedule', 'release')
        target = self.root / 'elsewhere'
        self.directory.rename(target)
        self.directory.symlink_to(target)
        self.factory('schedule', 'acquire', status=1)
        self.assertFalse((target / 'owner.lock').exists())


class FactoryScheduleTest(unittest.TestCase):
    setUp = test_factory_round.FactoryRoundTest.setUp
    factory = test_factory_round.FactoryRoundTest.factory

    def ticket(self, number, **changes):
        name = f'DEM-T-{number:03}'
        return {'id': name, 'status': 'Ready', 'confirmed': True, 'planning_verified': True,
                'dependencies': [], 'writes': [str(self.root / name)], 'effects': [],
                'active': False, 'queue': 'delivery', 'pi_authorized': False, **changes}

    def schedule(self, *tickets, holds=(), action='candidates', args=(), status=0):
        manifest = self.root / 'schedule.json'
        manifest.write_text(json.dumps({'limit': 2, 'tickets': tickets, 'holds': holds}))
        return self.factory('schedule', action, manifest, *args, status=status)

    def test_ready_requires_confirmation_planning_and_every_dependency(self):
        dependencies = [{'id': 'DEM-T-011', 'verified': True},
                        {'id': 'DEM-T-012', 'verified': False}]
        tickets = [self.ticket(1, dependencies=dependencies), self.ticket(2, confirmed=False),
                   self.ticket(3, planning_verified=False), self.ticket(4, status='Draft')]
        data = self.schedule(*tickets)
        self.assertEqual(data['eligible'], [])
        for ticket in tickets:
            self.assertTrue(data['held'][ticket['id']])
        self.assertIn('DEM-T-012', ' '.join(data['held']['DEM-T-001']))
        dependencies[1]['verified'] = True
        self.assertEqual(self.schedule(*tickets)['eligible'], ['DEM-T-001'])

    def test_pi_requires_separate_permission_even_when_relabelled(self):
        pi = self.ticket(1, id='DEM-PI-001', queue='process-improvement')
        self.assertEqual(self.schedule(pi)['eligible'], [])
        self.assertEqual(self.schedule(dict(pi, id='DEM-T-001'))['eligible'], [])
        self.assertEqual(self.schedule(dict(pi, queue='delivery'))['eligible'], [])
        self.assertEqual(self.schedule(dict(pi, pi_authorized=True))['eligible'], [pi['id']])
        queue_pi = self.ticket(2, queue='PI')
        self.assertEqual(self.schedule(queue_pi)['eligible'], [])
        self.assertEqual(self.schedule(dict(queue_pi, pi_authorized=True))['eligible'], [queue_pi['id']])

    def test_active_and_stale_blocked_claims_both_consume_capacity(self):
        tickets = [self.ticket(1, active=True, status='In Progress'),
                   self.ticket(2, active=True, status='Blocked'), self.ticket(3)]
        full = self.schedule(*tickets)
        self.assertEqual(full['available_slots'], 0)
        self.assertCountEqual(full['active'], ['DEM-T-001', 'DEM-T-002'])
        self.assertEqual(full['eligible'], [])
        spare = self.schedule(*tickets, args=('--limit', '3'))
        self.assertEqual(spare['available_slots'], 0)
        self.assertEqual(spare['limit'], 2)
        reduced = self.schedule(*tickets, args=('--limit', '1'), action='inspect')
        self.assertEqual(reduced['limit'], 1)
        self.assertEqual(reduced['available_slots'], 0)

    def test_exited_attempt_holds_only_affected_work_until_resolved(self):
        tickets = [self.ticket(1, effects=['publish']), self.ticket(2, effects=['index'])]
        hold = {'attempt': 'attempt-1', 'effects': ['publish'], 'state': 'unknown'}
        data = self.schedule(*tickets, holds=[hold])
        self.assertEqual(data['available_slots'], 2)
        self.assertEqual(data['eligible'], ['DEM-T-002'])
        self.assertIn(hold['attempt'], ' '.join(data['held']['DEM-T-001']))
        unknown = self.schedule(*tickets, holds=[dict(hold, effects=[])])
        self.assertEqual(unknown['eligible'], [])
        hold['state'] = 'resolved'
        self.assertCountEqual(self.schedule(*tickets, holds=[hold])['eligible'],
                              ['DEM-T-001', 'DEM-T-002'])

    def test_unknown_scopes_do_not_grant_independence(self):
        for scope in ({'writes': ['relative/path']}, {'writes': [str(self.root / '*.py')]},
                      {'writes': [str(self.root / 'file?.py')]}, {'writes': [str(self.root / '[ab]')]},
                      {'effects': ['unknown']}):
            with self.subTest(scope=scope):
                data = self.schedule(self.ticket(1, **scope))
                self.assertEqual(data['eligible'], [])
                self.assertTrue(data['held']['DEM-T-001'])

    def test_verified_dependency_must_not_conflict_with_manifest_state(self):
        dependency = self.ticket(1)
        dependent = self.ticket(2, dependencies=[{'id': dependency['id'], 'verified': True}])
        for state in ({'status': 'Ready'}, {'status': 'Done', 'active': True}):
            with self.subTest(state=state):
                data = self.schedule(dict(dependency, **state), dependent, action='inspect')
                self.assertIn(dependent['id'], data['held'])
                self.assertNotIn(dependent['id'], data['eligible'])
        data = self.schedule(dict(dependency, status='Done'), dependent)
        self.assertIn(dependent['id'], data['eligible'])

    def test_equal_nested_and_symlinked_paths_and_shared_effects_conflict(self):
        directory = self.root / 'src'
        directory.mkdir()
        (directory / 'app.py').touch()
        alias = self.root / 'alias'
        alias.symlink_to(directory, target_is_directory=True)
        first = self.ticket(1, writes=[str(directory / 'app.py')], effects=['deploy'])
        independent = self.ticket(3, writes=[str(self.root / 'src2')])
        pair = self.schedule(first, independent)
        self.assertCountEqual(pair['eligible'], [first['id'], independent['id']])
        self.assertEqual(pair['conflicts'], [])
        for other in (self.ticket(2, writes=first['writes']), self.ticket(2, writes=[str(directory)]),
                      self.ticket(2, writes=[str(alias / 'app.py')]), self.ticket(2, effects=['deploy'])):
            with self.subTest(other=other):
                data = self.schedule(first, other, independent, action='conflicts')
                conflict, = data['conflicts']
                self.assertCountEqual(conflict['tickets'], [first['id'], other['id']])
                self.assertTrue(conflict['reasons'])
                active = self.schedule(dict(first, active=True), other, independent)
                self.assertEqual(active['eligible'], [independent['id']])
                self.assertTrue(active['held'][other['id']])

    def test_explicit_batch_must_fit_and_be_independent(self):
        first = self.ticket(1, effects=['deploy'])
        second = self.ticket(2)
        third = self.ticket(3)
        tickets = (first, second, third)
        self.assertCountEqual(self.schedule(*tickets)['eligible'], [t['id'] for t in tickets])
        selection = ('--ticket', first['id'], '--ticket', second['id'])
        data = self.schedule(*tickets, action='check', args=selection)
        self.assertEqual(data['selected'], [first['id'], second['id']])
        self.schedule(*tickets, action='check', args=selection + ('--ticket', third['id']), status=1)
        self.schedule(*tickets, action='check', args=('--ticket', first['id'], '--ticket', first['id']), status=1)
        self.schedule(first, dict(second, writes=first['writes']), action='check', args=selection, status=1)
        self.schedule(first, dict(second, effects=['deploy']), action='check', args=selection, status=1)
        self.schedule(dict(first, active=True), second, action='check',
                      args=('--ticket', first['id']), status=1)
        self.schedule(first, dict(second, confirmed=False), action='check', args=selection, status=1)
        self.schedule(first, action='check', args=('--ticket', 'DEM-T-999'), status=1)
        full = (dict(first, active=True), dict(second, active=True), third)
        self.assertEqual(self.schedule(*full)['eligible'], [])
        self.schedule(*full, action='check', args=('--ticket', third['id']), status=1)

    def test_malformed_manifests_fail_closed(self):
        missing = self.ticket(1)
        del missing['active']
        for tickets in ([missing], [self.ticket(1, confirmed='false')],
                        [self.ticket(1, dependencies=[{'id': 'DEM-T-002'}])],
                        [self.ticket(1), self.ticket(1)]):
            with self.subTest(tickets=tickets):
                self.schedule(*tickets, status=1)
        self.schedule(self.ticket(1), holds=[{'attempt': 'attempt-1'}], status=1)
        self.schedule(self.ticket(1), args=('--limit', '0'), status=1)
