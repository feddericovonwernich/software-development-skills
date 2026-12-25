"""TicketDelivery's journal rules (delivery/ticket/model/journal.py), asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule on its own.
"""
import sys
import unittest

from support.cli import FACTORY
from support.ticket import DIGEST, never, refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket as model


class JournalTest(unittest.TestCase):
    PIN = dict(ticket='T-1', attempt=1, dispatch_sha256=DIGEST)

    def test_managed_journal_histories(self):
        self.assertTrue(model.legacy_journal(b'# Factory run\nrest'))
        self.assertFalse(model.legacy_journal(b'---\n'))
        fields = dict(journal='factory-v1', run='r', factory_run='/j', attempts=[self.PIN])
        blocked, other = dict(self.PIN, handoff=dict(outcome_sha256='o', outcome_status='BLOCKED')), dict(self.PIN, ticket='T-2')
        self.assertEqual(model.journal_histories(dict(fields, attempts=[blocked, other, dict(self.PIN, attempt=2)]), 'body', 'r', '/j'),
                         {'T-1': [blocked, dict(self.PIN, attempt=2)], 'T-2': [other]})
        for wrong in (dict(journal='factory-v2'), dict(run='other'), dict(factory_run='/k'), dict(attempts=None)):
            with self.subTest(wrong=wrong):
                refuses(self, 'invalid_journal', model.journal_histories, dict(fields, **wrong), 'body', 'r', '/j')
        refuses(self, 'invalid_journal', model.journal_histories, fields, ' ', 'r', '/j')
        for attempts in (['T-1'], [dict(self.PIN, attempt=True)], [dict(self.PIN, attempt=2)], [dict(self.PIN, dispatch_sha256='')],
                         [dict(self.PIN, handoff='o')], [dict(self.PIN, handoff={})], [self.PIN, dict(self.PIN, attempt=2)],
                         [dict(self.PIN, handoff=dict(outcome_sha256='o', outcome_status='COMPLETE')), dict(self.PIN, attempt=2)]):
            with self.subTest(attempts=attempts):
                refuses(self, 'invalid_journal', model.journal_histories, dict(fields, attempts=attempts), 'body', 'r', '/j')

    def test_saved_inputs_and_attempts(self):
        saved = dict(ok=True, violations=[], data=dict(attempt=1))
        self.assertEqual(model.saved_attempt(saved), dict(attempt=1))
        for wrong in (None, dict(saved, ok=False), dict(saved, violations=['v']), dict(saved, data=None), dict(saved, data=dict(attempt='1'))):
            with self.subTest(wrong=wrong):
                refuses(self, 'invalid_journal_input', model.saved_attempt, wrong)
        for value, number in (('1', 1), (999999, 999999)):
            self.assertEqual(model.attempt_number(value), number)
        for value in ('x', None, 0, 1000000):
            refuses(self, 'invalid_attempt', model.attempt_number, value)
        self.assertEqual(model.journal_attempt([self.PIN], None), 1)
        refuses(self, 'journal_conflict', model.journal_attempt, [], None)

    def test_pins(self):
        model.require_next_attempt(2, [self.PIN])
        refuses(self, 'journal_conflict', model.require_next_attempt, 3, [self.PIN])
        self.assertTrue(model.pin_appends([], 1, self.PIN))
        self.assertFalse(model.pin_appends([self.PIN], 1, self.PIN))
        refuses(self, 'journal_conflict', model.pin_appends, [self.PIN], 1, dict(self.PIN, ticket='T-2'))
        model.check_pin(dict(ticket='T-1', attempt=1, sha256=DIGEST), dict(self.PIN, handoff={}))
        refuses(self, 'dispatch_digest', model.check_pin, dict(ticket='T-1', attempt=1, sha256='b' * 64), self.PIN)
        model.require_current_pin([self.PIN], 1)
        for history, attempt in (([dict(self.PIN, handoff={})], 1), ([self.PIN], 2), ([], 1)):
            refuses(self, 'journal_conflict', model.require_current_pin, history, attempt)

    def test_replacement_resumes_the_blocked_original(self):
        previous = dict(orchestrator='a', handoff=dict(outcome_status='BLOCKED', outcome_sha256=DIGEST))
        self.assertEqual(model.require_replacement_resume(previous, dict(orchestrator='b'), lambda: DIGEST),
                         previous['handoff'])
        refuses(self, 'invalid_resume', model.require_replacement_resume, previous, dict(orchestrator='a'), never)
        refuses(self, 'invalid_resume', model.require_replacement_resume, previous, dict(orchestrator='b'), lambda: 'b' * 64)
        for unsettled in (dict(orchestrator='a'), dict(previous, handoff=dict(outcome_status='COMPLETE', outcome_sha256=DIGEST))):
            refuses(self, 'invalid_resume', model.require_replacement_resume, unsettled, dict(orchestrator='b'), never)

    def test_handoffs(self):
        accepted = dict(self.PIN, handoff=dict(outcome_sha256='o'))
        self.assertEqual(model.handoff_digest('reconcile', [accepted], 1, {}), (accepted, 'o'))
        self.assertEqual(model.handoff_digest('accept', [self.PIN], 1, dict(outcome_sha256='n')), (self.PIN, 'n'))
        self.assertEqual(model.handoff_digest('inspect', [self.PIN], 1, {}), (self.PIN, None))
        refuses(self, 'invalid_journal_input', model.handoff_digest, 'accept', [self.PIN], 1, {})
        refuses(self, 'journal_conflict', model.handoff_digest, 'reconcile', [self.PIN], 1, {})
        refuses(self, 'journal_conflict', model.handoff_digest, 'inspect', [self.PIN], 2, {})
        entry = dict(orchestrator='o', record='r', assignment='a', dispatch='d', outcome='out')
        data = dict(status='matched_outcome', launch_claim_present=True, writer='o', delivery_record='r',
                    assignment='a', dispatch='d', outcome='out')
        model.require_claimed_handoff(data, entry, 'x')
        refuses(self, 'journal_conflict', model.require_claimed_handoff, data, entry, None)
        for wrong in (dict(status='missing_outcome'), dict(launch_claim_present=False), dict(writer='w'), dict(delivery_record='s'),
                      dict(assignment='b'), dict(dispatch='e'), dict(outcome='other')):
            with self.subTest(wrong=wrong):
                refuses(self, 'journal_conflict', model.require_claimed_handoff, dict(data, **wrong), entry, 'x')
        for journaled in ({}, dict(handoff=dict(a=1))):
            model.require_same_handoff(journaled, dict(a=1))
        refuses(self, 'journal_conflict', model.require_same_handoff, dict(handoff=dict(a=1)), dict(a=2))

    def test_owner_report(self):
        owner = dict(attempt=1, sha256=DIGEST, after_reports=0)
        brief = dict(reports=[dict(after_rounds=1)], rounds=['r'])
        valid = dict(report=dict(status='BLOCKED'), owner=owner, attempt=1, entry=dict(dispatch_sha256=DIGEST), brief=brief, status='BLOCKED',
                     narrative='why')
        model.require_owner_report(**valid)
        for wrong in (dict(report=None), dict(owner=dict(owner, attempt=2)), dict(owner=dict(owner, sha256='b' * 64)),
                      dict(owner=dict(owner, after_reports=1)), dict(status='COMPLETE'), dict(brief=dict(brief, rounds=['r', 's'])),
                      dict(narrative=' ')):
            with self.subTest(wrong=wrong):
                refuses(self, 'invalid_report', model.require_owner_report, **{**valid, **wrong})


if __name__ == '__main__':
    unittest.main()
