# Factory handoff records

New machine-readable handoffs are Markdown with YAML mapping frontmatter between `---` delimiters and a human-readable body. Fields are case-sensitive. The shared codec uses PyYAML.

| Field | Meaning |
|---|---|
| `run`, `ticket` | Pinned delivery run and ticket IDs. |
| `record` | Absolute pinned delivery layout record. |
| `gate`, `scope`, `round` | Canonical gate, reviewed scope, and round ordinal. |
| `role`, `assignment`, `attempt`, `writer` | Authorized lane and exact assigned original. |
| `decision`, `binding` | Named decision/criteria and content-bound requirements, artifact, and evidence. |
| `status` | Outcome: `COMPLETE` or `BLOCKED`. |
| `verdict` | Review: `APPROVED`, `REQUEST_CHANGES`, or `BLOCKED`. Approval also records matching `approved_decision` and `approved_binding`. |
| `evidence` | Ordered `{path, sha256}` references to retained exact bytes. Captures add `factoryBuild` and `factorySourceRevision`. |

`render(fields, body)` adds authoring-session provenance and overrides supplied provenance values. `publish(path, text)` atomically publishes complete UTF-8 bytes without replacing an existing file. Collisions fail; corrections use new originals. These helpers do not judge a gate. A digest proves byte identity, not authorship, approval, or semantic adequacy. Preserve historical originals and match assignment, attempt, decision, binding, and evidence before accepting handoff. Historical unstructured records remain readable, not machine-readable.

## CLI

From the project root, invoke `.software-factory/bin/factory`; from a source checkout, use `<factory-source>/bin/factory`. Always put `--root ROOT` before the domain. Commands return JSON `{ok, violations, judgment_required, data}` with exit 0 (no violations), 1 (validation/runtime failure), or 2 (usage error). A clean result does not establish approval or authorization.

### Owner decisions through the native ask

Some recoveries need the human owner's decision on a form the CLI returns as `data.form` (`execution legacy-request`, `review inactivity-request`, `retry reset-request`). The scheduling owner presents it through its harness's native ask, in the same session that will apply it, and the apply command reads the answer from that session's transcript:

- **OMP:** the `ask` tool, with `data.form` unchanged.
- **Claude Code:** `AskUserQuestion` with exactly one question: `data.form` verbatim, never shortened or reformatted. Its options are the form's choices, each labelled exactly as the form labels it (for example `Keep blocked` and the approving label). Ask nothing else in that call.

Only the approving label, chosen in that answer, counts. A chat reply, an edited or split form, denial or cancellation is not approval. Never answer for the owner.

### Durable coordination history

`factory --root PLAN archive inspect RUN` verifies a private history of coordinator checkpoints under the planning repository's Git common directory (`software-factory/v1/archive`). This survives loss of a linked planning checkout, not deletion of the whole repository. The result lists original paths, hashes and saved objects, not transferable authority. Back up the common directory privately. Do not commit it. Managed runs retain scheduling ownership, journals, dispatches, launch claims, locators, ticket checkpoints, questions, answers, external holds and handoffs; this is not a backup of the implementation.

If the CLI reports `archive_failed`, the primary operation **already ran**. Inspect the original and archive before deciding whether an exact retry is safe. Do not repeat an uncertain launch, transition or external submission. For pre-archive installations, absence of history is not proof of inactivity.

### Orphan recovery

Use this only when the **planning checkout is missing** and the original delivery checkout and ticket brief survive in a linked worktree of the same Git repository. If planning is still available, reconcile the original journal instead. An absent locator alone is not proof of a lost checkout. Do not remove a checkout to qualify. Never reconstruct historical handoffs from chat, change the ticket to Cancelled, or use a standalone launch to bypass reconciliation.

Operate from a surviving planning checkout with the current installed factory. Use a fresh coordinator identity and `schedule acquire` before any mutation. `OLD` is the lost run ID, not the new coordinator run. Check both `recovery status TICKET` and the retained original independently.

```sh
factory recovery inspect TICKET --run OLD --worktree ABSOLUTE_OLD_DELIVERY
factory recovery hold TICKET --run OLD --worktree ABSOLUTE_OLD_DELIVERY
factory recovery preserve TICKET --run OLD --worktree ABSOLUTE_OLD_DELIVERY
factory recovery status TICKET
```

These commands do not transfer ownership. The hold is shared across linked planning checkouts. Preserve before modifying any source. Save the returned `snapshot` digest and inspect the archive. Protect the Git common directory and backups like the original checkout; they contain private candidate and coordination records. An archive is evidence, not a replacement planning pin. If authorization, prior submissions or writer activity remain uncertain, **stop here**. Inspect Herdr panes, running jobs, outstanding claims and any real external target. A local process check can veto an attestation but cannot prove inactivity. Unknown effects remain held even with a flag.

The snapshot separates tracked and non-ignored untracked candidate files, staged blobs and original delivery evidence. Ignored inputs, installed tooling and credential-like paths are not candidate material. This is not a general backup or a secret scanner: retain the checkout itself, restrict access and do not publish the archive. Symlinks in candidate or evidence, malformed holds and changing originals require investigation, not a bypass.

If work changed after the hold, first stop and reconcile the writer. With explicit authority, `factory recovery refresh TICKET --run OLD --worktree ABSOLUTE_OLD_DELIVERY --previous CURRENT_DECISION_DIGEST --authorized-by OWNER --reason TEXT` appends a new held observation for the same orphan. Use the current `digest` from `status`, not the snapshot hash. Earlier evidence stays intact. Preserve again and obtain fresh decisions for the new snapshot. Refresh cannot override an adopted successor or erase a recorded hold.

Use a dedicated planning branch in the surviving checkout before adoption and through closure. The CLI rejects detached HEAD, `main`, `master` and known remote defaults. Check any additional shared base against project policy. Only with the owner's explicit authority for each decision and independently verified inactivity and effects:

```sh
factory recovery retire TICKET --run OLD --snapshot SHA --authorized-by OWNER --reason 'inactivity and effect reconciliation evidence' --writers-inactive --effects-cleared
factory recovery adopt TICKET --run OLD --snapshot SHA --authorized-by OWNER --reason 'scope and successor authority'
```

Retirement closes the old attempt only, never the ticket. Scheduling stays blocked until adoption. Adopt in the intended successor coordinator before preparing its assignment, with a confirmed intake and committed Ready ticket and project. If a different status, conflicting assignment, changed source or missing authority prevents adoption, stop for planning reconciliation. No command here authorizes a status rewrite, external action, commit or publication. An exact repeat of the current step returns the recorded result. On interruption inspect status rather than starting another run.

Use the normal journal, selection, assignment and launch path. The new dispatch binds the adoption and provides the preserved candidate for selective reuse, not its approvals. Use a new branch and linked worktree, re-establish the real predecessor, assess risk, verify each change and obtain fresh reviews and closure. Retain the old worktree and evidence unchanged through recovery.

If the committed planning documents change after adoption but **before launch reservation**, recheck scope and obtain explicit renewed consent. In that same coordinator, use `factory recovery reauthorize TICKET --run OLD --snapshot SHA --previous CURRENT_DECISION_DIGEST --authorized-by OWNER --reason TEXT`. This appends the new ticket, intake and project digests without rewriting the adoption. It cannot replace a launch or approve stale instructions: if existing dispatch instructions no longer apply, stop for reconciliation.

### Pin, bind, and dispatch

For `round create`, supply `--inputs DRAFT` for production or `--review-inputs DRAFT` for review instead of `--binding` and `--manifest`. Write the draft in assigned scratch space. Choose ordered retained paths relative to the delivery root and any decision-specific fields (snapshot, revision, proof, slices, technical artifact). For example:

```json
{"requirements":["inputs/round-01/evidence/ticket.md"],"artifact":["architecture/round-01/evidence/design.md"],"technical_artifact":"architecture/round-01/evidence/design.md","evidence":[]}
```

Omit `producers`. The CLI verifies the selected files and retains `binding.json` beside the round. Review creation includes the accepted producer originals in brief order. Use the returned `binding` and review `manifest` to check the gate and close the ticket. For preflight capture before inputs exist, create an `inputs` round with an empty selection (`requirements`, `artifact` and `evidence` each `[]`).

Prepare the required files under the pinned delivery root before hashing. A binding manifest has ordered lists of retained `{ "path": "relative/to/delivery-root", "sha256": "lowercase SHA-256" }` objects:

```json
{"requirements":[{"path":"evidence/requirements.md","sha256":"<64-hex>"}],"artifact":[{"path":"code.patch","sha256":"<64-hex>"}],"evidence":[{"path":"code/round-01/evidence/test.log","sha256":"<64-hex>"}]}
```

Optional `revision` and `baseline_revision` identify exact commits or scoped snapshot digests; both participate in the binding digest when present. Inspect validates each retained original and returns `.data.binding`:

```sh
F="$PWD/.software-factory/bin/factory" # source checkout: <factory-source>/bin/factory
"$F" --root "$PWD" run init RUN-ID TICKET-ID
"$F" --root "$PWD" run route RECORD --mode full --predecessor present --reason 'Shared interface change'
"$F" --root "$PWD" binding inspect RECORD MANIFEST.json
# After architecture and whole-ticket test gates pass, with a non-owner author:
"$F" --root "$PWD" round create RECORD code 1 --scope ticket --mode full \
  --decision 'Does the implementation satisfy the agreed criteria?' --binding BINDING_SHA
"$F" --root "$PWD" dispatch prepare ROUND_FILE author \
  --prerequisite compile --assignment author-1 --attempt 1 --writer AUTHOR --body dispatch.md
"$F" --root "$PWD" dispatch inspect DISPATCH.md
```

Use the returned pinned record, round and dispatch paths. `round create` records a decision and digest; it does not decide whether either is adequate. `dispatch prepare` immutably registers the assignment and exact outcome destination. `dispatch inspect` verifies identity against the round ledger. For post-author review pass `--manifest MANIFEST` to `round create` with the accepted `producers` references; see [closure](factory-closure.md) for snapshot, staged proof and report contracts.

Increase round numbers within each gate and scope, including producer rounds. Gaps are allowed; backfilling is not. A review's `prerequisites` maps each earlier review path to its binding and ordered verdict digests at creation. A later acceptance does not rewrite this snapshot; renew stale dependent reviews. Malformed references or decreasing ordinals stop resume with `invalid_round`. Decisions pinned by correction or drift and replacement approvals pinned at escalation are frozen: no new assignment, reservation or acceptance.

Verdict digests follow assignment order, not acceptance time. A late earlier attempt may insert a digest between retained approvals. Keep all of them for provenance, but count only the latest attempt per seat for approval and correction routing. Resume preserves historical `approved_inputs` and `approved_tests` if their bindings and ordered digests still match the retained originals. New production and advancement require the exact current approvals; renew affected work without rewriting history.

As the assigned reviewer, inspect the dispatch and decide independently. Publish from that dispatch, not a guessed verdict path:

```sh
"$F" --root "$WORKTREE" artifact verdict "$DISPATCH" --verdict APPROVED \
  --body findings.md --evidence-file check-output.txt
```

Choose `APPROVED`, `REQUEST_CHANGES` or `BLOCKED`. The command derives the exact `verdict.md` destination, assignment, decision and binding, including approval fields for `APPROVED`. Supply raw `--evidence-file FILE` or retained `--evidence-ref RELATIVE_PATH` entries instead of retyping hashes. Only architecture or tests/plan review may substitute `--evidence-not-applicable REASON` for technical evidence. Stop on an invalid dispatch, evidence mismatch or collision; never redirect the verdict.

Use `factory_assignment_context` in a dispatched worker, on either harness. Producers submit Markdown and evidence with `factory_submit_outcome` or explain a blocker with `factory_report_blocker`. For early capture use `factory_capture_evidence`; pass its retained relative path in `evidence_refs`.

### Observed checks

`dispatch prepare --check FILE` binds a check to an implementation dispatch: `{"setup": ARGV or null, "test": ARGV, "report": {"format": "junit", "path": RELATIVE_PATH}, "timeout_seconds": N}`. The test command must name an approved test path, as an argument or `path::selector`; any report format but `junit` is refused as `unsupported_runner`. The worker runs it with `factory_run_check` (`assignment run-check DISPATCH`). The factory runs setup, then the test, in the worktree with no shell and the bound timeout per phase. It retains their output and the report, removes the report from the worktree, and writes a check receipt beside the dispatch. Receipts are numbered and never edited; a later run adds one. Runs of one dispatch share the report path, so they take turns: a second `run-check` waits on the run lock `<dispatch>.check.lock` until the first has published, then runs and takes the next number.

The Assignment decides whether the latest receipt is fresh proof, and `run-check` returns the same answer for the run it just made: `passed`, `cause`, `action` and `reason`. Any implementation dispatch that binds a check completes only on a fresh receipt, and publication attaches its retained output to the outcome. An authored log, a copied or renamed report, a receipt of another dispatch, attempt or execution, and a repeated receipt never count. Act on `action`:
- `run_check`: no fresh run for the current bytes, for example after a product change. Run the check again.
- `implement`: the test command failed or the report shows failures or errors. Fix the implementation, or report `NO_PROGRESS` citing the retained output.
- `repair_setup`: setup failed, no readable report, no test case, or every case skipped. Repair the setup or the binding, or report the impediment.
- `restore`: the approved tests changed, or the run changed product files. Restore them; a run with ambiguous effects is never proof.

A receipt has the trust of the delivery root it sits in, and the factory cannot observe effects outside the worktree.

### Verifying a retained candidate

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
| `reset_decision` (not eligible, `objective_held`) | exhausted | the owner's reset decision (`resetAction: request_reset`); see [renew an exhausted objective](#renew-an-exhausted-objective) |

While a verification is eligible the objective is not stopped: `block-ticket` refuses with `recovery_required` and names the route (`objective PREREQUISITE: verify_retained`, or `strategy, verify_retained`), with the command in the violation's `rows`. An exhausted objective may stop on the owner's decision, as any other exhausted objective.

### Recover a stalled ticket whose behavior was already retained

Factory builds before #71 could record an author that found the behavior already present, changed nothing and asked for `COMPLETE` as `NO_PROGRESS`, settled as a stall. Recovery is the same as for a genuine stall: nothing detects or reclassifies the old outcome, no counter is reset and no original is edited. Use one new, correctly bound verification with a fresh run. In order:

1. Install the new factory build.
2. A fresh scheduling owner resumes the unfinished ticket on the same pin, worktree and attempt: `upgrade inspect DISPATCH`, then the action it returns ([resume an unfinished ticket after an upgrade](#resume-an-unfinished-ticket-after-an-upgrade)), the [writer reconciliation](#reconcile-writer-authority) and the schedule checks. Never start another ticket attempt for this.
3. In the ticket session: `run resume-check RECORD`, then `objective inspect RECORD PREREQUISITE` and read `verifyRetained`.
4. Follow its route: prepare the verification, after a recorded strategy when `requires` is `strategy`. On `reset_decision`, stop: block the ticket naming the owner's reset decision, and prepare only after the owner renews the budget. On any other cause, act on it as in the table above.
5. The worker runs `factory_run_check` (`assignment run-check DISPATCH`) and completes (`assignment complete`).
6. `handoff accept`, then `retry record RECORD PREREQUISITE --assignment A --attempt N --disposition resolved`.
7. Independent reviews of the code slice, whose reviewers exclude the verifier and the writers of the retained candidate, then `gate check` and closure.

Recovery does not answer a pending owner question. Answer it through `question answer`; the verification neither requires nor closes it.

Reviewers call `factory_review_source` with a `review_sources` ID (for example `S3`) and cite `current_evidence` IDs in `factory_submit_verdict` → `evidence_refs`. IDs apply only to that dispatch; refresh context on continuation. Evidence labels identify predecessor and candidate checks by revision. RED is expected on the predecessor, not the candidate. A shared log can have both roles; supporting evidence has no designated role. Inspect the actual results before deciding. The CLI equivalents below use retained paths:

```sh
"$F" --root "$WORKTREE" assignment context "$DISPATCH"
"$F" --root "$WORKTREE" assignment run-check "$DISPATCH"   # only when the dispatch binds a check
"$F" --root "$WORKTREE" assignment complete "$DISPATCH" --body result.md --evidence check-output.txt
# Instead of completion when blocked:
"$F" --root "$WORKTREE" assignment block "$DISPATCH" --body blocker.md
```

### Execution objectives

`objective inspect RECORD [PREREQUISITE]` projects accepted attempts, evidence, retry decisions, retained capability, permitted next actions and any remaining checkpoint. The original dispatch and publication receipt, not terminal text, identify the work. A checkpoint dispatch leads with its `## Assigned unit`, which `dispatch prepare` also returns as `assignment`, next to `completion`, what completing the dispatch requires; the parent acceptance and coordinator notes after it are context, and only the `integrate` checkpoint has `integration: true`. `BLOCKED` on a worker transport does not change ticket status. An interrupted launch has no invented outcome.

For an evidenced stop use `assignment block DISPATCH --disposition PARTIAL --handoff '{"category":"dependency_repair","reason":"Restore the failing storage contract before wiring the gateway"}' --body FILE --evidence LOG`. Other handoff categories are `authorized_pause` and `resource_limit`. If the work is still actionable, keep implementing; a partial result is not a successful milestone. Keep actual check logs in the assigned scratch directory, outside product paths. An implementation file may support the observation, but is not execution proof.

For a genuine impediment use `assignment block DISPATCH --body FILE --impediment '{"category":"dependency","operation":"compile","observation":"local module unavailable","impact":"cannot run assertions","resolution":"restore pinned dependency"}' --evidence LOG`. Categories: `missing_input`, `invalid_input`, `environment`, `dependency`, `access`, `authorization`, `conflicting_requirements`, `uncertain_effects`, `capability`, `unknown`, `missing_deliverable`. Never perform an unauthorized operation to get evidence. A missing deliverable or unsupported claim is no progress. Captured paths and log digests are facts, not proof of technical sufficiency.

`retry.exhausted` describes consumed alternatives, not whether a verified checkpoint can advance. Follow the top-level `objective inspect` actions. Settle a reserved attempt using its original identity and actual model before continuing. A clean, evidenced, accepted and resolved `PARTIAL` whose scoped changes still match the checkout can justify one continuation per checkpoint, including a fixer reopening an earlier dependency. The factory binds that continuation to the original outcome. It does not grant another model upgrade or strategy. Repeating partial work does not restore the allowance. `exhausted` as an objective action permits a blocked handoff with a specific owner decision; `reconcile` does not.

If a pending checkpoint needs smaller milestones, supply `--milestones FILE` on its next eligible implementation dispatch. Use the same `{id,writes,check}` shape, with 2–6 ordered milestones narrowed to the parent. The last child is followed by a fresh check of the original parent. Reuse the immutable child plan on continuation. Decomposition never grants a retry.

For example, give `dispatch prepare` this `--steps` file once, then keep the same prerequisite through each accepted checkpoint and the final independently reviewed decision:

```json
[
  {"id":"storage","writes":["store.py"],"check":"Reload persisted records in a second process"},
  {"id":"integrate","writes":["cli.py"],"check":"Exercise the original CLI against persistent data"}
]
```

No path grants authority over protected inputs. Each step depends on all earlier steps. Use `continuity delivery RECORD` in the delivery checkout or `continuity factory RUN` in the planning checkout for read-only lifecycle observations. See the [recovery rules](../skills/software-development/sdlc-orchestrator/workflow.md#keep-the-objective-active) for settlement, repair and escalation.

### Pending reviews

`objective inspect RECORD` lists under `reviews` one entry for each gate decision whose latest review round is not approved. Each entry carries the seats and their verdicts, the approval, the staged proof `preflight`, the review `prerequisite` with its `retry` state, the `disposition` of a rejection, the contextual `route` and `next = {action, actor, canBlock, reason, command}`. Act on `next`; its `command` is the CLI call, with placeholders for what you decide, such as the writer. `continuity delivery RECORD` reports the same `next` when the delivery is idle. `block-ticket` refuses while a review's or an objective's next action does not permit blocking, and names each one.

The review prerequisite is the one the reviewers are dispatched under. A producer's exhausted or halted budget does not hold the review, and the review's budget does not hold the producer. Use `retry inspect RECORD PREREQUISITE` to see what a budget governs.

A reviewer's packet ends with the obligations of its gate: what the decision weighs now and what belongs to a later gate. The designated technical artifact is labelled by its role and digest. The same bytes retained by an earlier round are the same artifact.

### Dispose of a rejecting verdict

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

### Recover a contextual review

For an unclaimed structured A assignment, `factory --root WORKTREE review resolve DISPATCH` reports the next action. `objective inspect RECORD` includes outstanding contextual seats under `reviewRecovery`, even when filtering by a different implementation prerequisite. They are the contextual `route` of the [pending reviews](#pending-reviews). A review hold does not spend implementation retries.

- `prepare`: B already approved this round and A has no pending dispatch. Prepare `contextual-a` on that round at the indicated attempt, then resolve its dispatch. Do not request inactivity confirmation or block the ticket merely because A has not been assigned.
- `open_round`: the original A is live and settled, and it must reassess a round it already reviewed. Create round `nextRound` on the same `binding`. Prepare `contextual-a` there with the original `writer` and an assignment that is not in `excludeAssignments`. Prepare a fresh `fresh-b` too: both `seats` are required. Never retire a healthy A for this, and never request a higher attempt on its own round.
- `start`, `continue`, `replace`: use the native `herdr_review_continue` tool with `dispatch` only. The installed launcher rechecks the decision when reserving. Continuation uses the verified original writer; replacement requires a new writer. Never modify the original.
- `wait`, `reconcile`, `hold`: wait for ongoing work or reconcile the indicated publication, identity or evidence. A hold on a dispatch names its `cause` and `required_action`. `round_order` and `assignment_reused` mean `open_round`; `writer_mismatch` and `model_mismatch` mean prepare again for the indicated writer; only `host_invalidated` means `reconcile_host`. Its `settlement.eligible` says whether `dispatch settle DISPATCH --authorized --never-launched` applies. Settle only when it is true. A claim, launch host, outcome or receipt is never eligible. Escalate contradictions to the scheduling owner with the dispatch and reason. Never launch twice, assume that a reboot proves inactivity, or use a blocked handoff to dispose of an active claim.

`dispatch prepare` refuses, before anything is created, a contextual dispatch that no route could admit. The violation code is the cause: `round_order`, `assignment_reused`, `writer_mismatch` or `model_mismatch`. It also refuses with `review_held` while the contextual series is unreconciled, for example while an earlier reservation is unsettled or A's execution is open. Follow `objective inspect` or reconcile the series. Do not retry with another attempt number.
- `request_decision`: the scheduling owner runs `factory --root PLANNING_ROOT review inactivity-request RECORD DISPATCH`, checks the named predecessor and presents the exact `data.form` through the [native ask](#owner-decisions-through-the-native-ask). Only after independent human confirmation use `review inactivity-apply RECORD DISPATCH --request SHA` in the same planning session. Resolve again. If confirmation is unavailable, name the pending decision explicitly when blocking. This attestation neither approves a review nor grants a retry. Historical evidence already covered by an applicable decision needs no duplicate approval.

An unknown external effect still permits a blocked report, never another review launch. Publishing a ticket outcome invalidates pending inactivity requests. After blockage, reconcile the original handoff and [settle](#reconcile-attempts) any verified never-submitted dispatch before transfer; use historical writer reconciliation on the blocked pin, not a new launch under the previous owner.

Keep Reviewer B's accepted original only for its exact candidate. A changed candidate requires a new binding and new independent reviews. A reminder after a missed publication grants no authority. After a repeated stop, reconcile the claim, release or retirement evidence, and any late publication. Only a verified, explicitly retired unpublished assignment can be replaced without a predecessor verdict. Use a fresh writer, never continue the retired host or submit a verdict for a reviewer.

### Resume an unfinished ticket after an upgrade

When a ticket execution has no published outcome, preserve the journal dispatch, worktree, retry ledger and all accepted work. A fresh scheduling owner uses `factory --root PLANNING_ROOT upgrade inspect DISPATCH`. For `stop_required`, have the operator confirm the exact idle original and stop only that session. Never close a workspace or assume a missing pane proves exit. Recheck after the update. On `resume` or `prompt` use `factory_resume_ticket` with just `dispatch`. On `reconcile_prompt` or a native `submitted` result observe the original operation; do not replay it. For `wait` or `hold` follow the reported reason. This is not permission to take over a live writer, alter history or start another implementation round.

### Reconcile writer authority

For a managed ticket or worker, use the original dispatch and pinned delivery checkout. A reservation identifies one execution and generation for that assignment, attempt and scope. A pane is only an address: follow a move only when exactly one session matches the recorded identity and checkout. Never adopt a reused pane or a matching name.

```sh
"$F" --root "$WORKTREE" execution inspect "$DISPATCH"
"$F" --root "$WORKTREE" execution reconcile "$RECORD"
```

`inspect` shows one writer; `reconcile` reads the delivery inventory without changing it. Check each writer and blocker, then follow `data.action` before replacement or renewal:

- `active_delivery`: there is no blocked ticket to transfer. Follow `reviewRecovery` and `objective inspect RECORD` within the current assignment. This does not grant writer authority.
- `proceed`: continue the normal handoff, effect and scheduling checks. This is not launch approval.
- `hold`: wait for active writers. Investigate missing managed hosts without a terminal record, unavailable observations, duplicate sessions, unknown or unclaimed work and conflicting originals. Preserve evidence; never infer inactivity from silence, idle, publication or acceptance.
- `request_legacy`: only for closed historical work with absent hosts and verified accepted originals or explicit retirements. Follow the owner procedure below. Never use it for a missing current writer.

Native launch runs `execution activate DISPATCH`; `execution guard DISPATCH` checks the assigned actor, and native completion runs `execution release DISPATCH` after publication and a clean end. These are **not operator recovery commands**. Never copy launch credentials, force release or continue a stale generation. For an interrupted writer, independently verify it stopped and cannot publish, check late originals and effects, and confirm you hold [retirement authority](#retirement-authority). Only then use the exact identity from `inspect`:

```sh
"$F" --root "$WORKTREE" execution retire "$DISPATCH" --execution-id "$ID" --generation "$N" --authorized --writer-inactive --reason "$EVIDENCE"
```

Reconcile again. Retirement ends writer authority; it does not adjudicate output or settle a dispatch. Follow [attempt reconciliation](#reconcile-attempts) separately.

For `request_legacy` on the accepted `BLOCKED` handoff, the scheduling owner alone reviews the full inventory and runs:

```sh
"$F" --root "$PLANNING" execution legacy-request "$RECORD"
# Present data.form through the native ask of this owner session (see Owner decisions above).
# Only after the human approves, use this request's digest:
"$F" --root "$PLANNING" execution legacy-apply "$RECORD" --request "$REQUEST"
```

Follow the [native ask](#owner-decisions-through-the-native-ask) rules. Stop on denial, cancellation or missing approval. A chat reply is not a native decision. If the inventory changes, reconcile afresh; never reuse stale approval. Apply records the decision for that snapshot without rewriting originals, clearing uncertain effects, granting work authority or restoring attempts. Run `execution reconcile` again. If exhausted, obtain a **separate** reset decision below.

#### Retirement authority

**The coordinator that dispatched a writer holds the authority to retire it.** The ticket orchestrator that owns the brief retires the workers and reviewers dispatched under it. The factory orchestrator retires the ticket orchestrators it dispatched. This needs no owner decision: once the writer is proven inactive, retire it and settle its dispatch yourself. Do not ask the owner for permission in chat. That isn't required, and a chat reply is not a decision.

Authority does not prove inactivity. Prove it on the harness the host record names, by the session's recorded identity: the launch's `--session-id` on Claude Code, Herdr's `agent_session` on OMP. `factory --root ROOT runtime locate PANE --id SESSION --harness HARNESS` must return `missing`, meaning that no live session has that identity and its pane is gone or back at a shell. Also check that no late original, receipt or external effect arrived. An absent pane alone proves nothing, because the session may have moved. Any other `locate` status (`unknown`, `working`, `blocked`, idle) is a `hold`, and so are a late original and an uncertain effect.

Your authority does not reach a writer another coordinator dispatched, a legacy writer, or one with uncertain effects. Refer those to the scheduling owner, through the owner procedures above where one applies.

### Renew an exhausted objective

A reset renews the ordinary attempts, strategy and capability reservation for **one** exhausted implementation prerequisite. The scheduling owner must first accept and reconcile the current managed `BLOCKED` handoff, establish writer inactivity and clear uncertain effects. Keep scheduling ownership for the decision. From the planning checkout:

```sh
"$F" --root "$PLANNING" retry reset-request "$RECORD" "$PREREQUISITE" --reason "$REASON_FILE" --recovery-plan "$PLAN_FILE"
# Present data.form through the coordinator's native ask (see Owner decisions above). Only after affirmative approval:
"$F" --root "$PLANNING" retry reset-apply "$RECORD" "$PREREQUISITE" --request "$REQUEST"
```

Use short plain-text files. The request digest binds the specific delivery, product, ledger, plan and owner session. A chat reply, edited prompt, denial, cancellation or command-line flag is not approval. If state changes, reconcile before proposing another round. After an uncertain apply, inspect the ledger and repeat only the identical apply; it cannot grant another round. The local native session and Herdr are trusted records, not an isolation boundary against another process with the same OS privileges.

`retry inspect` reports `round`, `roundStalls`, `strategiesUsed` and `upgradesUsed` separately from `totalStalls`, `historicalStrategies` and `historicalUpgrades`. Earlier ledgers begin in round 1. A retained model at the policy ceiling can use the capability slot for a fresh diagnosis without another model increase. Recheck scheduling and use [blocked replacement](#blocked-replacement); never relaunch a closed assignment or change pins, tests, gate requirements or external authority.

### Claude Code lane files

A lane on Claude Code keeps its files in a private directory (mode 0700) named by its launcher, each named after the session the launch starts with `--session-id ID`. `runtime claude-lane DIRECTORY --session-id ID` writes `ID.settings.json` (the factory's hooks, for `--settings`) and `ID.mcp.json` (the lane host, for `--mcp-config`). The lane host serves its hooks on `ID.sock` and, at every session start, writes the session receipt `ID.session.json`: `{"harness": "claude", "source", "session_id", "transcript_path", "cwd"}`, as Claude Code reported them. After `/clear` the receipt names the new session, which no longer matches the launch; the lane then refuses to continue the bound work.

### Publication integrity

The CLI retains a sibling `.receipt.json` before publishing each worker outcome or verdict. Handoff checks compare assignment, producer, operation, dispatch digest, original digest and evidence. After interruption the assigned writer can retry the same dispatch and identical submission. Never amend an original, adopt an unreceipted file or regenerate historical receipts. Finish existing runs on their original installed version.

For unsupported or partial publication, hold dependent work. Inspect the actual writer and original, rule out any remaining ability to publish, and confirm you hold [retirement authority](#retirement-authority). Use `dispatch settle DISPATCH --authorized --writer-inactive --digest SHA --reason TEXT` with the verified outcome SHA-256, or the receipt SHA-256 when no outcome exists. Retain the rejected bytes and settlement. A valid or accepted handoff cannot be discarded this way.

On either harness, the factory's write guard blocks direct file-tool mutations of `.software-factory/` and managed `.sdlc/orchestrations/` records. On Claude Code it also denies any tool the factory does not map (`unmapped_tool`). Use the CLI, not shell workarounds. Keep temporary inputs outside managed paths or in the current run's `scratch/<assignment-id>/` (component name if no assignment). Optional feedback belongs only in the authorized assignment file. The planning coordinator can maintain its index and create new ticket dispatches; the assigned ticket owner can create its completion handoff. Use `assignment block-ticket` for a blocked ticket. These controls prevent mistakes, not arbitrary shell or subprocess writes. Receipts are consistency checks, not signatures or proof against an unrestricted same-user writer.

This records an original; it does not attest that the writer performed the work or that evidence supports the result. Validate the outcome and evidence independently before an observed-writer `handoff accept`. Final-verification reports use `final-verification-report.md` then `final-verification-report-02.md`, etc. The last brief link is current; each writer must match the ticket owner at publication (standalone default `orchestrator`).

For structured factory assignments initialize the pinned brief with `run init RUN TICKET --record RECORD --owner ID` using the assigned orchestrator. `assignment inspect-ticket` is read-only. After confirming the old writer cannot act, `herdr_ticket_spawn` reserves the replacement and transfers an existing brief before starting the agent. If interrupted, reconcile the claim, workspace, prior reports and `run resume-check RECORD` first. For a missing transfer only, use `factory --root DELIVERY run handover RECORD --attempt N --owner ID --dispatch-sha256 SHA` with the latest replacement and independently retained dispatch digest. Never resend a claim. The transfer checks the original repository, branch, base and locator and records the report boundary. `owner` in resume output is active; the brief retains the original owner and ordered `ownership` dispatch digests. Never edit old reports or assign a ticket orchestrator to any worker or reviewer lane.

### Reconcile attempts

`dispatch inspect` is read-only. Structured startup and continuation use `dispatch reserve DISPATCH --digest SHA` to recheck the original and retry ledger and claim the attempt. Keep one stable prerequisite per exclusive work item: unresolved author and fixer claims exclude equivalent writers across rounds, not separate reviewer seats. Unknown, halted, settled or conflicting retries cannot launch; upgrades must match the prepared dispatch and model.

Preparation, inspection and reservation require the active route. After escalation or corrected tests, retire obsolete assignments explicitly with `dispatch settle DISPATCH --authorized --reason TEXT`:

- Add `--never-launched` only after confirming the dispatch was never submitted. Any claim, outcome, acceptance or ambiguous launch state prevents this cancellation. Absence of files alone does not establish inactivity. Only this verified cancellation removes the assignment from reviewer conflicts. A claimed producer remains excluded even after retirement.
- For a claimed assignment, confirm the writer cannot act and the unaccepted outcome is missing or invalid. Reconcile valid originals instead. A symlink in an evidence reference invalidates the handoff without reading its target; it does not prevent retirement of the safely retained original. Unsafe dispatch, claim or outcome paths still block settlement.
- If a claimed author or fixer published `COMPLETE` but the evidence does not contain the assigned work, inspect the original with `handoff validate`. Before acceptance only, add `--reject-incomplete --writer-inactive --digest SHA` with the validated outcome digest and explain the substantive omission in `--reason`. This retains the original and receipt without crediting the work. Never use this to discard a verdict or bypass a blocker.

Preserve the dispatch, settlement, any claim and rejected original with their digests. Retirement prevents launch, publication and acceptance; it supplies no approval and does not settle retries or effect holds. Use a new attempt, in a new production round after renewed tests. If resolution evidence disappears, `hold resolve` requires fresh retained evidence and authorization; only the latest linked resolution counts.

For factory ticket handoff use `assignment reconcile-ticket FACTORY_RUN RUN TICKET --attempt N --dispatch-sha256 SHA --outcome-sha256 SHA` against the planning root. Supply independently retained factory-index digests, not hashes inferred from current files. Omit the outcome digest only while awaiting an original. Require `status: COMPLETE` or `BLOCKED` and matching identity. A matched outcome is not a gate decision.

The Done transition pins the verified report digest on the ticket and retains the factory closure manifest. After Done, the dispatched ticket owner runs `factory --root WORKTREE assignment submit-ticket RECORD --body FILE` with a Markdown summary without frontmatter. The CLI rechecks that same closure and report before publishing the assigned planning outcome. Retry only the same summary after an interrupted publication; reconcile any conflicting original.

### Blocked ticket handoff

The current factory-assigned ticket owner names the blocker, impact, missing proof and next decision in the body. Use the pinned checkout and current attempt:

```sh
"$F" --root "$WORKTREE" assignment block-ticket "$RECORD" --attempt "$ATTEMPT" \
  --body blocker.md --evidence captures.json
```

`--evidence` takes the same captured-record array; omission means `[]`. The command publishes and links the immutable BLOCKED verification report in delivery **before** publishing the assigned BLOCKED outcome in planning. It does not transition the ticket, clear holds or authorize replacement. A failed report must not be bypassed with a manual outcome.

The two writes are not a transaction. On error or interruption inspect the brief, report, claim and exact outcome before retrying. If only the report step succeeded, resume with the same owner, attempt, body and evidence; preserve the original. Reconcile an existing outcome instead of overwriting it. Stop on conflicts or uncertain ownership. Verify both originals and retain the outcome digest independently before scheduling.

### Coordinator journal

If initialization is interrupted, retry `journal init` with the same body. Publication leaves either no index or one complete index. Stop on unexpected files or extra links; never remove them to force initialization. For managed runs, `assignment inspect-ticket --launch` requires the current unaccepted pin and exact dispatch bytes, including for replacements.

Only the `schedule acquire` owner in the planning checkout can use `journal`. Keep distinct saved results per attempt in ignored coordinator scratch. Supply a Markdown body without frontmatter describing the approved checkpoint, scope, constraints and separate commit, push, PR and external-effect authorities. Initialize only a new run. Never overwrite a prior index; continue its existing `assignment reconcile-ticket` procedure with independently retained digests.

```sh
"$F" --root "$PLANNING" journal init --body "$SCOPE"
# Save successful assignment prepare-ticket or prepare-replacement stdout as PREPARED.
"$F" --root "$PLANNING" journal pin "$PREPARED"
# Only now reserve and launch. After the original arrives:
"$F" --root "$PLANNING" journal inspect "$ID" --attempt "$ATTEMPT" > "$INSPECTION"
# Read the snapshot and independently verify authorship, meaning, rounds, report and evidence.
"$F" --root "$PLANNING" journal accept "$INSPECTION" --accept
"$F" --root "$PLANNING" journal reconcile "$ID" --attempt "$ATTEMPT" > "$RECONCILIATION"
```

Stop on any failure. Pinning compares the original against the saved preparation before recording its identity, paths and digest. Inspection does not accept anything. Acceptance rechecks the saved observation against the pinned dispatch, claim, delivery locator, brief, linked report and outcome. Reconciliation uses the retained digests and returns the `assignment reconcile-ticket` result for blocked replacement. Neither acceptance nor reconciliation frees capacity, resolves effects or authorizes further work. Retry unchanged inputs only; never replace a pin or refresh a suspect observation to make it match.

### Schedule a selected set

The scheduling manifest requires `limit`, `tickets`, and `holds`. For each fresh candidate give the `project` slug and ticket `id`. The CLI reads status, queue and confirmation and compares the ticket, intake and project note with the planning checkout's HEAD. `prepare-ticket` repeats this even if the project was omitted. Check approval and any required merge proof separately. Supply Boolean `active`, `pi_authorized`, plus `dependencies`, `writes`, and `effects` lists. Dependency entries are `{ "id": "...", "verified": true }`; `writes` are absolute literal paths. Holds are `{ "attempt": "...", "effects": [...], "state": "unknown|resolved" }`. For external state or blocked recovery without `project`, provide the reconciled `status`, `queue`, `confirmed` and `planning_verified` values.

```json
{"limit":2,"tickets":[{"project":"demo","id":"DEM-T-001","active":false,"pi_authorized":false,"dependencies":[],"writes":["/work/a"],"effects":["preview-a"]}],"holds":[]}
```

```sh
"$F" --root "$PWD" schedule inspect schedule.json
"$F" --root "$PWD" schedule check schedule.json --ticket DEM-T-001
```

`inspect` reports candidates and conflicts; `check` validates only the supplied selected set. Neither chooses a business objective. Independently verify confirmation, planning evidence, scope, effect holds, priority, and every `judgment_required` item.

### Blocked replacement

A published `BLOCKED` handoff can precede the start checkpoint. Leave that ticket `Ready`; use the same replacement commands below, never a second fresh launch. The CLI requires the unchanged ticket recorded by `block-ticket` and no delivery rounds beyond preflight inputs. After start, keep the planning ticket `Blocked`. Neither path authorizes work until the old writer is inactive, the blocker is resolved and preflight and authorization are renewed.

Refresh the scheduling snapshot. With the managed journal, save `journal reconcile` as above and run `schedule check MANIFEST --ticket ID --resume-journal ID` against the planning checkout. Repeat `--resume-journal` for each selected Blocked ticket. This reads the latest accepted attempt and applies the same blocked checks without copying digests.

For a prior unmanaged index, save the following `assignment reconcile-ticket` result in ignored factory scratch and check the entire selection against the planning checkout:

```sh
"$F" --root "$PLANNING" assignment reconcile-ticket "$FACTORY_RUN" "$RUN" "$ID" \
  --attempt "$ATTEMPT" --dispatch-sha256 "$DISPATCH_SHA" --outcome-sha256 "$OUTCOME_SHA" \
  > "$RECONCILIATION"
"$F" --root "$PLANNING" schedule check "$MANIFEST" --ticket "$ID" \
  --resume-blocked "$RECORD" "$ATTEMPT" "$DISPATCH_SHA" "$OUTCOME_SHA"
```

Repeat `--resume-blocked` once per selected Blocked ticket. Use its canonical factory `delivery.json`, current owner attempt and independently retained dispatch and outcome SHA-256 values. The check verifies the pin, repository and branch, current ownership, original launch claim, matched BLOCKED outcome, blocked report, run reconciliation and planning `ticket validate --resume`. It does not reserve capacity, prove inactivity, resolve a blocker or authorize a replacement.

After success and independent authorization, use the scheduling owner's pane and a Markdown instructions body **without frontmatter**. Do not draft or write the dispatch.

```sh
"$F" --root "$PLANNING" assignment prepare-replacement "$ID" \
  --reconciliation "$RECONCILIATION" --manifest "$MANIFEST" --orchestrator "$NEW_OWNER" --body "$BODY"
```

The command repeats the selected ticket's scheduling and blocked checks against the saved reconciliation and linked `block-ticket` report. It preserves the factory writer, pin, repository, branch and base, and publishes the next assignment with the verified predecessor outcome digest. Retain the returned dispatch digest before launch. Publication neither claims the launch nor transfers ownership. After interruption retry identical inputs only while unclaimed; a conflicting original, claim, outcome or drift requires reconciliation. Inspection and handover recheck the predecessor. Only resume In Progress after the Blocked Gate and preflight pass; never relabel Ready.

**Prior-answer exception only:** Instead of `prepare-replacement`, select the exact authorized prior question/answer sequence that still applies, not simply the newest answer. For a Blocked replacement include `resume_outcome_sha256` from the retained index (and `pi_authorized: true` only for separately authorized PI work). Do not copy question or answer digests into the draft. Publish the complete replacement Markdown draft **once** via:

```sh
"$F" --root "$PLANNING" question bind-answer "$RECORD" "$SEQUENCE" --dispatch-draft replacement.md
"$F" --root "$PLANNING" assignment inspect-ticket "$FACTORY_RUN" "$RUN" "$ID" --attempt "$NEXT"
```

Binding verifies the selected originals and generates the `answer_binding` object in dispatch frontmatter. Inspection rechecks that binding; it does not judge applicability, reserve a launch or transfer ownership. Stop on mismatch and obtain any missing decision. For this exception verify the inspection digest against the saved binding result and use the successful `assignment inspect-ticket` JSON as `journal pin` input before reservation and handover.

### Process feedback

One original `<assignment>.md` per authorized assignment has YAML frontmatter `assignment`, `writer`, `run`, `ticket`, `role`, and a nonempty `entries` list. Each entry contains `id` (`<assignment>:<positive-sequence>`), `actor_role` (`<writer>/<role>`), `run`, `ticket`, `observation`, `impact`, `affected_tool`, and optional `suggestion`. Validation compares file identity to an assignments JSON object:

```json
{"assignments":[{"assignment":"author-1","writer":"alice","run":"run-1","ticket":"PROJ-T-001","role":"author"}]}
```

`feedback collect ROOT` projects only allowlisted fields from existing originals; `feedback validate ROOT --assignments FILE` also checks authorized writer/assignment and duplicate IDs. It does not scan missing files or create entries. Sanitize originals before sharing; the validator rejects common credential patterns but cannot guarantee arbitrary text contains no secret.

For closure fields, required round bindings, evidence, and explicit limitations, use the [factory closure guide](factory-closure.md). `closure check` validates structure, pinned revisions, retained inputs, and selected current rounds; it does not authorize `Done`, judge semantic coverage, or prove caller attestations. Keep ticket transition and commit/push/PR authorization separate.
