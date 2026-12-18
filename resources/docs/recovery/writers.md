# Writers and attempts

For any coordinator: whether a writer can still act, who retires it, and how to settle its attempt. Examples write `$F` for the factory CLI: `.software-factory/bin/factory` in an installation, `src/bin/factory` in a source checkout ([CLI](../factory-records.md#cli)).

## Reconcile writer authority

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
# Present data.form through the native ask of this owner session (see factory-records.md, Owner decisions).
# Only after the human approves, use this request's digest:
"$F" --root "$PLANNING" execution legacy-apply "$RECORD" --request "$REQUEST"
```

Follow the [native ask](../factory-records.md#owner-decisions-through-the-native-ask) rules. Stop on denial, cancellation or missing approval. A chat reply is not a native decision. If the inventory changes, reconcile afresh; never reuse stale approval. Apply records the decision for that snapshot without rewriting originals, clearing uncertain effects, granting work authority or restoring attempts. Run `execution reconcile` again. If exhausted, obtain a **separate** [reset decision](budget.md).

## Retirement authority

**Who.** The coordinator that dispatched a writer holds the authority to retire it. The ticket orchestrator that owns the brief retires the workers and reviewers dispatched under it. The factory orchestrator retires the ticket orchestrators it dispatched. Using that authority needs no owner decision. Do not ask the owner for permission in chat: it isn't required, and a chat reply is not a decision. Your authority does not reach a writer another coordinator dispatched, a legacy writer, or one with uncertain effects. Refer those to the scheduling owner, through the owner procedures above where one applies.

**Whether.** Authority is never a reason to retire. Retirement is terminal, so act on what the factory observed, not on a check of your own. Retiring ends a writer's authority: the factory refuses every further call from that execution. It does not judge the writer's output, and it settles nothing by itself.

A worker or reviewer **with a published outcome** that is not yet accepted shows `await_release`: its execution is still open, and acceptance requires it closed. A live writer releases it at its clean end, so wait. If the writer's host is gone (see the proof below) and no other session holds its identity, retire only the open execution. Then validate and accept the unchanged original. Never settle a valid outcome as rejected, and never retire a writer that is still working.

A worker or reviewer **without a published outcome**: `continuity delivery RECORD` reports its `action`.
- `reconcile_continuation`: not a retirement. The claim gets one bounded continuation in the same session (OMP).
- `reconcile_retirement`: the writer stopped again without publishing, and the factory recorded both stops. Its session may still sit idle in its pane. Check for late originals, receipts and effects, then retire the exact execution and generation from `execution inspect` and settle the dispatch.
- `reconcile_publication` with publication `partial`: a receipt exists without its outcome. Reconcile that publication ([publication integrity](../factory-records.md#publication-integrity)); never retire over it.
- `reconcile_publication` with publication `missing`, from an idle session: the writer ended its turn without publishing. On OMP its native continuation follows; wait for it. A Claude Code worker gets no continuation, so this stop is final. Check for late originals, receipts and effects, then retire the execution and settle the dispatch as for `reconcile_retirement`. Retirement leaves the idle session unable to act. You may then close it with a normal `/exit`, after verifying that the session is the one you launched and that no user is working in it.
- `reconcile_absence`: the writer is no longer observed. Absence alone is not proof of exit. Look for a moved session first (see the proof below). Retire only when the proof holds, and if the session reappears, reconcile again instead of retiring.
- A reservation that crashed before startup has a claim but no launch host. Confirm that the launch never started, then retire it and settle the claimed assignment ([reconcile attempts](#reconcile-attempts)). `--never-launched` does not apply to a claimed assignment.

A **ticket orchestrator**:
- **Without a published outcome:** never retire it. Resume the ticket on its pin, through the same execution ([after an upgrade](upgrades.md#resume-an-unfinished-ticket-after-an-upgrade)). Upgrade inspection accepts only an active execution, so retirement would end that recovery for good.
- **With a published outcome, `COMPLETE` or `BLOCKED`, not yet accepted:** `continuity factory` shows `await_release`. Treat it like a worker's: wait for a live owner. When its host is proven gone, retire only the open ticket execution. Then `journal inspect` and accept the unchanged original ([coordinator journal](../factory/scheduling.md#coordinator-journal)). An accepted `BLOCKED` handoff continues with [blocked replacement](../factory/tickets.md#blocked-replacement).
- `dispatch settle` applies to round assignments, not to ticket dispatches.

**Proof of absence.** Use the host the factory recorded for the dispatch, never a pane name or a guess. To look again by hand, run `factory --root WORKTREE runtime locate PANE` with the original pane and every reference the host records: `--id` and `--path` as recorded (both when both are present), plus `--harness claude` for a Claude Code lane; OMP is the default. A Claude Code session is identified by its launch `--session-id` or its `--resume` argument. `missing` means that no agent in this snapshot matches and the original pane is gone or back at a shell. It does not prove that no process or effect survives. Any other status (`unknown`, `working`, `blocked`, `idle`, `done`) is a `hold` on the absence route, and so are a late original and an uncertain effect.

**What the CLI rechecks.** `execution retire` refuses with `execution_held` only while the recorded host is `working`, `blocked` or `unknown`. It does not refuse an `idle` or `done` session. Distinguishing an idle session that stopped for good from one that may continue is your judgment, made from the action above.

## Reconcile attempts

`dispatch inspect` is read-only. Structured startup and continuation use `dispatch reserve DISPATCH --digest SHA` to recheck the original and retry ledger and claim the attempt. Keep one stable prerequisite per exclusive work item: unresolved author and fixer claims exclude equivalent writers across rounds, not separate reviewer seats. Unknown, halted, settled or conflicting retries cannot launch; upgrades must match the prepared dispatch and model.

Preparation, inspection and reservation require the active route. After escalation or corrected tests, retire obsolete assignments explicitly with `dispatch settle DISPATCH --authorized --reason TEXT`:

- Add `--never-launched` only after confirming the dispatch was never submitted. Any claim, outcome, acceptance or ambiguous launch state prevents this cancellation. Absence of files alone does not establish inactivity. Only this verified cancellation removes the assignment from reviewer conflicts. A claimed producer remains excluded even after retirement.
- For a claimed assignment, confirm the writer cannot act and the unaccepted outcome is missing or invalid. Reconcile valid originals instead. A symlink in an evidence reference invalidates the handoff without reading its target; it does not prevent retirement of the safely retained original. Unsafe dispatch, claim or outcome paths still block settlement.
- If a claimed author or fixer published `COMPLETE` but the evidence does not contain the assigned work, inspect the original with `handoff validate`. Before acceptance only, add `--reject-incomplete --writer-inactive --digest SHA` with the validated outcome digest and explain the substantive omission in `--reason`. This retains the original and receipt without crediting the work. Never use this to discard a verdict or bypass a blocker.

Preserve the dispatch, settlement, any claim and rejected original with their digests. Retirement prevents launch, publication and acceptance; it supplies no approval and does not settle retries or effect holds. Use a new attempt, in a new production round after renewed tests. If resolution evidence disappears, `hold resolve` requires fresh retained evidence and authorization; only the latest linked resolution counts.

## Unsupported publication

For unsupported or partial publication, hold dependent work. Inspect the actual writer and original, rule out any remaining ability to publish, and confirm you hold [retirement authority](#retirement-authority). Use `dispatch settle DISPATCH --authorized --writer-inactive --digest SHA --reason TEXT` with the verified outcome SHA-256, or the receipt SHA-256 when no outcome exists. Retain the rejected bytes and settlement. A valid or accepted handoff cannot be discarded this way.
