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

Holding the authority is not a reason to use it. Whether to retire comes from the factory's observation, not from the coordinator's own check:
- A published but unaccepted outcome waits for release (`await_release`). When the host is proven gone, only the open execution is retired, and the unchanged original is then accepted. A valid outcome is never settled as rejected. This holds for workers and for ticket orchestrators.
- A worker or reviewer without an outcome follows the action `continuity delivery` reports. `reconcile_retirement` (a verified repeated stop) permits retirement after checking late originals and effects. So does a Claude Code worker's `reconcile_publication` from an idle session, since Claude Code lanes get no continuation. `reconcile_absence` needs a search for a moved session first. A reservation that crashed before startup is settled as a claimed assignment once its launch is confirmed never to have started.
- A ticket orchestrator without a published outcome is never retired. It is resumed on its pin, because upgrade inspection accepts only an active execution and retirement is terminal.

The proof of absence uses every reference the host records (`--id`, `--path`, the harness). `missing` is evidence about one snapshot, not proof that no process or effect survives. `execution retire` refuses only a `working`, `blocked` or `unknown` host, so telling an idle session that stopped for good from one that may continue is the coordinator's judgment, made from the reported action.

The scheduling owner keeps the cases where the coordinator knows no more than the owner does:
- writers another coordinator dispatched;
- legacy writers;
- writers with uncertain effects.

The rule is stated once, in [Retirement authority](../../../../resources/docs/recovery/writers.md#retirement-authority), and the skills link to it.

## Consequences

- An interrupted worker or ticket orchestrator is recovered without an owner decision, on either harness, and VF-084 needs no owner answer. An upgrade can still need the operator to stop an exact session ([after an upgrade](../../../../resources/docs/recovery/upgrades.md)).
- Who retires is guidance, not enforcement: the CLI checks the execution, the worktree, the state and the host, but not that the caller dispatched the writer. Checking that would be a separate change.
- A first draft of this rule (review of #162) said to retire once `runtime locate` returned `missing`. That would have refused verified repeated stops and crashed reservations, and allowed retiring an unfinished ticket that should be resumed. The decision above replaces it.
