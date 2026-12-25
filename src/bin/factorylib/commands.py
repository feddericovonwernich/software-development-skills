"""Each `factory` command and the module that implements it.

A command module exposes ``register(parser)``. Public modules in the domain
packages are commands; modules prefixed with ``_`` are shared internals.
"""

COMMANDS = {
    'archive': 'cli.archive',
    'artifact': 'cli.artifact',
    'assignment': 'cli.assignment',
    'binding': 'cli.binding',
    'closure': 'cli.closure',
    'continuity': 'cli.continuity',
    'decision': 'cli.decision',
    'delegate': 'cli.delegate',
    'dispatch': 'cli.dispatch',
    'docs': 'cli.docs',
    'evidence': 'cli.evidence',
    'execution': 'cli.execution',
    'feedback': 'cli.feedback',
    'gate': 'cli.gate',
    'git': 'cli.git',
    'handoff': 'cli.handoff',
    'hold': 'cli.hold',
    'intake': 'cli.intake',
    'journal': 'cli.journal',
    'objective': 'cli.objective',
    'leftover': 'cli.leftover',
    'permission': 'cli.permission',
    'project': 'cli.project',
    'publish': 'cli.publish',
    'question': 'cli.question',
    'recovery': 'cli.recovery',
    'retry': 'cli.retry',
    'review': 'cli.review',
    'round': 'cli.round',
    'run': 'cli.run',
    'runtime': 'cli.runtime',
    'schedule': 'cli.schedule',
    'telemetry': 'cli.telemetry',
    'ticket': 'cli.ticket',
    'upgrade': 'cli.upgrade',
    'vocabulary': 'cli.vocabulary',
}
