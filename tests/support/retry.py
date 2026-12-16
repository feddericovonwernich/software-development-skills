"""Model routing for retries."""


UPGRADE = 'openai-codex/gpt-6.2-sol'


UPGRADE_REASON = ('--authorizer', 'orchestrator', '--expected', 'AC1 compiles without errors',
                  '--prior-model', 'openai-codex/gpt-6.1-terra', '--reason', 'Diagnosis stalled',
                  '--policy', 'approved')


STRATEGY = ('--reason', 'Isolate the failing compile boundary', '--expected', 'Fixture compiles in isolation')
