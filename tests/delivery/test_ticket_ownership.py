"""TicketDelivery's ownership rules (delivery/ticket/model/ownership.py), asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule on its own.
"""
import sys
import unittest

from support.cli import FACTORY
from support.ticket import DIGEST, TICKET, never, refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket as model


class OwnershipTest(unittest.TestCase):
    def test_dispatch_identity(self):
        self.assertEqual(model.orchestrator(dict(writer='w', orchestrator='o')), 'o')
        refuses(self, 'dispatch_identity', model.orchestrator, dict(writer='o', orchestrator='o'))
        self.assertEqual(model.ticket_dispatch_attempt('ticket-dispatch.md'), 1)
        self.assertEqual(model.ticket_dispatch_attempt('ticket-dispatch-03.md'), 3)
        self.assertIsNone(model.ticket_dispatch_attempt('ticket-dispatch-3.md'))
        refuses(self, 'dispatch_identity', model.require_dispatch_pin, dict(run='r', ticket='T', attempt=2), 'r', 'T', 1)
        model.require_orchestrator_name('ticket-1')
        refuses(self, 'dispatch_identity', model.require_orchestrator_name, 'Ticket')
        model.check_dispatch_refs(dict(branch='b', base='main'))
        refuses(self, 'dispatch_identity', model.check_dispatch_refs, dict(branch=' b', base='main'))
        identity = dict(run='r', attempt=1)
        model.require_dispatch_identity(dict(identity, dispatch='/d'), identity, '/d')
        refuses(self, 'dispatch_identity', model.require_dispatch_identity, dict(identity, dispatch='/x'), identity, '/d')
        refuses(self, 'dispatch_identity', model.require_preserved_refs, dict(repository='a', branch='b', base='c'),
                dict(repository='a', branch='b', base='d'))
        refuses(self, 'dispatch_identity', model.require_no_answer_binding, dict(answer_binding={}))

    def test_launch_claims(self):
        expected = dict(dispatch='/d', name='o', attempt=1)
        self.assertTrue(model.launch_claim(None))
        self.assertTrue(model.launch_claim(dict(state='unknown')))
        self.assertFalse(model.launch_claim(dict(expected)))
        self.assertFalse(model.launch_claim(dict(expected), expected))
        self.assertTrue(model.launch_claim(dict(expected, name='x'), expected))
        self.assertTrue(model.launch_claim(dict(expected, extra=1), expected))

    def test_bodies(self):
        self.assertEqual(model.require_markdown('# Handoff\n', 'm'), '# Handoff\n')
        for body in ('', '---\nx', 'a\x01'):
            with self.subTest(body=body):
                self.assertEqual(str(refuses(self, 'invalid_body', model.require_markdown, body, 'm')), 'm')
        refuses(self, 'invalid_report', model.require_markdown, ' ', 'm', 'invalid_report')

    def test_replacements(self):
        prior = dict(status='matched_outcome', outcome_status='BLOCKED', launch_claim_present=True, attempt=1,
                     dispatch_sha256='d', outcome_sha256='o', run='r', ticket='T', delivery_record='/rec')
        saved = dict(ok=True, violations=[], data=prior)
        self.assertIs(model.blocked_reconciliation(saved), prior)
        refuses(self, 'invalid_resume', model.blocked_reconciliation, dict(saved, ok=False))
        model.require_reconciled_ticket(prior, 'r', 'T', '/rec')
        refuses(self, 'invalid_resume', model.require_reconciled_ticket, prior, 'r', 'U', '/rec')
        rows = [(1, None, None, 'a-01'), (2, None, None, 'b-02')]
        model.require_distinct_replacement('c', dict(orchestrator='b'), 'c-03', 3, lambda: rows)
        refuses(self, 'dispatch_identity', model.require_distinct_replacement, 'b', dict(orchestrator='b'), 'b-03', 3, never)
        refuses(self, 'dispatch_identity', model.require_distinct_replacement, 'a', dict(orchestrator='b'), 'a-01', 3,
                lambda: rows)

    def test_ownership_history(self):
        self.assertEqual(model.recorded_ownership(dict(owner='o')), ([dict(owner='o', after_reports=0)], True))
        refuses(self, 'invalid_brief', model.recorded_ownership, dict(owner='o', ownership={}))
        self.assertEqual(model.ownership_step(dict(attempt=2, after_reports=1), 1, 0, ['r'], '/j'), (2, 1))
        refuses(self, 'invalid_brief', model.ownership_step, dict(attempt=1, after_reports=0), 1, 0, [], '/j')
        refuses(self, 'invalid_brief', model.ownership_step, dict(attempt=2, after_reports=2), 1, 0, ['r'], '/j')
        opened = dict(run='r', ticket='T', factory_run='/j', record='/rec')
        fields = dict(opened, writer='w', orchestrator='o', attempt=2, outcome='/out')
        model.require_owner_dispatch(dict(owner='o'), fields, 2, opened, '/out')
        refuses(self, 'dispatch_identity', model.require_owner_dispatch, dict(owner='x'), fields, 2, opened, '/out')
        refuses(self, 'dispatch_identity', model.require_owner_dispatch, dict(owner='o'),
                dict(fields, attempt=1, answer_binding={}), 1, opened, '/out')
        refuses(self, 'invalid_brief', model.require_original_owner, [dict(owner='x', after_reports=0)], dict(owner='o'))

    def test_ticket_reconciliation(self):
        fields = dict(run='r', ticket='T', attempt=1, factory_run='/j', record='/rec', outcome='/out')
        model.require_pinned_ticket_dispatch(fields, 'r', 'T', 1, '/j', '/rec', '/out')
        refuses(self, 'dispatch_identity', model.require_pinned_ticket_dispatch, fields, 'r', 'T', 2, '/j', '/rec', '/out')
        outcome = dict(writer='o', attempt=1, status='BLOCKED', run='r')
        self.assertTrue(model.ticket_outcome_matches(outcome, dict(run='r'), '/rec', 'o'))
        self.assertFalse(model.ticket_outcome_matches(dict(outcome, status='DONE'), dict(run='r'), '/rec', 'o'))
        self.assertFalse(model.ticket_outcome_matches(dict(outcome, record='/x'), dict(run='r'), '/rec', 'o'))

    def test_current_scope(self):
        class Name(str):
            name = property(lambda self: str(self))
        rows = [(1, Name('ticket-dispatch.md'), None, 'o-01', None, dict(outcome='/x/outcome-01.md'))]
        owner = dict(attempt=1, owner='o')
        model.require_current_scope(rows, owner, None, ['ticket-dispatch.md.launch.json'], ['outcome-01.md'])
        refuses(self, 'invalid_resume', model.require_current_scope, rows, owner, None, ['other.launch.json'], [])
        refuses(self, 'invalid_resume', model.require_current_scope, rows, owner, dict(attempt=2, orchestrator='o'), [], [])
        model.require_active_ticket(TICKET, dict(sha256=DIGEST, owner='o'), False)
        refuses(self, 'dispatch_identity', model.require_active_ticket, TICKET, dict(sha256=DIGEST, owner='o'), True)

    def test_blocked_resume(self):
        owner = dict(owner='o', attempt=1, after_reports=0)
        data = dict(ownership=[owner], report=dict(status='BLOCKED', writer='o'), planning={'path': 'p'},
                    rounds=[dict(assignments=[dict(launchState='accepted')])])
        brief = dict(reports=[dict(after_rounds=1)])
        self.assertEqual(model.require_blocked_run(True, data, brief), (owner, data['report']))
        refuses(self, 'invalid_resume', model.require_blocked_run, False, data, brief)
        model.require_resumable_status('Blocked', None, {}, 'x', never)
        model.require_resumable_status('Ready', None, dict(preflight_ticket_sha256='x', outcome='o'), 'x', lambda: True)
        refuses(self, 'invalid_resume', model.require_resumable_status, 'Ready', None,
                dict(preflight_ticket_sha256='x', outcome='o'), 'x', lambda: False)
        refuses(self, 'invalid_resume', model.require_resumable_status, 'Blocked', 'Ready', {}, 'x', never)
        refuses(self, 'invalid_resume', model.require_resumable_status, 'Blocked', None,
                dict(preflight_ticket_sha256='x'), 'x', never)
        matched = dict(ok=True, data=dict(launch_claim_present=True, outcome_status='BLOCKED'))
        model.require_matched_blocked(matched, None, {})
        refuses(self, 'invalid_resume', model.require_matched_blocked, matched, matched['data'], {})

    def test_submission(self):
        owner = dict(owner='o', attempt=1, after_reports=0, sha256=DIGEST)
        report = dict(status='COMPLETE', writer='o', closure_sha256=DIGEST)
        rounds = [dict(assignments=[dict(launchState='settled')])]
        model.require_completed_report(report, owner, [dict(after_rounds=1)], rounds)
        refuses(self, 'invalid_report', model.require_completed_report, dict(report, closure_sha256='x'), owner,
                [dict(after_rounds=1)], rounds)
        model.require_done_ticket(dict(status='Done', verificationReportSha256='s'), dict(sha256='s'))
        refuses(self, 'invalid_ticket', model.require_done_ticket, dict(status='Blocked'), dict(sha256='s'))
        refuses(self, 'invalid_report', model.require_done_ticket, dict(status='Done'), dict(sha256='s'))
        refuses(self, 'invalid_report', model.require_assigned_closure, dict(record='/x', report_sha256='s'), '/rec',
                dict(sha256='s'))
        env = dict(SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator', SOFTWARE_FACTORY_WORKER_NAME='o',
                   SOFTWARE_FACTORY_ASSIGNMENT_ID='o-01')
        model.require_ticket_owner(TICKET, owner, env)
        refuses(self, 'dispatch_identity', model.require_ticket_owner, TICKET, owner,
                dict(env, SOFTWARE_FACTORY_DISPATCH='/other'))
        model.require_report_fields(dict(status='COMPLETE'), dict(status='COMPLETE', extra=1))
        refuses(self, 'invalid_report', model.require_report_fields, dict(attempt='1'), dict(attempt=1))


if __name__ == '__main__':
    unittest.main()
