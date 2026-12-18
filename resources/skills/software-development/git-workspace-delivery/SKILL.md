---
name: git-workspace-delivery
description: Use when recording confirmed intake, preparing a Git checkout for ticket delivery, recording a delivery checkpoint, or handing verified work off for a pull request.
version: 1.0.0
license: MIT
---

# Git Workspace Delivery

Owns Git workspace, checkpoint, and PR policy. Intake owns requirement confirmation; the orchestrator owns gates, verification, and ticket status.

## Factory CLI

`factory` means `.software-factory/bin/factory` from the project root, or `<factory-source>/src/bin/factory` from source. Place `--root ROOT` before the domain. Output is JSON `{ok, violations, judgment_required, data}`; exits: 0 no violations, 1 validation/runtime failure, 2 usage error. A clean result is not approval; resolve violations and make listed judgments.

```sh
factory --root "$PWD" git inspect
factory --root "$PWD" git preflight TICKET --base BASE --scope PATH
factory --root "$PWD" git planning-check TICKET --base BASE --approved REV --artifact PATH --pr PR
factory --root "$PWD" git checkpoint-check --milestone NAME --scope PATH
factory --root "$PWD" git delivery-check TICKET --base BASE --scope PATH
```

Repeat `--scope` and `--artifact` as needed. These commands inspect/check; they do not authorize or perform commits, pushes, PRs, merges, or deploys.

## Prepare and version intake

- Identify planning and implementation repositories, agreed bases, ticket scope, and branch/CI rules. Record each repository's base and work branch; keep planning and service revisions distinct in multi-repo work.
- Use a dedicated branch per ticket or coherent group. Reuse only when scope/base match; use a separate worktree for parallel work or unrelated changes. Preserve staged, unstaged, and untracked work; never stash, reset, or overwrite it to prepare. Resume recorded checkouts.
- Check authorization separately for local commits, each push, and each PR. An unlisted operation is disabled; PR authorization does not authorize push. Never merge, enable auto-merge, or update a shared base directly.
- Follow the ticket constitution's single-allocator rule. Commit confirmed intake, derived tickets/epics, and number updates together in the planning repository when authorized. Without commit authorization, leave them uncommitted and do not start delivery from them.

| Intake | Required handoff |
|---|---|
| One ticket, same repo, no independent planning approval | Intake is the first delivery-branch commit; include it in the delivery PR. |
| Separate planning repo, multiple tickets, or independent approval | Use a planning-only branch/PR. Before implementation, verify it merged and approved artifacts match the agreed planning base. Squash/rebase may replace commit ancestry. |

Reuse versioned intake. Missing planning prerequisites mean report the gap and leave unstarted tickets unchanged.

## Checkpoints and handoff

- For uncommitted reviews bind scoped snapshots, including additions and deletions, per [reviewed content](../../../docs/ticket/gates.md#reviewed-content). Keep the approved snapshot digest across an authorized equivalent checkpoint; verify the delivered bytes independently.
- Commit scoped tracked changes only after the applicable gate and with commit authorization. Light: reviewed GREEN change and closure. Full: start, approved architecture, approved tests/RED, reviewed GREEN implementation, material documentation decision if needed, closure. Skip empty checkpoints; record approval or waiver.
- Keep `.sdlc/orchestrations/` out of commits. Commit ticket status and living docs in their owning repository/branch. Keep planning and code revisions separate; use a companion planning PR when authorized.
- RED-only local commits require repository permission and must not be pushed. If every published commit must be green, retain RED evidence without a failing publication checkpoint and commit tests with the first reviewed GREEN implementation. Never rewrite shared history or force-push.
- Before handoff, verify exact branch revision, approvals, GREEN checks, scoped diff, and outgoing history. `git delivery-check` reports structure and supplied authorization flags; it does not establish approval or publish.
- Push only the agreed branch with push authorization; open/reuse one delivery PR only with PR authorization. Include ticket/intake links, actual verification, remaining issues, and exact revision. Without publication authority, hand off local branch/evidence.
- Report implementation, verification, push, PR, merge, release, and deployment separately. A green build is not a journey replay; `Done` does not claim publication or deployment.
