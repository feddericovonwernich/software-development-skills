"""Which harness and model each factory process runs on: the lane of a model map seat (ADR-030).

A seat in `bin/factory-models.json` is an OMP `provider/model` string, as before harnesses, or an object
`{"harness": "omp" | "claude", "model": "<id>"}`. Every launcher asks here; none reads the map itself.
"""
from .. import runtime
from ..core import Failure, configured_models
from ..delivery.assignment import COMPONENTS, process_seat

# Every seat a factory process starts with: the orchestrators' and the workers' by gate.
SEATS = tuple(sorted({process_seat(component, gate) for component in COMPONENTS for gate in ('architecture', '')}))


def _seat(models, seat):
    try:
        return runtime.seat_lane(models[seat])
    except (KeyError, TypeError) as exc:
        raise Failure('runtime_identity', f'Missing model for {seat} in bin/factory-models.json') from exc
    except ValueError as exc:
        raise Failure('runtime_identity', f'Invalid seat {seat} in bin/factory-models.json: {exc}') from exc


def lane(seat, *, harness=None, model=None):
    """The lane a process of `seat` starts: `{seat, harness, model}`.

    `harness` pins the harness a launch already recorded: a resumed session continues on its own harness,
    whatever the map says now, and the map's model serves only when the seat is still on that harness.
    `model` is an explicit model (a reserved upgrade), valid only for the lane's harness.
    """
    try:
        models = configured_models()
    except (OSError, ValueError) as exc:
        raise Failure('runtime_identity', 'Cannot read bin/factory-models.json') from exc
    configured, mapped = _seat(models, seat)
    if harness is not None and harness not in runtime.HARNESSES:
        raise Failure('runtime_identity', f'Unknown agent harness: {harness}')
    name = harness or configured
    if model is not None:
        try:
            runtime.seat_lane({'harness': name, 'model': model})
        except ValueError as exc:
            raise Failure('runtime_identity', f'Model {model} cannot run on {name} for {seat}') from exc
    elif name != configured:
        raise Failure('runtime_identity', f'{seat} runs on {configured} in bin/factory-models.json, not on {name}; '
                                          f'a session recorded on {name} resumes only while its seat runs there')
    return dict(seat=seat, harness=name, model=model or mapped)


def harnesses():
    """The harnesses some seat of the model map runs on; every seat must be valid."""
    try:
        models = configured_models()
    except (OSError, ValueError) as exc:
        raise Failure('runtime_identity', 'Cannot read bin/factory-models.json') from exc
    return sorted({_seat(models, seat)[0] for seat in SEATS})
