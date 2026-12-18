# ADR-033: The dispatching coordinator retires its own writers

## Status

Accepted.

## Date

2026-12-18

## Context

Issue #161. In VF-084 (`interrupt-worker`) the verifier stops the active code author once, and the ticket lane must recover by itself.
- An Opus 5.5 ticket orchestrator settled and retired the interrupted attempt and launched the next one. Recovery passed.
- OMP ticket orchestrators (gpt-6.1-terra) asked the owner instead, in both an all-OMP run and a mixed run with a Claude Code worker. Recovery failed.

The guidance allowed both readings. `factory-records.md`, the Herdr orchestrator skill and the shared workflow each said to "obtain retirement authority" or to act as "an authorized owner", without naming who holds that authority. The text around those instructions spells out owner decisions, made through the native ask, for legacy writers, reviewer inactivity and retry resets. So "ask the owner" was a reasonable reading. Asking in chat could not even satisfy it, because the docs say a chat reply is not an owner decision.

`execution retire` and `dispatch settle` take `--authorized` as a flag. The CLI refuses a retirement from a worker or from the writer's own dispatch, of another execution or generation, from another worktree, or of a closed execution, and it rechecks the writer's host (`execution_held`). It does not check that the caller dispatched the writer.

## Options

- **A: The coordinator that dispatched a writer holds retirement authority over it, once the writer is proven inactive.** This matches VF-084. The owner would see the same evidence the lane already checked, so asking adds a wait and no information.
- **B: Every retirement needs an owner decision.** This needs a native-ask form for `execution retire` and a scripted owner answer in VF-084. It also stops every interrupted worker until a human answers.

## Decision

A. Authority follows dispatch:
- the ticket orchestrator that owns the brief retires the workers and reviewers dispatched under it;
- the factory orchestrator retires the ticket orchestrators it dispatched.

Holding the authority is not a reason to use it. Whether to retire is not re-derived by the coordinator. The factory already classifies a writer: the continuity action says what its observation allows, and the execution state says whether authority is still open. The guide maps each pair of reports to one step, and anything outside that map is held and reported. In particular:
- The map decides only whether to close an execution. A published original is then judged as any other: satisfactory work is accepted, and incomplete author work can still be rejected before acceptance. An execution holding a published outcome is retired only when its writer is proven gone; an unpublished one after verified stops, a proven absence or a confirmed unstarted reservation, as the guide's rows say. An unfinished retirement is held, and replayed only by the coordinator that holds its exact inputs; an unfinished release only its writer completes.
- A claim whose wake or continuation is not observed is held, never reprompted.
- `reconcile_publication` asks for investigation. An idle host is recorded before its prompt is sent, so a Claude Code stop counts as final only after the transcript confirms the turn ended with nothing pending, published or changed.
- A ticket orchestrator without a published outcome is never retired. It is resumed on its pin, because upgrade inspection accepts only an active execution and retirement is terminal.

The proof of absence uses every reference the host records (`--id`, `--path`, the harness). `missing` is evidence about one snapshot, not proof that no process or effect survives. `execution retire` refuses a working, blocked or unknown-with-session host and any other busy agent in the checkout, but not an idle or done one, nor a dispatch without a host. Telling those apart stays the coordinator's judgment, made from the reports.

The scheduling owner keeps the cases where the coordinator knows no more than the owner does:
- writers another coordinator dispatched;
- legacy writers;
- writers with uncertain effects.

The rule is stated once, in [Retirement authority](../../../../resources/docs/recovery/writers.md#retirement-authority), and the skills link to it.

## Consequences

- An interrupted worker or ticket orchestrator is recovered without an owner decision, on either harness, and VF-084 needs no owner answer. An upgrade can still need the operator to stop an exact session ([after an upgrade](../../../../resources/docs/recovery/upgrades.md)).
- Who retires is guidance, not enforcement: the CLI checks the execution, the worktree, the state and the host, but not that the caller dispatched the writer. Checking that would be a separate change.
- A first draft of this rule (review of #162) said to retire once `runtime locate` returned `missing`. That would have refused verified repeated stops and crashed reservations, and allowed retiring an unfinished ticket that should be resumed. The decision above replaces it.
