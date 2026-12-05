# File-Based Agent Handoffs Implementation Plan

> **For agentic workers:** Use the executing-plans or subagent-driven-development skill. Keep this work out of the open Git workspace PR; use a separate feature branch at implementation time.

**Goal:** Make the originating agent's file, not the orchestrator's summary, the handoff between stages.

**Architecture:** The orchestrator writes a scoped dispatch, each assigned role writes one outcome, and the orchestrator validates and routes those original files. Existing tracked artifacts remain canonical; ignored run files preserve per-round evidence and approvals.

**Tech stack:** Markdown, Git revision references, existing `.sdlc/orchestrations/` convention. No runtime adapters or new automation.

**Spec:** The agreed conversation design: templated outcomes, receipt-only agent replies, untouched handoff content, new files for retries, and fresh reviewer context boundaries.

## Constraints

- Keep light and full gate counts, review independence, RED/GREEN rules, Git authorization, and ticket statuses unchanged.
- Do not commit run artifacts. The orchestrator owns dispatches, the shared ledger index, and closure. Each worker owns only its assigned outcome and explicitly authorized work files.
- The runtime may enforce file/tool access where available. Otherwise clearly treat the scoped input list and write boundaries as instructions, not a sandbox.

## 1. Define the dispatch and outcome contracts

- [ ] Create `skills/software-development/ticket-management-orchestrator/templates/agent-dispatch.md`. Require assignment ID, gate/round/role, ticket and acceptance criteria, objective, explicit input paths and versions, editable paths (none for the artifact under review), required checks, exact outcome path and template, and stop conditions. Save each dispatch under `dispatch/<gate>-<round>-<role>.md`; use an assignment suffix for parallel seats when needed.
- [ ] Define `outcomes/<gate>-<round>-<role>.md` using the same assignment key. Each outcome identifies its assignment, author, status (`COMPLETE` or `BLOCKED`), exact artifact/evidence references, and blockers or `none`. A review additionally records `APPROVED`, `REQUEST_CHANGES`, or `BLOCKED`: `COMPLETE` with `REQUEST_CHANGES` is a valid result but not approval. Chat returns only the outcome path and status. A missing/unwritable outcome is a failed handoff, never reconstructed from chat.
- [ ] Put revision binding in `SKILL.md`: use a commit SHA only when it contains the exact reviewed content; otherwise capture exact scoped diffs and file snapshots, including untracked inputs where relevant. Record immutable evidence paths and hashes for uncommitted snapshots and check output. If an artifact or relevant evidence changes, invalidate only approvals that depend on it; retain the old files and issue a new round. A checkpoint that preserves exact reviewed content does not itself invalidate approval.

## 2. Map every role to an original file

- [ ] **Architect:** use the existing architecture handoff template and living-doc links; write the proposed handoff as the outcome before approval. The orchestrator may apply the approved handoff to the tracked ticket without rewriting its meaning. Route blockers as written, never as an approved handoff.
- [ ] **Test author:** adapt `templates/test-matrix.md` as a per-round outcome that identifies the test revision/diff, acceptance mappings, and actual expected-failure output. Later GREEN evidence belongs in the implementation outcome; do not edit the approved RED record to add it.
- [ ] **Implementer, fixer, and documentation author:** add one `templates/agent-outcome.md` for the shared fields. Require a scoped diff and actual GREEN/check results for implementation, finding IDs or verdict-file references plus fixes and reruns for the fixer, and a docs diff or reasoned waiver tied to the implementation revision for documentation. Keep `references/fix-agent-prompts.md` focused on role-specific constraints; remove its conversational output schema.
- [ ] **Reviewers:** move the verdict schema from `references/reviewer-prompts.md` into `templates/review-verdict.md`. Require the exact artifact and evidence reviewed, findings, required fixes, and verdict. Reviewers can write only their assigned verdict file, not tracked work, another reviewer's output, or the index. The light reviewer uses the same verdict template once per round.
- [ ] Adapt `templates/review-ledger.md` to a link index: gate, round, reviewed revision, original outcome paths, current verdicts, superseded approvals, and checkpoint SHA if any. Remove duplicated findings and fix-log bodies. Update `templates/final-verification-report.md` to cite the accepted originals; keep both index and report orchestrator-owned.

## 3. Route files and enforce gates

- [ ] In `SKILL.md`, make the dispatch/outcome pair the only inter-agent handoff. Before advancing, the orchestrator checks the expected path and writer, assignment and version bindings, required fields and referenced evidence, and any required independent verdicts. Validate status values and ensure the next role receives the referenced files themselves. Missing, incomplete, or stale output keeps the gate open; request a new outcome or record the blocker under the existing policy.
- [ ] For each full gate, give Reviewer A current inputs plus prior findings and fix files. Dispatch Reviewer B to fresh context with only requirements, current scoped artifact, and current technical evidence. Exclude the shared ledger, old verdicts, fix narratives, and any attachment or reachable link provided by the dispatch that exposes them. Route original rejection files to the fixer; give fresh re-review only the corrected current inputs. Parallel reviewers write different paths.
- [ ] Update `references/worked-example.md` with one concrete flow showing tests → two distinct verdict files → implementer for approved tests, and rejection → fixer → new review round. For light, use short dispatches, targeted implementation outcome, and independent verdict, with no stage-specific documents added.

## 4. Verify with disposable fixture runs

- [ ] Before replacing instructions, give a fresh orchestrator the same cases below and record actual routing behavior. Repeat after implementation with fresh agents; inspect generated files and observable state, not just chat descriptions.
- [ ] **Light success:** one implementation outcome, one independent verdict, and file references in closure; no full-path stage files. **Full test success:** verified RED matrix and two distinct verdict files reach the implementer unchanged. **Rejected review:** original verdict reaches fixer; corrected artifact gets a new round; prior approval cannot close the gate.
- [ ] **Failure and isolation:** missing file, incomplete outcome, stale revision/evidence, and a receipt claiming success with no file all keep the gate open. A fresh reviewer does not receive prior verdicts through the dispatch, attachments, or links; a reviewer writing outside its assigned verdict file cannot advance the gate. Report any runtime enforcement limit separately from tested routing behavior.
- [ ] Verify every template link resolves and the run files are ignored. Do not update or publish the Git workspace PR as part of implementing this plan.
