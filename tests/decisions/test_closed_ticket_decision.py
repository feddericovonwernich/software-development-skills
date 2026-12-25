"""What is left to do once verification closed the ticket? (ADR-008)

Nothing, until a new round reopens it: `objective inspect` says `closed` and
offers no action, so a resumed coordinator cannot mistake a finished delivery
for one awaiting review. TicketDelivery's `closed` answers it.
"""
import sys
import unittest

from support.cli import FACTORY
from support.closure import ClosureFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery.ticket import closed


class ClosedTicketDecisionTest(ClosureFixture):
    def inspect(self):
        return self.factory('objective', 'inspect', self.record)

    def test_closure_closes_the_ticket_until_a_new_round(self):
        self.review('final', mode='light')
        self.assertFalse(self.inspect()['closed'])
        self.prepare_closure(self.checks, '--baseline', 'red')
        self.assertTrue(self.inspect()['closed'])
        self.factory('round', 'create', self.record, 'code', '3', '--binding', 'a' * 64,
                     '--decision', 'Reopen for a late correction')
        self.assertFalse(self.inspect()['closed'])


class ClosedRuleTest(unittest.TestCase):
    def test_only_a_closure_after_the_last_round_closes(self):
        closure = dict(status='COMPLETE', closure_sha256='a' * 64)
        links = [dict(after_rounds=2)]
        self.assertTrue(closed(closure, links, ['r1', 'r2']))
        self.assertFalse(closed(closure, links, ['r1', 'r2', 'r3']))
        self.assertFalse(closed(dict(status='COMPLETE'), links, ['r1', 'r2']))
        self.assertFalse(closed(dict(closure, status='BLOCKED'), links, ['r1', 'r2']))
        self.assertFalse(closed(closure, [], []))
        self.assertFalse(closed(None, [], []))
