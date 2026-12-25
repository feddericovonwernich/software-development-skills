"""Is this gate round approved? (#63: one approval per gate round)

Two surfaces used to answer it. `gate._test_approval`, which finds the approval
a test correction renews, and the earlier-approval check of `tests_correction`
counted a round whose seats each held an accepted APPROVED verdict.
`check_round`, behind `gate check` and `affected_decisions`, also requires
independent reviewers, the latest digest to be the accepted one, COMPLETE
outcomes, retained evidence and the binding. GateRound's round_approval is now
the one answer, fed by check_round's observations (ADR-011).

The CLI does not produce a round whose seats approve but whose check refuses:
dispatch prepare already refuses a reviewer who is not independent, and a
handoff is accepted only at its digest. So the losing input is simulated by
having check_round observe a reviewer who is not independent.
"""
import json
from pathlib import Path
import sys
from unittest.mock import patch

from support.cli import FACTORY
from support.closure import ClosureFixture
from support.handoff import metadata

sys.path.insert(0, str(FACTORY.parent))
from factorylib._layout import layout
from factorylib.cli import gate, review
from factorylib.core import Failure
from factorylib.delivery.gate import check_independence


class RoundApprovalDecisionTest(ClosureFixture):
    def setUp(self):
        super().setUp()
        self.review('architecture')
        self.approved = self.review('tests')
        # A later round over the same test bytes whose seats both approve.
        inputs = json.loads(Path(self.approved['manifest']).read_text())
        self.later = self.bound_review('tests', 'ticket', 6, 'full', inputs, self.originals['tests', 'ticket'])
        self.approve_round(self.later, self.final[1])
        self.opened = layout('open', self.record, '--worktree', self.root)

    def not_independent(self, latest, reviewers, authors):
        """check_round observes the later round's contextual reviewer as one of its authors."""
        if str(self.later.parent) in latest['contextual-a']['dispatch']:
            authors = {*authors, latest['contextual-a']['writer']}
        return check_independence(latest, reviewers, authors)

    def test_seats_that_approve_are_not_an_approval_the_check_refuses(self):
        later = str(self.later)
        self.assertEqual({review._validate(later, item['assignment'], item['attempt'])[0]['verdict']
                          for item in metadata(self.later)['assignments']}, {'APPROVED'})
        self.factory('review', 'check', later, '--binding', 'not-a-digest', status=1, violation='invalid_binding')
        # A review cannot derive a production history from its own round or later rounds.
        brief = metadata(self.delivery / 'ticket-run.md')
        fields = dict(metadata(self.later), round=3)
        inputs = json.loads(Path(fields['manifest']).read_bytes())
        with self.assertRaises(Failure) as refused:
            review.producers(fields, brief, brief['rounds'][:-1], self.opened, inputs, derive=True)
        self.assertEqual(refused.exception.code, 'invalid_round')
        self.assertTrue(review.approval(later, metadata(self.later)['binding'])['approved'])
        self.assertEqual(gate._test_approval(self.opened, ('tests', 'ticket'), {})[1], later)
        with patch.object(review, 'check_independence', self.not_independent):
            decision = review.approval(later, metadata(self.later)['binding'])
            self.assertEqual((decision['approved'], decision['invalid'], decision['failure'].code),
                             (False, True, 'review_independence'))
            # The test correction renews the earlier, real approval of the same bytes, not the refused round.
            self.assertEqual(gate._test_approval(self.opened, ('tests', 'ticket'), {})[1], self.approved['path'])
            # So does the renewal: before ADR-011 it picked the refused round and failed with its reason.
            active = metadata(self.delivery / 'ticket-run.md')['routes'][-1]
            affected = gate.affected_decisions(self.opened, active, False, 'ticket', True)
            self.assertEqual([entry['path'] for entry in affected], [self.approved['path']])
