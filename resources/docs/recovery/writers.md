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

Follow the [native ask](../factory-records.md#owner-decisions-through-the-native-ask) rules. Stop on denial, cancellation or missing approval. A chat reply is not a native decision. If the inventory changes, reconcile afresh; never reuse stale approval. Apply records the decision for that snapshot without rewriting originals, clearing uncertain effects, granting work authority or restoring attempts. Run `execution reconcile` again. If exhausted, obtain a **separate** reset decision below.

## Retirement authority

**The coordinator that dispatched a writer holds the authority to retire it.** The ticket orchestrator that owns the brief retires the workers and reviewers dispatched under it. The factory orchestrator retires the ticket orchestrators it dispatched. This needs no owner decision: once the writer is proven inactive, retire it and settle its dispatch yourself. Do not ask the owner for permission in chat. That isn't required, and a chat reply is not a decision.

Authority does not prove inactivity. Prove it on the harness the host record names, by the session's recorded identity: the launch's `--session-id` on Claude Code, Herdr's `agent_session` on OMP. `factory --root ROOT runtime locate PANE --id SESSION --harness HARNESS` must return `missing`, meaning that no live session has that identity and its pane is gone or back at a shell. Also check that no late original, receipt or external effect arrived. An absent pane alone proves nothing, because the session may have moved. Any other `locate` status (`unknown`, `working`, `blocked`, idle) is a `hold`, and so are a late original and an uncertain effect.

Your authority does not reach a writer another coordinator dispatched, a legacy writer, or one with uncertain effects. Refer those to the scheduling owner, through the owner procedures above where one applies.

## Reconcile attempts

`dispatch inspect` is read-only. Structured startup and continuation use `dispatch reserve DISPATCH --digest SHA` to recheck the original and retry ledger and claim the attempt. Keep one stable prerequisite per exclusive work item: unresolved author and fixer claims exclude equivalent writers across rounds, not separate reviewer seats. Unknown, halted, settled or conflicting retries cannot launch; upgrades must match the prepared dispatch and model.

Preparation, inspection and reservation require the active route. After escalation or corrected tests, retire obsolete assignments explicitly with `dispatch settle DISPATCH --authorized --reason TEXT`:

- Add `--never-launched` only after confirming the dispatch was never submitted. Any claim, outcome, acceptance or ambiguous launch state prevents this cancellation. Absence of files alone does not establish inactivity. Only this verified cancellation removes the assignment from reviewer conflicts. A claimed producer remains excluded even after retirement.
- For a claimed assignment, confirm the writer cannot act and the unaccepted outcome is missing or invalid. Reconcile valid originals instead. A symlink in an evidence reference invalidates the handoff without reading its target; it does not prevent retirement of the safely retained original. Unsafe dispatch, claim or outcome paths still block settlement.
- If a claimed author or fixer published `COMPLETE` but the evidence does not contain the assigned work, inspect the original with `handoff validate`. Before acceptance only, add `--reject-incomplete --writer-inactive --digest SHA` with the validated outcome digest and explain the substantive omission in `--reason`. This retains the original and receipt without crediting the work. Never use this to discard a verdict or bypass a blocker.

Preserve the dispatch, settlement, any claim and rejected original with their digests. Retirement prevents launch, publication and acceptance; it supplies no approval and does not settle retries or effect holds. Use a new attempt, in a new production round after renewed tests. If resolution evidence disappears, `hold resolve` requires fresh retained evidence and authorization; only the latest linked resolution counts.

## Unsupported publication

For unsupported or partial publication, hold dependent work. Inspect the actual writer and original, rule out any remaining ability to publish, and confirm you hold [retirement authority](#retirement-authority). Use `dispatch settle DISPATCH --authorized --writer-inactive --digest SHA --reason TEXT` with the verified outcome SHA-256, or the receipt SHA-256 when no outcome exists. Retain the rejected bytes and settlement. A valid or accepted handoff cannot be discarded this way.
