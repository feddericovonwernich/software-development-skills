# Factory records

The contracts every factory role shares: the record format, the CLI, session names, owner decisions, the coordination history and publication. The [guide index](README.md) says which guide to read for a task.

New machine-readable handoffs are Markdown with YAML mapping frontmatter between `---` delimiters and a human-readable body. Fields are case-sensitive. The shared codec uses PyYAML.

| Field | Meaning |
|---|---|
| `run`, `ticket` | Pinned delivery run and ticket IDs. |
| `record` | Absolute pinned delivery layout record. |
| `gate`, `scope`, `round` | Canonical gate, reviewed scope, and round ordinal. |
| `role`, `assignment`, `attempt`, `writer` | Authorized lane and exact assigned original. |
| `decision`, `binding` | Named decision/criteria and content-bound requirements, artifact, and evidence. |
| `status` | Outcome: `COMPLETE` or `BLOCKED`. |
| `verdict` | Review: `APPROVED`, `REQUEST_CHANGES`, or `BLOCKED`. Approval also records matching `approved_decision` and `approved_binding`. |
| `evidence` | Ordered `{path, sha256}` references to retained exact bytes. Captures add `factoryBuild` and `factorySourceRevision`. |

`render(fields, body)` adds authoring-session provenance and overrides supplied provenance values. `publish(path, text)` atomically publishes complete UTF-8 bytes without replacing an existing file. Collisions fail; corrections use new originals. These helpers do not judge a gate. A digest proves byte identity, not authorship, approval, or semantic adequacy. Preserve historical originals and match assignment, attempt, decision, binding, and evidence before accepting handoff. Historical unstructured records remain readable, not machine-readable.

## CLI

From the project root, invoke `.software-factory/bin/factory`; from a source checkout, use `src/bin/factory`. Always put `--root ROOT` before the domain. Commands return JSON `{ok, violations, judgment_required, data}` with exit 0 (no violations), 1 (validation/runtime failure), or 2 (usage error). A clean result does not establish approval or authorization.

Examples write `$F` for the factory CLI: `.software-factory/bin/factory` in an installation, `src/bin/factory` in a source checkout.

## Session names

The factory names every session it starts, and the name is both its Herdr agent name and its `writer` in the records. Never choose one: the CLI returns it, and the launch tools use it as recorded.

| Session | Name | Example |
|---|---|---|
| Coordinator | `<key>-factory`, for the project key; it is also the `writer` of the project's ticket dispatches | `dem-factory` |
| Ticket owner | `<ticket>-owner-<attempt>`, returned by `assignment prepare-ticket` and `prepare-replacement` as `orchestrator` | `dem-t-002-owner-1` |
| Worker | `<ticket>-<decision>-<lane>-<n>`, returned by `dispatch prepare` as `writer` | `dem-t-002-code-s01-a-1` |

A worker's decision is its gate and scope (`arch`, `plan` for the tests plan, `tests-s01`, `code-s01`, `code-all`, `docs`, `final`) and its lane is `author`, `fixer`, `verifier`, `a`, `b`, `check` (the checker) or `review` (an independent reviewer). `n` counts the lane's sessions in that decision: a contextual Reviewer A that continues keeps its name, and every new session, a replacement included, takes the next number. A replayed preparation keeps the name its published dispatch records, and a new name skips one the delivery's records already hold. A long project key is shortened to fit Herdr's 32 characters, so two deliveries can produce the same name; a launch under a name another live session holds is refused. Naming reads the delivery's records, so a damaged one refuses `dispatch prepare`, `prepare-replacement` and `question bind-answer` alike until it is reconciled: a malformed brief history (`invalid_route`, `invalid_brief`), a damaged ticket dispatch (`dispatch_invalid`), or a dispatch at a lane's attempt path whose identity is malformed or names another location, or a link at or inside the path the layout gives an attempt, dangling or not (`invalid_dispatch`, `invalid_round`, each naming the path). Report it; never edit a record to clear it. The coordinator's workspace is labelled `Software Factory - <KEY>` and each ticket's workspace with its ticket ID.

A launch refuses a name another live Herdr agent holds, before it claims anything; stop that session first. Sessions started before this release keep the names they recorded.

## Owner decisions through the native ask

Standing permissions and some recoveries need the human owner's decision on a form the CLI returns as `data.form` (`permission request`, `execution legacy-request`, `review inactivity-request`, `review answer-request`, `retry reset-request`). The scheduling owner presents it through its harness's native ask, in the same session that will apply it, and the apply command reads the answer from that session's transcript:

- **OMP:** the `ask` tool, with `data.form` unchanged.
- **Claude Code:** `AskUserQuestion` with exactly one question: `data.form` verbatim, never shortened or reformatted. Its options are the form's choices, each labelled exactly as the form labels it (for example `Keep blocked` and the approving label). Ask nothing else in that call.

Only the approving label, chosen in that answer, counts. A chat reply, an edited or split form, denial or cancellation is not approval. Never answer for the owner.

### The owner's delegate

The owner can name one person or assistant outside the factory who may answer some forms for them, until a date. While that holds, such a form has one more choice at its end, "I am NAME, the owner's delegate: ...". Present it like any other form, with every choice.

```sh
"$F" --root "$PLANNING" delegate request demo --name NAME --answers intakes --answers items --days 7
"$F" --root "$PLANNING" delegate apply demo --request "$REQUEST"
"$F" --root "$PLANNING" delegate show demo                        # who, for what and until when
"$F" --root "$PLANNING" delegate withdraw demo --reason "$TEXT"   # at once, without a form
```

| Kind | The delegate may |
|---|---|
| `ticket-permissions` | allow the factory something for one ticket until this run ends, `merge` included, with the checks the owner approved. `decide` also needs `items` |
| `intakes` | confirm what gets built |
| `review-rounds` | grant up to 5 more review rounds in one answer |
| `items`, `leftovers` | answer a question of a review, say where an open problem goes |
| `data-risk` | the same for private data, security or lost data |
| `budgets` | start a new round for exhausted work |

- **Accept a delegate's answer only through the choice that names them.** Not a chat message, and not the owner's choice picked by somebody who says they are not the owner: do not apply that, and make a new request.
- Make a naming request only when the owner asks for it, also to extend one. Never propose a delegate, and never make one because the delegate asks. No session of the factory can be one.
- The answer counts when `apply` records it. `delegation_ended` means that the delegation ended or changed before that: make a new request. `delegation_stale` says the same of a naming form.
- `no_delegate` in the result of a request says why its form has no choice for the delegate. The owner answers it.
- **Always the owner's:** naming a delegate, the permissions of the whole project, giving back what was taken back, closing a ticket without its last look, the inactivity forms, and every statement with `--authorized-by` (`recovery refresh`, `retire`, `adopt`, `reauthorize` and `ticket restart`). No program checks who made such a statement, so check it yourself.
- A delegate's answer approves no new account, key or live service, no deletion that cannot be undone and no weaker check, also when the text they approved names one. Ask the owner about these.
- **A delegate cannot change what the owner answered themselves:** a permission for a ticket in this run, an item, the place of an open problem. More rounds they may grant, also after the owner did. Ask for other permissions in a request of their own.
- A delegation holds in every run of the project. `project_changed` means that the ticket's note is in another project than its delivery: put it back.
- **Never write the delegate's name** in a file, an issue, a pull request or a message to an agent. Write "the owner's delegate". The factory's own records keep the name.

## The owner's standing permissions

What the owner lets the factory do without asking is kept per project. The owner grants it on a form, the factory keeps each answer in a private ledger under the planning repository's Git common directory (`software-factory/v1/permissions`), and `standing-permissions.md` in the project's vault folder shows it. One command answers, for every role and also after a resume:

```sh
"$F" --root "$PLANNING" permission check merge demo              # the project
"$F" --root "$WORKTREE" permission check push "$RECORD"          # a pinned ticket; its lanes always name it
```

| Permission | Lets the factory |
|---|---|
| `decide` | take an implementation decision itself, with an ADR that its reviewers judge |
| `model-logins` | use its own model logins in a product test, within the ticket's exposure and effects |
| `commit`, `push`, `pull-request` | commit approved work, push its branch, open its pull request |
| `merge` | merge a reviewed ticket, or a planning pull request, whose approved checks are green |
| `next-ticket` | start the next ready ticket |
| `file-issues` | file what a closed ticket's reviews left open as issues, except what the owner decides about |

- The answer is `allowed`, `ask` or `owner`, with `reason` and `next`. Without a grant for the project or for that ticket, after a withdrawal, or with a record that differs from the ledger, it is `ask`. A ledger that cannot be read allows nothing: the command fails. `owner` means that no permission can cover it: `new-credentials`, `new-live-service`, `unrecoverable-deletion`, `weaken-gate`, `bypass-protection`.
- Nothing else grants: not a dispatch, a brief, a journal, an intake, an ADR, a note or an earlier answer. Never edit `standing-permissions.md` or the ledger. Removing a name from the file by hand takes that permission away; adding one gives nothing.
- The coordinator asks with `permission request SLUG --grant NAME`, presents `data.form` through the native ask, and applies the answer with `permission apply SLUG --request SHA`. `--ticket ID` limits it to those tickets of this run. `permission withdraw SLUG NAME --reason TEXT` takes one back at once, without a form.
- Another clone of the project does not have the ledger, so there the answer is `ask` until the owner confirms the form once.
- `next-ticket` also needs [the confirmed intake](#the-confirmed-intake).
- `file-issues` holds for the GitHub repository on its form, while that is no more public than it was then. For a project that is the repository of the planning checkout; for a ticket, the one of its delivery. Where there is none with issues, it cannot be granted (`no_issue_repository`).
- The rules of each action are with the action: commits and publication in [git-workspace-delivery](../skills/software-development/git-workspace-delivery/SKILL.md), decisions and model logins in the [shared workflow](../skills/software-development/sdlc-orchestrator/workflow.md).

## The confirmed intake

The owner confirms the exact text of an intake on the native form, and the factory keeps that text in a private ledger beside the permissions (`software-factory/v1/intakes`). A note that says `Confirmed` states it; only the ledger proves it. `intake validate SLUG ID` returns the answer as `confirmation`: `confirmed`, `changed`, `withdrawn` or `unconfirmed`, with `reason` and `next`.

```sh
"$F" --root "$PLANNING" intake confirm-request demo DEM-R-001 DEM-R-002    # or --ready: those that waiting tickets come from
"$F" --root "$PLANNING" intake confirm-form demo --request SHA            # show a request again, exactly
"$F" --root "$PLANNING" intake confirm-apply demo --request SHA
"$F" --root "$PLANNING" intake withdraw demo DEM-R-001 --reason TEXT      # the owner takes it back; no form
```

`data.asks` holds one or more native asks. Make one call for each, in order, and wait for each answer: on OMP the `ask` tool with `html` unchanged, on Claude Code `AskUserQuestion` with that input unchanged. The owner approves every page. After a denial, a changed page or a repeated one, make a new request. `data.left` names the intakes for the next request, and `data.lacking` those whose scope is not complete.

- **What counts** is everything in the note except what the factory keeps in it: status, version and source, the intake and project links, related notes, conversation context, readiness and the breakdown into tickets, the replay owner, and how and when it was confirmed. The form says so. The text behind a link is not part of it.
- **A new ticket** starts only from a text in force. A delivery pins that text at `run init`, or later with `run pin-intake RECORD`; until then its brief says `pending` and it does no work. The pin never changes. A brief without `intake` is from an earlier release and goes on as it was.
- **A merge** needs the pinned text to be the one in force. If the owner confirmed another text or withdrew it since, the owner decides.
- To build another scope in a blocked ticket, correct the intake first and have it confirmed; correct the ticket's own note only after the replacement has taken over.
- Another clone of the project does not have the ledger. The owner confirms there again.

## Durable coordination history

`factory --root PLAN archive inspect RUN` verifies a private history of coordinator checkpoints under the planning repository's Git common directory (`software-factory/v1/archive`). This survives loss of a linked planning checkout, not deletion of the whole repository. The result lists original paths, hashes and saved objects, not transferable authority. Back up the common directory privately. Do not commit it. Managed runs retain scheduling ownership, journals, dispatches, launch claims, locators, ticket checkpoints, questions, answers, external holds and handoffs; this is not a backup of the implementation.

If the CLI reports `archive_failed`, the primary operation **already ran**. Inspect the original and archive before deciding whether an exact retry is safe. Do not repeat an uncertain launch, transition or external submission. For pre-archive installations, absence of history is not proof of inactivity.

## Publication integrity

The CLI retains a sibling `.receipt.json` before publishing each worker outcome or verdict. Handoff checks compare assignment, producer, operation, dispatch digest, original digest and evidence. After interruption the assigned writer can retry the same dispatch and identical submission. Never amend an original, adopt an unreceipted file or regenerate historical receipts. Finish existing runs on their original installed version, except where [after an upgrade](recovery/upgrades.md) gives a supported path.

This records an original; it does not attest that the writer performed the work or that evidence supports the result. Validate the outcome and evidence independently before an observed-writer `handoff accept`. Final-verification reports follow the [closure guide](factory-closure.md#closure-json-and-retained-report).


On either harness, the factory's write guard blocks direct file-tool mutations of `.software-factory/` and managed `.sdlc/orchestrations/` records. On Claude Code it also denies any tool the factory does not map (`unmapped_tool`). It refuses `standing-permissions.md` in every lane, and any shell command that merges a pull request, force-pushes or changes branch protection; a dispatched ticket's lanes are also refused `git push` and `gh pr create`, because `publish` checks what leaves. Use the CLI, not shell workarounds. Keep temporary inputs outside managed paths or in the current run's `scratch/<assignment-id>/` (component name if no assignment). Optional feedback belongs only in the authorized assignment file. The planning coordinator can maintain its index and create new ticket dispatches; the assigned ticket owner can create its completion handoff. Use `assignment block-ticket` for a blocked ticket. These controls prevent mistakes, not arbitrary shell or subprocess writes. Receipts are consistency checks, not signatures or proof against an unrestricted same-user writer.