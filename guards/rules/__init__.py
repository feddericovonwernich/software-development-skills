"""Every deterministic guard rule, by scope. guards/HISTORY.md records why each exists.

A new rule goes in rules/tests/ (how tests are written and what they may start)
or rules/code/ (how factory code is written), is listed in its module's RULES,
and gets an entry in guards/HISTORY.md. See
.agent/skills/deterministic-guards/SKILL.md.
"""
from pathlib import Path

from ._rule import ROOT, Context, Rule


def registry():
    """All rules, active ones only: retired rules live on in guards/HISTORY.md."""
    from .code import (approvals, boundaries, documented_commands, history, identity, layout, locks, naming, registrations, repository, size,
                       verifier, vocabulary)
    from .tests import process_policy, static
    rules = [*static.RULES, *process_policy.RULES, *layout.RULES, *locks.RULES, *history.RULES, *repository.RULES, *verifier.RULES, *boundaries.RULES,
             *vocabulary.RULES, *registrations.RULES, *size.RULES, *naming.RULES,
             *documented_commands.RULES, *identity.RULES, *approvals.RULES]
    ids = [rule.id for rule in rules]
    duplicated = {rule_id for rule_id in ids if ids.count(rule_id) > 1}
    if duplicated:
        raise ValueError(f'Duplicate rule ids: {sorted(duplicated)}')
    return rules


def check(context):
    """Every breach of a static rule, as '[rule-id] path:line: message'."""
    breaches = []
    for rule in registry():
        if rule.check is None:
            continue
        for path, line, message in rule.check(context):
            try:
                shown = Path(path).relative_to(context.root)
            except ValueError:
                shown = path
            breaches.append(f'[{rule.id}] {shown}:{line}: {message}')
    return breaches

