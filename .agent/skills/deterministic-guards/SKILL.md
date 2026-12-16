---
name: deterministic-guards
description: Turn slop found in the software factory repository into deterministic guard rules so agents cannot reintroduce it. Use whenever you work on this repository, and always when you fix a defect, review a change, or see an agent-made pattern that a machine could have rejected.
---

# Deterministic guards

Keep this in mind for all work on the factory repository. A fix is not finished while the same mistake can come back unnoticed. When you find slop, ask: **could a deterministic check have refused this?** If yes, add the guard in the same change as the fix.

Slop is a pattern that is wrong for this codebase and easy for an agent to repeat. Examples already guarded: tests that start real processes, sleeping, installing `HEAD` instead of the working tree, helpers that unittest collects as tests, `__file__`-relative paths, modules outside their domain package, locks that keep stale observations. Each one has an entry in [guards/HISTORY.md](../../../guards/HISTORY.md); read it before writing a rule, to extend an existing one instead of duplicating it.

## Decide whether it is a guard

A guard must be all of:

1. **Decidable.** It is computed from source (AST, file layout) or from counted behaviour while a test runs, with no heuristics, thresholds tuned to today's code, network or clock.
2. **Exact.** It has no false positives on the current repository. If the honest rule has a few legitimate exceptions, name them in the rule, next to the reason, or let the code declare them at the site (as `@process_policy.real_processes(reason)` does). Never exempt by silencing a whole file.
3. **Actionable.** Its message says what to do instead, not just what is wrong.

Anything that needs judgment stays with review: policy ownership, authority and recovery decisions go to [decision-ownership-review](../decision-ownership-review/SKILL.md), not to a textual rule. Say so in the change when you find slop that cannot be guarded, and why.

## Add the guard

1. Choose the scope. Rules about how tests are written or what they may start go in `guards/rules/tests/`; rules about factory code go in `guards/rules/code/`. A static rule is a `Rule(id, scope, forbids, check)` whose check yields `(path, line, message)`; list it in its module's `RULES`, and add the module to `guards.rules.registry()` if it is new. Runtime rules belong in `guards/rules/tests/process_policy.py`.
2. Prove it in `guards/tests/`. Show at least one breach it catches and one near miss it accepts. For code rules, introduce the defect into a copy of `src/bin/factorylib`, as `test_guards_code_rules.py` does.
3. Run it on the repository. Fix every existing breach in the same change, or declare each legitimate exception with its reason. Do not merge a rule that the repository breaks.
4. Record it in `guards/HISTORY.md` under **Active**: scope, the PR that adds it and the date, what it prevents, the incident that motivated it (or "preventive" and why), and how to comply. `guards/tests/test_guards_history.py` fails until the entry and the rule match.
5. Run `python3 guards/run.py`. CI runs the same on every pull request and every push to `main`.

## Never weaken a guard silently

Do not delete, loosen or bypass a rule to make a change pass. Fix the change. If a rule is wrong, change it in its own reviewed change: update its entry, or move it to **Retired** with the PR and the reason. History entries are never deleted. A declared exception always carries a reason that a reviewer can check.

When you report your work, list any guard you added, extended or retired, and any slop you found but could not guard.
