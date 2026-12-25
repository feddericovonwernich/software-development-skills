"""TicketDelivery's report rules (delivery/ticket/model/reports.py), asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule on its own.
"""
import sys
import unittest

from support.cli import FACTORY
from support.ticket import TICKET, never, refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket as model


class ReportTest(unittest.TestCase):
    PINNED = dict(record='/rec', run='r', ticket='T-1')

    def test_a_report_revision_is_the_pinned_deliverys(self):
        self.assertTrue(model.report_index_valid(dict(self.PINNED, reports=[]), self.PINNED))
        for wrong in (dict(reports='x'), dict(run='other'), dict(record='/other'), dict(ticket='T-2')):
            self.assertFalse(model.report_index_valid(dict(self.PINNED, **wrong), self.PINNED), wrong)
        link = dict(path='report-1.md', sha256='s')
        self.assertTrue(model.report_link_valid(link, 'report-1.md'))
        for wrong in ('report-1.md', dict(link, path='report-2.md'), dict(link, sha256=None)):
            self.assertFalse(model.report_link_valid(wrong, 'report-1.md'), wrong)
        history = [dict(owner='o', after_reports=0), dict(owner='p', after_reports=1)]
        self.assertEqual([model.report_owner(history, number) for number in (1, 2)], ['o', 'p'])
        self.assertEqual([model.ticket_owner(dict(owner='o', **owned)) for owned in ({}, dict(ownership=history))], ['o', 'p'])
        report = dict(self.PINNED, writer='o', status='COMPLETE')
        self.assertTrue(model.report_valid(report, 'Text', self.PINNED, 'o'))
        self.assertFalse(model.report_valid(report, ' ', self.PINNED, 'o'))
        for wrong in (dict(run='other'), dict(writer='p'), dict(status='PARTIAL')):
            self.assertFalse(model.report_valid(dict(report, **wrong), 'Text', self.PINNED, 'o'), wrong)

    def test_what_a_submitted_report_must_say(self):
        for status, body, final in (('COMPLETE', 'Text', True), ('BLOCKED', 'Text', True), ('PARTIAL', 'Text', False), ('COMPLETE', ' ', False)):
            self.assertEqual(model.report_final(dict(status=status), body), final)
        complete = dict(status='COMPLETE', closure_sha256='a' * 64, checks=['c'], revision='r')
        for closing in (complete, dict(status='BLOCKED')):
            self.assertTrue(model.report_closes(closing))
        for wrong in (dict(closure_sha256='a' * 63), dict(closure_sha256='g' * 64), dict(checks=[]), dict(revision='')):
            self.assertFalse(model.report_closes(dict(complete, **wrong)), wrong)
        owned = dict(ownership=[dict(attempt=1), dict(attempt=2)])
        for fields, brief, valid in ((dict(), {}, True), (dict(attempt=2), owned, True), (dict(attempt=1), owned, False),
                                     (dict(attempt=2.0), owned, False), (dict(attempt=2), {}, False)):
            self.assertEqual(model.report_attempt_valid(dict(complete, **fields), brief), valid, fields)
        self.assertTrue(model.report_attempt_valid(dict(status='BLOCKED', attempt=1), owned))
        for status, handoff, omits in (('COMPLETE', {}, True), ('COMPLETE', dict(dispatch='/d'), False), ('BLOCKED', dict(dispatch='/d'), True)):
            self.assertIs(model.report_omits_handoff(dict(status=status, **handoff)), omits)


class BlockedTest(unittest.TestCase):
    def test_blocked_report_and_link(self):
        fields = model.blocked_fields(TICKET, [], 'c')
        self.assertEqual((fields['writer'], fields['claim_sha256'], fields['status']), ('o', 'c', 'BLOCKED'))
        model.require_current_blocked(1, ['l'], 2, ['a', 'b'])
        for links, boundary in ((['l', 'm'], 2), (['l'], 1)):
            refuses(self, 'invalid_report', model.require_current_blocked, 1, links, boundary, ['a', 'b'])
        refuses(self, 'dispatch_identity', model.require_owner_attempt, dict(attempt=1), 2)
        model.require_owner_ticket(TICKET, dict(sha256=TICKET['sha256'], owner='o'))
        for owner in (dict(sha256='b' * 64, owner='o'), dict(sha256=TICKET['sha256'], owner='p')):
            refuses(self, 'dispatch_digest', model.require_owner_ticket, TICKET, owner)
        link = dict(expected=lambda: fields, path='/report', link_sha256='s', report_body=lambda: 'why')
        model.check_blocked_link({}, {}, 'why', **dict(link, expected=never, report_body=never))
        report, outcome = dict(fields, decision='d', preflight_ticket_sha256='p'), dict(
            fields, decision='d', preflight_ticket_sha256='p', report='/report', report_sha256='s')
        model.check_blocked_link(report, outcome, 'why', **link)
        refuses(self, 'invalid_resume', model.check_blocked_link, report, outcome, 'other', **link)
        for wrong in (dict(writer='p'), dict(decision='e'), dict(preflight_ticket_sha256='q'), dict(report='/other'), dict(report_sha256='t')):
            with self.subTest(outcome=wrong):
                refuses(self, 'invalid_resume', model.check_blocked_link, report, dict(outcome, **wrong), 'why', **link)
        # One side alone that names the other is no link.
        for one, other in ((dict(report, writer='p'), outcome), ({}, outcome), (report, {})):
            refuses(self, 'invalid_resume', model.check_blocked_link, one, other, 'why', **link)


if __name__ == '__main__':
    unittest.main()
