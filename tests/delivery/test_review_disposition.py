"""A rejected review has one disposition and its own budget (ADR-016, ADR-017).

VF-110: a review is governed by its reviewers' prerequisite, never a producer's, and a rejected review is not a
stall. VF-111: a disputed rejection is reviewed again once; a defect is corrected; an untriaged rejection asks for
triage, and a repeated dispute on the same artifact and binding goes to the owner.
"""
import json
from pathlib import Path

from support.handoff import HandoffFixture, metadata
from support.retry import STRATEGY, UPGRADE, capability, seat_model, upgrade_reason

FIX, REVIEW, REVIEW_B = 'ac1-fix', 'ac1-review', 'ac1-review-b'
# The seats of the architecture gate's lanes that these tests upgrade (ADR-034).
SEATS = {'fixer': 'architecture', 'fresh-b': 'architectureReviewerB'}


class _Reviews(HandoffFixture):
    initial_gate = 'architecture'

    def setUp(self):
        super().setUp()
        self.body = self.root / 'body.md'
        self.body.write_text('Review AC1.\n')
        self.producer = Path(self.factory('round', 'create', self.record, 'architecture', '2', '--mode', 'full',
                                          '--decision', 'Produce AC1', '--binding', 'a' * 64)['round'])
        self.evidence = self.capture_evidence(self.producer)
        self.author = self.publish(self.producer, 'author', self.evidence)

    def open_review(self, *, exhausted_fixer=False):
        if exhausted_fixer:
            # The fixer's budget is spent before the review exists, as in the incident.
            self.exhaust(self.producer, 'fixer', FIX, 'fix')
        self.review = self.bound_review('architecture', 'ticket', 3, 'full',
                                        self.design_inputs(self.producer, self.evidence), [self.author])

    def status(self):
        status, = self.factory('objective', 'inspect', self.record)['reviews']
        return status

    def ledger(self):
        return {path: path.read_bytes() for path in sorted((self.delivery / 'retries').rglob('*')) if path.is_file()}

    def retry(self, prerequisite, assignment, attempt, disposition, *options, **expected):
        return self.factory('retry', 'record', self.record, prerequisite, '--assignment', assignment,
                            '--attempt', str(attempt), '--disposition', disposition, *options, **expected)

    def spend(self, round_file, role, prerequisite, prefix, number):
        """A dispatch that launched and stopped without publishing."""
        prepared = self.factory('dispatch', 'prepare', round_file, role, '--assignment', f'{prefix}-{number}',
                                '--attempt', str(number), '--writer', f'{prefix}-writer', '--body', self.body,
                                '--prerequisite', prerequisite)
        self.factory('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'])
        self.factory('dispatch', 'settle', prepared['dispatch'], '--authorized', '--writer-inactive',
                     '--reason', 'Exited without publishing')

    def exhaust(self, round_file, role, prerequisite, prefix, start=1):
        """Two stalls, the upgrade and the strategy, each spent: the budget is exhausted."""
        for number in range(start, 5):
            model = ('--actual-model', UPGRADE) if number >= 3 else ()
            if number == 3:
                disposition, target = capability(SEATS[role])
                self.retry(prerequisite, f'{prefix}-3', 3, disposition, '--model', target, *upgrade_reason(SEATS[role]))
            if number == 4:
                self.retry(prerequisite, f'{prefix}-4', 4, 'strategy', *STRATEGY)
            self.spend(round_file, role, prerequisite, prefix, number)
            self.retry(prerequisite, f'{prefix}-{number}', number, 'stalled', *model)


class SeatBoundUpgradeTest(_Reviews):
    """ADR-034: one prerequisite can govern lanes on different seats; an upgrade binds the seat it was reserved for."""

    def prepare(self, round_file, role, prefix, number, **expected):
        return self.factory('dispatch', 'prepare', round_file, role, '--assignment', f'{prefix}-{number}',
                            '--attempt', str(number), '--writer', f'{prefix}-writer', '--body', self.body,
                            '--prerequisite', REVIEW, **expected)

    def test_an_upgrade_reaches_only_the_seat_it_was_reserved_for(self):
        self.open_review()
        for number in (1, 2):
            self.spend(self.review, 'fresh-b', REVIEW, 'reader', number)
            self.retry(REVIEW, f'reader-{number}', number, 'stalled')
        before = self.ledger()
        # Architecture Reviewer B already runs its harness's upgrade target: it retains it (ADR-034).
        disposition, target = capability('architectureReviewerB')
        self.assertEqual((disposition, target), ('retained', UPGRADE))
        reserve = ('--model', target, *upgrade_reason('architectureReviewerB'))
        # The seat's harness decides the target and its lane's model is the prior: another seat's harness, an
        # invented prior or an upgrade where the lane is at its target are refused.
        self.retry(REVIEW, 'reader-3', 3, 'retained', *reserve, '--seat', 'architectureReviewerA',
                   status=1, violation='upgrade_not_allowed')
        self.retry(REVIEW, 'reader-3', 3, 'upgraded', *reserve, status=1, violation='upgrade_not_allowed')
        invented = [*reserve]
        invented[invented.index('--prior-model') + 1] = 'openai-codex/gpt-6.1-terra'
        self.retry(REVIEW, 'reader-3', 3, 'upgraded', *invented, status=1, violation='upgrade_not_allowed')
        # Only a seat a round's dispatch runs on can be reserved.
        for seat in ('ticketOrchestrator', 'factoryOrchestrator'):
            self.retry(REVIEW, 'reader-3', 3, 'retained', *reserve, '--seat', seat, status=2)
        self.assertEqual(self.ledger(), before)
        self.retry(REVIEW, 'reader-3', 3, 'retained', *reserve)
        # Reviewer A has its own budget: it is never dispatched under B's (ADR-035).
        self.factory('dispatch', 'prepare', self.review, 'contextual-a', '--assignment', 'reader-3', '--attempt', '3',
                     '--writer', 'critic', '--body', self.body, '--prerequisite', REVIEW,
                     status=1, violation='prerequisite_shared')
        reviewer = self.prepare(self.review, 'fresh-b', 'reader', 3)
        self.assertEqual(self.factory('dispatch', 'inspect', reviewer['dispatch'])['model'], UPGRADE)
        self.factory('dispatch', 'reserve', reviewer['dispatch'], '--digest', reviewer['sha256'])
        self.factory('dispatch', 'settle', reviewer['dispatch'], '--authorized', '--writer-inactive',
                     '--reason', 'Exited without publishing')
        self.retry(REVIEW, 'reader-3', 3, 'stalled', status=1, violation='upgrade_fields_required')
        self.retry(REVIEW, 'reader-3', 3, 'stalled', '--actual-model', UPGRADE)
        state = self.factory('retry', 'inspect', self.record, REVIEW)
        self.assertEqual((state['retainedModel'], state['retainedSeat']), (UPGRADE, 'architectureReviewerB'))
        # Reviewer A, under its own budget, runs its own seat (on Claude Code) with no retry model.
        other = self.factory('dispatch', 'prepare', self.review, 'contextual-a', '--assignment', 'mender-4',
                             '--attempt', '4', '--writer', 'mender-writer', '--body', self.body,
                             '--prerequisite', 'ac1-review-a')
        inspected = self.factory('dispatch', 'inspect', other['dispatch'])
        self.assertEqual((inspected['seat'], inspected['harness']), ('architectureReviewerA', 'claude'))
        self.assertNotIn('model', inspected)


class ReviewBudgetTest(_Reviews):
    """VF-110: an exhausted fixer and an available review, the inverse, an unknown attempt and both exhausted."""

    def test_an_exhausted_fixer_does_not_hold_an_available_review(self):
        self.open_review(exhausted_fixer=True)
        self.publish(self.review, 'fresh-b', self.evidence, prerequisite=REVIEW)
        fixer = self.factory('retry', 'inspect', self.record, FIX)
        self.assertEqual((fixer['exhausted'], fixer['lanes'], fixer['governs']),
                         (True, ['fixer'], [dict(gate='architecture', scope='ticket')]))
        self.assertEqual(self.factory('retry', 'inspect', self.record, REVIEW)['lanes'], ['fresh-b'])
        before = self.ledger()
        status = self.status()
        self.assertEqual((status['prerequisite'], status['retry']['exhausted']), (REVIEW, False))
        self.assertEqual((status['next']['action'], status['next']['canBlock']), ('prepare', False))
        # A rejected review is not a producer stall, and a review attempt is not the fixer's.
        rejected = self.publish(self.review, 'fresh-b', self.evidence, attempt=2, verdict='REQUEST_CHANGES',
                                writer='reader-two', prerequisite=REVIEW)
        self.retry(REVIEW, 'fresh-b-2', 2, 'stalled', status=1, violation='review_not_stall')
        self.retry(FIX, 'fresh-b-2', 2, 'resolved', status=1, violation='retry_unregistered')
        self.retry(REVIEW, 'elsewhere-1', 1, 'resolved', status=1, violation='retry_unregistered')
        self.assertEqual(self.ledger(), before)
        self.assertTrue(rejected.exists())

    def test_both_exhausted_and_an_unknown_review_attempt(self):
        self.open_review(exhausted_fixer=True)
        self.spend(self.review, 'fresh-b', REVIEW, 'reader', 1)
        self.retry(REVIEW, 'reader-1', 1, 'unknown')
        self.assertEqual(self.status()['next']['action'], 'reconcile')
        self.retry(REVIEW, 'reader-1', 1, 'stalled')
        self.exhaust(self.review, 'fresh-b', REVIEW, 'reader', start=2)
        status = self.status()
        self.assertEqual((status['prerequisite'], status['budgets']['fresh-b']['retry']['exhausted']), (REVIEW, True))
        # B's exhausted budget does not hold A, which has its own (ADR-035).
        self.assertEqual(status['next']['action'], 'prepare')
        self.publish(self.review, 'contextual-a', self.evidence, prerequisite='ac1-review-a')
        status = self.status()
        self.assertEqual((status['next']['action'], status['next']['actor'], status['next']['canBlock']),
                         ('exhausted', 'owner', True))
        # Both exhausted: the owner decides, and the fixer's ledger is the one it already was.
        fixer = self.factory('retry', 'inspect', self.record, FIX)
        self.assertEqual((fixer['exhausted'], fixer['lanes']), (True, ['fixer']))

    def test_an_exhausted_review_does_not_touch_the_fixer(self):
        self.open_review()
        self.exhaust(self.review, 'fresh-b', REVIEW, 'reader')
        self.publish(self.review, 'contextual-a', self.evidence, prerequisite='ac1-review-a')
        self.assertEqual(self.status()['next']['action'], 'exhausted')
        self.assertEqual(self.factory('retry', 'inspect', self.record, FIX)['records'], [])


class FindingDispositionTest(_Reviews):
    """VF-111."""

    def setUp(self):
        super().setUp()
        self.open_review()

    def dispose(self, round_file, assignment, attempt, disposition, *options, **expected):
        return self.factory('review', 'dispose', round_file, '--assignment', assignment, '--attempt', str(attempt),
                            '--disposition', disposition, '--reason', 'Candidate results belong to the code gate',
                            *options, **expected)

    def test_vf111(self):
        self.publish(self.review, 'contextual-a', self.evidence, prerequisite=REVIEW)
        self.publish(self.review, 'fresh-b', self.evidence, verdict='REQUEST_CHANGES', prerequisite=REVIEW_B)
        untriaged = self.status()
        self.assertEqual((untriaged['disposition'], untriaged['next']['action'], untriaged['next']['canBlock']),
                         (None, 'triage', False))
        record = self.dispose(self.review, 'fresh-b-1', 1, 'disputed_timing', '--finding', 'B1')
        self.assertEqual((record['disposition'], record['finding_refs'], record['round']), ('disputed_timing', ['B1'], 3))
        self.assertEqual(self.dispose(self.review, 'fresh-b-1', 1, 'disputed_timing', '--finding', 'B1'), record)
        self.dispose(self.review, 'fresh-b-1', 1, 'artifact_defect', status=1, violation='original_mismatch')
        self.dispose(self.review, 'contextual-a-1', 1, 'artifact_defect', status=1, violation='disposition_not_rejection')
        disputed = self.status()
        self.assertEqual((disputed['next']['action'], disputed['next']['disputed']), ('rereview', True))
        self.assertEqual(disputed['next']['command'][:5], ['dispatch', 'prepare', str(self.review), 'fresh-b', '--attempt'])

        # The same artifact, identified by its digest, rejected again after the dispute: the owner adjudicates.
        again = self.publish(self.review, 'fresh-b', self.evidence, attempt=2, verdict='REQUEST_CHANGES',
                             prerequisite=REVIEW_B)
        labels = [metadata(Path(item['dispatch']))['artifact_roles'] for item in metadata(self.review)['assignments']
                  if item['role'] == 'fresh-b']
        self.assertEqual(len(labels), 2)
        self.assertEqual(labels[0], labels[1])
        self.assertTrue(again.exists())
        bound = self.status()
        self.assertEqual((bound['next']['action'], bound['next']['actor'], bound['next']['canBlock']),
                         ('adjudicate', 'owner', True))
        self.factory('dispatch', 'prepare', self.review, 'fresh-b', '--assignment', 'fresh-b-3', '--attempt', '3',
                     '--writer', 'reader-three', '--body', self.body, '--prerequisite', REVIEW_B,
                     status=1, violation='dispute_bound')
        same = json.loads(Path(metadata(self.review)['manifest']).read_bytes())
        originals = [self.delivery / item['path'] for item in same.pop('producers')]
        following = self.bound_review('architecture', 'ticket', 4, 'full', same, originals)
        # The unchanged successor has no verdict yet, and is still the owner's to adjudicate (astra round 8).
        step = self.status()['next']
        self.assertEqual((step['action'], step['actor'], step['canBlock']), ('adjudicate', 'owner', True))
        self.factory('dispatch', 'prepare', following, 'fresh-b', '--assignment', 'fresh-b-4', '--attempt', '1',
                     '--writer', 'reader-four', '--body', self.body, '--prerequisite', REVIEW_B,
                     status=1, violation='dispute_bound')

        # The corrected artifact is a new decision, with its own disputes.
        corrected = self.root / 'corrected.md'
        corrected.write_text('AC1: return a zero count when the input has no records.\n')
        captured = self.factory('evidence', 'capture', self.record, corrected,
                                (self.review.parent / 'evidence/corrected.md').relative_to(self.delivery))
        changed = dict(same, technical_artifact=captured['path'], artifact=[{k: captured[k] for k in ('path', 'sha256')}])
        fixed = self.bound_review('architecture', 'ticket', 5, 'full', changed, originals)
        # The corrected binding is prepared as usual.
        self.assertEqual(self.status()['next']['action'], 'prepare')
        self.factory('dispatch', 'prepare', fixed, 'fresh-b', '--assignment', 'fresh-b-5', '--attempt', '1',
                     '--writer', 'reader-five', '--body', self.body, '--prerequisite', REVIEW_B)

    def test_a_two_seat_dispute_rereviews_a_under_its_own_budget(self):
        # B registered before A; both reject and both are disputed. The rereview dispatches the first role in order,
        # under that role's own prerequisite, which escalation reads too (ADR-035).
        self.publish(self.review, 'fresh-b', self.evidence, verdict='REQUEST_CHANGES', prerequisite=REVIEW_B)
        self.publish(self.review, 'contextual-a', self.evidence, verdict='REQUEST_CHANGES', prerequisite=REVIEW)
        for assignment in ('fresh-b-1', 'contextual-a-1'):
            self.dispose(self.review, assignment, 1, 'disputed_scope', '--finding', 'F1')
        status = self.status()
        step = status['next']
        self.assertEqual((step['action'], step['command'][3]), ('rereview', 'contextual-a'))
        self.assertEqual(step['command'][step['command'].index('--prerequisite') + 1], REVIEW)
        self.assertEqual(status['budgets']['contextual-a']['prerequisite'], REVIEW)
        self.factory(*step['command'], '--assignment', 'contextual-a-2', '--writer', 'context-two', '--body', self.body)

    def _two_disputes(self):
        self.publish(self.review, 'fresh-b', self.evidence, verdict='REQUEST_CHANGES', prerequisite=REVIEW_B)
        self.publish(self.review, 'contextual-a', self.evidence, verdict='REQUEST_CHANGES', prerequisite=REVIEW)
        for assignment in ('fresh-b-1', 'contextual-a-1'):
            self.dispose(self.review, assignment, 1, 'disputed_scope', '--finding', 'F1')

    def test_a_repeated_rejection_after_a_two_seat_dispute_goes_to_the_owner(self):
        # A2 rejects again while B1 is still current: status and admission both count A1's dispute (astra round 6).
        self._two_disputes()
        self.publish(self.review, 'contextual-a', self.evidence, attempt=2, verdict='REQUEST_CHANGES',
                     prerequisite=REVIEW)
        step = self.status()['next']
        self.assertEqual((step['action'], step['actor'], step['canBlock']), ('adjudicate', 'owner', True))
        self.factory('dispatch', 'prepare', self.review, 'fresh-b', '--assignment', 'fresh-b-2', '--attempt', '2',
                     '--writer', 'reader-two', '--body', self.body, '--prerequisite', REVIEW_B,
                     status=1, violation='dispute_bound')

    def test_an_approving_rereview_leaves_the_peers_first_rereview(self):
        # A2 approves: B1's dispute is B's first, so its rereview is offered and admitted.
        self._two_disputes()
        self.publish(self.review, 'contextual-a', self.evidence, attempt=2, prerequisite=REVIEW)
        step = self.status()['next']
        self.assertEqual((step['action'], step['command'][3]), ('rereview', 'fresh-b'))
        self.assertEqual(step['command'][step['command'].index('--prerequisite') + 1], REVIEW_B)
        self.factory(*step['command'], '--assignment', 'fresh-b-2', '--writer', 'reader-two', '--body', self.body)

    def test_an_exhausted_lane_is_the_owners_for_the_whole_decision(self):
        # B's lane spends its budget. Neither its own prerequisite nor a new one admits another B, on this binding or
        # a corrected one: the owner decides (ADR-035).
        self.exhaust(self.review, 'fresh-b', REVIEW_B, 'reader')
        self.publish(self.review, 'contextual-a', self.evidence, prerequisite=REVIEW)
        step = self.status()['next']
        self.assertEqual((step['action'], step['actor'], step['canBlock']), ('exhausted', 'owner', True))
        prepare = ('dispatch', 'prepare', self.review, 'fresh-b', '--assignment', 'reader-9', '--attempt', '9',
                   '--writer', 'reader-nine', '--body', self.body)
        self.factory(*prepare, '--prerequisite', REVIEW_B, status=1, violation='retry_halted')
        self.factory(*prepare, '--prerequisite', f'{REVIEW_B}-2', status=1, violation='prerequisite_switched')
        same = json.loads(Path(metadata(self.review)['manifest']).read_bytes())
        originals = [self.delivery / item['path'] for item in same.pop('producers')]
        corrected = self.root / 'corrected.md'
        corrected.write_text('AC1: return a zero count when the input has no records.\n')
        captured = self.factory('evidence', 'capture', self.record, corrected,
                                (self.review.parent / 'evidence/corrected.md').relative_to(self.delivery))
        changed = dict(same, technical_artifact=captured['path'], artifact=[{k: captured[k] for k in ('path', 'sha256')}])
        fixed = self.bound_review('architecture', 'ticket', 4, 'full', changed, originals)
        self.publish(fixed, 'contextual-a', self.evidence, attempt=2, prerequisite=REVIEW)
        status, = [item for item in self.factory('objective', 'inspect', self.record)['reviews']
                   if item['round'] == str(fixed)]
        # Status and admission agree on the corrected binding too.
        self.assertEqual(status['budgets']['fresh-b']['prerequisite'], REVIEW_B)
        self.assertEqual((status['next']['action'], status['next']['actor']), ('exhausted', 'owner'))
        self.factory('dispatch', 'prepare', fixed, 'fresh-b', '--assignment', 'reader-new', '--attempt', '1',
                     '--writer', 'reader-new', '--body', self.body, '--prerequisite', f'{REVIEW_B}-2',
                     status=1, violation='prerequisite_switched')

    def _corrected(self):
        same = json.loads(Path(metadata(self.review)['manifest']).read_bytes())
        originals = [self.delivery / item['path'] for item in same.pop('producers')]
        corrected = self.root / 'corrected.md'
        corrected.write_text('AC1: return a zero count when the input has no records.\n')
        captured = self.factory('evidence', 'capture', self.record, corrected,
                                (self.review.parent / 'evidence/corrected.md').relative_to(self.delivery))
        changed = dict(same, technical_artifact=captured['path'], artifact=[{k: captured[k] for k in ('path', 'sha256')}])
        return changed, originals

    def _halt_b(self):
        for number in (1, 2):
            self.spend(self.review, 'fresh-b', REVIEW_B, 'reader', number)
            self.retry(REVIEW_B, f'reader-{number}', number, 'stalled')
        self.retry(REVIEW_B, 'reader-3', 3, 'strategy', *STRATEGY)

    def test_an_attempt_prepared_in_an_earlier_round_is_settled_first(self):
        # Opus round 8: B's strategy is prepared on round 3 and never launched; a corrected round 4 must not offer a
        # preparation its own budget refuses, but the attempt to settle, by commands that work there (round 9).
        self._halt_b()
        # A reservation never prepared on the lane's current key is no attempt to retire (astra round 11), and none
        # names an identity a round already registered (astra round 12).
        self.retry(REVIEW_B, 'reader-3', 3, 'stalled', status=1, violation='retry_unregistered')
        self.retry(REVIEW_B, 'reader-2', 2, 'strategy', *STRATEGY, status=1, violation='assignment_reused')
        earlier = self.factory('dispatch', 'prepare', self.review, 'fresh-b', '--assignment', 'reader-3', '--attempt',
                               '3', '--writer', 'reader-writer', '--body', self.body, '--prerequisite', REVIEW_B)
        self.publish(self.review, 'contextual-a', self.evidence, prerequisite=REVIEW)
        fixed = self.bound_review('architecture', 'ticket', 4, 'full', *self._corrected())
        self.publish(fixed, 'contextual-a', self.evidence, attempt=2, prerequisite=REVIEW)

        def status():
            current, = [item for item in self.factory('objective', 'inspect', self.record)['reviews']
                        if item['round'] == str(fixed)]
            return current['next']
        step = status()
        self.assertEqual((step['action'], step['command']), ('reconcile', ['assignment', 'reconcile', str(self.review)]))
        reconciled = self.factory(*step['command'])
        self.assertIn(earlier['dispatch'], [item['dispatch'] for item in reconciled['assignments']])
        self.factory('dispatch', 'settle', earlier['dispatch'], '--authorized', '--never-launched', '--reason', 'Superseded')
        self.assertEqual(status()['action'], 'reconcile')
        self.retry(REVIEW_B, 'reader-3', 3, 'stalled')
        self.assertNotEqual(status()['action'], 'reconcile')

    def test_a_settled_attempt_is_recorded_before_the_lane_is_prepared_again(self):
        # Astra round 12: B's strategy dispatch is settled unlaunched in the current round; its budget still holds it.
        self._halt_b()
        prepared = self.factory('dispatch', 'prepare', self.review, 'fresh-b', '--assignment', 'reader-3', '--attempt',
                                '3', '--writer', 'reader-writer', '--body', self.body, '--prerequisite', REVIEW_B)
        self.publish(self.review, 'contextual-a', self.evidence, prerequisite=REVIEW)
        self.factory('dispatch', 'settle', prepared['dispatch'], '--authorized', '--never-launched', '--reason', 'Not run')
        step = self.status()['next']
        self.assertEqual((step['action'], step['command']), ('reconcile', ['retry', 'inspect', str(self.record), REVIEW_B]))
        self.retry(REVIEW_B, 'reader-3', 3, 'stalled')
        self.assertNotEqual(self.status()['next']['action'], 'reconcile')

    def test_an_accepted_retry_verdict_is_recorded_before_a_rereview(self):
        # Astra round 13: B's strategy attempt delivers an accepted rejection; its budget still holds the attempt, so
        # the rereview waits for its record.
        for number in (1, 2):
            self.spend(self.review, 'fresh-b', REVIEW_B, 'reader', number)
            self.retry(REVIEW_B, f'reader-{number}', number, 'stalled')
        self.retry(REVIEW_B, 'fresh-b-3', 3, 'strategy', *STRATEGY)
        self.publish(self.review, 'contextual-a', self.evidence, prerequisite=REVIEW)
        self.publish(self.review, 'fresh-b', self.evidence, attempt=3, verdict='REQUEST_CHANGES', prerequisite=REVIEW_B)
        self.dispose(self.review, 'fresh-b-3', 3, 'disputed_timing', '--finding', 'B1')
        step = self.status()['next']
        self.assertEqual((step['action'], step['command']), ('reconcile', ['retry', 'inspect', str(self.record), REVIEW_B]))
        self.retry(REVIEW_B, 'fresh-b-3', 3, 'resolved')
        # Then B's rereview follows that resolution as verified progress (#187, ADR-041): the strategy worked, so the
        # rereview is not another equivalent stalled launch, and the round's capability step stays unspent.
        step = self.status()['next']
        self.assertEqual((step['action'], step['command'][:2]), ('rereview', ['dispatch', 'prepare']))
        budget = self.status()['budgets']['fresh-b']['retry']
        self.assertEqual((budget['haltEquivalent'], budget['resolvedProgress']), (True, True))
        self.assertIn('upgrade', budget['actions'])

    def test_a_round_with_an_interrupted_preparation_is_not_superseded(self):
        # Astra rounds 8 to 10: the retry ledger records B's preparation at its canonical dispatch, and the round never
        # registers it. A newer round waits until it is replayed or retired; it never launched, so the budget may
        # retire it even once a replay is refused (a peer's dispute bound, a reused identity).
        from factorylib._layout import _helper
        from factorylib.cli.retry import dispatch_slot
        self._halt_b()
        dispatch = self.review.parent / _helper['LANES']['fresh-b'] / 'attempt-03' / 'dispatch.md'
        with dispatch_slot(self.delivery, REVIEW_B, 'reader-3', 3, str(dispatch), SEATS['fresh-b']):
            pass
        self.publish(self.review, 'contextual-a', self.evidence, prerequisite=REVIEW)
        inputs = self._corrected()
        self.bound_review('architecture', 'ticket', 4, 'full', *inputs, violation='retry_unregistered')
        # Only the stall retires it, and only that attempt.
        self.retry(REVIEW_B, 'reader-3', 3, 'resolved', status=1, violation='retry_unregistered')
        self.retry(REVIEW_B, 'reader-4', 4, 'stalled', status=1)
        self.retry(REVIEW_B, 'reader-3', 3, 'stalled')
        fixed = self.bound_review('architecture', 'ticket', 4, 'full', *inputs)
        self.publish(fixed, 'contextual-a', self.evidence, attempt=2, prerequisite=REVIEW)
        step, = [item['next'] for item in self.factory('objective', 'inspect', self.record)['reviews']
                 if item['round'] == str(fixed)]
        self.assertNotEqual(step['action'], 'reconcile')

    def test_an_interrupted_capability_preparation_retires_with_its_bound_model(self):
        # Astra round 11: retiring a preparation that bound a model reports that model (ADR-034), though it never ran.
        from factorylib._layout import _helper
        from factorylib.cli.retry import dispatch_slot
        for number in (1, 2):
            self.spend(self.review, 'fresh-b', REVIEW_B, 'reader', number)
            self.retry(REVIEW_B, f'reader-{number}', number, 'stalled')
        disposition, target = capability(SEATS['fresh-b'])
        self.retry(REVIEW_B, 'reader-3', 3, disposition, '--model', target, *upgrade_reason(SEATS['fresh-b']))
        dispatch = self.review.parent / _helper['LANES']['fresh-b'] / 'attempt-03' / 'dispatch.md'
        with dispatch_slot(self.delivery, REVIEW_B, 'reader-3', 3, str(dispatch), SEATS['fresh-b']):
            pass
        self.retry(REVIEW_B, 'reader-3', 3, 'stalled', status=1, violation='upgrade_fields_required')
        self.retry(REVIEW_B, 'reader-3', 3, 'stalled', '--actual-model', 'claude-other-1', status=1,
                   violation='actual_model_mismatch')
        self.retry(REVIEW_B, 'reader-3', 3, 'stalled', '--actual-model', target)

    def _judged_repeat(self, first):
        # A1 disputed, A2 rejects again and is judged a defect; B1 still awaits its judgment. Admission and status
        # ask the same per-rejection question: B1 is triaged, not adjudicated (astra round 7).
        prerequisites = {'contextual-a': REVIEW, 'fresh-b': REVIEW_B}
        for role in (first, *({'fresh-b', 'contextual-a'} - {first})):
            self.publish(self.review, role, self.evidence, verdict='REQUEST_CHANGES', prerequisite=prerequisites[role])
        self.dispose(self.review, 'contextual-a-1', 1, 'disputed_scope', '--finding', 'F1')
        self.publish(self.review, 'contextual-a', self.evidence, attempt=2, verdict='REQUEST_CHANGES', prerequisite=REVIEW)
        self.dispose(self.review, 'contextual-a-2', 2, 'artifact_defect', '--finding', 'F1')
        self.assertEqual(self.status()['next']['action'], 'triage')

    def test_a_judged_repeat_does_not_bind_an_untriaged_peer_registered_first(self):
        self._judged_repeat('fresh-b')

    def test_a_judged_repeat_does_not_bind_an_untriaged_peer_registered_later(self):
        self._judged_repeat('contextual-a')

    def test_a_defect_is_corrected_and_a_hold_asks_the_owner(self):
        self.publish(self.review, 'fresh-b', self.evidence, verdict='REQUEST_CHANGES', prerequisite=REVIEW)
        self.dispose(self.review, 'fresh-b-1', 1, 'artifact_defect', '--finding', 'B1')
        status = self.status()
        self.assertEqual((status['disposition'], status['next']['action'], status['next']['disputed'],
                          status['next']['canBlock']), ('artifact_defect', 'correct', False, False))
        self.publish(self.review, 'fresh-b', self.evidence, attempt=2, verdict='BLOCKED', prerequisite=REVIEW)
        self.dispose(self.review, 'fresh-b-2', 2, 'external_hold')
        held = self.status()['next']
        self.assertEqual((held['action'], held['actor'], held['canBlock']), ('ask', 'owner', True))
