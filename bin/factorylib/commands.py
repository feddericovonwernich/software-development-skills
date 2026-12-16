"""Each `factory` command and the module that implements it.

A command module exposes ``register(parser)``. Public modules in the domain
packages are commands; modules prefixed with ``_`` are shared internals.
"""

COMMANDS = {
    'archive': 'delivery.archive',
    'artifact': 'handoffs.artifact',
    'assignment': 'delivery.assignment',
    'binding': 'review.binding',
    'closure': 'review.closure',
    'continuity': 'recovery.continuity',
    'dispatch': 'delivery.dispatch',
    'docs': 'planning.docs',
    'evidence': 'handoffs.evidence',
    'execution': 'delivery.execution',
    'feedback': 'handoffs.feedback',
    'gate': 'review.gate',
    'git': 'integrations.git',
    'handoff': 'handoffs.handoff',
    'hold': 'recovery.hold',
    'intake': 'planning.intake',
    'journal': 'delivery.journal',
    'objective': 'recovery.objective',
    'project': 'planning.project',
    'question': 'planning.question',
    'recovery': 'recovery.recovery',
    'retry': 'recovery.retry',
    'review': 'review.review',
    'round': 'delivery.round',
    'run': 'delivery.run',
    'runtime': 'integrations.runtime',
    'schedule': 'delivery.schedule',
    'telemetry': 'integrations.telemetry',
    'ticket': 'planning.ticket',
    'upgrade': 'integrations.upgrade',
}
