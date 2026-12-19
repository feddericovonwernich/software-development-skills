# Reviews

For the ticket orchestrator: act on a review that has not approved. Examples write `$F` for the factory CLI: `.software-factory/bin/factory` in an installation, `src/bin/factory` in a source checkout ([CLI](../factory-records.md#cli)).

## Pending reviews

`objective inspect RECORD` lists under `reviews` one entry for each gate decision whose latest review round is not approved. Each entry carries the seats and their verdicts, the approval, the staged proof `preflight`, each reviewer's own `budgets` (`prerequisite` and `retry` state; the top-level `prerequisite` and `retry` are the latest reviewer's), the `disposition` of a rejection, the contextual `route` and `next = {action, actor, canBlock, reason, command}`. Act on `next`; its `command` is the CLI call, with placeholders for what you decide, such as the writer. `continuity delivery RECORD` reports the same `next` when the delivery is idle. `block-ticket` refuses while a review's or an objective's next action does not permit blocking, and names each one.

Each review lane, one reviewer role of one gate decision, has its own prerequisite: dispatch Reviewer A and Reviewer B under different ones, and each lane's later attempts in the decision under its own. `dispatch prepare` refuses a prerequisite another lane uses (`prerequisite_shared`) and a lane that changes prerequisite (`prerequisite_switched`). An exhausted lane is the owner's decision, a corrected artifact included. A retry reservation names a new assignment or attempt (`assignment_reused` otherwise); a strategy for a continuing contextual original names a new assignment, since its continuation cannot reuse one. An attempt whose dispatch is already settled or accepted is recorded with `retry record` before the lane is prepared again. An attempt prepared in an earlier round and still held is settled first: `next` is `reconcile` with `assignment reconcile` on that round; settle its dispatch where eligible, then `retry record` its outcome. A preparation its round never registered never launched: `retry record --disposition stalled` retires it, with `--actual-model` naming the model its preparation bound, if any (ADR-034). Only a stall retires it; a strategy or capability reservation never prepared on a key no lane runs any more retires the same way. `round create` refuses to supersede a round whose retry preparation never registered (`retry_unregistered`): replay that `dispatch prepare`, or retire it, first. A prerequisite shared before this rule keeps the lanes it has. A step is held only by the budget of the reviewer it dispatches. When a contextual Reviewer A's budget has spent its strategy and its original continues, the capability slot cannot reach it, and `next` is the owner's (`exhausted`); while its series is held, `next` is `reconcile`. A producer's exhausted or halted budget does not hold the review, and the review's budgets do not hold the producer. Use `retry inspect RECORD PREREQUISITE` to see what a budget governs.

A reviewer's packet ends with the obligations of its gate: what the decision weighs now and what belongs to a later gate. The designated technical artifact is labelled by its role and digest. The same bytes retained by an earlier round are the same artifact.

## Dispose of a rejecting verdict

A rejecting verdict stands; you record what it is about, once, beside it:

```bash
factory --root WORKTREE review dispose ROUND --assignment ID --attempt N --disposition DISPOSITION --reason TEXT [--finding REF]... [--question PATH]
```

| Disposition | When | `next` |
|---|---|---|
| `disputed_timing`, `disputed_scope` | the finding belongs to another gate or scope, on unchanged inputs | `rereview` on the same binding; with the original A live, `open_round` with A and a fresh B |
| `artifact_defect` | the artifact needs a real correction | `correct`: route the original findings to the author or fixer, then a new binding and both reviews |
| `incomplete_binding` | the binding lacks retained inputs the decision needs | `rebind` in a new round; never copy or invent evidence |
| `missing_publication` | an original was not published | `reconcile` |
| `external_hold` | an authority or owner decision holds it; `--question` links the recorded question | `ask` or `hold`, for the owner; the ticket may be blocked with the decision |

Without a disposition the rejection's `next` is `triage`, which does not permit blocking. A historical rejection without one shows the same, and closure and `gate check` never require one. Recording the same disposition again returns it; a different one is refused with `original_mismatch`.

A dispute is answered once. When the same artifact and binding are rejected again after a dispute, `next` is `adjudicate`: the owner decides, and you block with that decision. `dispatch prepare`, `dispatch reserve` and `review resolve` refuse another reviewer for it with `dispute_bound`. A corrected artifact, with a new digest, is a new decision.

## Recover a contextual review

For an unclaimed structured A assignment, `factory --root WORKTREE review resolve DISPATCH` reports the next action. `objective inspect RECORD` includes outstanding contextual seats under `reviewRecovery`, even when filtering by a different implementation prerequisite. They are the contextual `route` of the [pending reviews](#pending-reviews). A review hold does not spend implementation retries.

- `prepare`: B already approved this round and A has no pending dispatch. Prepare `contextual-a` on that round at the indicated attempt, then resolve its dispatch. Do not request inactivity confirmation or block the ticket merely because A has not been assigned.
- `open_round`: the original A is live and settled, and it must reassess a round it already reviewed. Create round `nextRound` on the same `binding`. Prepare `contextual-a` there with the original `writer` and an assignment that is not in `excludeAssignments`. Prepare a fresh `fresh-b` too: both `seats` are required. Never retire a healthy A for this, and never request a higher attempt on its own round.
- `start`, `continue`, `replace`: use the native `herdr_review_continue` tool with `dispatch` only. The installed launcher rechecks the decision when reserving. Continuation uses the verified original writer; replacement requires a new writer. Never modify the original.
- `wait`, `reconcile`, `hold`: wait for ongoing work or reconcile the indicated publication, identity or evidence. A hold on a dispatch names its `cause` and `required_action`. `round_order` and `assignment_reused` mean `open_round`; `writer_mismatch` and `model_mismatch` mean prepare again for the indicated writer; only `host_invalidated` means `reconcile_host`. Its `settlement.eligible` says whether `dispatch settle DISPATCH --authorized --never-launched` applies. Settle only when it is true. A claim, launch host, outcome or receipt is never eligible. Escalate contradictions to the scheduling owner with the dispatch and reason. Never launch twice, assume that a reboot proves inactivity, or use a blocked handoff to dispose of an active claim.
- `request_decision`: the scheduling owner runs `factory --root PLANNING_ROOT review inactivity-request RECORD DISPATCH`, checks the named predecessor and presents the exact `data.form` through the [native ask](../factory-records.md#owner-decisions-through-the-native-ask). Only after independent human confirmation use `review inactivity-apply RECORD DISPATCH --request SHA` in the same planning session. Resolve again. If confirmation is unavailable, name the pending decision explicitly when blocking. This attestation neither approves a review nor grants a retry. Historical evidence already covered by an applicable decision needs no duplicate approval.

`dispatch prepare` refuses, before anything is created, a contextual dispatch that no route could admit. The violation code is the cause: `round_order`, `assignment_reused`, `writer_mismatch` or `model_mismatch`. A continuation never takes a retry model: `model_mismatch` there means a capability reservation is pending for this attempt, and it starts a fresh session. An interrupted preparation resumes only on the route it was prepared for; `retry_held` names it. It also refuses with `review_held` while the contextual series is unreconciled, for example while an earlier reservation is unsettled or A's execution is open. Follow `objective inspect` or reconcile the series. Do not retry with another attempt number.

An unknown external effect still permits a blocked report, never another review launch. Publishing a ticket outcome invalidates pending inactivity requests. After blockage, reconcile the original handoff and [settle](../recovery/writers.md#reconcile-attempts) any verified never-submitted dispatch before transfer; use historical writer reconciliation on the blocked pin, not a new launch under the previous owner.

Keep Reviewer B's accepted original only for its exact candidate. A changed candidate requires a new binding and new independent reviews. A reminder after a missed publication grants no authority. After a repeated stop, reconcile the claim, release or retirement evidence, and any late publication. Only a verified, explicitly retired unpublished assignment can be replaced without a predecessor verdict. Use a fresh writer, never continue the retired host or submit a verdict for a reviewer.
