# Ticket Run

Run ID: `<date>-<project>-<ticket-group>`
Ticket ID: `<canonical ticket>`
Layout: `round-first-v1`
Recorded delivery root and locator: `<absolute root and exact record link>`
Factory index: `<absolute factory-run.md link, or standalone>`
Final verification: `<exact report link; retain earlier reports if superseded>`
Project slug: `<project>`
Planning repository/base/branch: `<checkout and refs>`
Implementation repository/base/branch: `<checkout and refs>`
Versioned intake and planning gate: `<revision; merged planning PR or same-branch intake>`
Ticket root: `obsidian-vault/tickets-system/<project>/tickets/`
Docs root: `obsidian-vault/docs/<project>/`
Path and risk rationale: `<light | full; rationale>`
Write/test and independent review availability: `<access, test command, reviewer roles>`
Git authorization: `<commits, push and PR creation, each with target scope or disabled>`

For light, record the ticket, linked confirmed intake, preflight above, and targeted acceptance checks; omit the full-only milestone table.

## Tickets Included

| Ticket ID | File | Title | Initial Status | Target Status |
|---|---|---|---|---|
| `<ID>` | `<path>` | `<title>` | `Ready` | `Done` |

## Parsed Requirements

| Requirement ID | Source Ticket | User Story / Requirement Atom | Constraints |
|---|---|---|---|
| `REQ-001` | `<ticket>` | `<actor + behavior + outcome>` | `<constraints>` |

## Acceptance Criteria from Gherkin

| AC ID | Source Ticket | Scenario | Given/When/Then Summary | Test Strategy | Earliest milestone blocked and why | Smallest proving observation |
|---|---|---|---|---|---|---|
| `AC-001` | `<ticket>` | `<scenario>` | `<Given/When/Then>` | `<targeted check, or link to the staged plan row>` | `<milestone and dependency or risk>` | `<result and evidence>` |

## Ticket Readiness Checks

- [ ] Frontmatter status is `Ready` or valid resume status.
- [ ] Ticket ID matches filename stem ID.
- [ ] User Story includes actor + behavior + outcome.
- [ ] Constraints/Assumptions present.
- [ ] Happy path scenario present.
- [ ] Edge/failure/constraint scenario present.
- [ ] Traceability mode valid.
- [ ] Source intake linked, `Confirmed`, and explicit user confirmation evidence matches scope.

## Full Milestone Plan

Checkpoint commits follow `git-workspace-delivery`, including authorization, empty checkpoints, and RED publication rules.

| Milestone | Commit Message | Required Approval |
|---|---|---|
| Start | `chore(orchestration): start implementation for <ticket-group>` | Intake Gate |
| Architecture | `docs(architecture): approve architecture for <ticket-group>` | Architecture reviewers A/B |
| Tests | `test: add approved tests for <ticket-group>` (or retain evidence only under Git workspace checkpoint rules) | Test reviewers A/B + bound baseline decision and applicable evidence |
| Implementation | `feat: implement <ticket-group>` | Code reviewers A/B + GREEN |
| Separate documentation decision (if required) | `docs: update user-facing docs for <ticket-group>` | Docs reviewers A/B |
| Closure | `chore(tickets): close implemented tickets for <ticket-group>` | Final Integration Gate |

## Gate Rounds

| Gate | Scope | Round | Round record |
|---|---|---|---|
| `<canonical gate>` | `<ticket, plan, slice ID, or cumulative>` | `<gate round>` | `<round.md link>` |

Status and accepted originals live in the round record; use this table to navigate to it.

## Checkpoint

- Last verified behavior: `<exact revision and original evidence links, or none>`.
- Functional proof: `<controlled scope and accepted evidence, or not proved>`.
- Remaining enablement and closure blockers: `<required checks still outstanding and their milestones; separately link any out-of-scope follow-ups and triggers>`.
- Blocker and layer: `<condition and setup / behavior / evidence / dependency / authority / external effect as applicable, or none>`.
- Next observable result and accountable owner: `<result and owner>`.
- Offline proof and required replay: `<separate results or missing evidence; link any replay attempt, correlation identity and outstanding effect hold>`.

## Blockers

| Ticket | Blocker | Required Decision | Owner | Status |
|---|---|---|---|---|
| `<ticket>` | `<blocker>` | `<decision>` | `<owner>` | `open/resolved` |

For repeated stalls, link the original attempts; record the unresolved prerequisite, last verified behavior, materially different next action and falsifiable result. Before submitting an approved upgrade, link that prerequisite to its exact assignment and attempt, authorizer and policy or decision, and previous and approved models. Add the verified actual model and disposition as they are established. Recover these records before retrying on resume.
