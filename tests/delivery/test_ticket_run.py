"""TicketDelivery's run and brief rules (delivery/ticket/model/run.py), asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule on its own.
"""
import sys
import unittest

from support.cli import FACTORY
from support.ticket import DIGEST, TICKET, never, refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket as model


class RunTest(unittest.TestCase):
    DATA = dict(planning_root='/p', worktree='/w')

    def test_access(self):
        self.assertEqual(model.assigned_attempt('ticket_orchestrator', '2', None), '2')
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
        refuses(self, 'dispatch_identity', model.require_assigned_record, 'ticket_orchestrator', '/a', None)
        model.require_assigned_record(None, None, None)
        refuses(self, 'invalid_layout', model.require_pinned_run, dict(run='r', ticket='T', factory_run='/j'), 'r', 'U', None)
        refuses(self, 'invalid_layout', model.require_pinned_run, dict(run='r', ticket='T', factory_run='/j'), 'r', 'T', '/k')
        refuses(self, 'dispatch_identity', model.require_assigned_owner, 'a', 'b')
        self.assertEqual(model.initial_ownership(1), [(1, False)])
        self.assertEqual(model.initial_ownership(3), [(1, True), (3, False)])
        refuses(self, 'invalid_recovery', model.require_successor_pin, dict(digest='d'), [])
        refuses(self, 'dispatch_identity', model.require_latest_assignment, 2, 3)
        refuses(self, 'dispatch_identity', model.require_advancing, 2, [dict(attempt=2)])
        refuses(self, 'dispatch_identity', model.require_replacement_owner, dict(owner='o', sha256='d'), 'o', 'e')
        refuses(self, 'review_independence', model.require_independent, 'o', 'o', lambda: False)
        model.require_independent('o', 'o', lambda: True)
        model.require_independent('w', 'o', never)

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
        model.require_brief_writer(standalone, 'o', {}, {})
        refuses(self, 'dispatch_identity', model.require_brief_writer, standalone, 'o', {},
                dict(SOFTWARE_FACTORY_RUN_ID='other'))
        pinned = dict(record='/rec', run='r', ticket='T')
        model.require_pinned_brief(pinned, pinned)
        refuses(self, 'invalid_brief', model.require_pinned_brief, pinned, pinned, ' ')
        refuses(self, 'brief_invalid', model.require_resumable_brief, dict(pinned, rounds=None), '/rec', pinned)

    def test_route_corrections(self):
        self.assertEqual(model.correction_scope(True, None, False), 'ticket')
        self.assertIsNone(model.correction_scope(True, None, True))
        self.assertEqual(model.correction_scope(True, 'slice-01', True), 'slice-01')
        refuses(self, 'invalid_route', model.correction_scope, False, 'ticket', False)

    def test_resume_findings(self):
        item = dict(assignment='a', attempt=1, writer='w', sha256=DIGEST, dispatch='/d', outcome='/o')
        self.assertTrue(model.assignment_identity(item, '/d', '/o'))
        self.assertFalse(model.assignment_identity(dict(item, attempt='1'), '/d', '/o'))
        refuses(self, 'review_independence', model.owner_assigned, 'o', [dict(owner='o')], lambda: False)
        self.assertTrue(model.accepts_outcome('x', 'x', 'COMPLETE', 'verifier'))
        self.assertFalse(model.accepts_outcome('x', 'x', 'COMPLETE', 'reviewer'))
        self.assertIn('REQUEST_CHANGES', model.RECOGNIZED_OUTCOMES)
        violation, judgment = model.retry_findings('compile', dict(unknown=True, haltEquivalent=True))
        self.assertEqual(violation['code'], 'retry_unknown')
        self.assertIn('compile', judgment)
        self.assertEqual(model.retry_findings('compile', dict(unknown=False, haltEquivalent=False)), (None, None))


if __name__ == '__main__':
    unittest.main()
