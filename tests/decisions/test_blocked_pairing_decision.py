"""Does a BLOCKED handoff pair with its planning ticket's status? (ADR-036)

`assignment block-ticket` asks blocked_pairing before it publishes anything. `schedule check
--resume-journal`, `prepare-replacement` and `run handover` ask require_resumable_status before they resume,
and `retry reset-request` and `reset-apply` ask it before they renew a budget. Before ADR-036 publication
asked nothing after start, so an In Progress ticket published a handoff that nothing would resume: issue #178.

For every status and round history: a handoff that publication accepts resumes as it was recorded, a status
publication refuses never resumes, and an interrupted publication finishes exactly when its handoff would
resume: both ask paired(). Once the owner linked its handoff, which only block-ticket's identity marks, only a
replacement moves the ticket to In Progress, publishes a report or registers a round. `ticket reconcile-blocked`
moves only a started handoff's In Progress ticket to Blocked, the one status that then resumes.
"""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.ticket import (
    PREFLIGHT, STARTED, blocked_pairing, blocked_status_repair, handoff_identity, recorded_pairing, replay_pairing,
    require_generic_report, require_no_handoff, require_resumable_status,
)

STATUSES = ('Draft', 'Ready', 'In Progress', 'Blocked', 'Done', 'Cancelled')

TICKET = 'a' * 64


def published(status, inputs_only):
    """The report block-ticket would publish now, or None when it refuses."""
    try:
        pairing = blocked_pairing(status, lambda: inputs_only)
    except Failure as refusal:
        assert refusal.code == 'blocked_status', refusal.code
        return None
    return dict(status='BLOCKED', outcome='outcome.md', **({'preflight_ticket_sha256': TICKET} if pairing == PREFLIGHT else {}))


def resumes(status, report, inputs_only, ticket=TICKET):
    try:
        require_resumable_status(status, None, report, ticket, lambda: inputs_only)
    except Failure as refusal:
        assert refusal.code == 'invalid_resume', refusal.code
        return False
    return True


class BlockedPairingDecisionTest(unittest.TestCase):
    def test_what_publication_accepts_resumes_and_nothing_else_does(self):
        for status in STATUSES:
            for inputs_only in (True, False):
                with self.subTest(status=status, inputs_only=inputs_only):
                    report = published(status, inputs_only)
                    if report is None:
                        for recorded in (PREFLIGHT, STARTED):
                            other = dict(status='BLOCKED', outcome='outcome.md',
                                         **({'preflight_ticket_sha256': TICKET} if recorded == PREFLIGHT else {}))
                            self.assertFalse(resumes(status, other, inputs_only))
                    else:
                        self.assertTrue(resumes(status, report, inputs_only))
        self.assertIsNone(published('In Progress', True))  # The stranded state of #178.
        self.assertIsNone(published('Ready', False))  # Ready after production started.

    def test_an_interrupted_publication_finishes_exactly_when_its_handoff_would_resume(self):
        # block-ticket replays a linked report only while the ticket pairs as it recorded, bytes included;
        # otherwise the outcome it publishes would leave a handoff nothing resumes (review of #179).
        preflight, started = published('Ready', True), published('Blocked', False)
        malformed = (dict(preflight, outcome=None), {k: v for k, v in preflight.items() if k != 'outcome'},
                     dict(preflight, preflight_ticket_sha256=None), dict(started, outcome=None))
        for report in (preflight, started, *malformed):
            for status in STATUSES:
                for inputs_only in (True, False):
                    for ticket in (TICKET, 'b' * 64):
                        with self.subTest(report=report, status=status, inputs_only=inputs_only, ticket=ticket):
                            try:
                                replay_pairing(report, status, ticket, lambda: inputs_only)
                                finished = True
                            except Failure as refusal:
                                self.assertEqual(refusal.code, 'blocked_status')
                                finished = False
                            self.assertEqual(finished, resumes(status, report, inputs_only, ticket))

    def test_only_a_replacement_continues_a_ticket_whose_handoff_is_linked(self):
        # Only block-ticket's identity marks the handoff, so a standalone owner's or a mistaken BLOCKED report never
        # holds a ticket (review of #179), and a later revision does not hide the handoff before it.
        owner = dict(attempt=1, owner='original', after_reports=0, dispatch='/d.md', sha256='d' * 64)
        identity = handoff_identity(owner, '/outcome-01.md', 'c' * 64)
        handoff = dict(status='BLOCKED', attempt=1, dispatch='/d.md', dispatch_sha256='d' * 64, claim_sha256='c' * 64,
                       outcome='/outcome-01.md')
        revision = dict(status='BLOCKED')
        for action in ('In Progress', 'report', 'round'):
            for reports in ([handoff], [handoff, revision], [revision, handoff]):
                with self.subTest(action=action, reports=reports), self.assertRaises(Failure) as refused:
                    require_no_handoff(reports, identity, action)
                self.assertEqual(refused.exception.code, 'blocked_status')
            for reports, bound in (([], identity), ([revision], identity), ([dict(handoff, status='COMPLETE')], identity),
                                   ([dict(handoff, outcome='/other.md')], identity),
                                   ([dict(handoff, dispatch_sha256='e' * 64)], identity), ([dict(handoff, attempt=2)], identity),
                                   ([{k: v for k, v in handoff.items() if k != 'claim_sha256'}], identity),
                                   ([handoff], handoff_identity(dict(owner='original', after_reports=0), None, None))):
                with self.subTest(action=action, reports=reports, bound=bound):
                    require_no_handoff(reports, bound, action)

    def test_a_recorded_pairing_never_resumes_under_the_other(self):
        preflight = published('Ready', True)
        started = published('Blocked', False)
        self.assertEqual((recorded_pairing(preflight), recorded_pairing(started)), (PREFLIGHT, STARTED))
        self.assertFalse(resumes('Blocked', preflight, True))
        self.assertFalse(resumes('Ready', started, True))

    def test_repair_moves_only_an_accepted_started_handoff_to_the_status_that_resumes(self):
        accepted = dict(handoff=dict(outcome_status='BLOCKED'))
        started = published('Blocked', False)
        self.assertIs(blocked_status_repair(accepted, lambda: started, lambda: 'In Progress'), True)
        self.assertIs(blocked_status_repair(accepted, lambda: started, lambda: 'Blocked'), False)
        self.assertTrue(resumes('Blocked', started, False))
        for entry, report, status, code in (
                ({}, started, 'In Progress', 'execution_held'),
                (dict(handoff=dict(outcome_status='COMPLETE')), started, 'In Progress', 'execution_held'),
                (accepted, published('Ready', True), 'In Progress', 'invalid_resume'),
                (accepted, dict(started, status='COMPLETE'), 'In Progress', 'invalid_report'),
                (accepted, started, 'Ready', 'invalid_transition'),
                (accepted, started, 'Done', 'invalid_transition')):
            with self.subTest(entry=entry, status=status, code=code):
                with self.assertRaises(Failure) as refused:
                    blocked_status_repair(entry, lambda: report, lambda: status)
                self.assertEqual(refused.exception.code, code)

    def test_only_block_ticket_writes_a_handoff_s_fields(self):
        identity = handoff_identity(dict(attempt=1, dispatch='/d.md', sha256='d' * 64), '/outcome-01.md', 'c' * 64)
        for field in ('outcome', 'dispatch', 'claim_sha256', 'report'):
            with self.subTest(field=field), self.assertRaises(Failure) as refused:
                require_generic_report({'status': 'BLOCKED', field: 'x'}, identity)
            self.assertEqual(refused.exception.code, 'invalid_report')
        require_generic_report({'status': 'BLOCKED', 'evidence': []}, identity)

    def test_a_handoff_whose_launch_claim_is_gone_holds_the_ticket(self):
        owner = dict(attempt=1, dispatch='/d.md', sha256='d' * 64)
        handoff = dict(status='BLOCKED', attempt=1, dispatch='/d.md', dispatch_sha256='d' * 64, claim_sha256='c' * 64,
                       outcome='/outcome-01.md')
        with self.assertRaises(Failure) as refused:
            require_no_handoff([handoff], handoff_identity(owner, '/outcome-01.md', None), 'round')
        self.assertEqual(refused.exception.code, 'launch_claim_invalid')
        require_no_handoff([dict(handoff, attempt=2)], handoff_identity(owner, '/outcome-01.md', None), 'round')
        with self.assertRaises(Failure) as refused:
            require_no_handoff([handoff], handoff_identity(owner, '/outcome-01.md', 'e' * 64), 'round')
        self.assertEqual(refused.exception.code, 'launch_claim_invalid')
        unclaimed = {key: value for key, value in handoff.items() if key != 'claim_sha256'}
        require_no_handoff([unclaimed], handoff_identity(owner, '/outcome-01.md', 'c' * 64), 'round')
        require_generic_report({'status': 'BLOCKED', 'outcome': 'final/round-01/author/attempt-01/outcome.md'}, None)
