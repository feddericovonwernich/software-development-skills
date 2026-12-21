"""May this ticket be blocked now?

The objective projection answers it for the coordinator (`canBlock` and the
next actions); `require_blockable` answers it when the ticket report is
published, whether through `assignment block-ticket`, a ticket transition or
an artifact. With an unknown-effect hold both ask TicketDelivery's
effects_unknown and agree (ADR-005): reconcile the effect, and the ticket may
stop meanwhile, as for an uncertain_effects impediment.
"""
from support.objective import ObjectiveFixture


class BlockabilityDecisionTest(ObjectiveFixture):
    def test_unknown_effect_hold_after_an_unsuccessful_attempt(self):
        self.prepare(1)
        self.assertEqual(self.no_progress(), 'NO_PROGRESS')
        self.call(*self.f.block, status=1, violation='recovery_required')
        self.call('hold', 'record', self.f.record, 'unconfirmed-send', '--effect', 'remote write')
        objective = self.inspect()
        self.assertEqual((objective['actions'], objective['canBlock']), (['reconcile'], True))
        # The hold records why; publishing the block report needs no separate --decision.
        self.transition('Blocked')
        self.call(*self.f.block)
