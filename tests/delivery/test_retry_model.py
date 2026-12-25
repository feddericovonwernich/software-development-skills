"""RetryBudget decisions moved out of `cli/retry.py` and `cli/_reset.py`, asked with plain values."""
import sys
import unittest

from support import ROOT
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.retry import (
    RESERVATIONS, admit_dispatch, attempt_settlement, budget, check_ledger_path, check_ledger_record,
    check_objective_settlement, check_record_request, next_record, partial_consumed, seat_model,
)

MODEL = 'anthropic/claude-opus-5-5'
RESET = dict(disposition='reset', round=2, objective_history=True)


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


def strategy(attempt):
    return item('strategy', attempt, reason='r', expected='e')


def prepared(attempt, **fields):
    return item('prepared', attempt, dispatch='d', **fields)


def exhausted(**seat):
    """Two stalls, a stalled upgrade (to MODEL, for `seat`) and a stalled strategy: all a round allows."""
    return [*halted(), item('upgraded', 3, model=MODEL, **seat), prepared(3), item('stalled', 3, actual_model=MODEL),
            strategy(4), prepared(4), item('stalled', 4, actual_model=MODEL)]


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
        # The ledger refuses a seat that is not a name before replay asks whether it is a reviewer's (#187).
        check_ledger_record(dict(fields, seat='reviewerA'), 'ac1', 1)
        self.refused('retry_invalid', check_ledger_record, dict(fields, seat=['reviewerA']), 'ac1', 1)


class ReplayTest(Refusal, unittest.TestCase):
    def test_a_record_is_allowed_only_by_the_records_before_it(self):
        upgrade, progress = item('upgraded', 3, model=MODEL), prepared(3, verified_progress=True)
        for code, name, records in (
                ('retry_held', 'an attempt settled twice', [item('stalled', 1), item('stalled', 1)]),
                ('retry_held', 'another attempt than the pending one', [*halted(), strategy(3), item('resolved', 4)]),
                ('upgrade_not_allowed', 'an upgrade after one stall', [item('stalled', 1), item('upgraded', 2, model=MODEL)]),
                ('upgrade_not_allowed', 'an upgrade of a pending attempt', [*halted(), strategy(3), upgrade]),
                ('upgrade_not_allowed', 'a second upgrade after the first repaired',
                 [*halted(), upgrade, prepared(3), item('resolved', 3, actual_model=MODEL), item('upgraded', 4, model=MODEL)]),
                ('invalid_model', 'an upgrade to no model', [*halted(), item('upgraded', 3)]),
                ('invalid_model', 'an upgrade to a model family', [*halted(), item('upgraded', 3, model='opus')]),
                ('strategy_fields_required', 'a strategy without a reason', [*halted(), item('strategy', 3, expected='e')]),
                ('strategy_fields_required', 'a strategy that expects nothing', [*halted(), dict(strategy(3), expected=' ')]),
                ('strategy_not_allowed', 'a strategy after one stall', [item('stalled', 1), strategy(2)]),
                ('strategy_not_allowed', 'a strategy for a pending attempt', [*halted(), upgrade, strategy(3)]),
                ('strategy_not_allowed', 'a second strategy',
                 [*halted(), strategy(3), prepared(3), item('stalled', 3), strategy(4)]),
                ('retry_duplicate', 'a preparation nobody reserved', [*halted(), prepared(3)]),
                ('retry_duplicate', 'a reservation prepared twice', [*halted(), strategy(3), prepared(3), prepared(3)]),
                ('retry_duplicate', 'a reservation without a dispatch', [*halted(), strategy(3), item('prepared', 3)]),
                ('retry_duplicate', 'progress before the halt', [item('stalled', 1), prepared(2, verified_progress=True)]),
                ('retry_duplicate', 'progress prepared twice', [*halted(), progress, progress]),
                ('retry_duplicate', 'progress without a dispatch', [*halted(), item('prepared', 3, verified_progress=True)]),
                ('retry_duplicate', 'an ambiguity recorded twice', [item('unknown', 1), item('unknown', 1)]),
                ('retry_halted', 'a third stall nothing reserved', [*halted(), item('unknown', 3), item('stalled', 3)])):
            with self.subTest(name):
                self.refused(code, budget, records, configured)

    def test_the_budget_offers_the_actions_its_round_has_left(self):
        free = ['repair', 'narrow', 'continue', 'replace', 'ask']
        again = [*exhausted(), RESET, item('stalled', 5), item('stalled', 6)]
        for name, records, actions in (
                ('one stall', [item('stalled', 1)], free),
                ('two stalls', halted(), ['repair', 'ask', 'narrow', 'replace', 'upgrade']),
                ('a reservation', [*halted(), strategy(3)], ['continue', 'hold']),
                ('an ambiguous attempt', [*halted(), strategy(3), item('unknown', 3)], ['hold', 'reconcile', 'ask']),
                ('a spent strategy', [*halted(), strategy(3), prepared(3), item('stalled', 3)], ['repair', 'ask', 'upgrade']),
                ('both spent', exhausted(), ['ask', 'exhausted']),
                ('a reset', [*exhausted(), RESET], free),
                ('two stalls on the upgrade target', again, ['repair', 'ask', 'narrow', 'replace', 'retain'])):
            with self.subTest(name):
                self.assertEqual(budget(records, configured)['actions'], actions)
        self.assertEqual(budget(again, lambda model: 'a/newer-target')['actions'][-1], 'upgrade')
        # An attempt found ambiguous after its preparation still names its dispatch.
        self.assertEqual(budget([*halted(), strategy(3), prepared(3), item('unknown', 3)], configured)['pending']['dispatch'], 'd')


class Admission(Refusal):
    def admit(self, records, assignment='fixer-3', attempt=3, dispatch='d.md', preparing=True, progress=False,
              seat='worker', model=None, continuation=False):
        return admit_dispatch('ac1', records, budget(records, configured), assignment, attempt, dispatch,
                              preparing=preparing, progress=progress, seat=seat, model=model,
                              continuation=continuation)


class DispatchTest(Admission, unittest.TestCase):
    def test_the_slot_admits_a_fresh_attempt_or_verified_progress_at_prepare(self):
        self.assertIsNone(self.admit([item('stalled', 1)]))  # A fresh attempt takes the slot without a record.
        self.refused('retry_halted', self.admit, [item('stalled', 1)], 'fixer-1', 1)  # A settled one is not dispatched again.
        self.refused('retry_held', self.admit, [item('unknown', 3)])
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
        # A strategy reserves no model: it runs on the one its seat retained.
        self.assertEqual(self.admit(exhausted()[:-2], 'fixer-4', 4, model=MODEL)['model'], MODEL)


class RecordRequestTest(Refusal, unittest.TestCase):
    def check(self, disposition='upgraded', model=MODEL, prior='anthropic/claude-sonnet-5', attempt=1,
              reason='r', configured_model=configured, seat='worker', expected='e'):
        check_record_request(attempt, disposition, reason, expected, 'owner', model, prior, 'policy', seat,
                             configured_model)

    def test_a_request_is_complete_before_its_target_is_asked(self):
        for code, changes in (
                ('invalid_attempt', dict(attempt=0)), ('upgrade_fields_required', dict(reason='')),
                ('upgrade_fields_required', dict(expected='')), ('upgrade_fields_required', dict(prior=' ')),
                ('upgrade_fields_required', dict(seat=None)), ('upgrade_fields_required', dict(seat=' ')),
                ('invalid_model', dict(model='opus')), ('invalid_model', dict(prior='sonnet')),
                ('invalid_model', dict(model='claude opus', prior='claude-sonnet-5-5'))):
            with self.subTest(changes=changes):
                self.refused(code, self.check, configured_model=unexpected, **changes)
        # A settlement needs no upgrade fields.
        self.check('stalled', model=None, prior=None, reason='', configured_model=unexpected)

    def test_an_upgrade_names_the_target_configured_for_its_lane(self):
        self.check()
        self.check('retained', prior=f' {MODEL} ')
        self.check('retained', model='claude-opus-5-5', prior='claude-opus-5-5')
        self.refused('upgrade_not_allowed', self.check, model='other/model')
        # The architect and Architecture Reviewer A start at their harness's upgrade target (ADR-034).
        failure = self.refused('upgrade_not_allowed', self.check, prior=MODEL)
        self.assertIn('reserve it as retained', str(failure))
        self.refused('upgrade_not_allowed', self.check, 'retained')
        # A Claude Code lane upgrades to its own harness's target (ADR-034); an OMP target is not it.
        self.check(model='claude-opus-5-5', prior='claude-sonnet-5-5')
        self.refused('upgrade_not_allowed', self.check, model=MODEL, prior='claude-sonnet-5-5')

        def lane(prior):
            # The lane decides the target, not the prior model's spelling. A Claude Code lane: an OMP-shaped prior (its
            # startup pin, `anthropic/...`) is not a model it ran.
            if not prior.startswith('claude-'):
                raise Failure('upgrade_not_allowed', 'reviewerA runs on claude')
            return 'claude-opus-5-5'
        self.refused('upgrade_not_allowed', self.check, model='claude-opus-5-5', prior='anthropic/claude-sonnet-5-5',
                     configured_model=lane)
        self.check(model='claude-opus-5-5', prior='claude-sonnet-5-5', configured_model=lane)


class ModelIdTest(unittest.TestCase):
    def test_the_ledger_the_launcher_and_the_launch_tools_accept_the_same_exact_ids(self):
        import re
        from factorylib.delivery.retry import MODEL_ID
        from factorylib.runtime import _claude
        # The retry ledger accepts the Claude Code ids the lane launcher accepts, and nothing looser.
        self.assertTrue(MODEL_ID.pattern.endswith('|' + _claude.MODEL.pattern))
        for model in ('openai-codex/gpt-6.2-sol', 'claude-opus-5-5'):
            self.assertTrue(MODEL_ID.fullmatch(model))
        for model in ('opus', 'claude opus', 'Claude-opus-5-5', 'gpt-6.2-sol'):
            self.assertFalse(MODEL_ID.fullmatch(model))
        # A reserved upgrade the ledger accepts must launch (ADR-034): the extension's modelId is the same pattern.
        source = (ROOT / 'src/extensions/factory-trace/core/launch.ts').read_text()
        pattern, = re.findall(r'^export const modelId = /\^\(\?:(.*)\)\$/;$', source, re.M)
        self.assertEqual(pattern.replace('\\/', '/'), MODEL_ID.pattern)


class NextRecordTest(Refusal, unittest.TestCase):
    def record(self, records, disposition, **fields):
        values = dict(reason='', expected='', authorizer=None, model=None, prior_model=None, policy=None,
                      actual_model=None, configured_model=unexpected)
        values.update(fields)
        return next_record(records, 'ac1', 'fixer-3', 3, disposition, **values)

    def test_a_record_carries_only_the_given_fields_in_order(self):
        fields = self.record([item('stalled', 1)], 'resolved', reason='fixed', actual_model=f' {MODEL} ')
        self.assertEqual(list(fields.items()), [
            ('sequence', 2), ('prerequisite', 'ac1'), ('assignment', 'fixer-3'), ('attempt', 3),
            ('disposition', 'resolved'), ('objective_history', True), ('reason', 'fixed'), ('actual_model', MODEL)])
        self.assertNotIn('actual_model', self.record([], 'stalled', actual_model=' '))
        fields = self.upgrade(halted(), ' anthropic/claude-sonnet-5 ')
        self.assertEqual({k: fields[k] for k in ('authorizer', 'model', 'seat', 'prior_model', 'policy')}, dict(
            authorizer='owner', model=MODEL, seat='worker', prior_model='anthropic/claude-sonnet-5', policy='p'))

    def upgrade(self, records, prior, seat='worker'):
        return self.record(records, 'upgraded', reason='r', expected='e', authorizer=' owner ', model=MODEL,
                           prior_model=prior, policy=' p ', configured_model=configured, seat=seat,
                           runs_on=lambda seat, model: True)

    def test_a_reservation_names_an_attempt_no_round_registered(self):
        # A registration that already exists would settle the reservation (ADR-035); a settlement needs one.
        for disposition in RESERVATIONS:
            self.refused('assignment_reused', self.record, halted(), disposition, authorizer='o', model=MODEL,
                         prior_model=MODEL, policy='p', registered=lambda: True)
        self.assertEqual(self.record(halted(), 'strategy', registered=lambda: False)['disposition'], 'strategy')
        self.assertEqual(self.record(halted(), 'resolved', registered=lambda: True)['disposition'], 'resolved')

    def test_a_later_round_continues_the_retained_model(self):
        records = [*exhausted(), RESET]
        self.refused('upgrade_not_allowed', self.upgrade, records, 'anthropic/claude-sonnet-5')
        self.assertEqual(self.upgrade(records, MODEL)['prior_model'], MODEL)
        # A model retained for one seat binds only that seat's lane in later rounds (ADR-034).
        records = [*exhausted(seat='reviewerB', prior_model='a/b'), RESET]
        self.refused('upgrade_not_allowed', self.upgrade, records, 'anthropic/claude-sonnet-5', seat='reviewerB')
        self.assertEqual(self.upgrade(records, 'anthropic/claude-sonnet-5')['seat'], 'worker')

    def test_a_reset_after_a_seatless_retention_keeps_it_only_where_it_ran(self):
        # A ledger from before seats were bound retained MODEL; after its reset, whether MODEL reaches the seat
        # depends on the seat's harness when the next reservation is recorded, and replay trusts that record.
        records = [*exhausted(), RESET, item('stalled', 5), item('stalled', 6)]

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


class ContinuationTest(Admission, unittest.TestCase):
    """ADR-035: a contextual continuation keeps its session; it never spends a capability reservation."""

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
        failure = self.refused('retry_held', self.admit, fresh, seat='reviewerA', continuation=True)
        self.assertIn('prepared as a fresh session', str(failure))
        continued = [*halted(), item('strategy', 3, reason='r', expected='e'),
                     item('prepared', 3, dispatch='d.md', seat='reviewerA', continuation=True)]
        failure = self.refused('retry_held', self.admit, continued, seat='reviewerA')
        self.assertIn('prepared as a continuation', str(failure))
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

    def test_a_reserved_model_reaches_the_seats_it_was_reserved_for(self):
        bound, unbound = (self.reserve('upgraded', MODEL, 'a/b', seat) for seat in ('reviewerB', None))
        self.assertEqual((bound['retainedSeat'], unbound['retainedSeat']), ('reviewerB', None))
        never = budget(halted(), configured)
        for name, state, seat, runs, reached in (
                ('its own seat', bound, 'reviewerB', None, True), ('another seat', bound, 'reviewerA', None, False),
                ('nothing reserved', never, 'worker', None, False),
                # Unbound and unprepared, it reaches only the seats whose harness runs it.
                ('unbound', unbound, 'worker', True, True), ('unbound, on another harness', unbound, 'worker', False, False)):
            with self.subTest(name):
                runs_on = unexpected if runs is None else lambda seat, model: runs
                self.assertEqual(seat_model(state, seat, runs_on), MODEL if reached else None)

    def test_a_prepared_attempt_keeps_the_model_its_preparation_bound(self):
        # An interrupted preparation resumes with the model it bound, whatever the map says now; the launch then
        # checks it against the seat's lane. Prepared before preparations recorded their seat, it settles on the
        # retained model, so it keeps it on any seat: the launch then refuses that lane instead of dropping the model.
        upgrade, plan = item('upgraded', 3, model=MODEL), strategy(3)
        for name, records, binding, seat, runs, model in (
                ('its seat', [upgrade, prepared(3, seat='worker', model=MODEL)], dict(seat='worker', model=MODEL), 'worker', False, MODEL),
                ('another seat', [upgrade, prepared(3, seat='worker', model=MODEL)], dict(seat='worker', model=MODEL), 'reviewerA', False, None),
                ('a strategy bound none', [plan, prepared(3, seat='worker')], dict(seat='worker', model=None), 'worker', True, None),
                ('a legacy one', [upgrade, prepared(3)], None, 'worker', True, MODEL),
                ('a legacy one, on another harness', [upgrade, prepared(3)], None, 'worker', False, MODEL)):
            with self.subTest(name):
                state = budget([*halted(), *records], configured)
                self.assertEqual(state['preparedBinding'], binding and dict(binding, continuation=None))
                self.assertEqual(seat_model(state, seat, lambda seat, model: runs), model)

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

    def test_a_lane_retains_its_upgrade_target_and_later_only_the_model_its_seat_kept(self):
        state = self.reserve('retained', MODEL, MODEL, 'architecture')
        self.assertEqual((state['upgradesUsed'], state['retainedModel'], state['held']), (1, MODEL, True))
        self.refused('upgrade_not_allowed', self.reserve, 'retained', MODEL, 'a/b', 'architecture')
        # A record from before seats were bound retains only after a reset, as it did.
        self.refused('upgrade_not_allowed', self.reserve, 'retained', MODEL, MODEL)
        for seat in (dict(), dict(seat='worker')):
            again = [*exhausted(**seat), RESET, item('stalled', 5), item('stalled', 6)]
            with self.subTest(seat=seat):
                budget([*again, item('retained', 7, model=MODEL, prior_model=MODEL, **seat)], configured)
                self.refused('upgrade_not_allowed', budget,
                             [*again, item('retained', 7, model='a/other', prior_model='a/other', **seat)], configured)


class ObjectiveSettlementTest(Refusal, unittest.TestCase):
    """The ledger entry that settles an accepted attempt of an objective must agree with its outcome."""

    @staticmethod
    def attempt(number, disposition, **fields):
        return {**dict(prerequisite='ac1', gate='architecture', step='s', assignment=f'fixer-{number}', attempt=number,
                       disposition=disposition, outcome_sha256=f'o{number}'), **fields}

    def test_an_attempt_is_settled_by_the_record_its_outcome_requires(self):
        stalled, resolved = item('stalled', 3), item('resolved', 3, reason='r', expected='e')
        for outcome, record, settles in (
                ('IMPEDIMENT', resolved, True), ('IMPEDIMENT', dict(resolved, reason=''), False),
                ('IMPEDIMENT', dict(resolved, expected=''), False), ('IMPEDIMENT', dict(resolved, disposition='stalled'), False),
                ('NO_PROGRESS', stalled, True), ('NO_PROGRESS', resolved, False),
                ('PARTIAL', stalled, True), ('COMPLETE', resolved, True), ('COMPLETE', item('unknown', 3), False)):
            with self.subTest(outcome=outcome, record=record):
                # Later records of other attempts settle nothing, nor does a reset, which names the last attempt.
                records = [record, item('reset', 3), item('stalled', 4)]
                self.assertIs(attempt_settlement(records, self.attempt(3, outcome)), record if settles else None)

    def test_partial_work_funds_one_continuation_of_its_step(self):
        first, second = self.attempt(1, 'PARTIAL'), self.attempt(2, 'PARTIAL', progress_from='o1')
        for name, history, consumed in (('continued', [first, second], True),
                                        ('not continued', [first, dict(second, progress_from=None)], False),
                                        ('partial on another step', [dict(first, step='t'), second], False),
                                        ('complete, not partial', [dict(first, disposition='COMPLETE'), second], False)):
            with self.subTest(name):
                self.assertEqual(partial_consumed(history), consumed)

    def test_a_settlement_never_strands_or_miscounts_an_outcome(self):
        attempt, repair = self.attempt, dict(reason='r', expected='e')
        repeated = [attempt(2, 'PARTIAL'), attempt(3, 'PARTIAL', progress_from='o2')]
        for code, disposition, history, fields in (
                ('objective_pending', 'resolved', [attempt(3, 'PENDING', gate='code')], {}),
                ('objective_pending', 'stalled', [attempt(3, 'PENDING', gate='final')], {}),
                (None, 'resolved', [attempt(3, 'PENDING')], {}),
                (None, 'strategy', [attempt(3, 'PENDING', gate='code')], {}),
                ('recovery_required', 'resolved', [attempt(3, 'NO_PROGRESS')], {}),
                (None, 'stalled', [attempt(3, 'NO_PROGRESS')], {}),
                ('recovery_required', 'stalled', [attempt(3, 'COMPLETE')], {}),
                (None, 'resolved', [attempt(3, 'COMPLETE')], {}),
                (None, 'resolved', [attempt(3, 'COMPLETE', gate='code')], {}),
                ('recovery_required', 'resolved', repeated, {}),
                (None, 'stalled', repeated, {}),
                (None, 'resolved', repeated[1:], {}),
                (None, 'resolved', repeated, dict(halted=True)),
                (None, 'resolved', [repeated[0], dict(repeated[1], disposition='COMPLETE')], {}),
                (None, 'resolved', [attempt(3, 'IMPEDIMENT')], repair),
                ('recovery_required', 'stalled', [attempt(3, 'IMPEDIMENT')], repair),
                ('recovery_required', 'resolved', [attempt(3, 'IMPEDIMENT')], dict(reason='r')),
                ('recovery_required', 'resolved', [attempt(3, 'IMPEDIMENT')], dict(expected='e')),
                ('objective_held', 'resolved', [attempt(3, 'IMPEDIMENT')], dict(repair, effects_unknown=True)),
                (None, 'resolved', [attempt(3, 'NO_PROGRESS', prerequisite='ac2'), attempt(2, 'NO_PROGRESS')], {}),
                ('recovery_required', 'resolved', [attempt(3, 'COMPLETE', prerequisite='ac2'), attempt(3, 'NO_PROGRESS')], {})):
            with self.subTest(code=code, disposition=disposition, history=history, fields=fields):
                fields = dict(fields)
                facts = [lambda value=fields.pop(name, False): value for name in ('halted', 'effects_unknown')]
                record = dict(fields, prerequisite='ac1', assignment='fixer-3', attempt=3, disposition=disposition)
                if code:
                    self.refused(code, check_objective_settlement, record, lambda: history, *facts)
                else:
                    check_objective_settlement(record, lambda: history, *facts)


if __name__ == '__main__':
    unittest.main()
