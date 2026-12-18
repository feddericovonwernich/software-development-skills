"""Model routing for retries."""


UPGRADE = 'openai-codex/gpt-6.2-sol'


def upgrade_reason(seat):
    """The fields of an upgrade reserved for a lane of `seat` that ran an OMP model below the upgrade target."""
    return ('--authorizer', 'orchestrator', '--expected', 'AC1 compiles without errors',
            '--prior-model', 'openai-codex/gpt-6.1-terra', '--reason', 'Diagnosis stalled',
            '--policy', 'approved', '--seat', seat)


UPGRADE_REASON = upgrade_reason('worker')


STRATEGY = ('--reason', 'Isolate the failing compile boundary', '--expected', 'Fixture compiles in isolation')
