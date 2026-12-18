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

`execution retire` and `dispatch settle` take `--authorized` as a flag. The CLI refuses a retirement only from a worker or for the wrong execution or generation.

## Options

- **A: The coordinator that dispatched a writer holds retirement authority over it, once the writer is proven inactive.** This matches VF-084. The owner would see the same evidence the lane already checked, so asking adds a wait and no information.
- **B: Every retirement needs an owner decision.** This needs a native-ask form for `execution retire` and a scripted owner answer in VF-084. It also stops every interrupted worker until a human answers.

## Decision

A. Authority follows dispatch:
- the ticket orchestrator that owns the brief retires the workers and reviewers dispatched under it;
- the factory orchestrator retires the ticket orchestrators it dispatched.

Authority does not prove inactivity. The proof is the same on both harnesses:
- `runtime locate --harness` (the harness the host record names, with the session's recorded identity) returns `missing`;
- no late original, receipt or external effect has arrived.

Any other status is a hold.

The scheduling owner keeps the cases where the coordinator knows no more than the owner does:
- writers another coordinator dispatched;
- legacy writers;
- writers with uncertain effects.

The rule is stated once, in `factory-records.md#retirement-authority`, and the skills link to it.

## Consequences

- An interrupted worker or ticket orchestrator is recovered without a human, on either harness. VF-084 needs no owner answer.
- The rule is guidance, not enforcement: the CLI still accepts `--authorized` from any non-worker. Checking the dispatcher against the retiring component would be a separate change.
