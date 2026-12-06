# Orchestration Brief

Run ID: `<date>-<project>-<ticket-group>`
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

| AC ID | Source Ticket | Scenario | Given/When/Then Summary | Test Strategy |
|---|---|---|---|---|
| `AC-001` | `<ticket>` | `<scenario>` | `<summary>` | `<contract/integration/behavior>` |

## Ticket Readiness Checks

- [ ] Frontmatter status is `Ready` or valid resume status.
- [ ] Body status matches frontmatter.
- [ ] Ticket ID matches filename stem ID.
- [ ] User Story includes actor + behavior + outcome.
- [ ] Constraints/Assumptions present.
- [ ] Happy path scenario present.
- [ ] Edge/failure/constraint scenario present.
- [ ] Traceability mode valid.
- [ ] Source intake linked, `Confirmed`, and confirmation evidence matches scope.

## Full Milestone Plan

Checkpoint commits follow `git-workspace-delivery`, including authorization, empty checkpoints, and RED publication rules.

| Milestone | Commit Message | Required Approval |
|---|---|---|
| Start | `chore(orchestration): start implementation for <ticket-group>` | Intake Gate |
| Architecture | `docs(architecture): approve architecture for <ticket-group>` | Architecture reviewers A/B |
| Tests | `test: add approved failing tests for <ticket-group>` | Test reviewers A/B + RED |
| Implementation | `feat: implement <ticket-group>` | Code reviewers A/B + GREEN |
| Documentation | `docs: update user-facing docs for <ticket-group>` | Docs reviewers A/B |
| Closure | `chore(tickets): close implemented tickets for <ticket-group>` | Final Integration Gate |

## Blockers

| Ticket | Blocker | Required Decision | Owner | Status |
|---|---|---|---|---|
| `<ticket>` | `<blocker>` | `<decision>` | `<owner>` | `open/resolved` |
