# ADR-034: Reviewers have their own seats, and each pair spans two model families

## Status

Accepted

Supersedes in part [ADR-032](ADR-032-live-verification-puts-any-seat-on-either-harness.md): its "Scenarios that install their own historical build ... refuse `--models`". Builds [ADR-030](ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md)'s per-review-seat extension point, and amends its single `retryUpgradeModel` id.

## Date

2026-12-18

## Context

The owner wants no review pair drawn from one model family. The architect (and the architect who revises after drift) runs on gpt-6.2-sol, contextual Reviewer A on Claude Code with Opus 5.5, and fresh Reviewer B on gpt-6.2-sol. In the other gates the authors stay on OpenAI's gpt-6-luna, Reviewer A runs on Claude Sonnet 5.5, and Reviewer B on gpt-6.1-terra. Reviewer A is always from another family than the authors, and Reviewer B is never the authors' exact model.

Before this, a worker's seat followed its gate alone: one `architecture` seat for the architecture gate's author, fixer and both reviewers, and one `worker` seat for every other worker, reviewers included. Both reviewers of a pair always ran on one model, usually the author's.

A lane already knows its review mode: every launch exports `SOFTWARE_FACTORY_REVIEW_MODE` (`contextual`, `fresh` or `independent`) from its dispatch, and `dispatch inspect` reports it.

## Options

### Shape of the map

- **A: Flat reviewer seats: `architectureReviewerA` and `architectureReviewerB` for the architecture gate, `reviewerA` and `reviewerB` for every other gate.** Each is a seat like the others (an OMP string or `{harness, model}`), chosen from the gate and the review mode. The map stays flat, and every seat has one model.
- **B: Grouped objects** (`architecture: {author, contextual, fresh}`). `{"harness", "model"}` is already an object seat, so the shapes would need telling apart, and every reader of the map would change.
- **C: A reviewer pair per gate** (`testsReviewerA`, `codeReviewerA`, ...). Eight more seats where two serve every non-architecture gate alike; the architecture gate is the one whose reviews the owner prices differently.

### A map without the new seats

- **A: Refuse it** (`Missing model for reviewerA`), as every missing seat already is.
- **B: Fall back to `architecture` or `worker`.** Older customized maps would keep working, but the map would no longer show who reviews.

### The single independent review of light mode

- **A: Reviewer A's seat.** The only review comes from another family than the authors.
- **B: Reviewer B's seat.** The author's family reviews its own work.

### Upgrading a lane on Claude Code

ADR-030 kept `retryUpgradeModel` one model id, which runs only on the upgraded lane's harness. With every Reviewer A on Claude Code and an OMP upgrade id, no Reviewer A could be upgraded.

- **A: `retryUpgradeModel` may be `{harness: model}`.** A lane upgrades to the entry for the harness its prior model ran on; one id keeps its meaning.
- **B: Keep one id** and accept that the Claude Code lanes are never upgraded.

## Decision

Shape **A**; a missing seat is **refused**; the independent review takes **Reviewer A's seat**; and the upgrade model may name **one model per harness** (A).

- `model_seat(gate, review_mode)` (`delivery/assignment/model/vocabulary.py`) owns the rule. In the architecture gate: `contextual` and `independent` run on `architectureReviewerA`, `fresh` on `architectureReviewerB`, and the author and fixer (the Architect Revision Agent included) on `architecture`. In every other gate: `contextual` and `independent` on `reviewerA`, `fresh` on `reviewerB`, and authors, fixers and verifiers on `worker`. Orchestrators keep their own seats in every gate.
- `factory runtime lane` and `runtime seat` take `--review-mode`. `software-factory-lane`, `software-factory-omp` and `software-factory-claude` pass `SOFTWARE_FACTORY_REVIEW_MODE`. `dispatch inspect` reports the reviewer's own seat and harness, which the spawn tools already follow.
- `retryUpgradeModel` is one model id or `{"omp": ..., "claude": ...}`. `retry record` checks an upgrade against the entry for the harness of `--prior-model` (`cli/_lanes.upgrade_model`; the id patterns do not overlap, `runtime.model_harness`). The retry ledger accepts an exact model id on either harness (`delivery/retry` `MODEL_ID`, tested against `runtime/_claude.MODEL`). `factory runtime harnesses` refuses an invalid entry at startup.
- The shipped map:

| Seat | Model |
|---|---|
| `factoryOrchestrator` | OMP `openai-codex/gpt-6.3-astra` |
| `ticketOrchestrator` | OMP `openai-codex/gpt-6.2-sol` |
| `architecture` | OMP `openai-codex/gpt-6.2-sol` |
| `architectureReviewerA` | Claude Code `claude-opus-5-5` |
| `architectureReviewerB` | OMP `openai-codex/gpt-6.2-sol` |
| `worker` | OMP `openai-codex/gpt-6-luna` |
| `reviewerA` | Claude Code `claude-sonnet-5-5` |
| `reviewerB` | OMP `openai-codex/gpt-6.1-terra` |
| `retryUpgradeModel` | OMP `openai-codex/gpt-6.2-sol`, Claude Code `claude-opus-5-5` |

### Live verification

The shipped map puts seats on Claude Code, so the OMP-only scenarios (ADR-032) refuse it. They run with `create --models FILE` and an all-OMP map. Scenarios that install a historical build now accept `--models` too: the historical build keeps its own map, and the file replaces the candidate's map when the scenario installs or updates to the candidate (`install_bundle` and `legacy_fixture.upgrade`). `install` checks the installed map's digest for these scenarios as for the others. The verifier checks an upgrade object's entries on their own harnesses.

## Consequences

- A default installation now needs Claude Code as well as OMP: installed, logged in, and with the project trusted ([Claude Code lanes](../handbook/harnesses.md#claude-code-lanes)). Every Reviewer A and every light-mode review runs there. An installation without it moves those seats to OMP models in its own map.
- A customized map from before this change stops at startup with `Missing model for …` until it names the four reviewer seats.
- A contextual Reviewer A continues its own session (ADR-027), so moving a reviewer seat to another harness during a run refuses the continuation, as for any seat.
- Every OMP-only live scenario needs an all-OMP `--models` file while the shipped map has a Claude Code seat.
- Another split, such as a reviewer pair for one more gate, is more names in `model_seat`.
