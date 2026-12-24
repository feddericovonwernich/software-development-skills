# ADR-017: A rejecting verdict has one recorded disposition

## Status

Accepted

## Date

2026-12-17

## Context

#63 (EP-040), incident steps 1 to 3. The replacement A rejected the staged test correction because it asked for candidate integration evidence, which belongs to the code gate. The coordinators disputed the rejection, but the factory had no record of that judgment:
- Nothing distinguished a disputed timing or scope on unchanged inputs from a genuine defect, an incomplete binding, a missing publication or a real external hold. Each needs a different next step.
- The workflow said to "use the existing workflow triage record". No command wrote one, and no surface read one.
- A rejected review was counted like a producer stall. The coordinators offered a reset of the fixer's exhausted budget, which governed no review dispatch.
- `block-ticket` refused with `recovery_required` and did not name the step that was legal.
- Nothing bounded asking again. A coordinator could keep requesting reviews of the same artifact until one approved.

The decision has one owner: GateRound, whose round ledger holds the verdict, the binding and the technical artifact. The coordinator's judgment is a fact it needs, recorded once.

## Options

- **Parse the verdict and the coordinator's notes for the kind of finding.**
  - Pros: no new record.
  - Cons: prose is not a decision. The factory would overrule a reviewer, or a coordinator, from text. #63 rules out parsing verdict prose.
- **Record the disposition in the round ledger.**
  - Pros: one file per round.
  - Cons: the ledger is rewritten by `dispatch prepare` and `handoff accept`, and a disposition would race with them. A ledger entry that changes after acceptance also weakens the original verdict's audit.
- **An immutable record beside the verdict, written by one command, read by GateRound's records.**
  - Pros: one judgment per verdict that cannot drift. The verdict stays untouched. History without the record replays unchanged: its rejection projects `triage`.
  - Cons: one more file and one more command. The coordinator must record a judgment before the rejection routes anywhere.

For the dispute bound, the coordinator decided between:
- **no bound**: every dispute gets another review;
- **a bound of 1 per equivalence key**: one more review after a dispute, then the owner;
- **a bound of 2**.

The coordinator chose 1. One re-review answers a dispute about timing or scope. A second rejection of the same artifact and binding means the reviewers and the coordinator disagree, and asking again is shopping for an approval.

## Decision

The record is `<verdict>.disposition.json`, beside the reviewer's original, read by `read_disposition` in `delivery/gate/records.py`. It holds:
- `verdict_sha256`, `round`, `binding`, `technical_sha256`;
- `disposition`, `reason` and `finding_refs`;
- `decided_by`, the ticket owner;
- `question`, an optional recorded owner question, with its digest.

`factory review dispose ROUND --assignment ID --attempt N --disposition D --reason TEXT [--finding REF]... [--question PATH]` writes it under the delivery lock. Recording the same disposition again returns it. A different one is refused with `original_mismatch`. Only an accepted `REQUEST_CHANGES` or `BLOCKED` verdict has one (`disposition_not_rejection`).

GateRound owns the rules in `delivery/gate/model/dispositions.py`:
- `DISPOSITIONS`: `disputed_timing`, `disputed_scope`, `artifact_defect`, `incomplete_binding`, `missing_publication`, `external_hold`.
- `check_disposition` validates a record and its idempotence.
- `rejection_route(disposition, facts)` gives the next action of the current rejection:

  | Disposition | Action |
  |---|---|
  | none | `triage` (the coordinator, cannot block) |
  | `disputed_*` | `rereview` on the same binding; with a live A, `open_round` with the original A and a fresh B |
  | `artifact_defect` | `correct` |
  | `incomplete_binding` | `rebind` |
  | `missing_publication` | `reconcile` |
  | `external_hold` | `ask`, or `hold` when a question is recorded (the owner, can block with `--decision`) |

  It returns `disputed` and `disposition`, so another rule can ask whether the current rejection is disputed. `corrections(route, rejections)` names the verdicts that ask the artifact to change ([ADR-049](ADR-049-a-producer-whose-last-attempt-succeeded-takes-the-work-its-review-asks-for.md)).
- The equivalence key is (gate, scope, technical digest, binding). The binding digest does not include the round. `dispute_count` counts the disputes on a key. When an earlier dispute exists on the key, a rejection that is untriaged or disputed again routes to `adjudicate`, for the human owner, and can block. A changed technical digest starts a new key. `check_dispute_bound` refuses another reviewer on that key with `dispute_bound`, at `dispatch prepare`, at `dispatch reserve` and in `review resolve`, which holds with `cause: dispute_bound`.

`review_status` (ADR-016) asks `rejection_route` for a round with a rejecting seat.

`check_blockable` moved to `delivery/ticket/model/blockage.py`. It asks the review statuses that decide blockage: a contextual route, a rejection or an exhausted review budget. A review that only waits for its seats does not decide blockage, as before. The refusal names every row that does not permit blocking, with its action, and carries the rows. A closure report never requires a disposition: an untriaged rejection does not decide its blockage.

A rejected review is not a producer stall. RetryBudget's `check_registered` refuses, for new records only:
- `review_not_stall`: `stalled` for a reviewer assignment with an accepted verdict.
- `retry_unregistered`: an attempt dispatched under another prerequisite, or a settlement of a prerequisite that dispatches attempts for an attempt it did not dispatch. A reservation precedes its dispatch, so it is refused only in the first case.

History replays unchanged (ADR-006).

`retry inspect` adds `lanes` and `governs`, the lanes and the (gate, scope) decisions dispatched under the prerequisite. `continuity delivery` adds `next` in the `idle` and `attention` states: a worker's action, or the first pending review's `next`, or the first objective's. Closure and `gate check` never require a disposition.

## Consequences

- Positive: VF-110 and VF-111 in `tests/delivery/test_review_disposition.py`. VF-116 and the route table in `tests/decisions/test_finding_disposition_decision.py`: objective, continuity, prepare, reserve, resolve and `block-ticket` agree on an untriaged rejection, a dispute with a live A, an exhausted dispute and an unknown-effect hold.
- Negative: an untriaged rejection now refuses `block-ticket` and a Blocked transition, where it was accepted before. Record an `external_hold` disposition and name the decision. The review fixture's `_blocked` does this.
- Negative: a rejection with a pending reviewer decision and an actionable objective now refuses blocking, where a decision used to suffice. The refusal names both rows.
- Deviation from the plan: `retry_unregistered` does not refuse a settlement of a prerequisite that has dispatched nothing. The retry ledger's tests and existing ledgers record retries for synthetic attempts, and the rule could not be enforced there without rewriting them. An attempt dispatched under another prerequisite is always refused, which is the incident's case.
- Scoped out, as in #63: parsing verdict prose, projecting the status into native tools, and carrying approvals across rounds.
