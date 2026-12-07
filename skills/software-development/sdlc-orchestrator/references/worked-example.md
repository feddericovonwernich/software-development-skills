# Worked Examples

Paths starting with `dispatch/`, `outcomes/`, or `evidence/` below are relative to the run root, `.sdlc/orchestrations/<run-id>/`. These are illustrative assignments, not recorded runs.

## Light: Local empty-state text

A single `Ready`, standalone ticket changes empty-state copy on one screen. The source intake contains matching user confirmation. The change is reversible with no shared interface, permission, sensitive-data, persistence, or deployment impact. Write/test capability and an independent reviewer are available; commits are not authorized.

1. Record the light-path rationale and preflight in the brief; move the ticket to `In Progress`.
2. In `dispatch/final-1-implementer.md`, assign the ticket, its copy criterion, the screen/test write scope, and the targeted check. The implementer writes `outcomes/final-1-implementer.md` with the scoped diff binding, actual failing old-copy assertion (RED), and passing updated-copy check (GREEN), referencing output files by path and hash.
3. `dispatch/final-1-reviewer.md` gives an independent reviewer the ticket requirement, exact diff, and RED/GREEN evidence; the reviewer's only write is `outcomes/final-1-reviewer.md`. After checking that verdict approves the same content and evidence, cite both outcomes in closure and mark the ticket `Done`. There are no separate stage gates or commits. Record the shipped change once in the changelog.

## Full: Resumable onboarding checkpoint API

`ONB-T-448-add-resumable-onboarding-checkpoint-api.md` changes a shared interface and persistence. Validate ticket readiness and linked confirmed intake. With write/test access and the full path staffed, including contextual and fresh reviewers, start the run. If explicitly authorized, commit the start and subsequent approved milestones.

1. The architect designs the checkpoint contract in living docs under `obsidian-vault/docs/onboarding/` and writes the proposed handoff in `outcomes/architecture-1-architect.md`. Both reviewers approve the design and handoff before approved links are added to the ticket.
2. `dispatch/tests-1-test-author.md` assigns save, restore, and stale-write conflict coverage. `outcomes/tests-1-test-author.md` maps each criterion to a test and binds the test snapshot plus actual RED output (for example `evidence/tests-1-red.txt` and its hash).
3. `dispatch/tests-1-reviewer-a.md` and `dispatch/tests-1-reviewer-b.md` assign independent reviews of that exact test content and RED evidence. A can use prior findings and fixes if any; B receives only allowlisted current requirements, scoped tests, and technical evidence, including any evidence files linked from the current test matrix. Neither may write anything but their respective `outcomes/tests-1-reviewer-a.md` and `outcomes/tests-1-reviewer-b.md`. Both write `COMPLETE` and `APPROVED` with matching content bindings.
4. `dispatch/code-1-implementer.md` passes the original test matrix and the two verdict files unchanged, with the bound tests and evidence. The implementer adds production code, preserves approved tests, and captures GREEN in `outcomes/code-1-implementer.md`.
5. In the first code review round, A approves but `outcomes/code-1-reviewer-b.md` records `COMPLETE` / `REQUEST_CHANGES`: finding `CODE-01` identifies a race between the version check and the write. The gate stays open. `dispatch/code-1-fixer.md` passes the original rejection file. The fixer makes the version check atomic and records the finding reference, corrected diff, and rerun output in `outcomes/code-1-fixer.md`.
6. The corrected diff supersedes A's first-round approval. Issue `dispatch/code-2-reviewer-a.md` and `dispatch/code-2-reviewer-b.md` for the corrected content. A receives original findings and the fix outcome; fresh B receives only requirements, corrected code, and current evidence, with no links back to the fix outcome or any prior verdict. Wait for both `outcomes/code-2-reviewer-a.md` and `outcomes/code-2-reviewer-b.md` to approve the corrected bindings. Index the original and replacement verdicts without copying their findings. If an approved test is instead defective, run the Test Correction Gate and repeat affected approvals.
7. Both documentation reviewers approve the API docs against the accepted implementation revision. Final integration verification passes; cite accepted originals in the final report, move both ticket status fields to `Done`, and record the durable compatibility decision once at closure.

If an unresolved retention policy blocks implementation, keep the architecture outcome as written and do not advance it as an approved handoff. Set the started ticket to `Blocked` in both fields and cite the blocking outcome in the ledger and final report. Without an independent reviewer before start, leave it `Ready` and report the missing capability.

## Full staged: Private Telegram wake

In CCS-T-004, a private `/wake` must reach intake and be acknowledged only after acceptance, without granting authority. The original poller ignores unsolicited `/wake`. An assertion that no duplicate activation occurs on that baseline proves nothing: no activation occurs at all. The table illustrates a proposed plan, not executed evidence.

| Slice | Baseline and behavior driven by the test |
|---|---|
| Wake admission | Use the original production update entry point. An authorized private `/wake` reaches a controlled intake path exactly once for a fresh update; wrong identities cannot enter it, and reply-to guidance still works. The authorized assertion fails because the original handler ignores wake. Keep the incomplete path off real Telegram and verify it grants no authority. |
| Durable activation and recovery | Start from approved admission. Drive an actual activation, then simulate rollback, restart, repeated delivery, and uncertain launch responses at the approved production boundaries. Require one durable record, the correct cursor and ownership behavior, and no second launch when its outcome is ambiguous. Split this further if a prerequisite is missing; a fake that deduplicates on its own cannot prove production deduplication. |
| Receipt before acknowledgement | Start from approved activation. Hold a receipt from the controlled receiver, then send a malformed or mismatched receipt: neither should trigger acknowledgement. Send a valid receipt and require exactly one acknowledgement. The positive assertion fails before acknowledgement exists, so the negative assertions alone cannot earn RED credit. Also exercise an ambiguous send with an observed send attempt before asserting that recovery cannot duplicate it; make it a later slice if needed. |

Approve the complete plan before the first production edit. For each slice, bind RED to its baseline and obtain both RED and GREEN approvals before dependent work. If either reviewer rejects a slice, preserve its evidence and hold dependents; do not claim safety from earlier slices. Before closure, review the cumulative safeguards, synthetic trace-content proof, and private wake plus guidance replay on the same delivery binding. No live Telegram use while controlled safeguards or required enablement approvals are missing.

## Herdr transport for either example

After Herdr and shared preflight pass, create each dispatch exactly as above. Start a named agent in a new sibling pane and prompt it to read its dispatch; record the returned pane and agent identities in the brief. For full reviews, start independent A and fresh B agents with their separate dispatches and outcome paths. Inspect both actual verdict files and their bindings before advancing. If B requests changes, route the original verdict to a non-reviewer fixer and start a new fresh B for the next round. A settled agent state alone is not an approval. If a prompt times out, inspect its agent and pane before deciding whether to retry; do not touch unrelated panes.
