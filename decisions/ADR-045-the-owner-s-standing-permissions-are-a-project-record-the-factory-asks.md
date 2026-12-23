# ADR-045: The owner's standing permissions are a project record, and the factory asks it before it acts

## Status

Proposed

## Date

2026-12-23

## Context

Two factories, AL and ACS, stopped to ask their owner for things the owner had already allowed: a product decision inside a ticket, the use of the factory's own model logins in a product test, each push, each pull request, each merge and each next increment. The answers existed only as prose (an ADR in AL's vault, a section of `project.md` in ACS). No command reads them, and the shipped skills contradict them: "never merge", "absent means disabled", "obtain the owner's decision before scheduling a new increment".

Authority given during a run has the same gap. A dispatch is immutable, so what the owner allows later has no route to a ticket owner that is already working or is resumed after an upgrade (#147).

Today four places hold a part of the answer and none decides it: the coordinator journal's prose, the dispatch body, `git delivery-check --push-authorized` (which repeats what the caller asserts), and the skills.

One more fact, seen in ACS: a factory's GitHub login has the scopes `gist`, `read:org` and `repo`. GitHub refuses a push from it that changes `.github/workflows/`.

## Decision

### One owner: Permissions, a new Planning aggregate

It holds the owner's choices for a **project** or for one **ticket**, in two places:

- **The project record**, `obsidian-vault/tickets-system/SLUG/standing-permissions.md`, is versioned with the project. It states the permissions the owner granted, the checks a merge needs, and the approval's digest. The installer neither ships nor touches it.
- **The ledger**, append-only, lies in the planning repository's private factory store (`.git/software-factory/v1/permissions/SLUG/`), which every worktree of the clone shares, no branch can change and the write guard already protects. Each event is a `grant` with the native approval it was verified against, a `withdrawal`, or a `declined` offer, for the project or for a ticket.

**A project permission is in force only when the ledger's latest state, the committed record and the record on disk all hold it.** The ledger proves that the owner answered, and a branch switch or an old copy of the file cannot undo a withdrawal. The record lets the project show and review what was granted, and removing a name from it by hand is enough to stop it. A new clone has the record but no ledger: its answer is `ask`, and the owner confirms the same set there with one form. A grant or limit for one ticket is only in the ledger, since it ends with the ticket.

**The permissions:** `decide`, `model-logins`, `commit`, `push`, `pull-request`, `merge`, `next-ticket`; all are suggested. `commit` is not among the owner's points. It is here because closure needs commits (ADR-026), and a missing commit authority is the case of #147. **What stays the owner's** has names too: `new-credentials`, `new-live-service`, `unrecoverable-deletion`, `weaken-gate`, `bypass-protection`. No event or record can hold them.

### How the owner chooses, changes and withdraws

- **Granting goes through the native ask.** `permission request SLUG [--ticket ID] --grant NAME ... [--check NAME ...]` names the complete set that will be in force and returns a form that lists each permission as granted or asked each time. `permission apply --request SHA` verifies the answer with the same `owner_approval` as a retry reset, in the scheduling owner's session. It appends the event, publishes the record and commits that one file, as the form says. A grant for a ticket writes no project file.
- **A request holds for one state of the ledger.** Any later event makes it stale, so an old approval never restores a withdrawn permission. Repeating the request that is the latest event only completes what an interruption left undone: the record, then its commit.
- **Withdrawing needs no form.** `permission withdraw SLUG [--ticket ID] NAME ... --reason TEXT` counts from its event, before the record is rewritten and committed, and even if that fails. Anyone may run it: the owner in a terminal, or an agent the owner told. A mistake only causes a question. For a ticket it is a limit that holds against the project's grant until the owner lifts it with a form. A project withdrawal also ends earlier ticket grants of that name.
- **The first offer.** `schedule acquire` reports `permissions: {state, next}` per project. For `unrecorded` or `unconfirmed` the coordinator offers the form once. `permission decline` notes in the ledger that the owner declined; it writes and commits nothing in the project.
- **The record is committed only on a dedicated planning branch.** `request` refuses on a detached or shared base branch, by the same check as orphan recovery. On a new planning branch that lacks the record, `permission record SLUG` writes and commits it again from the ledger.

### One answer

**`factory permission check ACTION SLUG|RECORD` answers authority:** `{action, answer, scope, reason, next}`, where `answer` is `allowed`, `ask` or `owner`. A `RECORD` adds the ticket's grants and limits; the planning checkout is the one the delivery pins. A standalone run, whose planning checkout is its delivery checkout, gets `ask`. No skill, tool or script reads the record or the ledger.

Later aggregates compose that answer unchanged with facts they own:

| Decision | Owner | What it adds |
|---|---|---|
| May this ticket's branch be pushed, opened as a pull request or merged? | TicketDelivery (`model/publication.py`) | the conditions below |
| May this ticket start? | Schedule | eligibility, as today |
| May a decision be recorded as delegated, and may the ticket close on it? | TicketDelivery | the reviewed ADR |
| May this checkpoint be committed? | `git checkpoint-check` | its scope checks, as today |

**Prose no longer carries authority.** Journals, dispatches and briefs stop listing what is allowed or disabled. A limit the owner sets for a ticket is recorded with `permission withdraw --ticket`. In older records, "disabled" that only says nothing had been granted is not a limit.

### Publishing a ticket

`publish push|pull-request|merge RECORD` decides and acts; `--check` only decides. The pinned ticket owner pushes and opens the pull request, or the coordinator once that owner is closed. Only the coordinator merges. Each command reads the permission again immediately before its effect. A withdrawal stops every request not yet sent; it cannot recall one GitHub already has.

- **Destination.** The dispatch gives the branch and the base, compared without the remote's name. The branch is neither the base nor a shared base. The repository is the delivery checkout's `origin`. A pull request is reused or merged only when its repository, head repository, head branch and base are exactly these; otherwise the command refuses and names the difference.
- **Push.** The exact commit goes to that branch without force. Over every outgoing commit, not only the final diff, the command refuses run records, the permission record, and credentials. A finding names commit, path and kind, never the value.
- **Workflow files.** When outgoing commits change `.github/workflows/`, the command refuses before the push unless the login reports the `workflow` scope. It names the files, the checkout and the branch, and says that the owner pushes the branch with their own login and that the factory's login is not to be widened.
- **Pull request.** The title starts with the ticket ID. The body is the agent's, followed by the generated list of delegated decisions.
- **Merge.** The delivery has an accepted `COMPLETE` handoff, and all of this holds for the pull request's head commit:
  - **Everything the pull request adds was reviewed.** The candidate is the closure's baseline plus the complete reviewed change: the closed revision with its test checkpoint (ADR-026), or the snapshots of the final and documentation decisions. Every path that differs between the baseline and the head must be in it with the same bytes and mode. Below the baseline, whatever is not yet on the base counts as added too. Only this ticket's note, its source intake and the development log are exempt. When the closure cannot name a baseline, the answer is `ask`.
  - **Reviews are approved.** These are the factory's independent gates, which the accepted closure binds. A factory acts on GitHub as its owner and cannot approve its own pull request, so when GitHub requires a review or one requests changes, the owner resolves it there.
  - **Checks are green.** The owner approves with `merge` the names of the checks it needs; the coordinator proposes them from a recent pull request. Each must have succeeded on this commit. Skipped, missing, pending, cancelled or failed is not success. Every other check reported for the commit must have succeeded or been skipped by its workflow; the answer lists those skipped. Every workflow run of the commit is completed, and GitHub reports the pull request as `CLEAN` or `HAS_HOOKS`. `merge` cannot be granted without a check, so a project without CI keeps asking.
  - **Prerequisites are merged.** `prepare-ticket` records the manifest's dependencies in the dispatch, and replacements carry them. Beside them it returns the ticket's own `Dependencies` text as a judgment. A dependency is merged when the pull request of the branch its own ticket dispatch names is merged into the same base. Without such a dispatch, the answer is `ask`.
  - **It changes no workflow file.** Such a change can weaken the checks that judge it, and no program can tell whether it does.

  The command passes the commit (`--match-head-commit`) and the repository's default merge method, never `--admin` or `--auto`, keeps the branch, and reads the pull request again. GitHub binds only the head commit to the request, so a base edited in that instant is found afterwards, not prevented.
- **`ask`** for a missing permission: the coordinator asks with the ticket form. `ask` for a missing fact: the owner merges on GitHub.
- **Interruption.** Each command first observes the remote, so a repeat reports the pushed commit, the pull request or the merge as done. An unconfirmed merge is reported as uncertain and not repeated.

**The pull request comes before `Done`.** When push and pull request are allowed, the ticket owner publishes the final commit and sees its checks green while its gates can still correct it. After `Done` nothing can reopen the ticket, and this ADR adds no such transition. If a check fails then, a failure that is not of the change is run again. For anything that needs new content, `publish merge` names the branch, the commit and the reason, and the owner either merges on GitHub or asks for a corrective ticket that starts from that commit.

**Planning pull requests are merged by the owner.** Nobody reviews them, and a confirmed intake does not confirm every change in the vault. The coordinator pushes and opens them as today, after `permission check` and `git delivery-check`, which now applies the same scan of outgoing commits.

### Starting the next ticket

`prepare-ticket` refuses a new ticket unless `next-ticket` is allowed for it or the coordinator states the owner's choice with `--selected-by-owner TEXT`. The dispatch keeps which of the two it was. The text is an assertion, as today, and is recorded as one. A ticket started under the permission asks it again at its reservation. Recovery and replacement of a started ticket need neither. Priority, process-improvement election, and whether the last result changes the plan stay with the coordinator.

### Decisions the factory takes

- `decision record RECORD --question TEXT --adr PATH [--replaces N]` records a decision as delegated. It needs `decide`; without it the ticket owner asks through `question create`, as today. A later withdrawal does not undo a recorded decision.
- **The reviewers see it.** Every later review dispatch of the ticket lists the decisions in force and their ADRs for the reviewer to judge.
- **Closure refuses a decision** recorded after the final review round was created, or whose ADR is not in the reviewed change, is not `Accepted`, or lacks a context, a decision, an alternative with why it was not chosen, or a negative consequence. Template text does not count. The approval of that final review is what accepts the ADR; this settles only delegated decisions, not #169.
- `closure prepare` binds each ADR's digest and writes the list into the report.

### Using the factory's logins in a product test

The ticket owner asks `permission check model-logins RECORD` before it dispatches a check that uses them. The permission covers only providers the factory's model map already uses, and only the exposure and effects the ticket allows. The shared workflow says how: one isolated client per test, credentials only at run time, and few calls. Holds and acknowledgments (#164) do not change.

### Direct commands and file tools

The existing `beforeToolCall` hook gets two rules that need no permission, because they are never the right route:

- For every lane it refuses a shell command that merges a pull request, force-pushes, or changes branch protection or rulesets. For ticket owners and workers it also refuses `git push` and `gh pr create`. It names `publish`.
- For every lane it refuses a file tool on `standing-permissions.md`.

### Older installations

An update changes nothing in the vault. A project without the record is `unrecorded`: every answer is `ask`, and the coordinator offers the form at its next start. AL's and ACS's prose is not read. Their coordinator proposes that set in the form; once the owner approves, the prose becomes a link to the record. A dispatch from an earlier release names no dependencies, so its merge is the owner's.

## Options not taken

- **Permissions as prose** (what AL and ACS did): nothing can check it.
- **Only the versioned file, with a digest:** a digest shows an edit, not that the owner answered, and restoring an old version undoes a withdrawal. This was the first draft; both reviewers refused it.
- **Only the ledger:** the project would not show what its owner allowed, and another clone would start from nothing.
- **A signature:** lanes of the same user could read its key.
- **An addendum to the resumed dispatch** (#147): it solves one resume, and withdrawing it would need another record.
- **The caller's word for one push or merge** (`--owner-said`): an agent could give itself the answer. The ticket form costs one question and covers the ticket.
- **One form control per permission:** Claude Code's ask carries one question and one approving label (ADR-027).
- **`permission check` answering whether a merge is ready:** Planning would need Delivery's and GitHub's facts, against the dependency order.
- **Deriving the expected checks from the workflow files, or trusting whatever was reported:** triggers and path filters make the first a guess, and the second takes a workflow that never started for a green one.
- **Merging planning pull requests that touch only the project's folder:** that folder holds the permission record, other tickets and the operating boundaries.
- **A way back from `Done`:** a second ticket lifecycle for a rare case. Publishing before `Done` avoids most of it.
- **Refusing every `git push` of the coordinator:** a planning branch would have no route.
- **Widening the GitHub login:** a factory could then change the checks that hold it.

## Decision ownership

Question: may this factory do this now without asking? Evidence: the ledger and the record in the planning checkout. Policy owner: Permissions.

| Consumer | Before | After |
|---|---|---|
| `git delivery-check --push-authorized`, `--pr-authorized` | repeat the caller | removed; the scan of outgoing commits is one function, which `publish` also asks |
| Journal, dispatch and brief prose | the only authority | none |
| `schedule check`, `prepare-ticket`, reservation | judgment text | ask Permissions |
| Skills and guides | restate or contradict | name the command |
| Hook | none | refuses commands that are never right; reads no permission |

`tests/decisions/` feeds one state to `permission check`, `publish --check`, `prepare-ticket`, `git checkpoint-check` and `decision record`, for the coordinator, a ticket owner and a resumed owner, and requires one authority answer: no record; granted; not granted; withdrawn; withdrawn and then an old file restored, an old request applied again, or another branch checked out; granted only on disk, only in the delivery worktree, or only in the file; a ticket limit under a project grant; a ticket grant without a project record; an unreadable record or ledger. Every refusal names its next step.

## Consequences

- The owner answers one form per project and clone, and can change it at any time. A working or resumed ticket owner sees the change at its next command, without a new attempt. #147 is closed only when its live scenario passes.
- An owner who never records permissions answers a form per ticket where they answered in the conversation.
- A branch that must take a newer base after its review has new content, so its merge is the owner's, or it is reviewed again before `Done`.
- Renaming a CI check stops merging until the owner approves the new name.
- **Known limits.** No program can tell that an agent took a decision and did not record it. A lane with GitHub access can still merge by a route the hook does not recognize; only GitHub's branch protection prevents that. A lane that can run a shell could forge the ledger, as any record of the factory. The credential scan knows formats, not every secret. Another clone does not see a withdrawal made in this one.
