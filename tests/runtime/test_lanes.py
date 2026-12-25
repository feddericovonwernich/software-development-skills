"""The lane of a model map seat (ADR-030): a string seat is an OMP provider/model, as every map before harnesses;
an object names its harness. `factory runtime lane` answers which harness and model a factory process starts on."""
import sys
import unittest
from unittest import mock

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime
from factorylib.cli import _lanes
from factorylib.delivery.assignment import process_seat
from factorylib.core import Failure

OMP = 'openai-codex/gpt-6-luna'
MAP = {'factoryOrchestrator': {'harness': 'claude', 'model': 'claude-opus-5-5'}, 'ticketOrchestrator': OMP,
       'architecture': {'harness': 'omp', 'model': 'openai-codex/gpt-6.1-terra'},
       'architectureReviewerA': {'harness': 'claude', 'model': 'claude-opus-5-5'},
       'architectureReviewerB': 'openai-codex/gpt-6.2-sol', 'worker': OMP,
       'reviewerA': {'harness': 'claude', 'model': 'claude-sonnet-5-5'}, 'reviewerB': 'openai-codex/gpt-6.1-terra',
       'reviewChecker': {'harness': 'claude', 'model': 'claude-opus-5-6'},
       'retryUpgradeModel': {'omp': 'openai-codex/gpt-6.2-sol', 'claude': 'claude-opus-5-6'}}


def lane(models, seat, **options):
    with mock.patch.object(_lanes, 'configured_models', return_value=models):
        return _lanes.lane(seat, **options)


class SeatTest(unittest.TestCase):
    def test_a_string_is_an_omp_model_and_an_object_names_its_harness(self):
        self.assertEqual(runtime.seat_lane(OMP), ('omp', OMP))
        self.assertEqual(runtime.seat_lane({'harness': 'omp', 'model': OMP}), ('omp', OMP))
        self.assertEqual(runtime.seat_lane({'harness': 'claude', 'model': 'claude-sonnet-5-5'}), ('claude', 'claude-sonnet-5-5'))

    def test_an_unknown_harness_or_another_harness_s_model_id_is_refused(self):
        with self.assertRaisesRegex(Failure, 'Unknown agent harness'):
            runtime.launched({'SOFTWARE_FACTORY_HARNESS': 'other'})
        for seat in ({'harness': 'codex', 'model': OMP}, {'harness': 'claude', 'model': OMP},
                     {'harness': 'omp', 'model': 'claude-sonnet-5-5'}, 'claude-sonnet-5-5',
                     # Aliases are refused: Claude Code reports the exact id, which the startup check pins.
                     {'harness': 'claude', 'model': 'sonnet'}, {'harness': 'claude', 'model': 'claude sonnet'},
                     {'harness': 'claude'}, {'harness': 'claude', 'model': 'claude-x', 'effort': 'high'}, 7, None):
            with self.subTest(seat=seat), self.assertRaises(ValueError):
                runtime.seat_lane(seat)


class LaneTest(unittest.TestCase):
    def refused(self, models, seat, **options):
        with self.assertRaises(Failure) as caught:
            lane(models, seat, **options)
        self.assertEqual(caught.exception.code, 'runtime_identity')
        return str(caught.exception)

    def test_each_seat_resolves_its_harness_and_model(self):
        self.assertEqual(lane(MAP, 'factoryOrchestrator'),
                         dict(seat='factoryOrchestrator', harness='claude', model='claude-opus-5-5'))
        self.assertEqual(lane(MAP, 'worker'), dict(seat='worker', harness='omp', model=OMP))
        self.assertEqual(lane(MAP, 'architecture')['harness'], 'omp')

    def test_a_pinned_harness_wins_but_takes_the_map_s_model_only_on_that_harness(self):
        self.assertEqual(lane(MAP, 'factoryOrchestrator', harness='claude')['model'], 'claude-opus-5-5')
        self.assertIn('runs on claude in bin/factory-models.json, not on omp',
                      self.refused(MAP, 'factoryOrchestrator', harness='omp'))
        self.assertIn('Unknown agent harness', self.refused(MAP, 'worker', harness='codex'))
        # A moved seat never resumes on its old harness, even with an explicit model of that harness (ADR-034).
        self.assertIn('resumes only while its seat runs there',
                      self.refused(MAP, 'factoryOrchestrator', harness='omp', model='openai-codex/gpt-6.2-sol'))

    def test_an_explicit_model_must_run_on_the_lane_s_harness(self):
        upgrade = 'openai-codex/gpt-6.2-sol'
        self.assertEqual(lane(MAP, 'worker', model=upgrade)['model'], upgrade)
        # A reserved OMP upgrade on a Claude seat is a safe stop, never a silent change of harness.
        self.assertIn('cannot run on claude', self.refused(MAP, 'factoryOrchestrator', model=upgrade))
        self.assertEqual(lane(MAP, 'factoryOrchestrator', model='claude-fable-5')['model'], 'claude-fable-5')

    def test_a_missing_or_invalid_seat_is_refused(self):
        for error in (OSError, ValueError):
            with mock.patch.object(_lanes, 'configured_models', side_effect=error), self.assertRaisesRegex(Failure, 'Cannot read'):
                _lanes.lane('worker')
        self.assertIn('JSON object', self.refused([], 'worker'))
        self.assertIn('Missing model for worker', self.refused({k: v for k, v in MAP.items() if k != 'worker'}, 'worker'))
        self.assertIn('Invalid seat worker', self.refused({**MAP, 'worker': {'harness': 'claude', 'model': OMP}}, 'worker'))

    def test_harnesses_are_those_some_seat_uses(self):
        with mock.patch.object(_lanes, 'configured_models', return_value=MAP):
            self.assertEqual(_lanes.harnesses(), ['claude', 'omp'])
        strings = {**{seat: OMP for seat in _lanes.SEATS}, 'retryUpgradeModel': 'openai-codex/gpt-6.2-sol'}
        with mock.patch.object(_lanes, 'configured_models', return_value=strings):
            self.assertEqual(_lanes.harnesses(), ['omp'])
        self.assertEqual(_lanes.SEATS, ('architecture', 'architectureReviewerA', 'architectureReviewerB',
                                        'factoryOrchestrator', 'reviewChecker', 'reviewerA', 'reviewerB',
                                        'ticketOrchestrator', 'worker'))
        # A map from before the architecture reviewers' seats is refused at startup, not run on another seat's model.
        older = {k: v for k, v in MAP.items() if k != 'architectureReviewerA'}
        with mock.patch.object(_lanes, 'configured_models', return_value=older):
            with self.assertRaisesRegex(Failure, 'Missing model for architectureReviewerA'):
                _lanes.harnesses()

    def test_models_are_those_of_every_seat_and_of_the_upgrades_of_the_harnesses_in_use(self):
        with mock.patch.object(_lanes, 'configured_models', return_value=MAP):
            found = _lanes.models()
        self.assertEqual(sorted(found), ['claude', 'omp'])
        self.assertLessEqual({'openai-codex/gpt-6.2-sol', OMP}, set(found['omp']))
        self.assertIn('claude-opus-5-5', found['claude'])
        strings = {**{seat: OMP for seat in _lanes.SEATS}, 'retryUpgradeModel': {'omp': 'openai-codex/gpt-6.2-sol',
                                                                                 'claude': 'claude-opus-5-5'}}
        with mock.patch.object(_lanes, 'configured_models', return_value=strings):
            self.assertEqual(_lanes.models(), {'omp': sorted([OMP, 'openai-codex/gpt-6.2-sol'])})

    def test_reviewers_have_their_own_seats(self):
        for component, gate, review, seat in (
                ('worker', 'architecture', None, 'architecture'),  # the architect, and the fixer after drift
                ('worker', 'architecture', 'contextual', 'architectureReviewerA'),
                ('worker', 'architecture', 'fresh', 'architectureReviewerB'),
                # The single review of light mode takes Reviewer A's seat, another family than the authors'.
                ('worker', 'architecture', 'independent', 'architectureReviewerA'),
                ('worker', 'code', None, 'worker'),
                ('worker', 'code', 'contextual', 'reviewerA'),
                ('worker', 'tests', 'fresh', 'reviewerB'),
                ('worker', 'tests', 'checker', 'reviewChecker'),  # the checker's own seat (ADR-051, A13)
                ('worker', 'code', 'checker', 'reviewChecker'),
                ('worker', 'final', 'independent', 'reviewerA'),
                ('worker', 'documentation', 'fresh', 'reviewerB'),
                ('ticket_orchestrator', 'architecture', 'contextual', 'ticketOrchestrator')):
            with self.subTest(component=component, gate=gate, review=review):
                self.assertEqual(process_seat(component, gate, review), seat)
        self.assertEqual(lane(MAP, 'architectureReviewerA')['harness'], 'claude')
        self.assertEqual(lane(MAP, 'architectureReviewerB')['model'], 'openai-codex/gpt-6.2-sol')

    def test_the_upgrade_model_follows_the_harness_the_lane_ran_on(self):
        with mock.patch.object(_lanes, 'configured_models', return_value=MAP):
            self.assertEqual(_lanes.upgrade_model(OMP), 'openai-codex/gpt-6.2-sol')
            self.assertEqual(_lanes.upgrade_model('claude-sonnet-5-5'), 'claude-opus-5-6')
            self.assertEqual(_lanes.projected_upgrade('claude-sonnet-5-5'), 'claude-opus-5-6')
            self.assertIsNone(_lanes.projected_upgrade(None))
            self.assertEqual(_lanes.harnesses(), ['claude', 'omp'])
        # One model id is the upgrade target of the harness that runs it, and of no other.
        single = {**MAP, 'retryUpgradeModel': 'openai-codex/gpt-6.2-sol'}
        with mock.patch.object(_lanes, 'configured_models', return_value=single):
            self.assertEqual(_lanes.upgrade_model(OMP), 'openai-codex/gpt-6.2-sol')
            with self.assertRaisesRegex(Failure, 'names no upgrade target for claude'):
                _lanes.upgrade_model('claude-sonnet-5-5')
            self.assertIsNone(_lanes.projected_upgrade('claude-sonnet-5-5'))
        for bad in ({}, {'claude': 'openai-codex/gpt-6.2-sol'}, {'codex': 'x'}, ['openai-codex/gpt-6.2-sol'],
                    '', 'opus', 'sonnet', None, 'local/\ufeffsol', {'omp': 'local/\ufeffsol', 'claude': 'claude-opus-5-5'}):
            with self.subTest(bad=bad), mock.patch.object(_lanes, 'configured_models',
                                                          return_value={**MAP, 'retryUpgradeModel': bad}):
                with self.assertRaisesRegex(Failure, 'Invalid retryUpgradeModel'):
                    _lanes.harnesses()
                with self.assertRaisesRegex(Failure, 'Cannot read the configured upgrade model'):
                    _lanes.upgrade_model(OMP)
                # Replaying a ledger withholds the choice instead of failing (ADR-034).
                self.assertIsNone(_lanes.projected_upgrade(OMP))

    def test_every_harness_a_seat_runs_on_needs_an_upgrade_target(self):
        # Startup refuses a map whose Claude Code lanes could never be upgraded or retained (ADR-034).
        for upgrades in ('openai-codex/gpt-6.2-sol', {'omp': 'openai-codex/gpt-6.2-sol'}, {'claude': 'claude-opus-5-5'}):
            with self.subTest(upgrades=upgrades), mock.patch.object(
                    _lanes, 'configured_models', return_value={**MAP, 'retryUpgradeModel': upgrades}):
                with self.assertRaisesRegex(Failure, 'names no upgrade target for'):
                    _lanes.harnesses()
        without = {k: v for k, v in MAP.items() if k != 'retryUpgradeModel'}
        with mock.patch.object(_lanes, 'configured_models', return_value=without):
            with self.assertRaisesRegex(Failure, 'Invalid retryUpgradeModel'):
                _lanes.harnesses()

    def test_a_map_that_is_not_an_object_is_refused(self):
        for models in ([], 'openai-codex/gpt-6-luna', None):
            with self.subTest(models=models), mock.patch.object(_lanes, 'configured_models', return_value=models):
                with self.assertRaisesRegex(Failure, 'must be a JSON object'):
                    _lanes.harnesses()
                with self.assertRaisesRegex(Failure, 'must be a JSON object'):
                    _lanes.lane('worker')

    def test_a_reservation_s_target_is_its_seat_s_harness_s(self):
        with mock.patch.object(_lanes, 'configured_models', return_value=MAP):
            reviewer = _lanes.seat_upgrade('reviewerA')
            self.assertEqual(reviewer('claude-sonnet-5-5'), 'claude-opus-5-6')
            # Claude Code's startup pin is OMP-shaped; it is not a model a Claude Code lane ran.
            for prior in ('anthropic/claude-sonnet-5-5', OMP):
                with self.subTest(prior=prior), self.assertRaisesRegex(Failure, 'reviewerA runs on claude'):
                    reviewer(prior)
            self.assertEqual(_lanes.seat_upgrade('reviewerB')('anthropic/claude-sonnet-5-5'), 'openai-codex/gpt-6.2-sol')
            self.assertTrue(_lanes.runs_on('worker', 'openai-codex/gpt-6.2-sol'))
            self.assertFalse(_lanes.runs_on('reviewerA', 'openai-codex/gpt-6.2-sol'))
