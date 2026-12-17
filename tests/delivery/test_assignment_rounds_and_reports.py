"""The round record and report rules the assignment commands ask GateRound and TicketDelivery.

Asked with plain values. The commands' behavioural tests cover them end to end; these pin each rule on its own.
"""
import unittest

from support.assignment import SHA, ModelTest
from factorylib.delivery import gate, ticket


class RoundAndReportRulesTest(ModelTest):
    """The round record and report rules the assignment commands ask GateRound and TicketDelivery."""

    def test_round_records(self):
        fields = {'gate': 'code', 'scope': 'ticket', 'round': 1, 'run': 'u', 'ticket': 't', 'assignments': [],
                  'mode': 'full', 'decision': 'd', 'binding': SHA, 'record': 'r'}
        self.assertTrue(gate.round_shape_valid(fields))
        self.assertFalse(gate.round_shape_valid({**fields, 'round': 0}))
        opened = {'run': 'u', 'ticket': 't'}
        self.assertTrue(gate.round_pinned(fields, '/r.md', {'round': '/r.md'}, opened))
        self.assertFalse(gate.round_pinned(fields, '/s.md', {'round': '/r.md'}, opened))
        self.assertFalse(gate.round_pinned({**fields, 'binding': SHA.upper()}, '/r.md', {'round': '/r.md'}, opened))
        self.assertTrue(gate.accepted_digests_valid([{}, {'outcome_sha256': SHA}]))
        self.assertFalse(gate.accepted_digests_valid([{'outcome_sha256': 'x'}]))
        self.assertFalse(gate.accepted_digests_valid(['x']))
        self.assertTrue(gate.round_matches(fields, 'r', 'u', 't', 'code', None, 1))
        self.assertTrue(gate.round_matches({**fields, 'scope': 'plan'}, 'r', 'u', 't', 'code', 'plan', 1))
        self.assertFalse(gate.round_matches({**fields, 'scope': 'plan'}, 'r', 'u', 't', 'code', None, 1))
        self.assertFalse(gate.round_matches(fields, 'r', 'u', 't', 'code', None, 2))

    def test_reports(self):
        history = [{'owner': 'lead', 'after_reports': 0}, {'owner': 'next', 'after_reports': 1}]
        self.assertEqual(ticket.report_owner(history, 1), 'lead')
        self.assertEqual(ticket.report_owner(history, 2), 'next')
        self.assertEqual(ticket.ticket_owner({'owner': 'lead'}), 'lead')
        self.assertEqual(ticket.ticket_owner({'owner': 'lead', 'ownership': [{'owner': 'next'}]}), 'next')
        opened = {'record': 'r', 'run': 'u', 'ticket': 't'}
        self.assertTrue(ticket.report_index_valid({**opened}, opened))
        self.assertFalse(ticket.report_index_valid({**opened, 'reports': {}}, opened))
        self.assertTrue(ticket.report_link_valid({'path': 'final.md', 'sha256': SHA}, 'final.md'))
        self.assertFalse(ticket.report_link_valid({'path': 'other.md', 'sha256': SHA}, 'final.md'))
        report = {**opened, 'writer': 'lead', 'status': 'COMPLETE'}
        self.assertTrue(ticket.report_valid(report, 'Body', opened, 'lead'))
        self.assertFalse(ticket.report_valid(report, ' ', opened, 'lead'))
        self.assertFalse(ticket.report_valid(report, 'Body', opened, 'next'))
        self.assertTrue(ticket.report_final({'status': 'BLOCKED'}, 'Body'))
        self.assertFalse(ticket.report_final({'status': 'PARTIAL'}, 'Body'))
        complete = {'status': 'COMPLETE', 'closure_sha256': SHA, 'checks': ['c'], 'revision': 'r'}
        self.assertTrue(ticket.report_closes(complete))
        self.assertTrue(ticket.report_closes({'status': 'BLOCKED'}))
        self.assertFalse(ticket.report_closes({**complete, 'closure_sha256': 'x'}))
        self.assertFalse(ticket.report_closes({**complete, 'checks': []}))
        brief = {'ownership': [{'attempt': 2}]}
        self.assertTrue(ticket.report_attempt_valid({'status': 'COMPLETE', 'attempt': 2}, brief))
        self.assertTrue(ticket.report_attempt_valid({'status': 'BLOCKED', 'attempt': 1}, brief))
        self.assertFalse(ticket.report_attempt_valid({'status': 'COMPLETE', 'attempt': 1}, brief))
        self.assertTrue(ticket.report_omits_handoff({'status': 'COMPLETE'}))
        self.assertFalse(ticket.report_omits_handoff({'status': 'COMPLETE', 'dispatch': '/d'}))
        self.assertTrue(ticket.report_omits_handoff({'status': 'BLOCKED', 'dispatch': '/d'}))


if __name__ == '__main__':
    unittest.main()
