# ADR-045: The owner's standing permissions are a project record, and the factory asks it before it acts

## Status

Accepted

Amended by [ADR-046](ADR-046-the-owner-confirms-an-intake-once-and-the-factory-keeps-the-exact-text.md): the owner's confirmation of an intake is bound to its exact text, so starting a ticket and merging ask that confirmation instead of comparing the note with the planning base.

Amended by [ADR-052](ADR-052-what-a-ticket-leaves-open-gets-a-last-look-and-becomes-issues.md): an eighth permission, `file-issues`, lets the factory file what the reviews of a closed ticket left open. Its grant also keeps the repository and whether it was public, and the answer is `ask` for another repository or one that has become public. It covers nothing the owner decides about, and nothing else on GitHub: no comments, edits, labels or closing.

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

- **The project record**, `obsidian-vault/tickets-system/SLUG/standing-permissions.md`, is versioned with the project. It states the permissions the owner granted, the checks a merge needs, and the digest of the approval. The installer neither ships nor touches it.
- **The ledger**, append-only, lies in the planning repository's private factory store (`.git/software-factory/v1/permissions/SLUG/`), which every worktree of the clone shares, no branch can change and the write guard already protects. Each event is a `grant` with the native approval it was verified against, a `withdrawal` or a `declined` offer.

**The ledger decides, with its parameters; the record can only narrow it.** A project permission is in force when the ledger's current state holds it, and both the committed record and the record on disk carry that same approval and name it. The checks a merge needs come from the ledger: when the project and the ticket both grant `merge`, all the checks of both, so that neither weakens the other. So a branch switch or an old copy of the file restores nothing, and an earlier approval with fewer checks does not count. A name removed from the file by hand stops counting. A new clone has the record but no ledger: its answer is `ask`, and the owner confirms the same set there with one form. What the owner decides for one ticket is only in the ledger.

**The permissions:** `decide`, `model-logins`, `commit`, `push`, `pull-request`, `merge`, `next-ticket`; all are suggested. `commit` is not among the owner's points. It is here because closure needs commits (ADR-026), and a missing commit authority is the case of #147. **What stays the owner's** has names too: `new-credentials`, `new-live-service`, `unrecoverable-deletion`, `weaken-gate`, `bypass-protection`. No event or record can hold them.

### How the owner chooses, changes and withdraws

| Event | For the project | For a ticket |
|---|---|---|
| `grant`, project | becomes exactly the approved set and checks | limits stay; earlier grants of names not in the set end |
| `withdrawal`, project | the names end | earlier grants of those names end |
| `grant`, ticket | unchanged | the named permissions are allowed for it, in this factory run; limits on those names are lifted, others stay; its checks for `merge` add to the project's |
| `withdrawal`, ticket | unchanged | its grant ends, and a limit holds against the project's grant |

- **Granting goes through the native ask.** `permission request SLUG [--ticket ID ...] --grant NAME ... [--check SOURCE/NAME ...]` returns a form that shows the result for the project, or for each ticket: what is allowed, what is asked, which limits stay or are lifted, and the checks. One form can cover several tickets. `permission apply --request SHA` verifies the answer with the same `owner_approval` as a retry reset, in the scheduling owner's session, and appends the event. For the project it also publishes the record and commits that one file, as the form says. The message-only customer channel admits this form as it admits the retry form.
- **A request holds for one state of the ledger.** Any later event makes it stale, so an old approval never restores a withdrawn permission.
- **Withdrawing needs no form.** `permission withdraw SLUG [--ticket ID] NAME ... --reason TEXT` counts from its event, before the record is rewritten and committed, and even if that fails. Anyone may run it: the owner in a terminal, or an agent the owner told. A mistake only causes a question.
- **The record is never written over an edit.** Each event keeps the record it expects to find and the one it leaves. A repeated `apply`, or `permission record SLUG` on a planning branch that lacks the record, writes only over the expected text, or where that branch never had the file. After any other edit or a deletion it refuses, and names `withdraw`, which makes the owner's edit last, or a new form.
- **The first offer.** `schedule acquire` reports `permissions: {state, next}` per project. For `unrecorded` or `unconfirmed` the coordinator offers the form once. `permission decline` notes in the ledger that the owner declined; it writes nothing in the project.
- **The record is committed only on a dedicated planning branch**, by the same check as orphan recovery.

### One answer

**`factory permission check ACTION SLUG [--ticket ID]`, or `ACTION RECORD` once the delivery is pinned, answers authority:** `{action, answer, scope, reason, next}`, where `answer` is `allowed`, `ask` or `owner`; for `merge` also the checks, and for `next-ticket` the intake it judged (`id` and `sha256`), which the launch compares with the one its dispatch names. Both forms resolve to the same project and ticket in the planning checkout. The first is the coordinator's: a ticket's lane works in a delivery checkout, whose copy of the record is not the project's, so there the command refuses the slug and asks for the delivery record. No skill, tool or script reads the record or the ledger.

Later aggregates compose that answer unchanged with facts they own:

| Decision | Owner | What it adds |
|---|---|---|
| May this ticket's branch be pushed, opened as a pull request or merged? | TicketDelivery (`model/publication.py`) | the conditions below |
| May this ticket start? | Schedule | eligibility, as today |
| May a decision be recorded as delegated, and may the ticket close on it? | TicketDelivery | the reviewed ADR |
| May this checkpoint be committed? | `git checkpoint-check` | its scope checks, as today; without the permission it returns a judgment |

**`ask` always has someone to answer it:**

- **For a ticket of a factory:** the coordinator asks with the ticket form. A ticket owner asks the coordinator with `question create`, as today.
- **For pushing the planning branch and opening its pull request,** which belong to no ticket: the owner's word in the conversation, for that branch and target, as today. Merging it needs the project's `merge`; without it, the owner grants it with the form or merges on GitHub.
- **For a standalone run,** which has no coordinator: the user in that conversation is the owner. The agent then uses Git, as today. The standing record does not apply to it.

**Prose no longer carries authority.** Journals, dispatches and briefs stop listing what is allowed or disabled. A limit the owner sets for a ticket is recorded with `permission withdraw --ticket`. In older records, "disabled" that only says nothing had been granted is not a limit.

### Publishing a ticket

`publish push|pull-request|merge RECORD` decides and acts; `--check` only decides. The pinned ticket owner pushes and opens the pull request, or the coordinator once that owner is closed. Only the coordinator merges. Each command asks the permission again immediately before its effect and holds the ledger while the request leaves, so a withdrawal counts before the request or waits for it (another command waits 20 seconds and then says that it is `busy`); it cannot recall one GitHub already has. A merge also refuses when the owner named other checks while it ran. A dispatch whose base names no branch can be pushed; its pull request and merge are the owner's.

- **Destination.** The dispatch gives the branch and the base, compared without the remote's name. The branch is neither the base nor a shared base. The repository is the delivery checkout's `origin`. A pull request is reused or merged only when its repository, head repository, head branch and base are exactly these; otherwise the command refuses and names the difference.
- **Push.** The exact commit goes to that branch without force. Over every outgoing commit, not only the final diff, the command refuses run records and credentials, and any version of the permission record that is neither one the ledger published nor one that only removes names from it. That a version may be pushed does not mean that the factory may merge it. A finding names commit, path and kind, never the value.
- **Workflow files.** The factory never pushes commits that change `.github/workflows/`: its login lacks the `workflow` scope. The command refuses before the push. It names the files, the checkout and the branch, and says that the owner pushes the branch with their own login and that the factory's login is not to be widened.
- **Pull request.** The title starts with the ticket ID. The body is the agent's, followed by the generated list of delegated decisions between two markers. A repeat puts the current list there when a decision was taken, replaced or withdrawn since, and leaves the rest of the text as people left it, read again just before. When the markers are damaged it changes nothing and says so. The remote branch must be at the checkout's commit. `--check` also reports the state of the checks on it.
- **Merge.** The current factory run accepted a `COMPLETE` handoff of this same delivery record, and all of this holds for the pull request's head commit:
  - **The pull request is the reviewed change, whole and alone.** TicketDelivery derives one publication candidate from the decisions the closure verified, with the functions closure uses, so ADR-026 keeps one reading. A closure that binds a commit gives that commit's tree, plus the documentation snapshot if there is one. A closure that binds a snapshot gives the baseline plus the snapshot, the approved tests and the documentation snapshot. Outside the exempt paths, the head must equal the candidate in both directions: nothing added, and nothing reviewed missing, deletions and modes included. What the commits below the baseline still change on the base may be only exempt content, also in a path that the reviewed change touches: its reviewers saw only what came after the baseline. Exempt are only this ticket's note at its authorized version (the one the brief pinned, or the one closure left) and the counters in `project.md`, by the reading described below for planning pull requests, compared with the merge base. When the authorized version cannot be established, the answer is `ask`. What is already on the base with the same bytes is no difference and needs no exemption, whichever commit brought it. Two contents are the owner's on this route as on the planning one: a changed permission record, and an intake that the change makes or leaves `Confirmed`. The development log is part of the reviewed change. Any other combination, a missing baseline, or two decisions that give one path different states, means `ask`.
  - **Reviews are approved.** These are the factory's independent gates, which the accepted closure binds. A factory acts on GitHub as its owner and cannot approve its own pull request, so when GitHub requires a review or one requests changes, the owner resolves it there.
  - **Checks are green.** With `merge` the owner approves the checks it needs, each by its source and name (`CI/test` for a workflow's job, `app:SLUG/NAME`, `status:/CONTEXT`), written so that two different checks never share one, except those of two workflows that carry the same name; the coordinator proposes them from a recent pull request. Every result of that check on this commit must be success, counting the latest attempt of one that was run again. Skipped, missing, pending, cancelled or failed is not. Any other check on the commit must have succeeded, or have been skipped by its workflow's own condition; the form says so, and the answer lists those skipped. Every workflow run of the commit is completed, and GitHub reports the pull request as `CLEAN` or `HAS_HOOKS`. `merge` cannot be granted without a check, so a project without CI keeps asking.
  - **Prerequisites are merged.** `prepare-ticket` records the manifest's dependencies in the dispatch, beside the ticket's own `Dependencies` text, which it returns as a judgment. Each replacement's dispatch names those of its own manifest, and a merge needs the ones of every dispatch of the ticket. A dependency is merged when a pull request of the branch its own dispatch names is merged into the same base, and that pull request's head is the publication candidate of the dependency's accepted closure, by the same comparison. A matching branch, or a head that only descends from the closed commit, is not enough. Without that evidence the answer is `ask`.
  - **It changes no workflow file.** Such a change can weaken the checks that judge it, and no program can tell whether it does.

  The command sends the merge request with the commit and the repository's default merge method through GitHub's API, never `--admin` or `--auto` (`gh pr merge` turns on auto-merge by itself where a branch has a merge queue), keeps the branch, and reads the pull request again. GitHub binds only the head commit to the request, so a base edited in that instant is found afterwards, not prevented.
- **A missing fact,** as opposed to a missing permission, is not something the owner can grant: `next` says that the owner merges on GitHub. This also holds for a delivery that another factory run accepted.
- **Interruption.** Each command first observes the remote, so a repeat reports the pushed commit, the pull request or the merge as done. A merge is refused only when GitHub itself answers so; a lost connection or a server error is `merge_uncertain`. No record of the attempt is kept, because GitHub's own state is the better one: the request names the reviewed commit, GitHub merges a pull request once, and a repeat first reads that state and passes every check again. So a repeat can only do what the first attempt was allowed to do.

**The pull request comes before `Done` when it can.** After `Done` nothing can reopen the ticket, and this ADR adds no such transition. So the development-log entry is always part of the final reviewed candidate, whether that is a commit or a snapshot. When commit, push and pull request are allowed, the ticket owner publishes a commit that holds exactly that content and looks at its checks while its gates can still correct it.

- A failure of the change is a failed verification: it is corrected and reviewed again before `Done`.
- No permission, no CI, a check that does not start or an unavailable GitHub does not hold `Done`. The ticket closes on its own evidence, as today, publication is reported apart, and only the merge waits.
- After `Done`, a failure that is not of the change is run again. For anything that needs new content, `publish merge` names the branch, the commit and the reason, and the owner merges on GitHub or asks for a corrective ticket that starts from that commit.

### Merging a planning pull request

The coordinator pushes and opens the pull request of the project's planning branch with Git, as today, after `permission check` and `git delivery-check`, which now applies the same scan of outgoing commits, workflow files included. With the project's `merge` permission it may also merge it: `publish merge SLUG` decides and acts, and `--check` only decides. The rules for the destination, the checks, the merge request itself and an interruption are those of a ticket. No review is asked for. Instead all of this holds:

- **It is this run's planning branch, up to date.** The coordinator that owns the schedule runs the command in the run's planning checkout, which is on its dedicated branch. A branch that any ticket dispatch of the project names is a delivery branch and uses the ticket route. The head is that checkout's commit, whose content is what is judged; uncommitted changes are reported and not counted. The base is the repository's default branch, and its current tip is an ancestor of the head. So the head is exactly what the base will hold, and the checks and the validation judge that. The base is read again just before the request. When it has moved, `next` says to merge it into the planning branch and push again.
- **It changes only planning content of this project**, in the difference with that base tip and in every outgoing commit, so that nothing else enters the history even if it was restored later. A merge commit counts for what it adds beyond its parents, and the exact commits that an already merged pull request of this same branch and repository carried into this same base no longer count, so a squashed one does not return. A pull request into another branch proves nothing here. Planning content is Markdown in regular, non-executable files: notes in `tickets-system/SLUG/tickets`, `epics` and the project's intake folder, and the living documents, ADRs included, in `docs/SLUG/`. A file that a harness loads as instructions (`AGENTS.md`, `CLAUDE.md`), one in a hidden folder, and any other type of file are the owner's: a `conftest.py` under `docs/` runs in CI.
- **It neither makes nor leaves an intake `Confirmed`, in whatever folder it lies, and removes no note.** A changed intake that says `Confirmed` waits for the owner until the owner's confirmation is bound to its exact text, which is the next decision record (see below). Removing or renaming a note can break the ones that link to it.
- **`project.md` may change only in the allocator's counters.** Planning compares both versions as data: both are valid projects, every other field is equal in value and type, comments included, the body is the same text, the counter schema and its keys are the same, and no counter goes down. This one function, `counters_only`, also serves the ticket branches above.
- **The vault's own validation passes on it.** Every changed intake, epic and ticket can be read and has an ID that no other note has. A changed ticket that is `Ready`, `In Progress` or `Blocked` passes `ticket validate`, with the options its state needs; that elects and starts nothing. The changed documents pass `docs validate`.

**Still the owner's:** any change to the permission record (so the first planning pull request after a grant is merged by the owner), to the rest of `project.md` (the operating boundaries and the lifecycle stage are there), to the vault's policies and templates, to another project, to anything else outside those folders, and to `.github/workflows/`. One such path makes the whole pull request the owner's; `next` names it, so that the coordinator can propose the rest apart.

**The confirmation of an intake gets its own decision record and pull request after this one.** The owner decided that they confirm an intake once, through the native ask, and that the confirmation is kept with the digest of the exact text, out of reach of an edit of the note. That decision belongs to the Intake aggregate, not to Permissions: it says what the owner wants built, not what the factory may do. Until it exists, three rules keep an intake that the owner never saw from being built:

- A pull request that makes or leaves an intake `Confirmed`, or changes one that is `Confirmed` on the base, stays at `ask`, on both routes.
- **A ticket starts from an intake the owner has seen.** The project's `next-ticket` counts only when the ticket's source intake is on the default branch of the planning repository with the same bytes as in the planning checkout. Otherwise the answer is `ask`, and the ticket form is the route: it names the intake and the digest of its text, and the grant holds only for that text: once the text changes, only the project's own `next-ticket` can cover the new one. The dispatch names the intake and the digest of the text the ticket starts from, the first reservation refuses if that text changed since, and every replacement's dispatch carries it over. Recovery and replacement of a started ticket do not ask.
- **A ticket merges when the intake it was built from is the one on the base, and reached it through the owner:** every dispatch of the ticket names the same intake and digest, and both the planning checkout and the default branch of the planning repository, read from the remote, still hold that text. When the base lacks it, `next` names the pull request that carries the intake, or says to open it, and the owner merges that first. When the intake changed after the ticket started, the delivery does not cover the new text and the owner decides on GitHub. So does the owner for a ticket whose dispatch, from an earlier release, names no intake.

An owner who confirmed an intake in the conversation merges its pull request once, as today, and the tickets drawn from it afterwards do not wait.

**Nobody reviews these pull requests independently.** What they contain is checked only by the vault's validation and by CI, and neither can tell whether an intake says what the owner said, or whether a ticket asks for the right thing. The owner accepts that because planning content is text that runs nothing, Git keeps every version, and what is built from it still passes the independent reviews and the gates of its ticket. What is merged this way grants no permission: an ADR, an intake or a ticket that says the factory may do something is no answer to `permission check`, because only the ledger is. A new live target or exposure that a note names is `new-live-service`, which stays the owner's.

**Tickets' acceptance criteria are written by the factory from the intake,** and a planning pull request can change them. That is a limit of this decision. The plan and final reviewers of a ticket therefore compare its criteria with its confirmed intake, and a criterion that asks for less than the intake is a finding. The final review is the one that closure binds: `final/ticket` on light, `code/ticket` or `code/cumulative` on full, and `final/ticket` for a checklist on either. The plan's is `tests/plan` when the delivery is staged and `tests/ticket` when it is not. `round create` refuses those reviews unless the intake text that the ticket's dispatch names is among the requirements. It cannot tell whether the reviewers compared them well. A ticket dispatched before dispatches named an intake keeps the reviews it has. A merged planning pull request is also no longer proof that a person approved it: a project that requires an independent planning approval asks for a review on GitHub, which this command does not bypass.

### Starting the next ticket

`prepare-ticket` refuses a new ticket unless `next-ticket` is allowed for it, by the project's grant or by one for that ticket, with the intake rule above. When the owner chooses tickets in the conversation, the coordinator confirms them with one form, which can include what those tickets may do. So a word in the conversation no longer starts a ticket. The first reservation first compares the intake with the text the dispatch names, and then asks again and holds the ledger until the launch is reserved, so a withdrawal in between stops the launch and a new grant lets the same dispatch go on. It compares the intake once more after the answer, which is about the text it read. A prepared dispatch is an original that the journal may already pin, so it is not rewritten for a changed intake: the intake gets its text back, and the change is a later ticket. Recovery and replacement of a started ticket do not ask. Priority, process-improvement election, and whether the last result changes the plan stay with the coordinator.

### Decisions the factory takes

- `decision record RECORD --question TEXT --adr PATH [--replaces N]` records a decision as delegated, and `decision withdraw RECORD N --reason TEXT` drops one that no longer applies. It needs `decide`, held in the same way until the decision is written; without it the ticket owner asks through `question create`, as today. A later withdrawal does not undo a recorded decision.
- **The reviewers judge it.** The ADR is part of the reviewed change. `decision record` and `round create` refuse an ADR that closure would refuse, and `round create` refuses review inputs that omit the ADR of a decision in force, so the fresh reviewer's packet holds it too, and each review dispatch lists the decisions.
- **Closure refuses a decision** recorded, replaced or withdrawn after the final review round was created, or whose ADR is not in the reviewed change, is not `Accepted`, or lacks a context, a decision, a named alternative, why it was not chosen, or a negative consequence. Template text does not count. The author writes `Accepted`; it counts only from the approval of that review, so the reviewed bytes never change. This settles only delegated decisions, not #169.
- `closure prepare` binds each ADR's digest and writes the list into the report.

### Using the factory's logins in a product test

The ticket owner asks `permission check model-logins RECORD` before it dispatches a check that uses them, and whoever starts the model call asks again at that moment. The permission covers only providers the factory's model map already uses, and only the exposure and effects the ticket allows. The shared workflow says how: one isolated client per test, credentials only at run time, and few calls. Holds and acknowledgments (#164) do not change.

### Direct commands and file tools

The existing `beforeToolCall` hook gets two rules that need no permission, because they are never the right route:

- For every lane it refuses the usual shell forms of merging a pull request, force-pushing, and changing branch protection or rulesets, and names `publish merge` or the owner. For a dispatched ticket owner it also refuses `git push` and `gh pr create`, and names `publish`. A worker never publishes, in a factory or in a standalone run, and is told to leave that to the ticket owner. The owner of a standalone run uses Git, as its user says. The rule reads the command and not what a program does, so it guides and does not contain.
- For every lane it refuses a file tool on `standing-permissions.md`.

### Older installations

An update changes nothing in the vault. A project without the record is `unrecorded`: unless the ticket has a grant of its own, every answer is `ask` (or `owner`), and the coordinator offers the form at its next start. AL's and ACS's prose is not read. Their coordinator proposes that set in the form; once the owner approves, the prose becomes a link to the record. A dispatch from an earlier release names no dependencies, so its merge is the owner's.

## Options not taken

- **Permissions as prose** (what AL and ACS did): nothing can check it.
- **Only the versioned file, with a digest:** a digest shows an edit, not that the owner answered, and restoring an old version undoes a withdrawal. This was the first draft.
- **Only the ledger:** the project would not show what its owner allowed, and another clone would start from nothing.
- **A signature:** lanes of the same user could read its key.
- **An addendum to the resumed dispatch** (#147): it solves one resume, and withdrawing it would need another record.
- **The caller's word for one push, merge or ticket** (`--owner-said`, `--selected-by-owner`): an agent could give itself the answer. The ticket form costs one question and covers the tickets it names.
- **One form control per permission:** Claude Code's ask carries one question and one approving label (ADR-027).
- **`permission check` answering whether a merge is ready:** Planning would need Delivery's and GitHub's facts, against the dependency order.
- **Deriving the expected checks from the workflow files, or trusting whatever was reported:** triggers and path filters make the first a guess, and the second takes a workflow that never started for a green one.
- **Leaving every planning pull request to the owner:** the first version of this ADR did, because nobody reviews them. The owner decided otherwise: they would wait for the owner at each increment, which is what these permissions are meant to end.
- **Merging planning pull requests by folder alone:** the project's folder also holds the permission record and the operating boundaries.
- **Leaving all of `project.md` to the owner:** each new ticket or intake moves its counters, so almost every planning pull request would still wait.
- **Comparing `project.md` as text, line by line:** a line that looks like a counter can sit in the body, and a reformatted file would look like a change.
- **Computing the merge of a planning branch that is behind its base:** the checks would have judged another content than the one that lands, and two branches can issue the same ticket ID and still merge without a conflict.
- **A way back from `Done`:** a second ticket lifecycle for a rare case. Publishing before `Done` avoids most of it.
- **Refusing every `git push` of the coordinator:** a planning branch would have no route.
- **Widening the GitHub login, or asking it for its scopes before each push:** the first lets a factory change the checks that hold it; the second answers a question whose answer is known.

## Decision ownership

Question: may this factory do this now without asking? Evidence: the ledger and the record in the planning checkout. Policy owner: Permissions.

| Consumer | Before | After |
|---|---|---|
| `git delivery-check --push-authorized`, `--pr-authorized` | repeat the caller | removed; the scan of outgoing commits is one function, which `publish` also asks |
| Journal, dispatch and brief prose | the only authority | none |
| `prepare-ticket`, first reservation | judgment text | ask Permissions |
| Skills and guides | restate or contradict | name the command |
| `publish merge SLUG` | none; the owner merged | asks Permissions; Planning decides which changes are planning content (`planning_change`), TicketDelivery whether the checks are green |
| Hook | none | refuses commands that are never right; reads no permission |

`tests/delivery/test_permission_surfaces.py` feeds the same states to `permission check` by project and by delivery (as the coordinator, a ticket owner and a resumed owner), `publish --check`, `git checkpoint-check` and `decision record`, and requires one authority answer. The tests of `publish merge SLUG` and `prepare-ticket` do so for theirs. The states themselves are covered one by one where the answer is decided, in `tests/decisions/test_permission_decision.py`, and through the command in `tests/cli/test_permission.py`: no record; granted; not granted; withdrawn; withdrawn and then an old file restored, an old request applied again, or another branch checked out; granted only on disk, only in the delivery worktree, or only in the file; an old record with fewer checks; a name removed by hand and then `apply` repeated; a ticket limit under a project grant, and that limit after a grant of another name; a ticket grant without a project record, before and after the delivery is pinned; an unreadable record or ledger. Every refusal names its next step.

## Consequences

- The owner answers one form per project and clone, and can change it at any time. A working or resumed ticket owner sees the change at its next command, without a new attempt. #147 is closed only when its live scenario passes.
- An owner who never records permissions answers a form for the tickets they choose, where a word in the conversation was enough. Live verification scenarios answer it too.
- With `merge`, tickets, epics and documents reach the base without anybody but the factory reading them. CI and the validation do not see that a ticket asks for less than its intake; the reviewers of the ticket are asked to. Markdown that a project feeds to a generator can change what it generates.
- Registering a ticket type, the first process-improvement ticket or the first intake of an old vault, and a change of the counter schema change more than counters: the owner merges those.
- A counter can be raised without allocating anything. That skips numbers and breaks nothing.
- A ticket branch that only moves the counters merges without the owner. One that also carries a new intake, or notes of other tickets, merges once the planning pull request with them is merged and they no longer differ from the base.
- The base can move between the check and the merge. GitHub binds only the head, so an ID issued twice in that instant is found by the next validation, not prevented.
- A branch that must take a newer base after its review has new content, so its merge is the owner's, or it is reviewed again before `Done`.
- Renaming a CI check stops merging until the owner approves the new name.
- **Known limits.** No program can tell that an agent took a decision and did not record it. A lane with GitHub access can still merge by a route the hook does not recognize; only GitHub's branch protection prevents that. A lane that can run a shell could forge the ledger, as any record of the factory. The credential scan knows formats, not every secret. Another clone does not see a withdrawal made in this one.
