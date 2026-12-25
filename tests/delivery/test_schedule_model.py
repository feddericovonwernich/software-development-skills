"""The Schedule model's decisions, fed plain values."""
from pathlib import PurePosixPath
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery import schedule


def ticket(identifier, **fields):
    item = dict(id=identifier, status='Ready', queue=None, confirmed=True, planning_verified=True, active=False,
                pi_authorized=False, dependencies=[], writes=[], effects=[])
    item.update(fields)
    return item


def entry(item, paths=(), effects=(), unknown_path=False, unknown_effects=False):
    return item, [PurePosixPath(p) for p in paths], set(effects), unknown_path, unknown_effects


class OwnershipTest(unittest.TestCase):
    def test_owner_must_belong_to_the_run_and_carry_only_owner_fields(self):
        owner = {'run': 'r', 'factory_run': '/f', 'pane': 'p', 'session_id': 's'}
        schedule.require_owner_shape(owner, 'r', '/f')
        for bad in (None, dict(owner, run='x'), dict(owner, factory_run='/g'), dict(owner, extra=1)):
            with self.assertRaises(Failure):
                schedule.require_owner_shape(bad, 'r', '/f')

    def test_only_the_factory_coordinator_may_own_the_schedule(self):
        schedule.require_coordinator('factory_orchestrator', None, None)
        for args in (('ticket_orchestrator', None, None), ('factory_orchestrator', 'w', None),
                     ('factory_orchestrator', None, 'T-1')):
            with self.assertRaises(Failure) as caught:
                schedule.require_coordinator(*args)
            self.assertEqual(caught.exception.code, 'schedule_identity')

    def test_owner_record_pins_the_native_session(self):
        base = dict(run='r', pane='w1:p1', factory_run='/f')
        self.assertEqual(schedule.owner_record('r', 'w1:p1', '/f', {}, None), base)
        protocol = {'SOFTWARE_FACTORY_EXECUTION_PROTOCOL': '1'}
        self.assertEqual(schedule.owner_record('r', 'w1:p1', '/f', dict(protocol, SOFTWARE_FACTORY_OWNER_SESSION_ID='s'), None),
                         dict(base, session_id='s'))
        self.assertEqual(schedule.owner_record('r', 'w1:p1', '/f', dict(protocol, SOFTWARE_FACTORY_OWNER_SESSION='/x'),
                                               lambda value: value + '.jsonl'), dict(base, session='/x.jsonl'))
        self.assertEqual(schedule.owner_record('r', 'w1:p1', '/f', protocol, None), base)
        for env, message in ((dict(protocol, SOFTWARE_FACTORY_OWNER_SESSION='x'), 'Expected the native scheduling session'),
                             (dict(protocol, SOFTWARE_FACTORY_STARTUP_MODEL='m'), 'Missing native scheduling session')):
            with self.assertRaises(Failure) as caught:
                schedule.owner_record('r', 'w1:p1', '/f', env, lambda value: None)
            self.assertEqual((caught.exception.code, str(caught.exception)), ('schedule_identity', message))

        process = dict(pid=1, start='2', scope='here')
        for name, key in (('SOFTWARE_FACTORY_OWNER_SESSION_ID', 'session_id'), ('SOFTWARE_FACTORY_OWNER_SESSION', 'session')):
            self.assertEqual(schedule.owner_record('r', 'w1:p1', '/f', {**protocol, name: '/s'}, lambda value: value,
                                                   process=process), {**base, key: '/s', 'process': process})
        self.assertEqual(schedule.owner_record('r', 'w1:p1', '/f', {}, None, process=process), base)

    def test_a_session_adopts_only_its_own_lock_whatever_pane_and_process_it_records(self):
        process = dict(pid=1, start='2', scope='here')
        owner = dict(run='r', pane='w1:p2', factory_run='/f', session_id='s', process=process)
        legacy = {key: value for key, value in owner.items() if key != 'process'}
        earlier = dict(owner, process=dict(process, pid=9))
        for pinned, instance in ((owner, 'live'), (dict(owner, pane='w1:p1'), 'live'), (earlier, 'gone'),
                                 (earlier, 'different_boot'), (legacy, None)):
            self.assertTrue(schedule.may_adopt_owner(pinned, owner, instance), pinned)
        for pinned, instance in ((earlier, 'live'), (earlier, 'unknown'), (dict(owner, run='other'), 'live'),
                                 (dict(owner, session_id='t'), 'gone'), (dict(owner, extra=1), 'live'), ([], None)):
            self.assertFalse(schedule.may_adopt_owner(pinned, owner, instance), pinned)
        self.assertFalse(schedule.may_adopt_owner(owner, legacy, 'gone'))
        unsessioned = dict(run='r', pane='w1:p2', factory_run='/f')
        self.assertFalse(schedule.may_adopt_owner(dict(unsessioned, pane='w1:p1'), unsessioned, None))

    def test_only_a_moved_session_must_be_found_by_the_runtime(self):
        owner = dict(pane='w1:p2', process=dict(pid=1))
        self.assertFalse(schedule.adoption_moves(owner, owner))
        self.assertFalse(schedule.adoption_moves(dict(pane='w1:p2'), owner))
        self.assertTrue(schedule.adoption_moves(dict(owner, pane='w1:p1'), owner))
        self.assertTrue(schedule.adoption_moves(dict(owner, process=dict(pid=9)), owner))

    def test_a_fresh_coordinator_takes_the_lock_only_of_one_proven_ended(self):
        process = dict(pid=7, start='2', scope='here')
        pinned = dict(run='r', pane='w1:p1', factory_run='/f', session_id='old', process=process)
        fresh = dict(pinned, session_id='new', pane='w1:p2')
        reopened = dict(pinned, process=dict(process, pid=8))
        for owner in (fresh, dict(fresh, pane='w1:p1'), reopened):
            for instance in ('gone', 'different_boot'):
                schedule.require_ended_owner(pinned, owner, instance, lambda: ('missing', 'w1:p1'))

        def refused(message, pinned=pinned, owner=fresh, instance='gone', status='missing'):
            with self.assertRaises(Failure) as caught:
                schedule.require_ended_owner(pinned, owner, instance, lambda: (status, 'w1:p1'))
            self.assertEqual(caught.exception.code, 'schedule_locked')
            self.assertIn(message, str(caught.exception))
        without = lambda owner, key: {k: v for k, v in owner.items() if k != key}
        refused('names no session', pinned=without(pinned, 'session_id'))
        refused('this session records no process', owner=without(fresh, 'process'))
        refused('this session records no process', owner=without(fresh, 'session_id'))
        refused('it records no process', pinned=without(pinned, 'process'), instance=None)
        refused('process 7 is still running', instance='live')
        refused('cannot be observed from here', instance='unknown')
        refused('cannot identify every pane', status='unknown')
        refused('runs in the pane it names', owner=dict(fresh, pane='w1:p1'), status='unknown')
        for status in ('idle', 'done', 'working', 'blocked'):
            refused('still open in pane w1:p1', status=status)
        # Its own session is never told to close its own pane or end its own process.
        own = dict(pinned, pane='w1:p2')
        refused("this session's own", owner=own, instance='live')
        own['process'] = dict(process, pid=8)
        refused('also open in process 7', owner=own, instance='live')
        for status in ('unknown', 'blocked'):
            refused("this session's own", owner=own, status=status)

    def test_adopted_owner_must_be_live_in_this_pane(self):
        settled = ('idle', 'done')
        self.assertTrue(schedule.adopted_owner_live('working', 'w1:p2', 'w1:p2', settled))
        self.assertTrue(schedule.adopted_owner_live('idle', 'w1:p2', 'w1:p2', settled))
        self.assertFalse(schedule.adopted_owner_live('blocked', 'w1:p2', 'w1:p2', settled))
        self.assertFalse(schedule.adopted_owner_live('working', 'w1:p1', 'w1:p2', settled))


class ManifestTest(unittest.TestCase):
    def assertFails(self, code, message, call, *args):
        with self.assertRaises(Failure) as caught:
            call(*args)
        self.assertEqual((caught.exception.code, str(caught.exception)), (code, message))

    def test_header(self):
        self.assertEqual(schedule.manifest_header(dict(limit=1, tickets=[], holds=[])), (1, [], []))
        for data in ([], dict(limit=0, tickets=[], holds=[]), dict(limit=True, tickets=[], holds=[]),
                     dict(limit=1, tickets={}, holds=[]), dict(limit=1, tickets=[])):
            self.assertFails('invalid_manifest', 'Manifest requires a positive limit, tickets and holds',
                             schedule.manifest_header, data)

    def test_ticket_identity_refuses_duplicates(self):
        seen = set()
        self.assertEqual(schedule.ticket_identity({'id': 'T-1'}, seen), 'T-1')
        self.assertFails('invalid_manifest', 'Duplicate ticket: T-1', schedule.ticket_identity, {'id': 'T-1'}, seen)
        self.assertFails('invalid_manifest', 'Ticket must be an object', schedule.ticket_identity, 'T-2', seen)
        with self.assertRaises(Failure) as caught:
            schedule.ticket_identity({'id': '../x'}, seen)
        self.assertEqual(caught.exception.code, 'invalid_component')

    def test_ticket_project_follows_the_selection(self):
        self.assertIsNone(schedule.ticket_project({}, 'T-1', None))
        self.assertEqual(schedule.ticket_project({'project': 'p'}, 'T-1', None), 'p')
        self.assertEqual(schedule.ticket_project({}, 'T-1', ('T-1', 'q')), 'q')
        self.assertEqual(schedule.ticket_project({'project': 'q'}, 'T-1', ('T-1', 'q')), 'q')
        self.assertEqual(schedule.ticket_project({'project': 'p'}, 'T-2', ('T-1', 'q')), 'p')
        self.assertFails('invalid_manifest', 'Scheduling project differs from the selected ticket',
                         schedule.ticket_project, {'project': 'p'}, 'T-1', ('T-1', 'q'))

    def test_planning_facts_and_merge(self):
        self.assertFails('invalid_ticket', 'Expected a canonical scheduling ticket',
                         schedule.require_canonical_ticket, False, 'ticket')
        self.assertFails('invalid_ticket', 'Expected a canonical scheduling ticket',
                         schedule.require_canonical_ticket, True, 'intake')
        schedule.require_canonical_ticket(True, 'ticket')
        facts = schedule.planning_facts({'status': 'Ready', 'queue': 'PI'}, ['missing demo'], True)
        self.assertEqual(facts, dict(status='Ready', queue='PI', confirmed=False, planning_verified=True))
        item = {'id': 'T-1', 'status': 'Ready'}
        schedule.merge_planning(item, facts)
        self.assertEqual(item, dict(facts, id='T-1'))
        self.assertFails('invalid_manifest', 'Scheduling fields conflict with current planning records',
                         schedule.merge_planning, {'status': 'Done'}, facts)

    def test_ticket_fields(self):
        schedule.require_ticket_fields(ticket('T-1', queue='PI', dependencies=[{'id': 'T-0', 'verified': True}]), 'T-1')
        for item in (ticket('T-1', status=' '), ticket('T-1', status=None), ticket('T-1', queue=1), ticket('T-1', active=None),
                     ticket('T-1', writes=None)):
            self.assertFails('invalid_manifest', 'Incomplete ticket: T-1', schedule.require_ticket_fields, item, 'T-1')
        missing_queue = ticket('T-1')
        del missing_queue['queue']
        self.assertFails('invalid_manifest', 'Incomplete ticket: T-1', schedule.require_ticket_fields, missing_queue, 'T-1')
        for dependency in ({'id': 'T-0'}, 'T-0'):
            self.assertFails('invalid_manifest', 'Invalid dependency: T-1', schedule.require_ticket_fields,
                             ticket('T-1', dependencies=[dependency]), 'T-1')
        for deps in ([{'id': 'T-1', 'verified': True}], [{'id': 'T-0', 'verified': True}, {'id': 'T-0', 'verified': False}]):
            self.assertFails('invalid_manifest', 'Duplicate or self dependency: T-1', schedule.require_ticket_fields,
                             ticket('T-1', dependencies=deps), 'T-1')

    def test_scopes(self):
        self.assertEqual(schedule.write_scope(['/a', '/b/c']), (['/a', '/b/c'], False))
        for value in ('rel', ' ', '/a/*', '/a/[b]', 3):
            self.assertEqual(schedule.write_scope(['/a', value]), (['/a'], True))
        self.assertEqual(schedule.effect_scope([' deploy ', 'mail']), ({'deploy', 'mail'}, False))
        for value in ('*', 'Unknown', '', None):
            self.assertEqual(schedule.effect_scope(['mail', value]), ({'mail'}, True))
        self.assertEqual(schedule.held_effects('a1', ['mail']), ('a1', {'mail'}, False))
        self.assertEqual(schedule.held_effects('a1', []), ('a1', set(), True))
        self.assertEqual(schedule.held_effects('a1', ['mail', '*']), ('a1', {'mail'}, True))

    def test_holds(self):
        attempts = set()
        self.assertEqual(schedule.manifest_hold(dict(attempt='a1', state='unknown', effects=['mail']), attempts),
                         ('a1', {'mail'}, False))
        self.assertIsNone(schedule.manifest_hold(dict(attempt='a2', state='resolved', effects=[]), attempts))
        self.assertFails('invalid_manifest', 'Duplicate hold attempt: a1', schedule.manifest_hold,
                         dict(attempt='a1', state='resolved', effects=[]), attempts)
        for item in ('a3', dict(attempt='a3', state='pending', effects=[]), dict(attempt='a3', state='unknown')):
            self.assertFails('invalid_manifest', 'Invalid external effect hold', schedule.manifest_hold, item, attempts)

    def test_effective_limit_only_lowers(self):
        self.assertEqual(schedule.effective_limit(3, None), 3)
        self.assertEqual(schedule.effective_limit(3, 1), 1)
        self.assertEqual(schedule.effective_limit(3, 5), 3)
        self.assertFails('invalid_limit', 'Concurrency limit must be positive', schedule.effective_limit, 3, 0)


class EligibilityTest(unittest.TestCase):
    def test_resume_checks(self):
        opened = {'planning_root': '/r'}
        item = ticket('T-1', status='Blocked')
        schedule.require_resumable(opened, '/r', 'T-1', ['T-1'], {}, item)
        for args in (({'planning_root': '/o'}, '/r', 'T-1', ['T-1'], {}, item), (opened, '/r', 'T-1', [], {}, item),
                     (opened, '/r', 'T-1', ['T-1'], {'T-1': {}}, item), (opened, '/r', 'T-1', ['T-1'], {}, None),
                     (opened, '/r', 'T-1', ['T-1'], {}, ticket('T-1', status='Done')),
                     (opened, '/r', 'T-1', ['T-1'], {}, ticket('T-1', status='In Progress'))):
            with self.assertRaises(Failure) as caught:
                schedule.require_resumable(*args)
            self.assertEqual(caught.exception.code, 'invalid_resume')
            # Only a ticket left In Progress has a blocked handoff to reconcile first.
            self.assertEqual('reconcile-blocked' in str(caught.exception), bool(args[-1]) and args[-1]['status'] == 'In Progress')
        schedule.require_resume_binding({'attempt': 2, 'sha256': 'd'}, '2', 'd')
        for attempt, digest in (('3', 'd'), ('2', 'e')):
            with self.assertRaises(Failure) as caught:
                schedule.require_resume_binding({'attempt': 2, 'sha256': 'd'}, attempt, digest)
            self.assertEqual(str(caught.exception), 'Attempt or dispatch digest differs from current ownership')

    def test_conflict_reasons(self):
        a = entry(ticket('A'), ['/repo/src'], ['mail'])
        self.assertEqual(schedule.conflict(a, entry(ticket('B'), ['/repo/src/x'], ['mail', 'deploy'])),
                         ['overlapping write paths', 'overlapping effects: mail'])
        self.assertEqual(schedule.conflict(a, entry(ticket('B'), ['/repo/docs'], ['deploy'])), [])
        self.assertEqual(schedule.conflict(a, entry(ticket('B'), ['/repo/src'])), ['overlapping write paths'])
        unknown = entry(ticket('B'), unknown_path=True, unknown_effects=True)
        for pair in ((a, unknown), (unknown, a)):
            self.assertEqual(schedule.conflict(*pair), ['unknown write scope', 'unknown effect scope'])

    def test_eligibility(self):
        tickets = [
            entry(ticket('A', active=True), ['/repo/a']),
            entry(ticket('B'), ['/repo/a/b']),
            entry(ticket('C', dependencies=[{'id': 'A', 'verified': False}]), ['/repo/c']),
            entry(ticket('DEM-PI-001', status='Blocked', confirmed=False, planning_verified=False), ['/repo/d'], ['mail']),
            entry(ticket('E'), ['/repo/e']),
            entry(ticket('F', queue='PI', pi_authorized=True), ['/repo/f'], unknown_effects=True),
        ]
        holds = [('h1', {'mail'}, False)]
        active, available, eligible, held, conflicts = schedule.eligibility(3, tickets, holds, {'DEM-PI-001': {}},
                                                                             {'E': 'orphan recovery requires an authorized successor'})
        self.assertEqual((active, available, eligible), (['A'], 2, []))
        self.assertEqual(held, {
            'A': ['already active'],
            'B': ['active A: overlapping write paths'],
            'C': ['dependency not verified: A', 'dependency not complete or still active: A'],
            'DEM-PI-001': ['intake is not confirmed', 'planning is not verified',
                       'process improvement requires explicit authorization', 'unresolved external effect hold: h1'],
            'E': ['orphan recovery requires an authorized successor'],
            'F': ['unknown effect scope', 'unresolved external effect hold: h1', 'active A: unknown effect scope'],
        })
        self.assertEqual(conflicts[0], {'tickets': ['A', 'B'], 'reasons': ['overlapping write paths']})
        _, available, eligible, held, _ = schedule.eligibility(1, tickets[:1] + tickets[4:5], [], {}, {})
        self.assertEqual((available, eligible, held['E']), (0, [], ['no available slots']))
        _, _, eligible, held, _ = schedule.eligibility(1, [entry(ticket('G', status='Blocked'))], [], {}, {})
        self.assertEqual((eligible, held), ([], {'G': ['ticket is not Ready']}))
        self.assertEqual(schedule.eligibility(1, [entry(ticket('G'))], [], {}, {})[2], ['G'])

    def test_a_ticket_waits_for_its_dependencies_and_for_every_unknown_scope(self):
        waits = ['dependency not complete or still active: D']
        for name, others, holds, reasons in (
                ('a dependency done', [entry(ticket('D', status='Done'))], [], None),
                ('a dependency outside the manifest', [], [], None),
                ('a dependency not done', [entry(ticket('D'))], [], waits),
                ('a dependency done but still active', [entry(ticket('D', status='Done', active=True))], [], waits),
                ('a hold of unknown effects', [], [('h1', set(), True)], ['unresolved external effect hold: h1']),
                ('a hold of other effects', [], [('h1', {'mail'}, False)], None)):
            with self.subTest(name):
                dependent = entry(ticket('G', dependencies=[{'id': 'D', 'verified': True}]), ['/repo/g'])
                held = schedule.eligibility(3, [dependent, *others], holds, {}, {})[3]
                self.assertEqual(held.get('G'), reasons)
        self.assertEqual(schedule.eligibility(1, [entry(ticket('G'), unknown_path=True)], [], {}, {})[3],
                         {'G': ['unknown write scope']})

    def test_selection_violations(self):
        conflicts = [{'tickets': ['A', 'B'], 'reasons': ['overlapping write paths']}]
        violations = schedule.selection_violations(['A', 'A', 'B', 'C'], 2, ['A', 'B'], {'C': ['no available slots']}, conflicts)
        self.assertEqual(violations, [
            {'code': 'duplicate_selection', 'message': 'Ticket IDs must be distinct'},
            {'code': 'capacity_exceeded', 'message': 'Selected tickets exceed available slots'},
            {'code': 'ticket_not_eligible', 'message': 'C: no available slots'},
            {'code': 'ticket_conflict', 'message': 'A, B: overlapping write paths'},
        ])
        self.assertEqual(schedule.selection_violations(['Z'], 1, [], {}, [])[0]['message'], 'Z: ticket is not in the manifest')
        self.assertEqual(schedule.selection_violations(['A'], 1, ['A'], {}, conflicts), [])
        self.assertEqual([v['code'] for v in schedule.selection_violations(['B', 'A'], 2, ['A', 'B'], {}, conflicts)],
                         ['ticket_conflict'])


if __name__ == '__main__':
    unittest.main()
