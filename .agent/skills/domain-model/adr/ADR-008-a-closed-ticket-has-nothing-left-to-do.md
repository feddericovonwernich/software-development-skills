# ADR-008: A closed ticket has nothing left to do

## Status

Accepted

## Date

2026-12-17

## Context

The live VF-001 run after the migration (`d8ae582523c01b49173a25bfbfac7fb4`) closed its ticket. `closure prepare` published a `COMPLETE` report with a closure manifest after the last round. `objective inspect` still answered `actions: ['review']` for every implementation prerequisite. That answer predates the migration: `_decision` says `review` for any `COMPLETE` attempt with no next step, and nothing asked whether the ticket had already been closed.

A coordinator resumed after compaction reads `objective inspect` before acting (workflow.md). For it, `review` on a closed ticket is an invitation to start review rounds that are already approved and closed.

A later `BLOCKED` report may still supersede a closure, for example when the replay fails after approval. Existing tests in `tests/delivery/test_closure_*.py` cover this.

## Options

- **Leave the answer and document that objectives describe prerequisites, not the ticket.**
  - Pros: no change.
  - Cons: the projection is the coordinator's next-step answer, and this one is wrong. The fix would live only in prose that the skills already defer to the CLI on.
- **Refuse every later report, including `BLOCKED`, once the ticket is closed.**
  - Pros: a closed ticket is final.
  - Cons: it would forbid recording a failure discovered after closure, which the closure tests require. It changes behaviour beyond the anomaly.
- **Answer `closed` in the projection and offer no actions; leave publication unchanged.**
  - Pros: the coordinator is told the truth. Nothing it could already do is taken away. A later round or a `BLOCKED` report reopens the answer by itself.
  - Cons: two places could still disagree in principle: blocking stays allowed while the projection says there is nothing to do. That is intended: blocking after closure is a supersession, not a next step.

## Decision

TicketDelivery's `closed(report, links, rounds)` in `delivery/ticket/model/closure.py` decides it. The ticket is closed when its current report is `COMPLETE`, carries a `closure_sha256` and was published after the last round.

`objective inspect` returns `closed`. When it is true, every objective has `actions: []` and `canBlock: false`. `require_blockable` and publication are unchanged.

## Consequences

- Positive: a resumed coordinator sees a closed ticket as closed. `tests/decisions/test_closed_ticket_decision.py` characterizes the answer before closure, after it and after a reopening round.
- Negative: none for stored history. `closed` is computed, not recorded.
