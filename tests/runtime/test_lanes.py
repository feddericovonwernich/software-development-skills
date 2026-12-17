"""The lane of a model map seat (ADR-030): a string seat is an OMP provider/model, as every map before harnesses;
an object names its harness. `factory runtime lane` answers which harness and model a factory process starts on."""
import sys
import unittest
from unittest import mock

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime
from factorylib.cli import _lanes
from factorylib.core import Failure

OMP = 'openai-codex/gpt-6-luna'
MAP = {'factoryOrchestrator': {'harness': 'claude', 'model': 'claude-opus-5-5'}, 'ticketOrchestrator': OMP,
       'architecture': {'harness': 'omp', 'model': 'openai-codex/gpt-6.1-terra'}, 'worker': OMP,
       'retryUpgradeModel': 'openai-codex/gpt-6.2-sol'}


def lane(models, seat, **options):
    with mock.patch.object(_lanes, 'configured_models', return_value=models):
        return _lanes.lane(seat, **options)


class SeatTest(unittest.TestCase):
    def test_a_string_is_an_omp_model_and_an_object_names_its_harness(self):
        self.assertEqual(runtime.seat_lane(OMP), ('omp', OMP))
        self.assertEqual(runtime.seat_lane({'harness': 'omp', 'model': OMP}), ('omp', OMP))
        self.assertEqual(runtime.seat_lane({'harness': 'claude', 'model': 'claude-sonnet-5-5'}), ('claude', 'claude-sonnet-5-5'))

    def test_an_unknown_harness_or_another_harness_s_model_id_is_refused(self):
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

    def test_an_explicit_model_must_run_on_the_lane_s_harness(self):
        upgrade = 'openai-codex/gpt-6.2-sol'
        self.assertEqual(lane(MAP, 'worker', model=upgrade)['model'], upgrade)
        # A reserved OMP upgrade on a Claude seat is a safe stop, never a silent change of harness.
        self.assertIn('cannot run on claude', self.refused(MAP, 'factoryOrchestrator', model=upgrade))
        self.assertEqual(lane(MAP, 'factoryOrchestrator', model='claude-fable-5')['model'], 'claude-fable-5')

    def test_a_missing_or_invalid_seat_is_refused(self):
        self.assertIn('Missing model for worker', self.refused({k: v for k, v in MAP.items() if k != 'worker'}, 'worker'))
        self.assertIn('Invalid seat worker', self.refused({**MAP, 'worker': {'harness': 'claude', 'model': OMP}}, 'worker'))

    def test_harnesses_are_those_some_seat_uses(self):
        with mock.patch.object(_lanes, 'configured_models', return_value=MAP):
            self.assertEqual(_lanes.harnesses(), ['claude', 'omp'])
        strings = {seat: OMP for seat in _lanes.SEATS}
        with mock.patch.object(_lanes, 'configured_models', return_value=strings):
            self.assertEqual(_lanes.harnesses(), ['omp'])
        self.assertEqual(_lanes.SEATS, ('architecture', 'factoryOrchestrator', 'ticketOrchestrator', 'worker'))
