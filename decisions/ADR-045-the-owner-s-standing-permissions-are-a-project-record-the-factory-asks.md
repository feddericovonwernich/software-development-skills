# ADR-045: The owner's standing permissions are a project record, and the factory asks it before it acts

## Status

Proposed

## Date

2026-12-23

## Context

Two factories, AL and ACS, stopped to ask their owner for things the owner had already allowed: a product decision inside a ticket, the use of the factory's own model logins in a product test, each push, each pull request, each merge and each next increment. The answers existed only as prose (an ADR in AL's vault, a section of `project.md` in ACS), which no command reads and which the shipped skills contradict: "never merge", "absent means disabled", "obtain the owner's decision before scheduling a new increment".

Authority given during a run has the same gap. A dispatch is immutable, so what the owner allows later has no route to a ticket owner that is already working or is resumed after an upgrade (#147).

Today four places hold a part of the answer, and none decides it: the coordinator journal's prose, the dispatch body, `git delivery-check --push-authorized` (which only repeats what the caller asserts), and the skills.

One more fact, seen in ACS: a factory's GitHub login has the scopes `gist`, `read:org` and `repo`. GitHub refuses a push or a merge from it that changes `.github/workflows/`.

## Decision

### The record

- **A new Planning aggregate, Permissions, owns one record per project:** `obsidian-vault/tickets-system/SLUG/standing-permissions.md`, beside `project.md`. It is versioned with the project. The installer neither ships nor touches it.
- **It holds only what the owner chose:** `approved` (the permissions of the last approved form), the approval (request digest, nonce, native call and result digest; never the transcript's path), and `withdrawn` (name, time, reason). A permission is in force when it is approved and not withdrawn. The request digest is recomputed from `approved`, so adding a name by hand makes the record invalid.
- **The permissions:** `decide`, `model-logins`, `commit`, `push`, `pull-request`, `merge`, `next-ticket`. All are suggested. `commit` is not in the owner's list of six points; it is here because closure needs commits (ADR-026) and #147 is exactly a missing commit authority.
- **What stays the owner's has names too:** `new-credentials`, `new-live-service`, `unrecoverable-deletion`, `weaken-gate`, `bypass-protection`. No record can hold them; one that does is invalid.
- **What counts is the planning checkout's record:** a permission must be in force both in the committed record (`HEAD`) and in the file on disk. So a grant counts once it is committed, and a withdrawal counts at once. A ticket's commands read it through the planning root its delivery pins, never the copy in the delivery worktree, which a ticket's own branch could change.

### Who changes it

- **Only the owner widens it, through the native ask.** `permission request SLUG --grant NAME ...` names the complete set that will be in force and returns a form that lists every permission as granted or asked each time. `permission apply --request SHA` verifies the answer with the same `owner_approval` as a retry reset, in the scheduling owner's session, publishes the record and commits that one file; the form says so. To choose another set, the coordinator prepares another form.
- **Narrowing needs no form.** `permission withdraw SLUG NAME ... --reason TEXT` takes effect at once, during a run too, and commits the file. An agent that withdraws by mistake only causes a question. The owner can also delete the file or remove names by hand.
- **The first offer.** `schedule acquire`, which every coordinator runs before it schedules, reports `permissions: {state, next}` for each project. For `unrecorded` the coordinator offers the form once. When the owner declines, `permission withdraw SLUG --all` records that nothing is granted, so it is not offered again.

### Who answers

**Authority has one answer: `factory permission check ACTION SLUG|RECORD`** returns `{action, answer, reason, next}`. `answer` is `allowed`, `ask` (no record, not granted, withdrawn, uncommitted, invalid or unreadable; the reason says which) or `owner` (never delegated). An unknown action is a usage error. No skill, tool or script reads the record.

Each later aggregate composes that answer with facts it owns, and never re-derives it:

| Decision | Owner | Adds to the permission |
|---|---|---|
| May this be pushed, opened as a pull request, or merged? | TicketDelivery (`model/publication.py`) | the facts below |
| May this ticket start now? | Schedule | Ready, dependencies, slots, as today. `schedule check` returns `authority`. Without the permission it does not refuse: it asks for the judgment that the owner chose this ticket, as today |
| May this decision be recorded as delegated, and may the ticket close on it? | TicketDelivery | the linked ADR |

### Publishing

`publish push|pull-request|merge RECORD` decides and acts; `--check` only decides. `publish … --planning SLUG` does the same for the planning branch.

- **Push:** the checked-out branch is the one the ticket's dispatch names (for planning, any branch that is not a shared base), and it is not the base. The command pushes the exact commit to that branch without force, so Git refuses a push that is not a fast-forward. Over every outgoing commit, not only the final diff, it refuses run records and credentials. A finding names the commit, path and kind, never the value.
- **Workflow files:** when outgoing commits change `.github/workflows/`, the remote is GitHub over HTTPS and the login's scopes lack `workflow`, the command refuses before it pushes. It names the files, says that GitHub would refuse this login and that the owner pushes the branch with their own login, and says not to widen the factory's. When GitHub does not report scopes, it says that it cannot tell.
- **Pull request:** the pushed commit is the branch's head on the remote. An open pull request of the branch is reused. The title starts with the ticket ID; the body is the agent's, followed by the generated list of delegated decisions.
- **Merge:** only the coordinator merges, and only a delivery whose `COMPLETE` handoff it accepted. All of these hold for one commit, the pull request's head:
  - **It is the reviewed content.** Compared with the revision or snapshot the closure binds, it changes nothing but the project's own ticket records and the development log. A branch updated with a newer base is new content, so it needs a renewed review.
  - **Checks are green.** At least one check succeeded; every check run and status reported for the commit succeeded, or was skipped or neutral by its workflow's own condition; every workflow run of the commit is completed; and GitHub reports the pull request as mergeable (`CLEAN` or `HAS_HOOKS`), which is where a required check that never reported shows. Pending, cancelled, failed or stale is not green. No checks at all means ask.
  - **No human review is missing or requests changes** on GitHub.
  - **Prerequisites are merged.** `prepare-ticket` records the manifest's dependencies in the dispatch. For each, a pull request that names the ticket is merged into the same base and none is open. A dispatch without that field, or a dependency with no such pull request, means ask.
  - **It changes no workflow file.** Such a change can weaken the checks it is judged by, and no program can tell whether it does, so the owner merges it.

  The command gives GitHub the commit (`--match-head-commit`), never `--admin` or `--auto`, uses the repository's default merge method, keeps the branch, and reads the pull request again. If GitHub does not confirm the merge, it reports the uncertain state and does not repeat it.
- **A planning pull request** has no factory review: the owner confirmed its intake. It may be merged under the same permission only if it changes nothing outside `obsidian-vault/tickets-system/SLUG/`. The vault's shared policies are gates, so a change to them is the owner's.
- **Without the permission** the commands return `ask`. After the owner answers in the conversation, as today, `--owner-said TEXT` lets `push` and `pull-request` go on once; the text is retained with the run. It is the caller's assertion, like `ticket transition --authorize --reason`. `merge` does not accept it: today the factory never merges, so merging needs the record.
- **Interruption:** each command first observes the remote, so a repeat after a lost answer finds the pushed commit, the open pull request or the merge, and reports it as done.

### Decisions the factory takes

- `decision record RECORD --question TEXT --adr PATH` records a decision as delegated. It needs `decide`; without it, the ticket owner asks through `question create`, as today.
- Closure refuses a delegated decision unless its ADR is committed in the final commit (or in the planning checkout, when the project keeps its docs there), is `Accepted`, and has a context, a decision, at least one alternative with why it was not chosen, and a negative consequence, none of them template text.
- `closure prepare` binds each ADR's digest in the manifest and writes the list into the report. A later withdrawal does not undo a decision already recorded.
- Whether the question is inside the ticket, which option is best and whether the trade-off is well explained stay with the orchestrator and the reviewers, who see the ADR as part of the reviewed content.

### Direct commands in a lane

The existing `beforeToolCall` hook refuses, for every lane, a shell command that merges a pull request (`gh pr merge`, or `gh api` on a merge endpoint), force-pushes, or changes branch protection or rulesets, and names `publish`. A worker's `git push` and `gh pr create` are refused too. The hook applies no permission rule: these commands are never the right route, whatever the record says.

### Older installations

An update changes nothing in the vault. A project without the record is `unrecorded`: every answer is `ask`, and the coordinator offers the form at its next start. AL's and ACS's prose is not read. Their coordinator can propose that set in the form; after the owner approves, the prose is replaced by a link to the record.

## Options not taken

- **Permissions as prose in `project.md` or a project ADR** (what AL and ACS did): nothing can check it, and each agent reads it its own way.
- **A ticket-level `ticket authorize`, or an addendum to the resumed dispatch** (#147): each solves one ticket. The owner would still repeat the answer, and withdrawing it would need another record.
- **A file in the factory's private state:** agents could not commit it on a ticket branch, but it would not travel with the project or show in its history.
- **A digest only, or a signature, as proof of the approval:** the transcript stays on one machine, so another clone cannot check it. A signature needs a key that lanes of the same user could read. The digest detects an edited grant, not a forged record.
- **One form control per permission:** Claude Code's ask carries one question and one approving label (ADR-027). A complete set per form keeps one verification for both harnesses.
- **Asking the owner again to withdraw:** it delays the one change that must be immediate.
- **`permission check` answering whether a merge is ready:** Planning would then need Delivery's and GitHub's facts, against the dependency order. It answers authority; `publish --check` answers the whole question and carries that answer unchanged.
- **Trusting `gh pr checks` or auto-merge alone:** a workflow whose later jobs have not started looks green for a moment, and auto-merge acts after the permission may have been withdrawn.
- **Refusing every direct `git push`:** a repository or branch that `publish` does not cover would have no supported route.
- **Widening the GitHub login with `workflow`:** it would let a factory change the checks that hold it.

## Decision ownership

Question: may this factory do this now, without asking the owner? Evidence: the project's record in the planning checkout. Owner: Permissions, in Planning.

| Consumer | Before | After |
|---|---|---|
| `git delivery-check` flags `--push-authorized`, `--pr-authorized` | echo the caller | removed; the command keeps its scope and history checks, and shares `outgoing_violations` with `publish` |
| Journal and dispatch prose | the only authority | an explicit limit the owner set for a ticket still binds; silence is no longer a refusal, because the answer is asked when it is needed |
| Skills and guides | restate or contradict | name the command |
| Hook | none | refuses commands that are never right; reads no permission |

Equivalent inputs: the same record must give the same authority answer to `permission check`, `publish --check`, `schedule check` and `decision record`, for the coordinator and for a ticket owner in its worktree. `tests/decisions/` compares them for: no record, granted, not granted, withdrawn on disk only, granted on disk only, edited, unreadable, and a different copy in the delivery worktree. Every refusal names its next step.

## Consequences

- The owner answers one form per project, and can change it at any time. A resumed or working ticket owner sees the change at its next command, so #147's missing route exists without a new attempt.
- Merging after the base moved still trusts CI on the pull request's commit, unless branch protection requires an up-to-date branch. With two tickets in parallel, such a rule makes the second need a renewed review.
- Another clone of the project learns of a withdrawal only when the commit reaches it.
- **Known limits.** No program can tell that an agent took a decision and did not record it. A lane with GitHub access can still merge by a route the hook does not recognize; only GitHub's branch protection prevents that. A lane that can write files could forge the record: the write guard, the digest and the history make it visible, not impossible. The credential scan knows formats, not every secret. `--owner-said` is an assertion.
