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


class BlockedTest(unittest.TestCase):
    def test_blocked_report_and_link(self):
        fields = model.blocked_fields(TICKET, [], 'c')
        self.assertEqual((fields['writer'], fields['claim_sha256'], fields['status']), ('o', 'c', 'BLOCKED'))
        model.require_current_blocked(1, ['l'], 2, ['a', 'b'])
        refuses(self, 'invalid_report', model.require_current_blocked, 1, ['l', 'm'], 2, ['a', 'b'])
        refuses(self, 'dispatch_identity', model.require_owner_attempt, dict(attempt=1), 2)
        refuses(self, 'dispatch_digest', model.require_owner_ticket, TICKET, dict(sha256='b' * 64, owner='o'))
        link = dict(expected=lambda: fields, path='/report', link_sha256='s', report_body=lambda: 'why')
        model.check_blocked_link({}, {}, 'why', **dict(link, expected=never, report_body=never))
        outcome = dict(fields, report='/report', report_sha256='s')
        model.check_blocked_link(dict(fields, outcome='/out'), outcome, 'why', **link)
        refuses(self, 'invalid_resume', model.check_blocked_link, dict(fields, outcome='/out'), outcome, 'other', **link)


if __name__ == '__main__':
    unittest.main()
