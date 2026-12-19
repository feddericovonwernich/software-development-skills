"""RetryBudget decisions moved out of `cli/retry.py` and `cli/_reset.py`, asked with plain values."""
import sys
import unittest

from support import ROOT
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.retry import (
    admit_dispatch, budget, check_ledger_path, check_ledger_record, check_record_request, next_record, seat_model,
)
from factorylib.delivery.retry import check_governs, check_reserved_seat, check_review_budget, governed_rows

MODEL = 'anthropic/claude-opus-5-5'


def configured(prior):
    """The configured upgrade target for the harness `prior` ran on; a Claude Code lane upgrades to Opus."""
    return 'claude-opus-5-5' if prior.startswith('claude-') else MODEL


def unexpected(prior=None):
    raise AssertionError('the configured model is not needed')


def item(disposition, attempt, **fields):
    return dict(disposition=disposition, assignment=f'fixer-{attempt}', attempt=attempt,
                objective_history=True, **fields)


def halted():
    return [item('stalled', 1), item('stalled', 2)]


class Refusal:
    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(Failure) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception


class LedgerTest(Refusal, unittest.TestCase):
    def test_path_needs_its_sequence_name_and_a_regular_file(self):
        check_ledger_path('record-000002.md', 2, True)
        self.refused('retry_invalid', check_ledger_path, 'record-000001.md', 2, True)
        self.refused('retry_invalid', check_ledger_path, 'record-000002.md', 2, False)

    def test_record_must_sit_at_its_place_and_be_well_formed(self):
        fields = dict(prerequisite='ac1', sequence=1, disposition='reset', assignment='fixer-1', attempt=1)
        check_ledger_record(fields, 'ac1', 1)
        failure = self.refused('retry_invalid', check_ledger_record, fields, 'ac2', 1)
        self.assertEqual(str(failure), 'Retry ledger sequence or prerequisite is inconsistent')
        self.refused('retry_invalid', check_ledger_record, fields, 'ac1', 2)
        for change in (dict(disposition='other'), dict(assignment=3), dict(attempt=True), dict(attempt=0)):
            failure = self.refused('retry_invalid', check_ledger_record, {**fields, **change}, 'ac1', 1)
            self.assertEqual(str(failure), 'Retry ledger contains an invalid record')


class DispatchTest(Refusal, unittest.TestCase):
    def admit(self, records, assignment='fixer-3', attempt=3, dispatch='d.md', preparing=True, progress=False,
              seat='worker', model=None, continuation=False):
        return admit_dispatch('ac1', records, budget(records, configured), assignment, attempt, dispatch,
                              preparing=preparing, progress=progress, seat=seat, model=model,
                              continuation=continuation)

    def test_a_fresh_attempt_takes_the_slot_without_a_record(self):
        self.assertIsNone(self.admit([item('stalled', 1)]))

    def test_a_settled_attempt_is_not_dispatched_again(self):
        self.refused('retry_halted', self.admit, [item('stalled', 1)], 'fixer-1', 1)

    def test_a_halted_prerequisite_admits_only_verified_progress_at_prepare(self):
        self.refused('retry_halted', self.admit, halted())
        self.refused('retry_halted', self.admit, halted(), progress=True, preparing=False)
        self.assertEqual(self.admit(halted(), progress=True), dict(
            sequence=3, prerequisite='ac1', assignment='fixer-3', attempt=3, disposition='prepared',
            dispatch='d.md', seat='worker', continuation=False, objective_history=True, verified_progress=True))

    def test_a_reservation_is_bound_to_its_dispatch_at_prepare(self):
        records = [*halted(), item('strategy', 3, reason='r', expected='e')]
        self.assertEqual(self.admit(records), dict(
            sequence=4, prerequisite='ac1', assignment='fixer-3', attempt=3, disposition='prepared', dispatch='d.md',
            seat='worker', continuation=False))
        self.refused('retry_held', self.admit, records, preparing=False)
        self.refused('retry_held', self.admit, records, 'fixer-4', 4)
        prepared = [*records, dict(item('prepared', 3), dispatch='d.md')]
        self.assertIsNone(self.admit(prepared, preparing=False))
        self.refused('retry_held', self.admit, prepared, dispatch='other.md')

    def test_an_ambiguous_attempt_holds_the_slot(self):
        self.refused('retry_held', self.admit, [item('unknown', 3)])

    def test_a_reservation_is_prepared_only_for_the_seat_it_reserved(self):
        # ADR-034: an upgrade reserved for one seat's lane cannot be spent by another seat's dispatch.
        records = [*halted(), item('upgraded', 3, model=MODEL, prior_model='a/b', seat='reviewerB')]
        failure = self.refused('retry_held', self.admit, records, model=MODEL)
        self.assertIn('reviewerB', str(failure))
        self.assertEqual(self.admit(records, seat='reviewerB', model=MODEL), dict(
            sequence=4, prerequisite='ac1', assignment='fixer-3', attempt=3, disposition='prepared', dispatch='d.md',
            seat='reviewerB', model=MODEL, continuation=False))
        # A reservation from before seats were bound is prepared for a seat whose harness runs its model, as it was,
        # and refused for one that cannot run it: the upgrade would never run there.
        legacy = [*halted(), item('upgraded', 3, model=MODEL)]
        self.assertEqual(self.admit(legacy, model=MODEL)['model'], MODEL)
        failure = self.refused('retry_held', self.admit, legacy, seat='reviewerA')
        self.assertIn('does not run the reserved model', str(failure))


class RecordRequestTest(Refusal, unittest.TestCase):
    def check(self, disposition='upgraded', model=MODEL, prior='anthropic/claude-sonnet-5', attempt=1,
              reason='r', configured_model=configured, seat='worker'):
        check_record_request(attempt, disposition, reason, 'e', 'owner', model, prior, 'policy', seat,
                             configured_model)

    def test_attempt_must_be_positive(self):
        self.refused('invalid_attempt', self.check, attempt=0)

    def test_settlements_need_no_upgrade_fields(self):
        self.check('stalled', model=None, prior=None, reason='', configured_model=unexpected)

    def test_an_upgrade_names_every_field_and_the_configured_target(self):
        self.check()
        self.check('retained', prior=f' {MODEL} ')
        self.refused('upgrade_fields_required', self.check, reason='', configured_model=unexpected)
        self.refused('upgrade_fields_required', self.check, prior=' ', configured_model=unexpected)
        self.refused('invalid_model', self.check, model='opus', configured_model=unexpected)
        self.refused('upgrade_not_allowed', self.check, model='other/model')
        self.refused('upgrade_not_allowed', self.check, prior=MODEL)
        self.refused('upgrade_not_allowed', self.check, 'retained')
        # A Claude Code lane upgrades to its own harness's target (ADR-034); an OMP target is not it.
        self.check(model='claude-opus-5-5', prior='claude-sonnet-5-5')
        self.refused('upgrade_not_allowed', self.check, model=MODEL, prior='claude-sonnet-5-5')
        self.refused('invalid_model', self.check, model='claude opus', prior='claude-sonnet-5-5',
                     configured_model=unexpected)

    def test_an_upgrade_names_its_seat_and_the_exact_prior_model(self):
        self.refused('upgrade_fields_required', self.check, seat=None, configured_model=unexpected)
        self.refused('upgrade_fields_required', self.check, seat=' ', configured_model=unexpected)
        self.refused('invalid_model', self.check, prior='sonnet', configured_model=unexpected)

    def test_a_lane_already_at_its_upgrade_target_retains_it(self):
        # The architect and Architecture Reviewer A start at their harness's upgrade target (ADR-034).
        failure = self.refused('upgrade_not_allowed', self.check, prior=MODEL)
        self.assertIn('reserve it as retained', str(failure))
        self.check('retained', prior=MODEL)
        self.check('retained', model='claude-opus-5-5', prior='claude-opus-5-5')

    def test_the_lane_decides_the_target_not_the_prior_model_s_spelling(self):
        def lane(prior):
            # A Claude Code lane: an OMP-shaped prior (its startup pin, `anthropic/...`) is not a model it ran.
            if not prior.startswith('claude-'):
                raise Failure('upgrade_not_allowed', 'reviewerA runs on claude')
            return 'claude-opus-5-5'
        self.refused('upgrade_not_allowed', self.check, model='claude-opus-5-5', prior='anthropic/claude-sonnet-5-5',
                     configured_model=lane)
        self.check(model='claude-opus-5-5', prior='claude-sonnet-5-5', configured_model=lane)


class ModelIdTest(unittest.TestCase):
    def test_an_exact_model_id_is_either_harness_s(self):
        from factorylib.delivery.retry import MODEL_ID
        from factorylib.runtime import _claude
        # The retry ledger accepts the Claude Code ids the lane launcher accepts, and nothing looser.
        self.assertTrue(MODEL_ID.pattern.endswith('|' + _claude.MODEL.pattern))
        for model in ('openai-codex/gpt-6.2-sol', 'claude-opus-5-5'):
            self.assertTrue(MODEL_ID.fullmatch(model))
        for model in ('opus', 'claude opus', 'Claude-opus-5-5', 'gpt-6.2-sol'):
            self.assertFalse(MODEL_ID.fullmatch(model))

    def test_the_launch_tools_accept_the_ids_the_ledger_reserves(self):
        # A reserved upgrade the ledger accepts must launch (ADR-034): the extension's modelId is the same pattern.
        import re
        from factorylib.delivery.retry import MODEL_ID
        source = (ROOT / 'src/extensions/factory-trace/core/launch.ts').read_text()
        pattern, = re.findall(r'^export const modelId = /\^\(\?:(.*)\)\$/;$', source, re.M)
        self.assertEqual(pattern.replace('\\/', '/'), MODEL_ID.pattern)


class NextRecordTest(Refusal, unittest.TestCase):
    def record(self, records, disposition, **fields):
        values = dict(reason='', expected='', authorizer=None, model=None, prior_model=None, policy=None,
                      actual_model=None, configured_model=unexpected)
        values.update(fields)
        return next_record(records, 'ac1', 'fixer-3', 3, disposition, **values)

    def test_a_settlement_carries_only_the_given_fields_in_order(self):
        fields = self.record([item('stalled', 1)], 'resolved', reason='fixed', actual_model=f' {MODEL} ')
        self.assertEqual(list(fields.items()), [
            ('sequence', 2), ('prerequisite', 'ac1'), ('assignment', 'fixer-3'), ('attempt', 3),
            ('disposition', 'resolved'), ('objective_history', True), ('reason', 'fixed'), ('actual_model', MODEL)])
        self.assertNotIn('actual_model', self.record([], 'stalled', actual_model=' '))

    def upgrade(self, records, prior, seat='worker'):
        return self.record(records, 'upgraded', reason='r', expected='e', authorizer=' owner ', model=MODEL,
                           prior_model=prior, policy=' p ', configured_model=configured, seat=seat,
                           runs_on=lambda seat, model: True)

    def test_an_upgrade_binds_its_authority_and_seat(self):
        fields = self.upgrade(halted(), ' anthropic/claude-sonnet-5 ')
        self.assertEqual({k: fields[k] for k in ('authorizer', 'model', 'seat', 'prior_model', 'policy')}, dict(
            authorizer='owner', model=MODEL, seat='worker', prior_model='anthropic/claude-sonnet-5', policy='p'))

    def test_a_later_round_continues_the_retained_model(self):
        reset = dict(disposition='reset', round=2, objective_history=True)
        records = [*halted(), item('upgraded', 3, model=MODEL), item('prepared', 3, dispatch='d'),
                   item('stalled', 3, actual_model=MODEL), item('strategy', 4, reason='r', expected='e'),
                   item('prepared', 4, dispatch='d'), item('stalled', 4, actual_model=MODEL), reset]
        self.refused('upgrade_not_allowed', self.upgrade, records, 'anthropic/claude-sonnet-5')
        self.assertEqual(self.upgrade(records, MODEL)['prior_model'], MODEL)
        # A model retained for one seat binds only that seat's lane in later rounds (ADR-034).
        records[2] = item('upgraded', 3, model=MODEL, seat='reviewerB', prior_model='a/b')
        self.refused('upgrade_not_allowed', self.upgrade, records, 'anthropic/claude-sonnet-5', seat='reviewerB')
        self.assertEqual(self.upgrade(records, 'anthropic/claude-sonnet-5')['seat'], 'worker')


    def test_a_reset_after_a_seatless_retention_keeps_it_only_where_it_ran(self):
        # A ledger from before seats were bound retained MODEL; after its reset, whether MODEL reaches the seat
        # depends on the seat's harness when the next reservation is recorded, and replay trusts that record.
        reset = dict(disposition='reset', round=2, objective_history=True)
        records = [*halted(), item('upgraded', 3, model=MODEL), item('prepared', 3, dispatch='d'),
                   item('stalled', 3, actual_model=MODEL), item('strategy', 4, reason='r', expected='e'),
                   item('prepared', 4, dispatch='d'), item('stalled', 4, actual_model=MODEL), reset,
                   item('stalled', 5), item('stalled', 6)]

        def retain(model, runs_on):
            fields = self.record(records, 'retained', reason='r', expected='e', authorizer='owner', model=model,
                                 prior_model=model, policy='p', configured_model=configured, seat='worker',
                                 runs_on=runs_on)
            replayed = budget([*records, dict(fields, assignment='fixer-7', attempt=7)], configured)
            return replayed['retainedModel'], replayed['retainedSeat']
        # The worker moved to Claude Code, already at its target there: it retains that, not the OMP model.
        self.assertEqual(retain('claude-opus-5-5', lambda seat, model: False), ('claude-opus-5-5', 'worker'))
        # Still on the harness that ran it: it keeps the retained model, and nothing else.
        self.assertEqual(retain(MODEL, lambda seat, model: True), (MODEL, 'worker'))
        self.refused('upgrade_not_allowed', retain, 'claude-opus-5-5', lambda seat, model: True)


def row(attempt, role, *, gate='code', scope='ticket', prerequisite='p', mode='full'):
    return dict(gate=gate, scope=scope, role=role, assignment=f'fixer-{attempt}', attempt=attempt,
                prerequisite=prerequisite, mode=mode)


SEATS = {('code', 'contextual-a'): 'reviewerA', ('tests', 'contextual-a'): 'reviewerA',
         ('code', 'fresh-b'): 'reviewerB', ('tests', 'fresh-b'): 'reviewerB',
         ('architecture', 'contextual-a'): 'architectureReviewerA', ('architecture', 'fresh-b'): 'architectureReviewerB',
         ('code', 'author'): 'worker', ('code', 'fixer'): 'worker', ('code', 'independent'): 'reviewerA',
         ('tests', 'fixer'): 'worker'}
seat_of = lambda gate, role: SEATS[gate, role]


class ReviewBudgetTest(Refusal, unittest.TestCase):
    """ADR-035: each review lane, one reviewer role of one gate decision, has its own retry budget."""

    @staticmethod
    def rows(*lanes, binding='x'):
        return [dict(gate=gate, scope=scope, role=role, prerequisite=prerequisite, binding=binding)
                for gate, scope, role, prerequisite in lanes]

    def check(self, lane, prerequisite, rows, **options):
        return check_review_budget(lane, prerequisite, rows, seat_of, **{'binding': 'x', **options})

    def test_a_review_prerequisite_governs_one_lane(self):
        A, B = ('code', 'slice-01', 'contextual-a'), ('code', 'slice-01', 'fresh-b')
        self.check(A, 'a', [])
        self.check(A, 'a', self.rows((*A, 'a'), ('code', 'slice-01', 'author', 'compile')))
        failure = self.refused('prerequisite_shared', self.check, B, 'a', self.rows((*A, 'a')))
        self.assertIn('code slice-01 contextual-a', str(failure))
        # Not with another decision's reviewer, nor with a producer, in either order.
        self.refused('prerequisite_shared', self.check, A, 'a', self.rows(('tests', 'slice-01', 'contextual-a', 'a')))
        self.refused('prerequisite_shared', self.check, A, 'a', self.rows(('code', 'slice-01', 'author', 'a')))
        self.refused('prerequisite_shared', self.check, ('code', 'slice-01', 'fixer'), 'a', self.rows((*A, 'a')))
        # Producers share among themselves as before.
        self.check(('code', 'slice-01', 'fixer'), 'c', self.rows(('code', 'slice-01', 'author', 'c')))

    def test_a_review_lane_keeps_its_prerequisite_while_it_reviews_the_same_binding(self):
        A = ('code', 'slice-01', 'contextual-a')
        # Changing the prerequisite would leave the lane's own halt (astra round 5).
        failure = self.refused('prerequisite_switched', self.check, A, 'a-2', self.rows((*A, 'a')))
        self.assertIn('ask the owner', str(failure))
        # A legacy lane that changed prerequisite keeps its latest.
        self.check(A, 'a-2', self.rows((*A, 'a'), (*A, 'a-2')))
        self.refused('prerequisite_switched', self.check, A, 'a', self.rows((*A, 'a'), (*A, 'a-2')))
        # A corrected artifact is a new obligation: its binding may start a new budget (opus round 6).
        self.check(A, 'a-2', self.rows((*A, 'a')), binding='y')
        # But never one another lane governs.
        self.refused('prerequisite_shared', self.check, A, 'b', self.rows((*A, 'a'), ('code', 'slice-01', 'fresh-b', 'b')),
                     binding='y')

    def test_a_prerequisite_shared_before_the_rule_keeps_its_lanes(self):
        A, B = ('code', 'slice-01', 'contextual-a'), ('code', 'slice-01', 'fresh-b')
        shared = self.rows(('code', 'slice-01', 'author', 'p'), (*A, 'p'), (*B, 'p'))
        for lane in (A, B, ('code', 'slice-01', 'author')):
            self.check(lane, 'p', shared)
        # Its producers' objective keeps its repair roles (astra round 6).
        self.check(('code', 'slice-01', 'fixer'), 'p', shared)
        # It takes no new lane of another decision.
        self.refused('prerequisite_shared', self.check, ('tests', 'slice-01', 'contextual-a'), 'p', shared)
        self.refused('prerequisite_shared', self.check, ('tests', 'slice-01', 'fixer'), 'p', shared)

    def test_a_reservation_from_before_the_rule_is_prepared_where_it_was_reserved(self):
        # Main reserved B's seat on A's prerequisite before B was dispatched (astra round 6).
        A, B = ('architecture', 'ticket', 'contextual-a'), ('architecture', 'ticket', 'fresh-b')
        rows = self.rows((*A, 'p'))
        self.check(B, 'p', rows, reserved_seat='architectureReviewerB')
        self.refused('prerequisite_shared', self.check, B, 'p', rows)
        # Not a seat the prerequisite's lanes already run: a new lane of another decision on that seat.
        self.refused('prerequisite_shared', self.check, ('tests', 'ticket', 'contextual-a'), 'p',
                     self.rows(('tests', 'slice-01', 'contextual-a', 'p')), reserved_seat='reviewerA')

    def test_a_superseded_prerequisite_offers_no_lane(self):
        B = ('code', 'slice-01', 'fresh-b')
        rows = self.rows((*B, 'p'), (*B, 'q'))
        self.assertEqual(governed_rows('p', rows), [])
        self.assertEqual(governed_rows('q', rows), rows[1:])
        self.refused('retry_superseded', check_governs, 'p', rows)
        check_governs('q', rows)
        check_governs('unstructured', rows)
        self.refused('retry_superseded', check_reserved_seat, 'reviewerB', 'p', rows, seat_of, lambda *_: True)


class ReservedSeatTest(Refusal, unittest.TestCase):
    """ADR-035: a capability reservation starts a fresh session for a lane the budget governs."""

    def check(self, seat, rows, continues=(), held=()):
        asked = []

        def reachable(gate, scope):
            asked.append((gate, scope))
            return None if (gate, scope) in held else (gate, scope) not in continues
        check_reserved_seat(seat, 'p', rows, seat_of, reachable)
        return asked

    def test_only_the_governed_lane_may_be_reserved(self):
        rows = [row(1, 'fresh-b', gate='architecture'), row(2, 'fresh-b', gate='architecture')]
        self.check('architectureReviewerB', rows)
        for seat in ('architectureReviewerA', 'reviewerB', 'worker'):
            with self.subTest(seat=seat):
                failure = self.refused('upgrade_not_allowed', self.check, seat, rows)
                self.assertIn('reserve architectureReviewerB', str(failure))
        self.check('worker', [row(1, 'author'), row(2, 'fixer')])

    def test_a_contextual_seat_asks_the_series_of_its_governed_decision(self):
        rows = [row(1, 'contextual-a'), row(2, 'contextual-a')]
        self.assertEqual(self.check('reviewerA', rows), [('code', 'ticket')])
        failure = self.refused('upgrade_not_allowed', self.check, 'reviewerA', rows, {('code', 'ticket')})
        self.assertIn('ask the owner', str(failure))
        # Another prerequisite's live series on the same seat does not decide.
        other = [*rows, row(3, 'contextual-a', gate='tests', prerequisite='q')]
        self.assertEqual(self.check('reviewerA', other, {('tests', 'ticket')}), [('code', 'ticket')])
        # One series that can take the slot is enough; while none can, an unreconciled one holds, in any order.
        both = [*rows, row(5, 'contextual-a', scope='slice-02')]
        for held in ([('code', 'ticket')], [('code', 'slice-02')]):
            with self.subTest(held=held):
                self.check('reviewerA', both, held=held)
                self.refused('review_held', self.check, 'reviewerA', both,
                             {('code', 'ticket'), ('code', 'slice-02')} - set(held), held)
        # A light review's independent lane on the same seat starts fresh.
        self.check('reviewerA', [*rows, row(4, 'independent', scope='slice', mode='light')], {('code', 'ticket')})

    def test_a_ledger_that_governs_nothing_names_any_seat_but_a_continuing_reviewers(self):
        self.check('reviewerA', [])
        self.check('worker', [row(7, 'fresh-b', prerequisite=None)])
        original = [row(7, 'contextual-a', prerequisite=None)]
        self.check('reviewerA', original)
        self.refused('upgrade_not_allowed', self.check, 'reviewerA', original, {('code', 'ticket')})


class ContinuationTest(Refusal, unittest.TestCase):
    """ADR-035: a contextual continuation keeps its session; it never spends a capability reservation."""

    def admit(self, records, assignment='fixer-3', attempt=3, dispatch='d.md', preparing=True, seat='worker',
              model=None, continuation=False):
        return admit_dispatch('ac1', records, budget(records, configured), assignment, attempt, dispatch,
                              preparing=preparing, progress=False, seat=seat, model=model,
                              continuation=continuation)

    def test_a_capability_reservation_is_never_spent_on_a_continuation(self):
        reserved = [*halted(), item('retained', 3, model=MODEL, prior_model=MODEL, seat='reviewerA')]
        self.refused('model_mismatch', self.admit, reserved, seat='reviewerA', model=None, continuation=True)
        self.refused('retry_invalid', budget, [*reserved, item('prepared', 3, dispatch='d.md', seat='reviewerA',
                                                               model=MODEL, continuation=True)], configured)
        # A strategy is spent on whichever dispatch takes it, a continuation too.
        strategy = [*halted(), item('strategy', 3, reason='r', expected='e')]
        self.assertTrue(self.admit(strategy, seat='reviewerA', continuation=True)['continuation'])

    def test_an_interrupted_preparation_resumes_only_on_the_route_it_bound(self):
        # The same attempt, prepared as a fresh session on the reserved model or as a continuation, cannot resume
        # on the other route: settle it as never launched and prepare another attempt.
        fresh = [*halted(), item('retained', 3, model=MODEL, prior_model=MODEL, seat='reviewerA'),
                 item('prepared', 3, dispatch='d.md', seat='reviewerA', model=MODEL, continuation=False)]
        self.assertIsNone(self.admit(fresh, seat='reviewerA', model=MODEL))
        self.refused('retry_held', self.admit, fresh, seat='reviewerA', continuation=True)
        continued = [*halted(), item('strategy', 3, reason='r', expected='e'),
                     item('prepared', 3, dispatch='d.md', seat='reviewerA', continuation=True)]
        self.refused('retry_held', self.admit, continued, seat='reviewerA')
        self.refused('retry_held', self.admit, continued, seat='reviewerA', preparing=False)
        # A capability preparation from before routes were recorded is still a fresh session (astra round 3).
        old_capability = [*halted(), item('retained', 3, model=MODEL, prior_model=MODEL, seat='reviewerA'),
                          item('prepared', 3, dispatch='d.md', seat='reviewerA', model=MODEL)]
        self.refused('model_mismatch', self.admit, old_capability, seat='reviewerA', continuation=True)
        self.refused('model_mismatch', self.admit, old_capability, seat='reviewerA', continuation=True, preparing=False)
        self.assertIsNone(self.admit(old_capability, seat='reviewerA', model=MODEL))
        # A strategy preparation from before routes were recorded resumes on either: its route is unknown.
        legacy = [*halted(), item('strategy', 3, reason='r', expected='e'),
                  item('prepared', 3, dispatch='d.md', seat='reviewerA')]
        self.assertIsNone(budget(legacy, configured)['preparedBinding']['continuation'])
        for continuation in (True, False):
            self.assertIsNone(self.admit(legacy, seat='reviewerA', continuation=continuation, preparing=False))


class SettlementTest(Refusal, unittest.TestCase):
    """A settlement reports the model its preparation bound (ADR-034)."""

    def settle(self, records, actual=None):
        return budget([*records, item('stalled', 4, **({'actual_model': actual} if actual else {}))], configured)

    def test_a_dispatch_on_another_seat_settles_with_its_own_model(self):
        # A settled seatless upgrade, then a strategy prepared for a seat on another harness: no override ran.
        settled = [*halted(), item('upgraded', 3, model=MODEL), item('prepared', 3, dispatch='d'),
                   item('stalled', 3, actual_model=MODEL), item('strategy', 4, reason='r', expected='e')]
        other = [*settled, item('prepared', 4, dispatch='e', seat='reviewerA')]
        self.assertTrue(self.settle(other, 'claude-sonnet-5-5')['exhausted'])
        self.assertTrue(self.settle(other)['exhausted'])
        # Prepared for a seat that ran the retained model, the settlement reports it.
        same = [*settled, item('prepared', 4, dispatch='e', seat='worker', model=MODEL)]
        self.refused('upgrade_fields_required', self.settle, same)
        self.refused('actual_model_mismatch', self.settle, same, 'claude-sonnet-5-5')
        self.assertTrue(self.settle(same, MODEL)['exhausted'])
        # A preparation from before it recorded its seat keeps the earlier rule: the retained model.
        older = [*settled, item('prepared', 4, dispatch='e')]
        self.refused('upgrade_fields_required', self.settle, older)


class SeatModelTest(Refusal, unittest.TestCase):
    def reserve(self, disposition, model, prior, seat=None, round_records=()):
        fields = dict(model=model, prior_model=prior, **({'seat': seat} if seat else {}))
        return budget([*round_records, *halted(), item(disposition, 3, **fields)], configured)

    def test_a_reserved_model_reaches_only_its_own_seat(self):
        state = self.reserve('upgraded', MODEL, 'a/b', 'reviewerB')
        self.assertEqual(state['retainedSeat'], 'reviewerB')
        self.assertEqual(seat_model(state, 'reviewerB', unexpected), MODEL)
        self.assertIsNone(seat_model(state, 'reviewerA', unexpected))
        self.assertIsNone(seat_model(budget(halted(), configured), 'worker', unexpected))

    def test_an_unbound_reservation_reaches_the_seats_whose_harness_runs_it(self):
        state = self.reserve('upgraded', MODEL, 'a/b')
        self.assertIsNone(state['retainedSeat'])
        runs_on = lambda seat, model: seat != 'reviewerA'
        self.assertEqual(seat_model(state, 'worker', runs_on), MODEL)
        self.assertIsNone(seat_model(state, 'reviewerA', runs_on))

    def test_a_prepared_attempt_keeps_the_model_its_preparation_bound(self):
        # An interrupted preparation resumes with the model it bound, whatever the map says now; the launch then
        # checks it against the seat's lane.
        prepared = budget([*halted(), item('upgraded', 3, model=MODEL),
                           item('prepared', 3, dispatch='d', seat='worker', model=MODEL)], configured)
        self.assertEqual(prepared['preparedBinding'], dict(seat='worker', model=MODEL, continuation=None))
        self.assertEqual(seat_model(prepared, 'worker', lambda seat, model: False), MODEL)
        unbound = budget([*halted(), item('strategy', 3, reason='r', expected='e'),
                          item('prepared', 3, dispatch='d', seat='worker')], configured)
        self.assertIsNone(seat_model(unbound, 'worker', lambda seat, model: True))

    def test_an_interrupted_legacy_preparation_keeps_the_retained_model_on_any_seat(self):
        # Prepared before preparations recorded their seat, it settles on the retained model, so it keeps it even
        # on a seat whose harness cannot run it; the launch then refuses that lane instead of dropping the model.
        legacy = budget([*halted(), item('upgraded', 3, model=MODEL), item('prepared', 3, dispatch='d')], configured)
        self.assertIsNone(legacy['preparedBinding'])
        for runs in (True, False):
            self.assertEqual(seat_model(legacy, 'worker', lambda seat, model: runs), MODEL)
        # Unprepared, the same reservation reaches only seats whose harness runs it.
        self.assertIsNone(seat_model(self.reserve('upgraded', MODEL, 'a/b'), 'worker', lambda seat, model: False))

    def test_replay_refuses_a_preparation_that_changes_the_reserved_seat_or_model(self):
        reserved = [*halted(), item('upgraded', 3, model=MODEL, seat='worker', prior_model='a/b')]
        for prepared in (dict(seat='worker'), dict(seat='worker', model='a/other'), dict(seat='reviewerB', model=MODEL)):
            with self.subTest(prepared=prepared):
                self.refused('retry_invalid', budget, [*reserved, item('prepared', 3, dispatch='d', **prepared)],
                             configured)
        budget([*reserved, item('prepared', 3, dispatch='d', seat='worker', model=MODEL)], configured)
        # A strategy binds no model; preparations from before seats were recorded replay as they did.
        budget([*halted(), item('strategy', 3, reason='r', expected='e'), item('prepared', 3, dispatch='d', seat='worker')],
               configured)
        budget([*halted(), item('upgraded', 3, model=MODEL), item('prepared', 3, dispatch='d')], configured)

    def test_a_lane_at_its_upgrade_target_retains_it_in_its_first_round(self):
        state = self.reserve('retained', MODEL, MODEL, 'architecture')
        self.assertEqual((state['upgradesUsed'], state['retainedModel'], state['held']), (1, MODEL, True))
        self.refused('upgrade_not_allowed', self.reserve, 'retained', MODEL, 'a/b', 'architecture')
        # A record from before seats were bound retains only after a reset, as it did.
        self.refused('upgrade_not_allowed', self.reserve, 'retained', MODEL, MODEL)


if __name__ == '__main__':
    unittest.main()
