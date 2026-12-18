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

### Who

The coordinator that dispatched a writer holds the authority to retire it. The ticket orchestrator that owns the brief retires the workers and reviewers dispatched under it. The factory orchestrator retires the ticket orchestrators it dispatched. Using that authority needs no owner decision. Do not ask the owner for permission in chat: it isn't required, and a chat reply is not a decision. Your authority does not reach a writer another coordinator dispatched, a legacy writer, or one with uncertain effects. Refer those to the scheduling owner, through the owner procedures above where one applies.

### Whether

Authority is never a reason to retire. Retirement is terminal: the factory refuses every further call from that execution. It does not judge the writer's output and settles nothing by itself. The factory decides what a writer's state allows; do not re-derive it. Read two reports before you act: the continuity `action` (`continuity delivery RECORD` for round assignments, `continuity factory RUN` for tickets) and the execution `state` from `execution inspect DISPATCH`. Then follow the row that matches both. When no row matches, or the evidence conflicts, hold and report to your own dispatcher, or to the owner if you are the factory orchestrator. Never retire to make progress.

| Action | Execution | Do |
|---|---|---|
| `validate_handoff`, `inspect_ticket_handoff` | `released` or `retired` | Nothing to retire. Validate and accept the original with your own judgment. |
| `await_release` | `active` | The outcome is published and the writer still holds its execution. A live writer releases it at its clean end: wait. When the writer is proven gone ([proof of absence](#proof-of-absence)) and no effect is unresolved, retire that exact execution and generation, then validate and accept the unchanged original. Never settle a valid outcome as rejected. |
| `await_release` | `uncertain` | A terminal decision was committed but not finished; `execution inspect` reports it as `pending`, and any other decision conflicts. A pending retirement is replayed with the same execution, generation and reason. A pending release only its writer completes: hold and report. |
| `reconcile_continuation` | `active` | The claim gets one bounded continuation in the same session. Wait for it. |
| `reconcile_retirement` | `active` | The factory recorded two stops without publication. Check for late originals, receipts and effects. Then retire and settle the dispatch. |
| `reconcile_absence` | `active` | The writer is no longer observed. Absence alone is not proof of exit: look for a moved session first. Retire only when the proof of absence holds. If the session reappears, start again from the reports. |
| `reconcile_publication`, publication `partial` | `active` | A receipt exists without its outcome. While the writer lives, it retries the identical publication ([publication integrity](../factory-records.md#publication-integrity)). When it is proven gone and no effect is unresolved, keep the receipt, retire the execution, then `dispatch settle DISPATCH --authorized --writer-inactive --digest RECEIPT_SHA256 --reason ...`. A contextual reviewer with a retained receipt is not recovered this way: follow [review recovery](../ticket/reviews.md#recover-a-contextual-review). |
| `reconcile_publication`, publication `missing` | `active` | The writer is idle without an outcome. This is a request to investigate, not proof that its turn ended: a host is recorded idle before its prompt is sent. First confirm, from the exact session's transcript, that its last turn ended after the prompt, that no prompt or background work is pending, and that nothing was published or changed. Then: an implementation or review assignment on OMP continues natively, so wait for `reconcile_continuation`. A Claude Code lane, or a role that never continues, has stopped for good: retire and settle as for `reconcile_retirement`. If anything is unconfirmed, hold. |
| any | no launch host, claim present | A reservation that crashed before startup. Confirm the launch never started, then settle the claimed assignment ([reconcile attempts](#reconcile-attempts)). `--never-launched` does not apply to a claim. |

After retiring a Claude Code worker, its idle session can do nothing more. You may close it with a normal `/exit`, after verifying that the session is the one you launched and that no user works in it.

A **ticket orchestrator** follows the same rows through `continuity factory`, with one rule first: **without a published outcome it is never retired.** Resume the ticket on its pin, through the same execution ([after an upgrade](upgrades.md#resume-an-unfinished-ticket-after-an-upgrade)). Upgrade inspection accepts only an active execution, so retirement would end that recovery for good. An accepted `BLOCKED` handoff continues with [blocked replacement](../factory/tickets.md#blocked-replacement). `dispatch settle` applies to round assignments, not to ticket dispatches.

### Proof of absence

Use the host the factory recorded for the dispatch, never a pane name or a guess. To look again by hand, run `factory --root WORKTREE runtime locate PANE` with the original pane and every reference the host records: `--id` and `--path` as recorded (both when both are present), plus `--harness claude` for a Claude Code lane; OMP is the default. A Claude Code session is identified by its launch `--session-id` or its `--resume` argument. `missing` means that no agent in this snapshot matches and the original pane is gone or back at a shell. It does not prove that no process or effect survives. Also check the process itself where the host records one. Any other status (`unknown`, `working`, `blocked`, `idle`, `done`) is a hold on the absence route, and so are a late original and an uncertain effect.

### What `execution retire` rechecks

It refuses with `execution_held` when the target's recorded host is `working` or `blocked`, or `unknown` with a recorded session, and when any other agent that is neither idle nor done works in the same checkout. It does not refuse an `idle` or `done` host, and a dispatch without a recorded host does not obstruct it. Neither case proves that the writer is inactive: that judgment is yours, made from the rows above.

## Reconcile attempts

`dispatch inspect` is read-only. Structured startup and continuation use `dispatch reserve DISPATCH --digest SHA` to recheck the original and retry ledger and claim the attempt. Keep one stable prerequisite per exclusive work item: unresolved author and fixer claims exclude equivalent writers across rounds, not separate reviewer seats. Unknown, halted, settled or conflicting retries cannot launch; upgrades must match the prepared dispatch and model.

Preparation, inspection and reservation require the active route. After escalation or corrected tests, retire obsolete assignments explicitly with `dispatch settle DISPATCH --authorized --reason TEXT`:

- Add `--never-launched` only after confirming the dispatch was never submitted. Any claim, outcome, acceptance or ambiguous launch state prevents this cancellation. Absence of files alone does not establish inactivity. Only this verified cancellation removes the assignment from reviewer conflicts. A claimed producer remains excluded even after retirement.
- For a claimed assignment, confirm the writer cannot act and the unaccepted outcome is missing or invalid. Reconcile valid originals instead. A symlink in an evidence reference invalidates the handoff without reading its target; it does not prevent retirement of the safely retained original. Unsafe dispatch, claim or outcome paths still block settlement.
- If a claimed author or fixer published `COMPLETE` but the evidence does not contain the assigned work, inspect the original with `handoff validate`. Before acceptance only, add `--reject-incomplete --writer-inactive --digest SHA` with the validated outcome digest and explain the substantive omission in `--reason`. This retains the original and receipt without crediting the work. Never use this to discard a verdict or bypass a blocker.

Preserve the dispatch, settlement, any claim and rejected original with their digests. Retirement prevents launch, publication and acceptance; it supplies no approval and does not settle retries or effect holds. Use a new attempt, in a new production round after renewed tests. If resolution evidence disappears, `hold resolve` requires fresh retained evidence and authorization; only the latest linked resolution counts.

## Unsupported publication

For unsupported or partial publication, hold dependent work. Inspect the actual writer and original, rule out any remaining ability to publish, and confirm you hold [retirement authority](#retirement-authority). Use `dispatch settle DISPATCH --authorized --writer-inactive --digest SHA --reason TEXT` with the verified outcome SHA-256, or the receipt SHA-256 when no outcome exists. Retain the rejected bytes and settlement. A valid or accepted handoff cannot be discarded this way.
