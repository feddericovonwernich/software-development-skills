# ADR-034: Reviewers have their own seats, and each pair spans two model families

## Status

Accepted

Supersedes in part [ADR-032](ADR-032-live-verification-puts-any-seat-on-either-harness.md): its "Scenarios that install their own historical build ... refuse `--models`". Builds [ADR-030](ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md)'s per-review-seat extension point, and amends its single `retryUpgradeModel` id.

## Date

2026-12-18

## Context

The owner wants no review pair drawn from one model family. The architect (and the architect who revises after drift) runs on gpt-6.2-sol, contextual Reviewer A on Claude Code with Opus 5.5, and fresh Reviewer B on gpt-6.2-sol. In the other gates the authors stay on OpenAI's gpt-6-luna, Reviewer A runs on Claude Sonnet 5.5, and Reviewer B on gpt-6.1-terra. In every gate Reviewer A is from another family than the authors and than Reviewer B; outside the architecture gate, Reviewer B is not the authors' exact model either. The architect and Architecture Reviewer B both run gpt-6.2-sol, as the owner chose.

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

- **A: `retryUpgradeModel` may be `{harness: model}`.** A lane upgrades to the entry for its own harness; one id keeps its meaning for the harness that runs it.
- **B: Keep one id** and accept that the Claude Code lanes are never upgraded.

### Which lane an upgrade is for

One prerequisite's retry budget can govern lanes on several seats, such as both reviewers of a pair. Until now every lane ran one model, so `retry record` took the upgrade's harness from the `--prior-model` the orchestrator reported, and every later dispatch under the prerequisite ran the retained model. With seats on two harnesses, a mistyped or OMP-shaped prior (Claude Code's own startup pin is `anthropic/claude-...`) picks the wrong harness's target, which fails only at launch after the slot is spent; and Reviewer B's upgrade would be handed to Reviewer A.

- **A: The reservation names its seat.** `retry record --seat` gives the lane's seat, whose harness decides the target and must run the prior model. The reservation is prepared only for that seat, and the model it retains reaches only that seat's later dispatches.
- **B: Read the seat from the round ledger.** The reserved attempt is a new assignment, prepared after the reservation, so nothing registers its lane yet.
- **C: Check only at preparation.** The mistake still spends the slot, and the prerequisite holds for the owner.

### A lane already at its upgrade target

The architect and Architecture Reviewer B start on gpt-6.2-sol and Architecture Reviewer A on Opus 5.5, the upgrade targets of their harnesses. The budget's capability step after two stalls was an upgrade, which needs a model above the prior one, and exhaustion needs that step spent; the only other form, `retained`, was allowed only after a reset.

- **A: Retain the target in any round.** A lane that already runs its harness's target reserves it as `retained`, with the same authorizer, reason and falsifiable expectation, as a later round already does. The budget keeps one shape: two stalls, one capability reservation, one strategy, then exhaustion.
- **B: Skip the step when the lane is at the target.** The budget would need the lane's seat for every stall, and a reset's validity would depend on the map at replay time.

## Decision

Shape **A**; a missing seat is **refused**; the independent review takes **Reviewer A's seat**; the upgrade model may name **one model per harness** (A); a reservation **names its seat** (A); and a lane at its target **retains it** (A).

- `model_seat(gate, review_mode)` (`delivery/assignment/model/vocabulary.py`) owns the rule. In the architecture gate: `contextual` and `independent` run on `architectureReviewerA`, `fresh` on `architectureReviewerB`, and the author and fixer (the Architect Revision Agent included) on `architecture`. In every other gate: `contextual` and `independent` on `reviewerA`, `fresh` on `reviewerB`, and authors, fixers and verifiers on `worker`. Orchestrators keep their own seats in every gate.
- `factory runtime lane` and `runtime seat` take `--review-mode`. `software-factory-lane`, `software-factory-omp` and `software-factory-claude` pass `SOFTWARE_FACTORY_REVIEW_MODE`. `dispatch inspect` reports the reviewer's own seat and harness, which the spawn tools already follow.
- `retryUpgradeModel` is one model id, the target of the harness that runs it, or `{"omp": ..., "claude": ...}`. `factory runtime harnesses` refuses at startup a map that is not a JSON object, an invalid or alias entry, or one that names no target for a harness some seat runs on, so every lane can be upgraded or retained (`cli/_lanes.harnesses`).
- `retry record --disposition upgraded|retained` requires `--seat`, the seat `dispatch inspect` reports for the lane. Only a seat a round's dispatch runs on can be named (`_lanes.WORKER_SEATS`); the orchestrator seats are refused before anything is recorded. The seat's harness decides the target, and `--prior-model` must be the model that seat's lanes run under this budget: the model it retained, or else its own configured model (`cli/retry._check_prior`). The orchestrator names that model; it cannot choose another, so whether the step is an upgrade or a retention follows from the map.
- The record keeps the seat. Preparation refuses a dispatch of another seat, and a capability reservation prepared for a seat that would not run its model, such as one from before seats were bound prepared for a seat on another harness (`admit_dispatch`). Before preparing or reserving a launch, the reserved model is checked against the seat's current lane, so a seat moved to another harness is refused before any record or claim (`cli/retry.dispatch_slot`). The prepared record keeps the seat and the model it binds; its settlement must report that model, and one that binds none does not need the retained one (`delivery/retry` `budget`). Records prepared before they kept the seat keep the earlier rule. A reservation from before seats were bound reaches every seat whose harness runs its model, as it did. Replaying a ledger never fails on the map: a target the map no longer names only withholds that choice (`_lanes.projected_upgrade`).
- While an attempt is prepared, its seat runs the model the preparation bound, also when an interrupted preparation is repeated after the map changed; the launch then checks it against the seat's lane (`seat_model`, `preparedBinding`). A retention recorded for a seat after a reservation without one is checked against the prior model `retry record` verified for that seat, never against a later map.
- A contextual continuation keeps its session and the retry model its original reviewer was launched with, or none, as the ledger records it (`launch_model`), under any prerequisite: preparation, launch and submission give it that model, never the budget's or the map's (`cli/_contextual_admission.continuation`, `dispatch_slot(continues=...)`). A capability reservation bound to the next contextual attempt whose model differs, while the ledger says the original can continue, is refused at preparation with `model_mismatch` before anything is recorded: for the original writer, and for a fresh writer unless the runtime route already replaces the original. The required action is `withdraw`: a capability reservation no dispatch has taken can be withdrawn (`retry record --disposition withdrawn`), which returns the slot and the model retained before it, so the orchestrator can reserve one the continuation can use. A dispatch prepared otherwise is held at resolution (`model_mismatch`, `continue`: settle and prepare again). Replacing a live reviewer to change its model would need a new owner-authorized transition, which this decision does not add.
- `objective inspect` follows a pending reservation's own seat: its missing role with the exact assignment and attempt, then its dispatch through launch, verdict and acceptance to the retry's settlement (`settle_retry`), before any other seat. A reservation for the contextual seat selects nothing: the resolver's route decides (`delivery/gate/model/status._reserved`).
- Replay refuses a preparation that records its seat but changes the reserved seat, or the model of a capability reservation, as `admit_dispatch` does when it is written.
- The live verifier's gateway and reset checks drop a withdrawal with the unprepared reservation it withdraws, and refuse any other withdrawal (`gateway.spent`).
- `herdr_ticket_spawn` checks a requested model before a replacement claims, splits or hands over the ticket: the seat's model, or on a replacement attempt the upgrade target of the ticket seat's harness, the factory's bounded ticket upgrade (`checkTicketModel`). It resolves the lane with that model. An unstructured `herdr_spawn`, with no reservation to verify, runs only its seat's model, and only a reviewer names a review mode, which picks a reviewer's seat. One `retryUpgradeModel` id is a Claude Code target only when it is a Claude Code id, as `runtime.model_harness` decides. No retry ledger reserves a model for an orchestrator seat.
- A resumed session on a seat moved to another harness is refused also when an explicit model is given (`cli/_lanes.lane`).
- `retained` is allowed in any round when the prior model is already the lane's target; `upgraded` then tells the orchestrator to retain. `retry inspect` keeps offering the step as `upgrade` (`retain` in a later round that kept a model); it does not know the seat, so the stalled lane's seat decides whether `retry record` takes `upgraded` or `retained`, and refuses the other.
- The retry ledger and the launch tools accept an exact model id on either harness: `delivery/retry` `MODEL_ID`, tested against `runtime/_claude.MODEL` and against the extension's `modelId` (`core/launch.ts`).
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

The shipped map puts seats on Claude Code, so the OMP-only scenarios (ADR-032) refuse it. They run with `create --models FILE` and an all-OMP map. Scenarios that install a historical build now accept `--models` too: the historical build keeps its own map, and the file replaces the candidate's map when the scenario installs or updates to the candidate (`install_bundle` and `legacy_fixture.upgrade`). `install` checks the installed map's digest for these scenarios as for the others, before it publishes `installed`: a scenario returns the event's fields and `exercise.install` publishes them. The verifier checks an upgrade object's entries on their own harnesses, refuses a map with no target for a harness some seat runs on, as the candidate does, and its fixtures read an upgrade in either form (`harness.upgrade_for`). `launch` requires the project trusted in Claude Code whenever any seat of the installed map runs there, not only the coordinator's.

## Consequences

- A default installation now needs Claude Code as well as OMP: installed, logged in, and with the project trusted ([Claude Code lanes](../handbook/harnesses.md#claude-code-lanes)). Every Reviewer A and every light-mode review runs there. An installation without it moves those seats to OMP models in its own map.
- A customized map from before this change stops at startup with `Missing model for …` until it names the four reviewer seats.
- A contextual Reviewer A continues its own live session (ADR-027) on the harness it was launched on, whatever the map now says: moving its seat to another harness mid-run takes effect for the next launched session. Relaunching a session whose seat has moved is refused, as for any seat.
- `retry record` for an upgrade or retention needs `--seat` and the seat's own model as `--prior-model`; orchestrators read the seat from `dispatch inspect` and the model from `runtime lane`.
- Every OMP-only live scenario needs an all-OMP `--models` file while the shipped map has a Claude Code seat.
- Another split, such as a reviewer pair for one more gate, is more names in `model_seat`.
