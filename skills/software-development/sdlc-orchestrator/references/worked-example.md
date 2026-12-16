# Worked Examples

Assignment paths below are relative to the pinned delivery root. Every gate round has a `round.md` linked from `ticket-run.md`. These are illustrative assignments, not recorded runs.

## Light: Local empty-state text

A single `Ready` ticket linked to an existing epic changes empty-state copy on one screen. The source intake contains matching user confirmation. The same change would route identically without an epic. The change is reversible with no shared interface, permission, sensitive-data, persistence, or deployment impact. Write/test capability and an independent reviewer are available; commits are not authorized.

1. Record the light-path rationale and preflight in the brief; move the ticket to `In Progress`.
2. `final/round-01/author/attempt-01/dispatch.md` assigns the ticket, criterion, write scope and the targeted check. Its sibling `outcome.md` binds the diff and actual RED/GREEN output under that round's `evidence/`.
3. `final/round-01/review/independent/attempt-01/dispatch.md` gives the reviewer the exact requirement, diff and RED/GREEN evidence; the reviewer writes its assigned `verdict.md`. After verifying the binding and approval, cite the originals and mark `Done`. There are no full-path milestones or commits.

## Full: Resumable onboarding checkpoint API

`ONB-T-448-add-resumable-onboarding-checkpoint-api.md` changes a shared interface and persistence. Validate ticket readiness and linked confirmed intake. With write/test access and the full path staffed, including contextual and fresh reviewers, start the run. If explicitly authorized, commit the start and subsequent approved milestones.

1. The architect works under `architecture/round-01/author/attempt-01/` and writes its `outcome.md`. Both reviewers approve the design and handoff before approved links are added to the ticket.
2. Under `tests/round-01/author/attempt-01/`, the test author maps each criterion to a test and binds the tests plus actual RED output in the round's `evidence/`.
3. `tests/round-01/review/{contextual-a,fresh-b}/attempt-01/` contains the two distinct assignments. B receives only current allowlisted inputs including exact technical RED evidence. Each writes its own `verdict.md` on the common binding.
4. `code/round-01/author/attempt-01/dispatch.md` passes the original test matrix, original verdicts and evidence to the implementer, who preserves approved tests and records GREEN in the assigned `outcome.md`.
5. B's `code/round-01/review/fresh-b/attempt-01/verdict.md` returns `REQUEST_CHANGES` for a race. The gate stays open. In `code/round-02/fixer/attempt-01/`, the fixer receives the original finding and records the corrected diff and rerun evidence. The round links back to round 1.
6. Obtain both fresh verdicts on the corrected binding under `code/round-02/review/`; continue A with the original finding and fix, and give B only the corrected current inputs. The round record supersedes the affected approval and links both new originals when validated. A suspect test enters the Test Correction Gate.
7. The code reviewers approve the ordinary API docs with the implementation; cite exact originals and digests in the final report and update frontmatter status only.

If an unresolved retention policy blocks implementation, keep the architecture outcome as written and do not advance it as an approved handoff. Set the started ticket to `Blocked` in frontmatter and cite the blocking outcome in its round and final report. Without an independent reviewer before start, leave it `Ready` and report the missing capability.

## Full staged: Private Telegram wake

In CCS-T-004, a private `/wake` must reach intake and be acknowledged only after acceptance, without granting authority. The original poller ignores unsolicited `/wake`. An assertion that no duplicate activation occurs on that baseline proves nothing: no activation occurs at all. The table illustrates a proposed plan, not executed evidence.

| Slice | Baseline and behavior driven by the test |
|---|---|
| Wake admission | Use the original update entry point. An authorized private `/wake` reaches the controlled admission boundary; wrong identities stay out, reply-to guidance still works, and wake grants no authority. The positive assertion fails because the original handler ignores wake. Keep the incomplete path off real Telegram. |
| Durable activation | Start from approved admission and observe it accepting a request. Require a committed activation record and cursor advancement in the same transaction, rollback of both on failure, and one record after restart and redelivery. The positive record assertion fails on the admission-only baseline. The test uses the production persistence path, not fixture deduplication. |
| Launch | Start from approved durable activation and observe the persisted request. Require one actual launch attempt through the production adapter against a controlled target; this fails on the persistence-only baseline. An uncertain outcome must retain its claim and fail closed without a second attempt. |
| Launch recovery | Start from the approved launch behavior and observe the first attempt before losing its response. Require recovery to bind the unique original launch, not start another; the launch-only baseline retains the claim but cannot reconcile it. Zero or multiple matches remain blocked without a second launch. |
| Receipt before acknowledgement | Start from approved activation and launch. Hold the receipt, then supply a malformed or mismatched one: neither may trigger acknowledgement. Supply a valid receipt and require one acknowledgement. The positive assertion distinguishes missing acknowledgement on this baseline. Keep receipt validation and fail-closed handling of uncertain sends with the first acknowledgement implementation. To check an uncertain send, observe the initial attempt, restart, and drive the same accepted wake through the real recovery boundary. Verify that recovery reaches the retry decision without a second send; restart alone is insufficient. Do not claim a separate recovery RED if the baseline never attempted a send. |

Wake admission is the first controlled functional proof. Identity rejection and the absence of authority must hold there; otherwise the result proves unsafe admission. Launch recovery is an operational verification slice that does not block controlled admission, but its required result must be accepted before enabling the live path. The plan names and binds both checks up front; admission does not wait for recovery RED. Do not move required recovery into a follow-up.

Approve the complete plan before the first production edit. These slices can reach their assertions through existing boundaries, so they use observed RED under the [staged baseline rules](../workflow.md#staged-test-first-gates-full-only). Obtain slice test and GREEN approvals before dependent work. If either reviewer rejects a slice, preserve its evidence and hold dependents. The intermediate code reviews do not require whole-ticket replay. Both final code reviewers inspect the full ticket diff, approved tests and cumulative evidence, including synthetic trace-content proof and private wake plus guidance replay on the same delivery binding. No live Telegram use while controlled safeguards or required enablement approvals are missing.

For example, keep plan approval in `tests/plan/round-01/`, then the first slice RED in `tests/slice-01/round-02/`; the scope segment does not reset the `tests` round.

## Herdr transport for either example

After preflight, prepare the original dispatch before launch. Use `herdr_spawn` for each fresh seat and `herdr_review_continue` with only the dispatch for A, including A's first assignment. A settled agent state alone is not approval. Resume by validating the exact expected original and repairing its index if needed; pause if submission is ambiguous.
