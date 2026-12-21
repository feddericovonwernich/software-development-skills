"""Does a BLOCKED handoff pair with its planning ticket's status? (ADR-036)

`assignment block-ticket` asks blocked_pairing before it publishes anything. `schedule check
--resume-journal`, `prepare-replacement` and `run handover` ask require_resumable_status before they resume,
and `retry reset-request` and `reset-apply` ask it before they renew a budget. Before ADR-036 publication
asked nothing after start, so an In Progress ticket published a handoff that nothing would resume: issue #178.

For every status and round history: a handoff that publication accepts resumes as it was recorded, a status
publication refuses never resumes, and an interrupted publication finishes exactly when its handoff would
resume. Once the owner linked its handoff, only a replacement moves the ticket to In Progress. `ticket reconcile-blocked` moves only a started handoff's
In Progress ticket to Blocked, the one status that then resumes.
"""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.ticket import (
    PREFLIGHT, STARTED, blocked_pairing, blocked_status_repair, recorded_pairing, replay_pairing,
    require_no_further_report, require_open_handoff, require_resumable_status,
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
        for recorded in (PREFLIGHT, STARTED):
            report = dict(status='BLOCKED', outcome='outcome.md',
                          **({'preflight_ticket_sha256': TICKET} if recorded == PREFLIGHT else {}))
            for status in STATUSES:
                for inputs_only in (True, False):
                    for ticket in (TICKET, 'b' * 64):
                        with self.subTest(recorded=recorded, status=status, inputs_only=inputs_only, ticket=ticket):
                            try:
                                replay_pairing(report, status, ticket, lambda: inputs_only)
                                finished = True
                            except Failure as refusal:
                                self.assertEqual(refusal.code, 'blocked_status')
                                finished = False
                            self.assertEqual(finished, resumes(status, report, inputs_only, ticket))

    def test_only_a_replacement_resumes_a_ticket_whose_handoff_is_linked(self):
        handoff = dict(status='BLOCKED', outcome='outcome.md')
        revision = dict(status='BLOCKED')  # A later report revision does not hide the handoff before it.
        for refuse in (lambda reports: require_open_handoff('In Progress', reports), require_no_further_report):
            for reports in ([handoff], [handoff, revision]):
                with self.subTest(reports=reports), self.assertRaises(Failure) as refused:
                    refuse(reports)
                self.assertEqual(refused.exception.code, 'blocked_status')
        for target, reports in (('In Progress', []), ('In Progress', [revision]),
                                ('In Progress', [dict(handoff, status='COMPLETE')]), ('Blocked', [handoff]),
                                ('Done', [handoff])):
            with self.subTest(target=target, reports=reports):
                require_open_handoff(target, reports)
        require_no_further_report([revision])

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
