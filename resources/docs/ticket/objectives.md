# Implementation objectives

For the ticket orchestrator: what an implementation objective permits next. Examples write `$F` for the factory CLI: `.software-factory/bin/factory` in an installation, `src/bin/factory` in a source checkout ([CLI](../factory-records.md#cli)).

## Execution objectives

`objective inspect RECORD [PREREQUISITE]` projects accepted attempts, evidence, retry decisions, retained capability, permitted next actions and any remaining checkpoint. The original dispatch and publication receipt, not terminal text, identify the work. A checkpoint dispatch leads with its unit under `## Task` (`## Assigned unit` in earlier dispatches), which `dispatch prepare` also returns as `assignment`, next to `completion`, what completing the dispatch requires; the coordinator's details and the background after it never widen it, and only the `integrate` checkpoint has `integration: true`. `BLOCKED` on a worker transport does not change ticket status. An interrupted launch has no invented outcome.

`retry.exhausted` describes consumed alternatives, not whether a verified checkpoint can advance. Follow the top-level `objective inspect` actions. Settle a reserved attempt using its original identity and actual model before continuing. A clean, evidenced, accepted and resolved `PARTIAL` whose scoped changes still match the checkout can justify one continuation per checkpoint, including a fixer reopening an earlier dependency. The factory binds that continuation to the original outcome. It does not grant another model upgrade or strategy. Repeating partial work does not restore the allowance. `exhausted` as an objective action permits a blocked handoff with a specific owner decision; `reconcile` does not.

`dispatch prepare` admits an objective's next producer dispatch only once every decision before its own on the active route is approved on its latest round. An objective whose every action starts another dispatch, or asks the owner instead (`dispatches: true`), and whose budget holds no attempt, waits on the first of those decisions that is not approved, when it is a review in progress whose approval can satisfy admission: the decisions before it are current, and its round binds their accepted verdicts. `objective inspect` names that review as the objective's `waitsFor = {gate, scope, round}` (`null` otherwise), beside the retry `actions` it will offer afterwards. Until then the objective stops where that review stops: `block-ticket` takes the review's `next`. A review at the owner's stop permits a decision-bound block; a review still in progress refuses it as `waits for GATE/SCOPE`. These still hold the ticket: settling, reconciling, the repair of an unsettled impediment (`dispatches: false`), work on that decision or an earlier one, a pending retry of a decision it depends on, and a predecessor no review can satisfy now: its latest round is a producer round, predates the decision before it, or is a review round a renewal superseded or one bound to earlier verdicts. On a staged route whose plan cannot order the slices yet, architecture and the plan are the decisions known to come first.

If a pending checkpoint needs smaller milestones, supply `--milestones FILE` on its next eligible implementation dispatch. Use the same `{id,writes,check}` shape, with 2–6 ordered milestones narrowed to the parent. The last child is followed by a fresh check of the original parent. Reuse the immutable child plan on continuation. Decomposition never grants a retry.

For example, give `dispatch prepare` this `--steps` file once, then keep the same prerequisite through each accepted checkpoint and the final independently reviewed decision:

```json
[
  {"id":"storage","writes":["store.py"],"check":"Reload persisted records in a second process"},
  {"id":"integrate","writes":["cli.py"],"check":"Exercise the original CLI against persistent data"}
]
```

No path grants authority over protected inputs. Each step depends on all earlier steps. Use `continuity delivery RECORD` in the delivery checkout or `continuity factory RUN` in the planning checkout for read-only lifecycle observations. See the [recovery rules](../../skills/software-development/sdlc-orchestrator/workflow.md#keep-the-objective-active) for settlement, repair and escalation.

## Verifying a retained candidate

On a full staged route, a later slice's approved tests can find the behavior already present in the approved GREEN candidate of the previous slice: they classify their baseline `existing` on exactly that `revision`. `dispatch prepare ROUND author|fixer ... --verify-retained --check FILE` on the code slice asks the objective whether it may verify that candidate without an edit. It refuses `--steps`, `--milestones`, `--restart-step` and `--write-scope`, a dispatch without `--check`, and anything but a code author or fixer (`invalid_verification`). Otherwise it refuses with the cause, or binds what it admits:

| Cause | Meaning | Next |
|---|---|---|
| `no_retained_candidate` | not a later slice, or its approved tests did not find the behavior present on the approved predecessor | implement |
| `contradictory_source` | the tests observed another revision than the approved predecessor | implement |
| `candidate_drift` | the worktree differs from that revision, untracked files included (the approved tests excepted) | restore it, or implement |
| `change_requested` | the scope's current review rejects it, untriaged or with a disposition other than `disputed_timing` or `disputed_scope` | implement, or record the disposition |
| `objective_held` | unknown effects, or the objective must reconcile, settle or escalate first | reconcile |
| `verification_refuted` | an observed run of this verification already failed | implement |

The dispatch records `verify_retained`: `revision`, the approved `tests` and `source` rounds (path and binding, with the source's `writers`) and the `candidate` digest the bound check must observe. Its `completion` is `{kind: verify, change: forbidden, proof: observed_check}` and its assigned unit writes nothing. `dispatch reserve` asks the objective again and refuses with `dispatch_stale` and the cause, also `stale_source` when the approvals changed. `handoff accept` of a completed verification does too, and refuses one that was never reserved (`reservation_required`).

The worker runs the check with `factory_run_check` and submits `COMPLETE`: publication credits only a fresh receipt whose candidate is the bound one, with no product or approved-test change. `PARTIAL` is refused. If the run fails, `NO_PROGRESS` records the failed receipt and its retained output; a passing run or no run at all cannot be reported as `NO_PROGRESS`. Record that attempt `stalled`: `objective inspect` then shows `cause: verification_refuted` and the action `implement`, and a new ordinary implementation dispatch carries the work. A completed verification settles `resolved` like any completion and spends no stall.

`objective inspect` answers the same question for every code objective without checkpoints, before anything is prepared: `verifyRetained = {eligible, cause, reason, requires, revision, source}` (`null` where no verification can be requested). It sits on the objective, beside its `actions`, `reviews[]` and `reviewRecovery`; it does not change them. `requires` names what the retry budget needs first:

| `requires` | Budget | Next |
|---|---|---|
| `null` (eligible) | not halted, or a reservation is pending | `dispatch prepare ... --verify-retained --check FILE` |
| `strategy` (eligible) | halted, its strategy unused | `retry record RECORD PREREQUISITE --assignment A --attempt N --disposition strategy --reason ... --expected ...`, then prepare that attempt with `--verify-retained` |
| `reset_decision` (not eligible, `objective_held`) | exhausted | the owner's reset decision (`resetAction: request_reset`); see [renew an exhausted objective](../recovery/budget.md#renew-an-exhausted-objective) |

While a verification is eligible the objective is not stopped: `block-ticket` refuses with `recovery_required` and names the route (`objective PREREQUISITE: verify_retained`, or `strategy, verify_retained`), with the command in the violation's `rows`. An exhausted objective may stop on the owner's decision, as any other exhausted objective.
