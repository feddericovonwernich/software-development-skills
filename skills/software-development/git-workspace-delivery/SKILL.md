---
name: git-workspace-delivery
description: Use when recording confirmed intake, preparing a Git checkout for ticket delivery, recording a delivery checkpoint, or handing verified work off for a pull request.
version: 1.0.0
license: MIT
---

# Git Workspace Delivery

This skill owns Git workspace, checkpoint, and PR policy. Intake owns requirement confirmation and ticket readiness; the orchestrator owns review gates, verification, and ticket status.

## Prepare the workspace

1. Identify the planning and implementation repositories, their agreed base branches, the ticket scope, and applicable branch/CI rules. Record the base and work branch for each repository. In a multi-repo run, track the intake revision and the service branch separately; do not assume the service repository contains the ticket files.
2. Use a dedicated branch per ticket or coherent ticket group, based on the agreed base. Reuse its existing branch when the scope and base match. Use a separate worktree for parallel work or if the current checkout has unrelated edits. Preserve existing staged, unstaged, and untracked work; do not stash, reset, or overwrite it to prepare a branch. Resume with the recorded branches and checkouts rather than starting over.
3. Check authorization separately for **local commits**, **push**, and **opening each PR**. Record allowed operations and targets. Treat any operation not expressly authorized as disabled; PR authorization alone does not authorize pushing a branch. Do not merge, enable auto-merge, or update the shared base directly. Leave integration to the repository's separately authorized workflow.

## Version confirmed intake

Before writing numbered artifacts, follow the ticket constitution's single-allocator policy; a separate worktree does not establish allocation authority. Put the confirmed intake, its derived epics/tickets, and the associated number update in one scoped checkpoint commit in the planning repository. Without commit authorization, leave the bundle uncommitted and report the missing versioned checkpoint; never start delivery from uncommitted intake.

| Intake situation | Git handoff |
|---|---|
| One ticket in the same repository, no independent planning approval required | Record intake as the first commit on the delivery branch and include it in the delivery PR. Do not open a separate planning PR, even if the ticket links to an existing epic. |
| Planning and delivery are in separate repositories, intake spans multiple tickets, or scope needs independent approval | Use a planning-only branch and PR. If opening it is not authorized, hand off the committed branch for publication. Before implementation starts, verify the planning PR is merged and the approved intake and ticket content are present on the agreed planning base. A `Ready` label or open PR is not enough. Start delivery from the agreed implementation base once that gate is met. |

For a required planning PR, verify its merged state and compare the approved artifacts with the versions on the planning base. Do not require the original commit SHA to be an ancestor: squash and rebase merges can replace it.
Reuse any previously versioned intake; do not create another planning PR for unchanged, already merged scope. If a planning prerequisite is missing, report it and leave unstarted tickets unchanged.

## Record checkpoints

- With commit authorization, commit scoped tracked changes after each applicable gate passes. On light, commit the reviewed GREEN change and closure. On full, commit start, approved architecture, approved tests/RED, reviewed GREEN implementation (including ordinary docs), any separate material documentation decision, and closure. Skip empty checkpoints and record the approval or waiver instead. With no commit authorization, retain review evidence and report which checkpoints remain uncommitted.
- Keep local run evidence under `.sdlc/orchestrations/` out of commits. In separate repositories, commit ticket status, handoffs, and living docs in the repository that owns those files, on a dedicated branch. Do not push to its base to synchronize status. Record the planning and code revisions separately and use a linked companion PR for planning-repo changes when authorized; report what is still local or unmerged.
- A RED-only commit is allowed locally after required test approvals if the repository permits it. Do not push a RED branch tip. If every published commit must be green, record approved RED evidence without making a standalone RED commit on the branch intended for publication; commit tests with the first reviewed GREEN implementation. If that branch already contains a RED commit, leave it intact and build a compliant branch from the agreed base without the failing checkpoint; never rewrite shared history or force-push. Verify the resulting publishable revisions and refresh affected approvals before offering publication.
- If approved tests for a Full staged Not Applicable slice would fail as a standalone checkpoint and published commits must be green, retain the bound tests, baseline decision and approvals as immutable review evidence. Commit the tests with the first reviewed GREEN candidate instead. Do not label the checkpoint behavioral RED or publish a non-green commit to preserve it.

## Hand off a verified branch

After closure, confirm the exact branch revision has current required approvals and GREEN checks. Confirm that the outgoing diff and history include only scoped changes and meet repository policy. If content changes to prepare the branch, repeat affected checks and reviews before publication.

Push only the agreed branch with push authorization. Open or reuse one delivery PR for that branch only with PR authorization. Link the ticket, confirmed intake or merged planning PR, any companion PR, and the affected design docs. Include a change summary, actual verification results, and remaining issues. If only local commits are authorized, return branch, commit IDs, test/review evidence, and the publication handoff; no push or PR. If authorized to push but not open a PR, return the remote branch and handoff instead.

For an increment, include the replay steps or command, exact verified revision and target, expected and observed result, and limitations in the PR or local handoff. Add a preview URL when available; it does not replace instructions. Report preview availability, observed replay, and Git publication separately. A green build or a component checkpoint is not evidence that the journey ran. Do not claim deployability for an unverified target.

Report ticket state and PR state separately. `Done` means the implementation passed the orchestrator's gates; it does not mean pushed, merged, released, or deployed. In a separate planning repository, distinguish the ticket update on its work branch from the status still visible on the shared base.
