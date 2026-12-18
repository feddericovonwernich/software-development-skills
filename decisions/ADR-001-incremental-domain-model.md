# ADR-001: Move to the domain model incrementally behind ratchets

## Status

Accepted

## Date

2026-12-16

## Context

factorylib was organized by CLI command. Each command reopened the raw record files and derived the workflow state itself, so the same decision was computed at several stages, in the native tools and in the skills, and the copies drifted (#71, #63; #62 unified one decision without giving it a home, and it drifted again). Every package imported every other. #82 adopts the design in [architecture.md](../.agent/skills/domain-model/references/architecture.md): aggregates own their records and decisions, and every other surface asks them.

The factory is in use. Installations update from `main`, and running deliveries keep their records across updates.

## Options

- **Rewrite in a new package and switch over.**
  - Pros: a clean design without intermediate states.
  - Cons: the old and new code would run side by side for the whole migration, and every fix would be needed twice. Behaviour would change all at once, and the real risk is in the record history that installations already hold.
- **Incremental moves, enforced by ratchets.**
  - Pros: every step is a small PR that leaves the suite green. Today's crossings are counted, and the counts can only fall.
  - Cons: the tree is in an intermediate state for a while. A rank order has to say where legacy packages stand.
- **Incremental moves without enforcement.**
  - Pros: no guard work.
  - Cons: the old code paths keep growing while the new ones arrive, and this is how #62's unification drifted.

## Decision

Incremental moves enforced by ratchets. `guards/rules/code/boundaries.py` counts four kinds of crossing per file against `guards/baselines/`, and `guards/ratchet.py` refuses a change that raises a rule's total. Moves never change behaviour, and behaviour changes never move code. A behaviour change that settles a divergence between surfaces gets its own ADR and updates `tests/decisions/` in the same PR.

## Consequences

- Positive: every PR is reviewable on its own, and the rules make regressions visible.
- Negative: legacy packages rank as application code until they dissolve, so a module moved into an aggregate before its dependencies counts its imports of legacy code as crossings. Migrate bottom-up, and pair a move with the fixes that keep the totals from rising.
- Follow-up: the steps listed in #82.
