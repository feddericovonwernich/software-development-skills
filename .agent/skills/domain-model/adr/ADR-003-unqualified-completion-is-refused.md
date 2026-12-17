# ADR-003: An unqualified completion is refused before publication

## Status

Accepted

## Date

2026-12-16

## Context

`tests/decisions/test_progress_decision.py` characterized one input three ways. The input: an implementation assignment, no product edit, a passing check, and no recheck bound at dispatch. That is the #71 incident.
- **Ordinary dispatch:** publication silently recorded `BLOCKED/NO_PROGRESS`. The worker asked for `COMPLETE`, received an immutable original it did not submit, and the attempt was counted as a stall.
- **Persistent checkpoint:** publication refused with `continuation_required` and said what was missing. Nothing was published.
- **Validation:** a `COMPLETE` original with no change failed with `invalid_progress`.

The same happened on the ordinary path whenever a requested `COMPLETE` failed the rules for another reason: proof older than the repair, or changes outside the scope or to protected inputs. It was downgraded to `PARTIAL` or `NO_PROGRESS`. #71 decides that zero edits earn no automatic credit. Verifying retained work has to be bound at dispatch, and a submission that does not qualify should "identify what is needed before finalizing an immutable result, not silently publish a different disposition".

## Options

- **Keep the silent downgrade on ordinary dispatches.**
  - Pros: no change for workers.
  - Cons: the record misstates what the worker submitted. A stall is spent on a verification that may have been the right work. Two surfaces keep answering the same question differently.
- **Accept `COMPLETE` without a change when fresh proof is retained.**
  - Pros: #71's incident would pass.
  - Cons: it credits zero edits and arbitrary logs, which #71 rejects. Real omissions would pass too.
- **Refuse before publication on every path.**
  - Pros: one answer for every surface, and nothing immutable is written for a submission that does not qualify. The worker learns what is needed: make the change, retain fresh proof, restore the scope, or report an explicit unsuccessful attempt.
  - Cons: workers that relied on the downgrade must now submit `NO_PROGRESS` explicitly. A legitimate no-edit verification still needs the dispatch to bind a recheck, which #71's later steps (EP-045 onwards) extend.

## Decision

Refuse. `progress_decision` in the Assignment aggregate raises `continuation_required` for a requested `COMPLETE` that does not qualify, on ordinary dispatches as on checkpoints. The reason names what is missing. The worker's next legal actions are those the native tool and the workflow already teach: continue the same assignment, or report `NO_PROGRESS` with diagnostics.

Unchanged:
- Blocked reports on ordinary dispatches are still classified. An unsubstantiated `IMPEDIMENT` or an empty `PARTIAL` is recorded as `NO_PROGRESS`. Neither misstates a success.
- Checkpoints keep their stricter, documented contract: an explicit `NO_PROGRESS`, a concrete `PARTIAL` handoff, and fresh execution proof.

## Consequences

- Positive: the #71 failure class no longer spends a stall on a misrecorded success, and the ordinary path, checkpoints and validation agree.
- Negative: on the ordinary path, a submission that previously published `PARTIAL` because its proof was stale is now refused until fresh proof is retained.
- Follow-up: #71 EP-045 to EP-048 (binding a no-edit proof, factory-observed execution, recovering histories already recorded as `NO_PROGRESS`).
