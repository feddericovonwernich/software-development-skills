"""What happens next after a reviewer rejects? (#63, EP-040)

In the incident a rejection was disputed, the coordinators read a fixer's budget
as a block on review, `block-ticket` refused without naming the legal step, and
nothing bounded asking again. Every surface now asks one owner (ADR-017):
GateRound's rejection_route, from the verdict's one recorded disposition.

VF-116 feeds one history to `objective inspect`, `continuity delivery`,
`dispatch prepare` and `reserve`, `review resolve` and `block-ticket`: an
untriaged rejection, a dispute with a live original reviewer, an exhausted
dispute and a real unknown-effect hold. They agree on the next action, its
actor and whether the ticket may be blocked.
"""
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from support.cli import FACTORY
from support.handoff import metadata
from support.review import ReviewFixture

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery.gate import corrections, rejection_route


class FindingDispositionDecisionTest(ReviewFixture):
    def surfaces(self, state='idle'):
        """The next action as objective inspect and continuity project it."""
        status = next(s for s in self.factory('objective', 'inspect', self.record)['reviews'])
        delivery = self.factory('continuity', 'delivery', self.record)
        self.assertEqual(delivery['state'], state)
        if state == 'idle':
            self.assertEqual(delivery['next'], {k: status['next'][k] for k in
                                                ('action', 'actor', 'canBlock', 'reason', 'command')}, delivery)
        return status

    def block(self, *decision, **expected):
        return self.factory('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body,
                            *decision, **expected)

    def prepare(self, review, role, assignment, attempt, **expected):
        return self.factory('dispatch', 'prepare', review, role, '--assignment', assignment, '--attempt', str(attempt),
                            '--body', self.body, **expected)

    def test_vf116(self):
        self.predecessor(live=True, journal=True)
        # Untriaged: the coordinator records a disposition; the ticket is not blocked for it.
        untriaged = self.surfaces()
        self.assertEqual((untriaged['next']['action'], untriaged['next']['canBlock']), ('triage', False))
        self.block('--decision', 'Owner decides', status=1, violation='review_recovery')
        self.factory('review', 'dispose', self.review, '--assignment', 'review-first', '--attempt', '1',
                     '--disposition', 'disputed_scope', '--reason', 'Integration belongs to a later gate',
                     '--finding', 'A1')

        # Disputed, with the original A live: a later round on the same binding, never the same round.
        disputed = self.surfaces()
        self.assertEqual((disputed['next']['action'], disputed['next']['nextRound'], disputed['next']['writer']),
                         ('open_round', 4, self.launch['name']))
        self.prepare(self.review, 'contextual-a', 'reassess', 2, status=1, violation='round_order')
        self.block('--decision', 'Owner decides', status=1, violation='review_recovery')

        inputs = json.loads(Path(metadata(self.review)['manifest']).read_bytes())
        originals = [self.delivery / item['path'] for item in inputs.pop('producers')]
        following = self.bound_review('architecture', 'ticket', 4, 'full', inputs, originals)
        self.current = self.prepare(following, 'contextual-a', 'review-again', 1)
        self.assertEqual(self.current['writer'], self.launch['name'])  # ADR-044: the live original keeps its name.
        before = self.resolve('continue')
        # The fresh seat rejects the same artifact and binding again: the dispute is exhausted.
        self.publish(following, 'fresh-b', self.evidence, verdict='REQUEST_CHANGES')
        exhausted = self.surfaces()
        self.assertEqual((exhausted['next']['action'], exhausted['next']['actor'], exhausted['next']['canBlock']),
                         ('adjudicate', 'owner', True))
        self.prepare(following, 'fresh-b', 'fresh-again', 2, status=1, violation='dispute_bound')
        held = self.resolve('hold')
        self.assertEqual((held['cause'], held['required_action']), ('dispute_bound', 'adjudicate'))
        with patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'):
            self.reserve(before, status=1, violation='dispute_bound')
        self.block(status=1, violation='decision_required')

        # A real unknown effect is a safe stop on every surface (ADR-005).
        self.factory('hold', 'record', self.record, 'unconfirmed-send', '--effect', 'remote write')
        # Continuity reports the delivery blocked by the effect; there is no next review action to take.
        stop = self.surfaces('blocked')
        self.assertEqual((stop['next']['action'], stop['next']['canBlock']), ('hold', True))
        self._transition('Blocked')
        self.block()

    def test_the_route_says_whether_the_rejection_is_disputed(self):
        facts = dict(record='r', round='round', number=3, binding='b', roles=['fresh-b'], attempts={'fresh-b': 2},
                     disputes=0, live=None, question=None)
        for disposition, action, disputed in (
                (None, 'triage', False), ('disputed_timing', 'rereview', True), ('disputed_scope', 'rereview', True),
                ('artifact_defect', 'correct', False), ('incomplete_binding', 'rebind', False),
                ('missing_publication', 'reconcile', False), ('external_hold', 'ask', False)):
            route = rejection_route(disposition, facts)
            asked = corrections(route, [dict(sha256='v', verdict='REQUEST_CHANGES', disposition=disposition)])
            self.assertEqual((route['action'], route['disputed'], bool(asked)),
                             (action, disputed, disposition in (None, 'artifact_defect')))
        self.assertEqual(rejection_route('external_hold', dict(facts, question={'path': 'q'}))['action'], 'hold')
        for disposition in (None, 'disputed_timing'):
            self.assertEqual(rejection_route(disposition, dict(facts, disputes=1))['action'], 'adjudicate')
        self.assertEqual(rejection_route('artifact_defect', dict(facts, disputes=1))['action'], 'correct')
