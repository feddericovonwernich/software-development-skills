"""TicketDelivery's run and brief rules (delivery/ticket/model/run.py), asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule on its own.
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from support.cli import FACTORY
from support.ticket import DIGEST, TICKET, never, refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket as model


class RunTest(unittest.TestCase):
    DATA = dict(planning_root='/p', worktree='/w')

    def test_access(self):
        for requested in (None, '2'):
            self.assertEqual(model.assigned_attempt('ticket_orchestrator', '2', requested), '2')
        self.assertEqual(model.assigned_attempt(None, '2', '3'), '3')
        refuses(self, 'dispatch_identity', model.assigned_attempt, 'ticket_orchestrator', '2', '3')
        standalone = model.delivery_access(self.DATA, None)
        self.assertNotIn('dispatch', standalone)
        self.assertNotIn('assignment block-ticket', standalone['delivery']['operations'])
        factory = model.delivery_access(self.DATA, dict(path='/t.md'), dict(dispatch='/d', feedback='/f', outcome='/o'))
        self.assertEqual(factory['planning']['writes'], dict(ticket='/t.md', outcome='/o', question='question create',
                                                             feedback=None))
        self.assertIn('assignment block-ticket', factory['delivery']['operations'])

    def test_init_and_handover_identity(self):
        for role, assigned, record in ((None, None, None), (None, None, '/a'), (None, '/a', '/a'), ('ticket_orchestrator', '/a', '/a')):
            model.require_assigned_record(role, assigned, record)
        for role, assigned, record in (('ticket_orchestrator', '/a', None), ('ticket_orchestrator', None, None), (None, '/a', '/b'),
                                       ('ticket_orchestrator', None, '/b')):
            with self.subTest(role=role, assigned=assigned, record=record):
                refuses(self, 'dispatch_identity', model.require_assigned_record, role, assigned, record)
        pinned = dict(run='r', ticket='T', factory_run='/j')
        for factory in (None, '/j'):
            model.require_pinned_run(pinned, 'r', 'T', factory)
        for run, ticket, factory in (('q', 'T', None), ('r', 'U', None), ('r', 'T', '/k')):
            with self.subTest(run=run, ticket=ticket, factory=factory):
                refuses(self, 'invalid_layout', model.require_pinned_run, pinned, run, ticket, factory)
        refuses(self, 'dispatch_identity', model.require_assigned_owner, 'a', 'b')
        self.assertEqual(model.initial_ownership(1), [(1, False)])
        self.assertEqual(model.initial_ownership(2), [(1, True), (2, False)])
        model.require_successor_pin(dict(digest='d'), ['pin'])
        model.require_successor_pin(None, [])
        refuses(self, 'invalid_recovery', model.require_successor_pin, dict(digest='d'), [])
        refuses(self, 'dispatch_identity', model.require_latest_assignment, 2, 3)
        refuses(self, 'dispatch_identity', model.require_advancing, 2, [dict(attempt=2)])
        model.require_replacement_owner(dict(owner='o', sha256='d'), 'o', 'd')
        for owner, digest in (('o', 'e'), ('p', 'd')):
            refuses(self, 'dispatch_identity', model.require_replacement_owner, dict(owner='o', sha256='d'), owner, digest)
        refuses(self, 'review_independence', model.require_independent, 'o', 'o', lambda: False)
        model.require_independent('o', 'o', lambda: True)
        model.require_independent('w', 'o', never)

    def test_which_ticket_a_folder_holds_a_delivery_of(self):
        with tempfile.TemporaryDirectory() as folder:
            run, pin, brief = Path(folder), '{"ticket": "DEM-T-001"}', '---\nticket: DEM-T-001\n---\n'
            for files, found in (
                    ({'layout.json': pin, 'ticket-run.md': brief}, {'DEM-T-001'}), ({'ticket-run.md': brief.replace('DEM-T-001', "'DEM-T-001'  # One")}, {'DEM-T-001'}),
                    ({'layout.json': pin, 'ticket-run.md': brief.replace('001', '002')}, None), ({'ticket-run.md': '---\nticket: DEM-T-001\n'}, None),
                    ({'layout.json': pin, 'factory-record': '/plan/factory/DEM-T-002/delivery.json\n'}, None)):
                for name, text in files.items():
                    (run / name).write_text(text)
                with self.subTest(files=files):
                    if found:
                        self.assertEqual(model.delivered(run, json.loads), found)
                    else:  # Records that disagree, or were cut short, name no ticket.
                        self.assertRaises(ValueError, model.delivered, run, json.loads)
                for name in files:
                    (run / name).unlink()
            run.chmod(0o600)
            try:
                self.assertRaises(PermissionError, model.delivered, run, json.loads)
            finally:
                run.chmod(0o700)

    def test_brief_writers(self):
        factory = dict(factory_run='/j')
        env = dict(SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator', SOFTWARE_FACTORY_WORKER_NAME='o',
                   SOFTWARE_FACTORY_ASSIGNMENT_ID='o-01')
        model.require_brief_writer(factory, 'o', dict(attempt=1), env, TICKET)
        model.require_brief_writer(factory, 'o', dict(attempt=1), dict(env, SOFTWARE_FACTORY_DISPATCH='/d'), TICKET)
        refuses(self, 'dispatch_identity', model.require_brief_writer, factory, 'o', dict(attempt=2), env, TICKET)
        # ADR-014: a process launched for another dispatch is not the owner, for the brief as for submission.
        other = dict(env, SOFTWARE_FACTORY_DISPATCH='/other')
        refuses(self, 'dispatch_identity', model.require_brief_writer, factory, 'o', dict(attempt=1), other, TICKET)
        refuses(self, 'dispatch_identity', model.require_ticket_owner, TICKET, dict(owner='o', attempt=1, sha256=DIGEST),
                other)
        standalone = dict(factory_run=None, record='/rec', run='r', ticket='T')
        for env in ({}, dict(SOFTWARE_FACTORY_COMPONENT='factory_orchestrator', SOFTWARE_FACTORY_WORKER_NAME='o')):
            model.require_brief_writer(standalone, 'o', {}, env)
        for name in ('COMPONENT', 'WORKER_NAME', 'DELIVERY_RECORD', 'RUN_ID', 'TICKET_ID'):
            with self.subTest(name=name):
                refuses(self, 'dispatch_identity', model.require_brief_writer, standalone, 'o', {}, {'SOFTWARE_FACTORY_' + name: 'other'})

    def test_a_brief_is_the_pinned_runs(self):
        pinned = dict(record='/rec', run='r', ticket='T')
        for body in (None, 'Text'):
            model.require_pinned_brief(pinned, pinned, body)
        refuses(self, 'invalid_brief', model.require_pinned_brief, pinned, pinned, ' ')
        resumable = dict(pinned, rounds=[])
        model.require_resumable_brief(resumable, '/rec', pinned)
        refuses(self, 'brief_invalid', model.require_resumable_brief, dict(resumable, rounds=None), '/rec', pinned)
        for name in pinned:
            with self.subTest(name=name):
                refuses(self, 'invalid_brief', model.require_pinned_brief, dict(pinned, **{name: 'other'}), pinned)
                refuses(self, 'brief_invalid', model.require_resumable_brief, dict(resumable, **{name: 'other'}), '/rec', pinned)

    def test_route_corrections(self):
        self.assertEqual(model.correction_scope(True, None, False), 'ticket')
        self.assertIsNone(model.correction_scope(True, None, True))
        self.assertIsNone(model.correction_scope(False, None, False))
        for staged in (True, False):
            self.assertEqual(model.correction_scope(True, 'slice-01', staged), 'slice-01')
        refuses(self, 'invalid_route', model.correction_scope, False, 'ticket', False)

    def test_resume_findings(self):
        item = dict(assignment='a', attempt=1, writer='w', sha256=DIGEST, dispatch='/d', outcome='/o')
        self.assertTrue(model.assignment_identity(item, '/d', '/o'))
        for wrong in (dict(assignment=None), dict(writer=None), dict(attempt='1'), dict(dispatch='/x'), dict(outcome='/x'),
                      dict(sha256=None), dict(sha256='a' * 63)):
            with self.subTest(wrong=wrong):
                self.assertFalse(model.assignment_identity(dict(item, **wrong), '/d', '/o'))
        model.owner_assigned('w', [dict(owner='o')], never)
        model.owner_assigned('o', [dict(owner='o')], lambda: True)
        refuses(self, 'review_independence', model.owner_assigned, 'o', [dict(owner='o')], lambda: False)
        for actual, status, role, accepted in (('x', 'COMPLETE', 'verifier', True), ('x', 'COMPLETE', 'reviewer', False),
                                               ('y', 'COMPLETE', 'verifier', False), ('x', 'BLOCKED', 'verifier', False)):
            self.assertEqual(model.accepts_outcome('x', actual, status, role), accepted)
        self.assertIn('REQUEST_CHANGES', model.RECOGNIZED_OUTCOMES)
        violation, judgment = model.retry_findings('compile', dict(unknown=True, haltEquivalent=True))
        self.assertEqual(violation['code'], 'retry_unknown')
        self.assertIn('compile', judgment)
        self.assertEqual(model.retry_findings('compile', dict(unknown=False, haltEquivalent=False)), (None, None))


if __name__ == '__main__':
    unittest.main()
