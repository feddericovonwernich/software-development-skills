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
factory --root "$PWD" permission check ACTION RECORD
factory --root "$PWD" publish push RECORD
factory --root "$PWD" publish pull-request RECORD --title TITLE --body FILE
factory --root "$PWD" publish merge RECORD
```

Repeat `--scope` and `--artifact` as needed. The `git` commands inspect and check; they perform nothing. Only `publish` pushes, opens or merges for a dispatched ticket, and `--check` makes it say what it would need instead.

## Who allowed it

Whether the owner allows a commit, a push, a pull request or a merge has one answer: `permission check` ([standing permissions](../../../docs/factory-records.md#the-owners-standing-permissions)). Never take it from a dispatch, a brief, a journal, a project note or an earlier answer, and never repeat it as a flag. `checkpoint-check` and `publish` ask it themselves. On `ask` or `owner`, follow its `next`; finish what does not depend on it. A standalone run has no standing permissions: ask its user for each of them.

## Prepare and version intake

- Identify planning and implementation repositories, agreed bases, ticket scope, and branch/CI rules. Record each repository's base and work branch; keep planning and service revisions distinct in multi-repo work.
- Use a dedicated branch per ticket or coherent group. Reuse only when scope/base match; use a separate worktree for parallel work or unrelated changes. Preserve staged, unstaged, and untracked work; never stash, reset, or overwrite it to prepare. Resume recorded checkouts.
- Each permission stands alone: `pull-request` does not allow `push`. Never merge with Git or `gh`, enable auto-merge, or update a shared base directly; `publish merge` is the only merge, and the coordinator runs it.
- Follow the ticket constitution's single-allocator rule. Commit confirmed intake, derived tickets/epics, and number updates together in the planning repository when `commit` is allowed. Otherwise leave them uncommitted and do not start delivery from them.

| Intake | Required handoff |
|---|---|
| One ticket, same repo, no independent planning approval | Intake is the first delivery-branch commit; include it in the delivery PR. `publish merge` accepts there only the ticket's own source intake, with the text it is pinned to; put a change to any other intake on the planning branch. |
| Separate planning repo, multiple tickets, or independent approval | Use a planning-only branch/PR. Before implementation, verify it merged and approved artifacts match the agreed planning base. Squash/rebase may replace commit ancestry. |

The coordinator pushes the planning branch and opens its pull request with Git after `permission check` and `git delivery-check`. With the project's `merge` permission, `publish merge SLUG` merges it once every approved check is green, if it carries only this project's planning content and the owner [confirmed the text](../../../docs/factory-records.md#the-confirmed-intake) of every intake it leaves `Confirmed`. The owner merges one that changes the permission record, the operating boundaries, the vault's policies or templates, or anything outside the project's planning folders; keep such a change in a pull request of its own.

Tickets and links can be added to a confirmed intake at any time. A change to its scope needs the owner's confirmation, and a ticket already pinned to the earlier text is then the owner's to merge.

Reuse versioned intake. Missing planning prerequisites mean report the gap and leave unstarted tickets unchanged.

## Checkpoints and handoff

- For uncommitted reviews bind scoped snapshots, including additions and deletions, per [reviewed content](../../../docs/ticket/gates.md#reviewed-content). Keep the approved snapshot digest across an authorized equivalent checkpoint; verify the delivered bytes independently.
- Commit scoped tracked changes only after the applicable gate and while `commit` is allowed. Light: reviewed GREEN change and closure. Full: start, approved architecture, approved tests/RED, reviewed GREEN implementation, material documentation decision if needed, closure. Skip empty checkpoints; record approval or waiver.
- Keep `.sdlc/orchestrations/` out of commits. Commit ticket status and living docs in their owning repository/branch. Keep planning and code revisions separate; use a companion planning PR when its permissions allow it.
- RED-only local commits require repository permission and must not be pushed. If every published commit must be green, retain RED evidence without a failing publication checkpoint and commit tests with the first reviewed GREEN implementation. Never rewrite shared history or force-push.
- Before handoff, verify exact branch revision, approvals, GREEN checks, scoped diff, and outgoing history. `git delivery-check` reports structure; it does not establish approval or publish.
- For a dispatched ticket use `publish push` and `publish pull-request`: they ask the permission, scan every outgoing commit and reuse one delivery PR, whose list of delegated decisions a repeat brings up to date. Its body includes ticket/intake links, actual verification, remaining issues, and exact revision; the delegated decisions are added to it. Without the permission, hand off local branch/evidence.
- When `commit`, `push` and `pull-request` are allowed, publish the reviewed content before `Done` and look at its checks (`publish pull-request RECORD --check`), while the gates can still correct a failure. A CI failure of the change is a failed verification. Missing permission, no CI, a check that never starts or an unavailable GitHub does not hold `Done`.
- The factory never pushes a commit that changes `.github/workflows/`: its GitHub login may not, and is not to be widened. `publish push` says so before it pushes, and the owner pushes that branch with their own login.
- The coordinator merges with `publish merge RECORD` after the accepted handoff. It merges only the reviewed change, with every approved check green and the prerequisites merged; otherwise `next` says what is missing or that the owner merges on GitHub. On `merge_uncertain`, look at its state with `--check` before anything else.
- Report implementation, verification, push, PR, merge, release, and deployment separately. A green build is not a journey replay; `Done` does not claim publication or deployment.
