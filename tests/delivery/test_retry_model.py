"""RetryBudget decisions moved out of `cli/retry.py` and `cli/_reset.py`, asked with plain values."""
import sys
import unittest

from support import ROOT
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.retry import (
    admit_dispatch, applied_reset, budget, check_ledger_path, check_ledger_record, check_record_request,
    check_request_digest, check_request_key, check_reset_event, check_reset_fresh, check_reset_handoff,
    check_reset_scope, next_record, reset_binding, reset_event, reset_pin, reset_subject, reset_target,
    reset_text, seat_model,
)
from factorylib.delivery.retry import check_reserved_seat

MODEL = 'anthropic/claude-opus-5-5'
KEY = 'a' * 64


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
              seat='worker', model=None):
        return admit_dispatch('ac1', records, budget(records, configured), assignment, attempt, dispatch,
                              preparing=preparing, progress=progress, seat=seat, model=model)

    def test_a_fresh_attempt_takes_the_slot_without_a_record(self):
        self.assertIsNone(self.admit([item('stalled', 1)]))

    def test_a_settled_attempt_is_not_dispatched_again(self):
        self.refused('retry_halted', self.admit, [item('stalled', 1)], 'fixer-1', 1)

    def test_a_halted_prerequisite_admits_only_verified_progress_at_prepare(self):
        self.refused('retry_halted', self.admit, halted())
        self.refused('retry_halted', self.admit, halted(), progress=True, preparing=False)
        self.assertEqual(self.admit(halted(), progress=True), dict(
            sequence=3, prerequisite='ac1', assignment='fixer-3', attempt=3, disposition='prepared',
            dispatch='d.md', seat='worker', objective_history=True, verified_progress=True))

    def test_a_reservation_is_bound_to_its_dispatch_at_prepare(self):
        records = [*halted(), item('strategy', 3, reason='r', expected='e')]
        self.assertEqual(self.admit(records), dict(
            sequence=4, prerequisite='ac1', assignment='fixer-3', attempt=3, disposition='prepared', dispatch='d.md',
            seat='worker'))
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
            seat='reviewerB', model=MODEL))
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


def row(attempt, role, *, gate='code', scope='ticket', accepted=False):
    return dict(gate=gate, scope=scope, role=role, assignment=f'fixer-{attempt}', attempt=attempt, accepted=accepted)


SEATS = {'contextual-a': 'reviewerA', 'fresh-b': 'reviewerB', 'author': 'worker'}


class ReservedSeatTest(Refusal, unittest.TestCase):
    """ADR-035: a capability reservation starts a fresh session for a lane that stalled in this round."""

    def check(self, seat, records, rows):
        return check_reserved_seat(seat, records, rows, lambda gate, role: SEATS[role])

    def test_only_the_seat_of_a_stalled_lane_is_reserved(self):
        rows = [row(1, 'fresh-b'), row(2, 'fresh-b')]
        self.check('reviewerB', halted(), rows)
        self.refused('upgrade_not_allowed', self.check, 'reviewerA', halted(), rows)

    def test_a_lane_that_delivered_since_its_stall_is_not_reserved(self):
        # A Reviewer A with an accepted verdict after its stall is a live original that continues.
        stalled = [row(1, 'contextual-a'), row(2, 'fresh-b')]
        self.check('reviewerA', halted(), stalled)
        later = [*stalled, dict(row(9, 'contextual-a', accepted=True), assignment='later')]
        self.refused('upgrade_not_allowed', self.check, 'reviewerA', halted(), later)
        # Another gate's or scope's delivery does not count.
        self.check('reviewerA', halted(), [*stalled, dict(later[-1], gate='tests')])
        self.check('reviewerA', halted(), [*stalled, dict(later[-1], scope='cumulative')])

    def test_only_the_current_round_counts(self):
        records = [item('stalled', 1), item('stalled', 2), dict(item('reset', 0), round=2),
                   item('stalled', 3), item('stalled', 4)]
        rows = [row(1, 'contextual-a'), row(2, 'contextual-a'), row(3, 'author'), row(4, 'author')]
        self.check('worker', records, rows)
        self.refused('upgrade_not_allowed', self.check, 'reviewerA', records, rows)

    def test_a_ledger_without_registered_stalls_is_not_checked(self):
        self.check('reviewerA', halted(), [])
        self.check('reviewerA', halted(), [row(7, 'fresh-b')])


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
        self.assertEqual(prepared['preparedBinding'], dict(seat='worker', model=MODEL))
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


class ResetRequestTest(Refusal, unittest.TestCase):
    def test_a_request_is_named_by_its_digest(self):
        check_request_key(KEY)
        for key in (None, 'A' * 64, 'a' * 63):
            self.refused('reset_invalid', check_request_key, key)
        check_request_digest(KEY, KEY)
        failure = self.refused('reset_invalid', check_request_digest, 'b' * 64, KEY)
        self.assertEqual(str(failure), 'Retry request changed')

    def test_reason_and_plan_are_short_plain_text(self):
        self.assertEqual(reset_text('  first\nsecond \n'), 'first\nsecond')
        for body in (' ', 'x' * 601, 'tab\there'):
            self.refused('reset_invalid', reset_text, body)
        self.assertEqual(reset_text('x' * 600), 'x' * 600)

    def test_only_the_scheduled_delivery_in_its_checkout_is_reset(self):
        opened = dict(factory_run='run', planning_root='/plan')
        check_reset_scope(opened, dict(factory_run='run'), '/plan')
        self.refused('reset_held', check_reset_scope, opened, dict(factory_run='other'), '/plan')
        self.refused('reset_held', check_reset_scope, opened, dict(factory_run='run'), '/elsewhere')

    def test_the_last_journal_entry_with_a_blocked_handoff_is_reset(self):
        self.assertEqual(reset_pin([1, 2]), 2)
        self.refused('reset_held', reset_pin, [])
        self.refused('reset_held', reset_pin, None)
        check_reset_handoff(dict(handoff=dict(outcome_status='BLOCKED')))
        self.refused('reset_held', check_reset_handoff, dict(handoff=dict(outcome_status='COMPLETE')))
        self.refused('reset_held', check_reset_handoff, {})

    def test_one_exhausted_objective_is_renewed(self):
        target = dict(prerequisite='ac1', resetAvailable=True, gate='code',
                      retry=dict(round=1, totalStalls=4), attempts=[dict(assignment='fixer-4', attempt=4)])
        self.assertIs(reset_target([dict(prerequisite='ac2'), target], 'ac1'), target)
        self.refused('reset_held', reset_target, [target, target], 'ac1')
        self.refused('reset_held', reset_target, [dict(target, resetAvailable=False)], 'ac1')
        self.refused('reset_held', reset_target, [], 'ac1')
        self.assertEqual(list(reset_subject('ac1', target).items()), [
            ('prerequisite', 'ac1'), ('step', 'code'), ('assignment', 'fixer-4'), ('attempt', 4),
            ('round', 2), ('stalls', 4)])
        target['attempts'][-1]['step'] = 'final'
        self.assertEqual(reset_subject('ac1', target)['step'], 'final')

    def test_a_request_goes_stale_when_any_bound_state_changes(self):
        check_reset_fresh(dict(a=1, b=2, reason='r'), dict(a=1, b=2))
        self.refused('reset_stale', check_reset_fresh, dict(a=1), dict(a=1, b=2))


class ResetEventTest(Refusal, unittest.TestCase):
    request = dict(prerequisite='ac1', assignment='fixer-4', attempt=4, round=2, blocked_outcome_sha256='b' * 64,
                   ledger='c' * 64, delivery_root='/run', session='/s.jsonl', reason='r')
    approval = dict(session='/s.jsonl', call='call-1', result='d' * 64)

    def test_an_event_repeats_its_request_binding(self):
        event = reset_event(self.request, 9, KEY, self.approval)
        self.assertEqual(event, dict(reset_binding(self.request), disposition='reset', sequence=9,
                                     objective_history=True, request=KEY, approval=self.approval))
        self.assertEqual(list(reset_binding(self.request)),
                         ['prerequisite', 'assignment', 'attempt', 'round', 'blocked_outcome_sha256'])
        check_reset_event(event, self.request, 'c' * 64, '/run')

    def test_an_event_that_differs_from_its_request_or_ledger_is_invalid(self):
        event = reset_event(self.request, 9, KEY, self.approval)
        self.refused('retry_invalid', check_reset_event, event, self.request, 'e' * 64, '/run')
        self.refused('retry_invalid', check_reset_event, event, self.request, 'c' * 64, '/other')
        self.refused('retry_invalid', check_reset_event, dict(event, round=3), self.request, 'c' * 64, '/run')
        for approval in (None, dict(self.approval, session='/x'), dict(self.approval, call=''),
                         dict(self.approval, result='short')):
            self.refused('retry_invalid', check_reset_event, dict(event, approval=approval),
                         self.request, 'c' * 64, '/run')

    def test_an_applied_request_is_found_again(self):
        event = dict(disposition='reset', request=KEY)
        records = [item('stalled', 1), dict(disposition='reset', request='f' * 64), event]
        self.assertIs(applied_reset(records, KEY), event)
        self.assertIsNone(applied_reset(records[:2], KEY))


if __name__ == '__main__':
    unittest.main()
