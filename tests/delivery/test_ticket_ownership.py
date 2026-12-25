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
    def each_refuses(self, code, rule, facts, *changes):
        """The rule accepts the facts, and refuses them once any one change is made."""
        rule(**facts)
        for change in changes:
            with self.subTest(rule=rule.__name__, change=change):
                refuses(self, code, rule, **dict(facts, **change))

    @staticmethod
    def each(name, value, *changes):
        """One change of the fact per row: the value with these fields replaced."""
        return [{name: dict(value, **change)} for change in changes]

    def test_dispatch_identity(self):
        self.assertEqual(model.orchestrator(dict(writer='w', orchestrator='o')), 'o')
        refuses(self, 'dispatch_identity', model.orchestrator, dict(writer='o', orchestrator='o'))
        self.assertEqual(model.ticket_dispatch_attempt('ticket-dispatch.md'), 1)
        self.assertEqual(model.ticket_dispatch_attempt('ticket-dispatch-03.md'), 3)
        self.assertIsNone(model.ticket_dispatch_attempt('ticket-dispatch-3.md'))
        pin = dict(run='r', ticket='T', attempt=1)
        self.each_refuses('dispatch_identity', model.require_dispatch_pin, dict(pin, fields=pin),
                          *self.each('fields', pin, dict(run='s'), dict(ticket='U'), dict(attempt=2)))
        refs = dict(branch='b', base='main')
        self.each_refuses('dispatch_identity', model.check_dispatch_refs, dict(fields=refs), *self.each(
            'fields', refs, *(dict(branch=value) for value in (None, 5, '', ' b', 'a\tb', 'a\x7fb')), dict(base='')))
        identity = dict(run='r', attempt=1)
        fields = dict(identity, dispatch='/d')
        self.each_refuses('dispatch_identity', model.require_dispatch_identity,
                          dict(fields=fields, identity=identity, dispatch='/d'),
                          *self.each('fields', fields, dict(dispatch='/x'), dict(run='s'), dict(attempt=True)))
        model.require_dispatch_identity(identity, identity, '/d')  # An older dispatch names no path of its own.
        original = dict(repository='a', branch='b', base='c', base_revision='d')
        self.each_refuses('dispatch_identity', model.require_preserved_refs, dict(fields=original, original=original),
                          *self.each('fields', original, *({name: 'x'} for name in original)))
        refuses(self, 'dispatch_identity', model.require_no_answer_binding, dict(answer_binding={}))

    def test_launch_claims(self):
        expected = dict(dispatch='/d', name='o', attempt=1)
        for claim, uncertain in ((None, True), (dict(state='unknown'), True), (dict(status='unknown'), True), (expected, False)):
            with self.subTest(claim=claim):
                self.assertIs(model.launch_claim(claim), uncertain)
        for claim, differs in ((expected, False), (dict(expected, feedback='/f', execution_id='e', generation=2), False),
                               (dict(dispatch='/d', name='o'), False),  # An older claim records no attempt.
                               (dict(dispatch='/d', attempt=1), True), (dict(expected, name='x'), True),
                               (dict(expected, attempt=True), True), (dict(expected, extra=1), True)):
            with self.subTest(claim=claim, expected=expected):
                self.assertIs(model.launch_claim(claim, expected), differs)
        # ADR-013: a ticket's claim names its feedback ledger. An older one names none; another ledger differs.
        built = model.ticket_claim(TICKET, 'o', DIGEST)
        self.assertEqual(built['feedback'], TICKET['feedback'])
        older = {key: built[key] for key in ('dispatch', 'record', 'outcome', 'name')}
        self.assertFalse(model.launch_claim(older, built))
        self.assertTrue(model.launch_claim(dict(older, feedback='/other'), built))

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
        self.each_refuses('invalid_resume', model.blocked_reconciliation, dict(saved=saved), dict(saved=None), *self.each(
            'saved', saved, dict(ok=False), dict(violations=['x']), dict(data=None), *self.each(
                'data', prior, dict(status='missing_outcome'), dict(outcome_status='COMPLETE'), dict(launch_claim_present=False),
                dict(attempt='1'), dict(dispatch_sha256=None), dict(outcome_sha256=None))))
        model.require_reconciled_ticket(prior, 'r', 'T', '/rec')
        refuses(self, 'invalid_resume', model.require_reconciled_ticket, prior, 'r', 'U', '/rec')
        rows = [(1, '/d1', {}, 'a-01'), (2, '/d2', {}, 'b-02')]
        distinct = model.require_distinct_replacement
        distinct('c', dict(orchestrator='b'), 'c-03', 3, lambda: rows)
        distinct('b', dict(orchestrator='a'), 'b-02', 2, lambda: rows)  # Preparing the same replacement again.
        refuses(self, 'dispatch_identity', distinct, 'b', dict(orchestrator='b'), 'b-03', 3, never)
        refuses(self, 'dispatch_identity', distinct, 'a', dict(orchestrator='b'), 'a-01', 3, lambda: rows)

    def test_ownership_history(self):
        history = [dict(owner='o', after_reports=0), dict(owner='p', after_reports=1)]
        self.assertEqual(model.recorded_ownership(dict(owner='o')), (history[:1], True))
        self.assertEqual(model.recorded_ownership(dict(owner='o', ownership=history)), (history, False))
        self.assertEqual(model.recorded_owners(dict(owner='o', ownership=history)), ['o', 'o', 'p'])
        brief = dict(owner='o', ownership=history, reports=[])
        self.each_refuses('invalid_brief', model.recorded_ownership, dict(brief=brief), *self.each(
            'brief', brief, dict(ownership={}), dict(reports={}), dict(owner=None)))
        self.each_refuses('invalid_brief', model.recorded_owners, dict(brief=brief), *self.each(
            'brief', brief, dict(ownership=['p']), dict(ownership=[dict(owner=' ')])))
        entry = dict(attempt=2, after_reports=1)
        step = dict(entry=entry, attempt=1, boundary=1, reports=['r'], factory_run='/j')
        self.assertEqual(model.ownership_step(**step), (2, 1))
        self.each_refuses('invalid_brief', model.ownership_step, step, dict(factory_run=None), dict(entry='p'), dict(attempt=2),
                          dict(boundary=2, reports=['r', 's']), dict(reports=[]),
                          *self.each('entry', entry, dict(attempt='2'), dict(after_reports=True)))
        opened = dict(run='r', ticket='T', factory_run='/j', record='/rec')
        fields = dict(opened, writer='w', orchestrator='o', attempt=2, outcome='/out')
        owned = dict(entry=dict(owner='o'), fields=dict(fields, answer_binding={}), attempt=2, opened=opened, outcome='/out')
        first = dict(owned, fields=dict(fields, attempt=1), attempt=1)
        self.each_refuses('dispatch_identity', model.require_owner_dispatch, owned, dict(entry=dict(owner='x')), dict(attempt=3),
                          dict(outcome='/x'), *self.each('opened', opened, dict(run='s'), dict(record='/x')))
        self.each_refuses('dispatch_identity', model.require_owner_dispatch, first,
                          dict(fields=dict(first['fields'], answer_binding={})))
        self.each_refuses('invalid_brief', model.require_original_owner, dict(history=history, brief=dict(owner='o')),
                          dict(brief=dict(owner='p')), dict(history=[dict(owner='o', after_reports=1)]))

    def test_ticket_reconciliation(self):
        pin = dict(run='r', ticket='T', attempt=1, factory_run='/j', record='/rec', outcome='/out')
        self.each_refuses('dispatch_identity', model.require_pinned_ticket_dispatch, dict(pin, fields=pin), *self.each(
            'fields', pin, dict(run='s'), dict(ticket='U'), dict(attempt=2), dict(attempt=True), dict(factory_run='/k'),
            dict(record='/x'), dict(outcome='/x')))
        outcome = dict(writer='o', attempt=1, status='BLOCKED', run='r')
        for change, matches in (({}, True), (dict(record='/rec', status='COMPLETE'), True), (dict(status='DONE'), False), (dict(record='/x'), False),
                                (dict(attempt='1'), False), (dict(run='s'), False), (dict(writer='p'), False)):
            with self.subTest(change=change):
                self.assertIs(model.ticket_outcome_matches(dict(outcome, **change), dict(run='r'), '/rec', 'o'), matches)

    def test_current_scope(self):
        def dispatch(attempt, assignment):
            name = f'ticket-dispatch-0{attempt}.md'
            return attempt, type('Name', (), dict(name=name)), None, assignment, None, dict(outcome=f'/x/outcome-0{attempt}.md')
        first, second = dispatch(1, 'o-01'), dispatch(2, 'p-02')
        claims = ['ticket-dispatch-01.md.launch.json', 'ticket-dispatch-02.md.launch.json']
        owned = dict(attempts=[first], owner=dict(attempt=1, owner='o'), replacement=None, claims=claims[:1],
                     outcomes=['outcome-01.md'])
        self.each_refuses('invalid_resume', model.require_current_scope, owned, dict(claims=claims), dict(attempts=[], claims=[], outcomes=[]),
                          dict(attempts=[first, second]))
        replaced = dict(owned, attempts=[first, second], claims=claims, replacement=dict(attempt=2, orchestrator='p'))
        self.each_refuses('invalid_resume', model.require_current_scope, replaced,
                          *self.each('replacement', replaced['replacement'], dict(attempt=3), dict(orchestrator='o')),
                          dict(attempts=[first, dispatch(2, 'o-01')]), dict(outcomes=['outcome-02.md']))
        active = dict(sha256=DIGEST, owner='o')
        self.each_refuses('dispatch_identity', model.require_active_ticket, dict(ticket=TICKET, owner=active, outcome_exists=False),
                          dict(outcome_exists=True), *self.each('owner', active, dict(sha256='b'), dict(owner='p')))

    def test_blocked_resume(self):
        owner = dict(owner='o', attempt=1, after_reports=0)
        report = dict(status='BLOCKED', writer='o')
        data = dict(ownership=[owner], report=report, planning={'path': 'p'},
                    rounds=[dict(assignments=[dict(launchState='accepted'), dict(launchState='settled')])])
        run = dict(ok=True, data=data, brief=dict(reports=[dict(after_rounds=1)]))
        self.assertEqual(model.require_blocked_run(**run), (owner, report))
        self.each_refuses('invalid_resume', model.require_blocked_run, run, dict(ok=False),
                          dict(brief=dict(reports=[dict(after_rounds=0)])), *self.each(
                              'data', data, dict(planning=None), dict(report=None), dict(report=dict(report, status='COMPLETE')),
                              dict(report=dict(report, writer='p')), dict(ownership=[dict(owner='o', after_reports=0)]),
                              dict(ownership=[dict(owner, after_reports=1)]),
                              dict(rounds=[dict(assignments=[dict(launchState='claimed')])])))
        preflight = dict(preflight_ticket_sha256='x', outcome='o')
        resumable = model.require_resumable_status
        resumable('Blocked', None, {}, 'x', never)
        resumable('Blocked', 'Blocked', {}, 'x', never)
        resumable('Ready', None, preflight, 'x', lambda: True)
        for status, scheduled, linked, message in (
                ('Blocked', 'Ready', {}, 'differs from the pinned planning ticket'),
                ('Ready', None, preflight, 'unchanged Ready ticket'), ('Blocked', None, preflight, 'differs from the blocked handoff'),
                ('In Progress', None, {}, 'ticket reconcile-blocked')):
            with self.subTest(status=status, scheduled=scheduled):
                refusal = str(refuses(self, 'invalid_resume', resumable, status, scheduled, linked, 'x', lambda: False))
                self.assertIn(message, refusal)
                self.assertEqual('reconcile-blocked' in refusal, status == 'In Progress')
        handoff = dict(launch_claim_present=True, outcome_status='BLOCKED')
        matched = dict(matched=dict(ok=True, data=handoff), reconciliation=None, report={})
        self.each_refuses('invalid_resume', model.require_matched_blocked, matched, dict(reconciliation=handoff), dict(
            matched=dict(ok=False, data=handoff)), *({'matched': dict(ok=True, data=dict(handoff, **change))}
                                                   for change in (dict(launch_claim_present=False), dict(outcome_status='COMPLETE'))))
        self.each_refuses('invalid_resume', model.require_matched_blocked,
                          dict(matched, reconciliation=handoff, report=dict(outcome='/out')),
                          dict(reconciliation=dict(handoff, attempt=2)))

    def test_submission(self):
        owner = dict(owner='o', attempt=1, after_reports=0, sha256=DIGEST)
        report = dict(status='COMPLETE', writer='o', closure_sha256=DIGEST)
        completed = dict(report=report, owner=owner, links=[dict(after_rounds=1)],
                         rounds=[dict(assignments=[dict(launchState='accepted'), dict(launchState='settled')])])
        self.each_refuses('invalid_report', model.require_completed_report, completed, dict(report=None),
                          dict(owner=dict(owner, after_reports=1)), dict(links=[dict(after_rounds=0)]),
                          dict(rounds=[dict(assignments=[dict(launchState='claimed')])]), *self.each(
                              'report', report, dict(status='BLOCKED'), dict(writer='p'), dict(closure_sha256='x')))
        model.require_done_ticket(dict(status='Done', verificationReportSha256='s'), dict(sha256='s'))
        refuses(self, 'invalid_ticket', model.require_done_ticket, dict(status='Blocked'), dict(sha256='s'))
        refuses(self, 'invalid_report', model.require_done_ticket, dict(status='Done'), dict(sha256='s'))
        self.each_refuses('invalid_report', model.require_assigned_closure,
                          dict(verified=dict(record='/rec', report_sha256='s'), record='/rec', link=dict(sha256='s')),
                          dict(record='/x'), dict(link=dict(sha256='t')))
        env = dict(SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator', SOFTWARE_FACTORY_WORKER_NAME='o',
                   SOFTWARE_FACTORY_ASSIGNMENT_ID='o-01')
        self.each_refuses('dispatch_identity', model.require_ticket_owner, dict(ticket=TICKET, owner=owner, env=env), *self.each(
            'env', env, dict(SOFTWARE_FACTORY_COMPONENT='worker'), dict(SOFTWARE_FACTORY_WORKER_NAME='p'),
            dict(SOFTWARE_FACTORY_ASSIGNMENT_ID='o-02'), dict(SOFTWARE_FACTORY_ATTEMPT='2'), dict(SOFTWARE_FACTORY_DISPATCH='/other')),
            *self.each('ticket', TICKET, dict(sha256='b'), dict(orchestrator='p')))
        fields = dict(status='COMPLETE', attempt=1)
        self.each_refuses('invalid_report', model.require_report_fields, dict(report=dict(status='COMPLETE'), fields=fields),
                          dict(report=dict(status='BLOCKED')), dict(report=dict(attempt=True)))


if __name__ == '__main__':
    unittest.main()
