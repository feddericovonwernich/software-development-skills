# Operating the factory

## Working with a running factory

Describe the work to the factory orchestrator in the **Software Factory** Herdr workspace. It handles intake and coordinates independent tickets in separate worktree-backed workspaces, two at a time by default.

To give exhausted work (an architecture, tests, code or documentation author) another full round, ask the factory coordinator to [renew its retry budget](../resources/docs/recovery/budget.md#renew-an-exhausted-objective). Review the proposed recovery plan and confirm in the native prompt. The reset keeps completed work, model capability, prior attempts and approval boundaries.

## What the factory may do without asking

At its first start in a project the coordinator shows you one form with eight permissions, all suggested. Leave out any you do not want by saying so, and it makes the form again. Until you answer, the factory asks you each time. A ticket also starts from a form that names it and its intake, also when you ask for it in the conversation.

| Permission | What you allow |
|---|---|
| `decide` | take implementation decisions itself. Each gets an ADR with its alternatives, which the independent reviewers judge and the pull request lists |
| `model-logins` | use the factory's own model logins in tests of your product, within the ticket's limits. It spends your subscriptions |
| `commit`, `push`, `pull-request` | commit approved work, push its branches and open pull requests |
| `merge` | merge a ticket's pull request when the factory's reviewers approved exactly that content, every check you named is green, and the tickets it depends on are merged; and a planning pull request, which nobody else reads, when its checks are green |
| `next-ticket` | go on to the next ready ticket when one ends |
| `file-issues` | file the real problems a finished ticket left open as issues in the repository the form names. Not what you decide about yourself, and nothing else there. It asks again if that repository becomes public |

Change your mind at any time, also during a run: tell the coordinator. Taking a permission back works at once and needs no form; giving one shows a form. Your answers are kept privately in the clone, and `standing-permissions.md` in the project's vault folder shows them. Removing a name from that file also takes the permission away; writing one in gives nothing. In another clone of the project the factory asks you to confirm once.

**These always stay yours:** new accounts, keys or tokens; live or external services you have not approved; deleting what cannot be recovered; weakening a guard, a review or a gate; and bypassing or changing branch protection. So do pushes that change `.github/workflows`: the factory's GitHub login may not, and you push that branch with your own.

**Planning pull requests** carry tickets, epics and documents. With `merge`, the factory also merges those that hold only the project's planning content, once your checks are green. Nobody but the factory reads them first; the vault's validation and your CI are all that check them. An intake goes with them when you confirmed its text (see below). You still merge a change to the permission record, the operating boundaries, or the vault's policies and templates.

**You confirm each intake once, on a form that shows its text.** The factory builds only that text. It keeps your answer privately in the clone, where an edit of the note does not reach it. If someone changes the scope afterwards, no new ticket starts from it and no planning pull request carries it until you confirm the new text on a form that shows what changed. Tickets already started keep the text they started from, and merging them is then yours. The factory's own links, ticket numbers and status in the note need no new answer. You do not see the tickets' acceptance criteria, which the factory writes from the intake; the independent reviewers compare them with the text you confirmed. To take a confirmation back, tell the coordinator.

After an update, intakes you confirmed in the conversation need this form once before a new ticket starts from them; one form can cover several. Tickets already under way go on.

What to know before you allow `merge`:

- It needs at least one check, so a project without CI keeps asking. Name the checks that matter: the factory cannot tell that your CI tests too little. Checks with path filters may not start on a pull request that changes the vault alone, and it then waits for you. Renaming a check stops the merges until you approve the new name.
- GitHub sees the factory as you. GitHub lets nobody approve their own pull request, so if your branch requires an approving review, another person with access gives it, or you merge as an administrator yourself.
- The factory's refusals stop mistakes, not a hostile lane. Only a [ruleset](containers.md#github-login) on GitHub holds one.
- These go to you: a delivery reviewed without a baseline (a checklist), a ticket whose prerequisite another factory run delivered, a ticket that an earlier release started, a ticket whose base is a commit and not a branch (the factory still pushes it), and a branch that took newer changes of `main` after its review.
- The scan for credentials knows common formats, not every secret.

**If your notes already say this in words,** as a decision record or as a section of `project.md`, those words grant nothing now. The coordinator proposes the same permissions in the form, and once you approve it, replaces them with a link to the record. An update changes nothing in your vault on its own.

## Let somebody answer for you

When you are away, or work through an assistant, you can name one delegate for a project ([ADR-053](../decisions/ADR-053-the-owner-can-name-a-delegate-who-answers-for-them.md)). Tell the coordinator the name, what they may answer and for how long: 7 days unless you say otherwise, 30 at most. It shows you a form, and only your answer there names them.

It holds for the project, in every run until that date. What they allow for a ticket ends with the run.

You choose the kinds: what the factory may do for one ticket, what gets built, more review rounds, questions of a review, where open problems go, the same for private data and security, and new rounds for exhausted work. The form says what each includes. The first one lets them allow a merge.

Your delegate then picks the choice with their own name, in the coordinator's terminal. The records say that they answered, not you. Only the private records of the project hold the name; everything else says "the owner's delegate".

- Tell the coordinator to end it, or run `factory delegate withdraw PROJECT --reason TEXT`. It counts at once. What was answered before stays; take back a permission or an intake as usual. `factory delegate show PROJECT` says who can answer and until when.
- What you answered yourself stays until you change it: a permission for a ticket, an answer to a review, the place of an open problem.
- **These stay with you:** the permissions of the whole project, giving back what you took back, which checks a merge needs, new accounts, keys and live services, deleting what cannot be recovered, and saying that an old delivery is over.
- **The factory cannot see who sits at the terminal.** It knows which choice was picked. Somebody who picks yours leaves a false record, and somebody at that terminal could name themselves. Give access only to people and assistants you trust.
- An assistant that is part of the factory, such as the coordinator, cannot be your delegate.

## What a review may ask you

A third agent, the checker, decides what blocks a test plan, tests or code while your factory works on a ticket ([ADR-051](../decisions/ADR-051-a-checker-decides-what-blocks-a-review.md)). It can approve work although one of the two reviewers still asks for changes. The factory comes to you in these cases, each time on a form:

- **A question only you can answer**, for example whether you asked for some behavior. The form shows the question and the answer it would record. The next ruling judges the work against that answer.
- **The limit.** Five review rounds of one decision ended without approval. You can grant more rounds, or leave the ticket blocked and change the plan.
- **What happens to a leftover.** When a ticket's reviews are approved, the checker looks once more, in the finished product, at everything they left open, and writes the issues for what is still true ([ADR-052](../decisions/ADR-052-what-a-ticket-leaves-open-gets-a-last-look-and-becomes-issues.md)). You are asked about each item that is serious, that nobody proved, or that concerns private data, security or lost data. You can have it fixed now, make it an issue, keep it in a place of your own, or name an issue you wrote. The ticket closes only after your answer about a serious one.

**When the issues appear.** After the ticket's pull request is merged, the factory files the rest with your permission `file-issues`; without it, it asks once for the ticket and shows the titles. If something else was merged than what was reviewed, you confirm each text, or say that your merge already fixed the problem. The factory run ends only when every item has its issue or your answer. A project without a GitHub repository for issues gets Tech Debt tickets.

The issues carry your GitHub name and may be public. The factory removes what it knows to be private and the coordinator reads every text, but neither knows everything about your project.

To see what a ticket left behind, ask the coordinator, or run `factory leftover list RECORD`.

## Process feedback

The [Software Factory Engineering Constitution](../resources/skills/software-development/software-factory-orchestrator/references/engineering-constitution.md) guides factory changes and blocker diagnosis. It explains which decisions belong to agents and which operations the factory should enforce.

Agents record process friction in their own local `.sdlc/orchestrations/<run-id>/feedback/` files as they work. The orchestrator turns actionable observations into `PI` process-improvement proposals in the planning project's ticket system. Proposals start as `Draft` and are excluded from the normal development queue; a human must elect to pursue a proposal before an intake is created, then confirm the requirements and explicitly request implementation before work can begin. Feedback files remain local, and proposals contain sanitized summaries rather than secrets.

## Langfuse

Langfuse is available at `http://localhost:3037`. The initial login is `factory@localhost.invalid`. To print its generated password on the local machine:

```sh
awk -F= '$1 == "LANGFUSE_INIT_USER_PASSWORD" { print substr($0, index($0, "=") + 1) }' "${XDG_STATE_HOME:-$HOME/.local/state}/software-factory/langfuse.env"
```

Starting a factory starts Langfuse too. To start it alone, run `./.software-factory/bin/software-factory-langfuse`.

Keep the state directory and both environment files private: existing database volumes depend on their credentials. If startup reports a missing command, install it and retry; if Langfuse cannot start, check Docker and whether port 3037 is already in use. An incomplete or unsafe state directory is not automatically replaced because it may contain credentials needed by existing data.

## Telemetry

The factory captures full prompt, system instruction, model response and tool input/output content through OMP's native OTLP exporter on OMP lanes. This can include source code, secrets and personal data; restrict local machine access and protect backups. OMP and Langfuse may impose payload or content-type limits. Each factory launch generates a `SOFTWARE_FACTORY_RUN_ID` shared by its orchestrators and workers (a launch with `--resume-run` reuses the run's ID, so its traces join that run); Langfuse records it in observation metadata as `resourceAttributes.langfuse.trace.metadata.factory_run_id`. Ticket processes also carry `resourceAttributes.langfuse.trace.metadata.ticket_id`. Each ticket orchestrator and worker has a named lifetime span under its dispatch span, with its turns beneath it. Workers replace their process-global OpenTelemetry context manager to preserve that parent; later turns can outlive the dispatch span. The lifetime span ends on clean session shutdown and may not be exported after a crash or forced pane close. A lane on Claude Code exports Claude Code's own traces (a beta: one span per prompt and per model call, with usage and Claude Code's cost estimate) and the factory's spans from its lane host. Its model calls are separate traces, joined to the run by the same metadata, and Claude Code adds the signed-in account's e-mail and ids to every span. See [ADR-031](../decisions/ADR-031-claude-code-lanes-trace-through-claude-code-s-spans-and-their-lane-host.md).

Factory telemetry v1 adds structured assignment, review-pair and context-audit records. See the [workflow and read-only query contract](../resources/skills/software-development/sdlc-orchestrator/references/telemetry.md). Context audit coverage is partial for direct local file-tool results; absence of a flagged read does not verify isolation.

From an installed project, use `./.software-factory/bin/factory telemetry summary --run "$SOFTWARE_FACTORY_RUN_ID"` for a run summary. Replace `summary` with `reviews` for the Bun review report. Supply `--pages /absolute/path/to/pages.jsonl` for a complete cursor-linked export instead of live local access. The report script is `extensions/factory-trace/report.ts` in source and `.software-factory/extensions/factory-trace/report.ts` after installation. Keep exports private; unknown costs are not zero.

## Stopping and backing up

The stack retains data in Docker volumes when stopped. From the project repository, stop it without deleting data with:

```sh
docker compose --project-name software-factory-langfuse --env-file "${XDG_STATE_HOME:-$HOME/.local/state}/software-factory/langfuse.env" -f .software-factory/deploy/langfuse/compose.yml down
```

Back up the database and object-storage volumes together with the private state directory before upgrading the pinned images; restore and deletion of volumes are explicit administrative actions. The local Compose stack does not provide high availability or automated backups.
