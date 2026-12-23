"""Which harness and model each factory process runs on: the lane of a model map seat (ADR-030).

A seat in `bin/factory-models.json` is an OMP `provider/model` string, as before harnesses, or an object
`{"harness": "omp" | "claude", "model": "<id>"}`. Every launcher asks here; none reads the map itself.
"""
from .. import runtime
from ..core import Failure, configured_models
from ..delivery.assignment import COMPONENTS, REVIEW_MODES, model_seat, process_seat

UPGRADE = 'retryUpgradeModel'
# Every seat a factory process starts with: the orchestrators', and the workers' by gate and review mode.
SEATS = tuple(sorted({process_seat(component, gate, review) for component in COMPONENTS
                      for gate in ('architecture', '') for review in (None, *REVIEW_MODES.values())}))
# The seats a dispatch of a round runs on: those a retry reservation can name (ADR-034).
WORKER_SEATS = tuple(sorted({model_seat(gate, review) for gate in ('architecture', '')
                             for review in (None, *REVIEW_MODES.values())}))


def _seat(models, seat):
    try:
        return runtime.seat_lane(models[seat])
    except (KeyError, TypeError) as exc:
        raise Failure('runtime_identity', f'Missing model for {seat} in bin/factory-models.json') from exc
    except ValueError as exc:
        raise Failure('runtime_identity', f'Invalid seat {seat} in bin/factory-models.json: {exc}') from exc


def _map():
    """The model map as a dict; a Failure when it cannot be read or is not a JSON object."""
    try:
        models = configured_models()
    except (OSError, ValueError) as exc:
        raise Failure('runtime_identity', 'Cannot read bin/factory-models.json') from exc
    if not isinstance(models, dict):
        raise Failure('runtime_identity', 'bin/factory-models.json must be a JSON object of seats')
    return models


def lane(seat, *, harness=None, model=None):
    """The lane a process of `seat` starts: `{seat, harness, model}`.

    `harness` pins the harness a launch already recorded: a resumed session continues on its own harness,
    whatever the map says now, and the map's model serves only when the seat is still on that harness.
    `model` is an explicit model (a reserved upgrade), valid only for the lane's harness.
    """
    models = _map()
    configured, mapped = _seat(models, seat)
    if harness is not None and harness not in runtime.HARNESSES:
        raise Failure('runtime_identity', f'Unknown agent harness: {harness}')
    name = harness or configured
    if name != configured:
        # With or without an explicit model: a seat moved to another harness never relaunches on the old one.
        raise Failure('runtime_identity', f'{seat} runs on {configured} in bin/factory-models.json, not on {name}; '
                                          f'a session recorded on {name} resumes only while its seat runs there')
    if model is not None:
        try:
            runtime.seat_lane({'harness': name, 'model': model})
        except ValueError as exc:
            raise Failure('runtime_identity', f'Model {model} cannot run on {name} for {seat}') from exc
    return dict(seat=seat, harness=name, model=model or mapped)


def _upgrades(value):
    """retryUpgradeModel as `{harness: model}` (ADR-034): one exact model id is the entry for the harness that runs
    it (ADR-030). ValueError when it is neither."""
    if isinstance(value, str):
        name = runtime.model_harness(value)
        if name is None:
            raise ValueError(f'{value!r} is not an exact model id of any harness')
        return {name: value}
    if not isinstance(value, dict) or not value:
        raise ValueError('expected one model id or {harness: model}')
    for name, model in value.items():
        runtime.seat_lane({'harness': name, 'model': model})
    return dict(value)


def harnesses():
    """The harnesses some seat of the model map runs on. Every seat must be valid, and retryUpgradeModel must name
    a valid upgrade target for each of those harnesses (ADR-034), so every lane can be upgraded or retained."""
    models = _map()
    used = sorted({_seat(models, seat)[0] for seat in SEATS})
    try:
        upgrades = _upgrades(models.get(UPGRADE))
    except ValueError as exc:
        raise Failure('runtime_identity', f'Invalid {UPGRADE} in bin/factory-models.json: {exc}') from exc
    missing = [name for name in used if name not in upgrades]
    if missing:
        raise Failure('runtime_identity', f'{UPGRADE} in bin/factory-models.json names no upgrade target for '
                                          f'{", ".join(missing)}, which some seat runs on')
    return used


def models():
    """The exact models of each harness that the map names, for its seats and their upgrades: `{harness: [model]}`."""
    used = harnesses()
    named = {_seat(_map(), seat) for seat in SEATS} | {(name, upgrade_target(name)) for name in used}
    return {name: sorted(model for harness, model in named if harness == name) for name in used}


def upgrade_target(harness):
    """The configured upgrade target of a lane on `harness` (ADR-034); a Failure when the map names none."""
    try:
        upgrades = _upgrades(_map()[UPGRADE])
    except (Failure, KeyError, ValueError) as exc:
        raise Failure('upgrade_not_allowed', 'Cannot read the configured upgrade model') from exc
    if harness not in upgrades:
        raise Failure('upgrade_not_allowed', f'{UPGRADE} names no upgrade target for {harness}')
    return upgrades[harness]


def upgrade_model(prior):
    """The upgrade target of the lane that ran `prior`: the entry for the harness that runs it (ADR-034)."""
    return upgrade_target(runtime.model_harness(prior))


def seat_upgrade(seat):
    """configured_model for a reservation of `seat`: the upgrade target of its lane, refusing a prior model that
    cannot have run there (a Claude Code startup pin such as `anthropic/claude-...` names no Claude Code model)."""
    name = lane(seat)['harness']

    def target(prior):
        if runtime.model_harness(prior) != name:
            raise Failure('upgrade_not_allowed', f'{seat} runs on {name}; {prior} is not an exact {name} model id. '
                                                 'Name the model the lane ran')
        return upgrade_target(name)
    return target


def projected_upgrade(model):
    """configured_model for replaying a ledger: the upgrade target of the harness that runs `model`, or None when
    the map names none, so an unavailable target withholds the choice instead of failing the replay."""
    try:
        return upgrade_model(model)
    except Failure:
        return None


def runs_on(seat, model):
    """Whether a lane of `seat` can run `model`: its harness runs that model id."""
    return lane(seat)['harness'] == runtime.model_harness(model)
