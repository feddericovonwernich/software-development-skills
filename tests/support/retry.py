"""Model routing for retries."""
import json

from support import ROOT


UPGRADE = 'openai-codex/gpt-6.2-sol'


SHIPPED = json.loads((ROOT / 'resources/factory-models.json').read_text())


def seat_model(seat):
    """The model a lane of `seat` runs in the shipped map."""
    value = SHIPPED[seat]
    return value if isinstance(value, str) else value['model']


def upgrade_reason(seat, prior=None):
    """The fields of a capability reservation for a lane of `seat`, which ran its seat's own model (ADR-034): an
    upgrade below the target, a retention at it (`capability(seat)` names which). prior: that model in another map."""
    return ('--authorizer', 'orchestrator', '--expected', 'AC1 compiles without errors',
            '--prior-model', prior or seat_model(seat), '--reason', 'Diagnosis stalled',
            '--policy', 'approved', '--seat', seat)


def capability(seat):
    """The disposition and model of the capability reservation of a lane of `seat` in the shipped map."""
    upgrades = SHIPPED['retryUpgradeModel']
    target = upgrades['claude' if seat_model(seat).startswith('claude-') else 'omp']
    return ('retained' if target == seat_model(seat) else 'upgraded'), target


UPGRADE_REASON = upgrade_reason('worker')


STRATEGY = ('--reason', 'Isolate the failing compile boundary', '--expected', 'Fixture compiles in isolation')
