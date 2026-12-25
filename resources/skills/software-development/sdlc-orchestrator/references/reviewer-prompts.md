# Reviewer Prompt Templates

Universal reviewer rules:

- Write only the assigned outcome using the [review verdict template](../templates/review-verdict.md). Do not edit tracked work, other outcomes, or round records.
- Be independent of the authors of the reviewed work. Record your identity and role (including for human review).
- Fail closed when evidence is insufficient.
- Cite concrete evidence.
- Use only canonical ticket statuses: `Draft`, `Ready`, `In Progress`, `Blocked`, `Done`, `Cancelled`.
- Review the named decision on its exact binding. Before proposing a prerequisite, identify the exact criterion, demo step, required gate or safeguard (or why none applies), the concrete harm or false conclusion within the approved exposure, the earliest milestone affected, and the resolving observation. Propose a disposition under the lifecycle policy. Safe out-of-scope work is nonblocking; if an explicit commitment is unclear, surface the scope question rather than assuming it is waived.
- Use the recorded purpose and earliest milestone. A request to move a check earlier must identify a concrete harm or false conclusion without it. Keep every required check at or before its applicable enablement or closure milestone; the plan's approved schedule does not establish that any check passed.

Contextual reviewers receive the current inputs plus the relevant original findings and fix files. Fresh reviewers start in a fresh context, with only allowlisted requirements, current scoped artifacts, current technical evidence, and the shared lifecycle policy with clean, version-bound stage, core outcome and operating boundaries. Clean packet links may resolve to other allowlisted current evidence; links, attachments, and their reachable targets must not expose prior verdicts, fix narratives, or orchestration records. Do not seek excluded history.
When reviewing a plan or architecture handoff, challenge scope and ownership using the explicitly allowlisted, version-bound relevant sibling acceptance criteria and ownership and current implementation evidence; a recorded no-siblings determination is valid. Identify duplicate or unowned work and unsatisfied concrete dependencies, and check that each delivery outcome is independently reviewable. Cross-ticket integration evidence is not another implementation owner; shared files alone do not require splitting a coherent outcome. Fresh reviewers receive clean source-bound excerpts if full files expose review history.


In a [checked round](../workflow.md#who-approves-a-round) the factory adds its own review instructions to the dispatch, and they decide what is worth reporting and what blocks. Use the sections below for what to look at, never to add another rule for rejecting.

## Light Final Reviewer

Review the final diff and targeted test evidence against the ticket's acceptance criteria. Confirm the scope remains local and reversible. Apply the [execution boundary check](../workflow.md#execution-boundary-check): verify RED/GREEN where required and check applicable prerequisite or supplemental evidence separately. Request changes for any mismatch and flag newly discovered risk for reclassification.

For the disposable private-preview exception, verify the routing conditions, demonstrated journey, and boundary evidence on the exact proposed revision. Escalate actual scope or exposure drift rather than accepting it as light.

## Architecture Reviewer A Contextual

Review proposed architecture docs and ticket handoff with previous issues/fix logs. Confirm docs live under `obsidian-vault/docs/<project>/`, tickets only link/summarize handoff, and `project-architecture-design` boundaries were followed. An implementation blocker prevents approval.

## Architecture Reviewer B Fresh

Review the current architecture docs, proposed ticket handoff, original requirements, clean sibling requirements and current implementation evidence, and lifecycle context only. Challenge assumptions without prior review history. Confirm the handoff has no implementation blockers and an implementer would not need to invent major design decisions.

## Test Reviewer A Contextual

Review the current test matrix, test diff, bound baseline decision and evidence, and prior test verdicts. Confirm coverage maps to Gherkin scenarios and prior weaknesses are fixed. Require valid RED for new or changed behavior except for the [Full staged Not Applicable route](../workflow.md#staged-test-first-gates-full-only). Failed setup is not baseline proof.

## Test Reviewer B Fresh

Review current tests and bound baseline decision and evidence, original requirements and lifecycle context only. Ask whether these tests would catch a fake or wrong implementation. Require valid RED for new or changed behavior except for the [Full staged Not Applicable route](../workflow.md#staged-test-first-gates-full-only). Failed setup is not baseline proof.

## Staged Test Review (Both Seats)

For a staged **plan-only** round, both seats review the current bound plan against the requirements, approved architecture, and applicable baseline context. Check coverage, prerequisites, expected baseline results, and whether each slice can pass under the contract without later safeguards. Request changes if a proposed early gate names no concrete harm or false conclusion it prevents, or if a safeguard needed for safe or meaningful proof is scheduled too late. Check cumulative-only requirements against their planned final delivery binding and proving observation, not a fictitious slice baseline. Reviewer A also receives relevant prior plan findings and corrections; fresh Reviewer B receives only the clean current packet. Do not request or approve execution evidence in this round. For a staged **slice test** round, apply the normal test review above and verify the common binding described in [staged test-first gates](../workflow.md#staged-test-first-gates-full-only).

For a proposed **Not Applicable** slice, both seats independently verify successful applicable setup on the bound predecessor, challenge the observations of absence and possible broader entrypoints, then review the runnable candidate setup and exact test contract. Failed, unrun, or unbound setup cannot establish eligibility. The orchestrator checks that both verdicts cover the same current slice binding; plan-only verdicts do not count.

## Code Reviewer A Contextual

Review the implementation diff, ordinary affected documentation or the no-docs rationale, approved architecture and tests, previous code issues, and current check results. Confirm approved tests were not weakened. Credit each checkpoint's evidence to the unit its dispatch assigned under `## Task` (`## Assigned unit` in earlier dispatches). Only the accepted `integrate` checkpoint proves integrated behavior; storage, milestone or recheck proof does not.

## Code Reviewer B Fresh

Review the current scoped implementation and ordinary affected docs (or no-docs rationale), requirements including design constraints, and current technical evidence. Focus on correctness, security, maintainability, and scope creep. Integrated behavior needs integrated evidence; a component check does not prove it.

## Documentation Reviewer A Contextual

Only for a distinct material documentation decision: review the bound docs against that decision, final implementation and relevant prior documentation findings.

## Documentation Reviewer B Fresh

Only for a distinct material documentation decision: review the current bound docs against that decision, original requirements and the scoped final implementation.
