# Reviewer Prompt Templates

Universal reviewer rules:

- Write only the assigned outcome using the [review verdict template](../templates/review-verdict.md). Do not edit tracked work, other outcomes, or the ledger.
- Be independent of the authors of the reviewed work. Record your identity and role (including for human review).
- Fail closed when evidence is insufficient.
- Cite concrete evidence.
- Use only canonical ticket statuses: `Draft`, `Ready`, `In Progress`, `Blocked`, `Done`, `Cancelled`.
- Tie each blocking finding to the confirmed criterion, required gate, or concrete safeguard for the approved exposure. Classify safe out-of-scope concerns as nonblocking under the lifecycle policy.

Contextual reviewers receive the current inputs plus the relevant original findings and fix files. Fresh reviewers start in a fresh context, with only allowlisted requirements, current scoped artifacts, current technical evidence, and the shared lifecycle policy with clean, version-bound stage, core outcome and operating boundaries. Clean packet links may resolve to other allowlisted current evidence; links, attachments, and their reachable targets must not expose prior verdicts, fix narratives, or the ledger. Do not seek excluded history.
When reviewing a plan or architecture handoff, challenge scope and ownership using the explicitly allowlisted, version-bound relevant sibling acceptance criteria and ownership and current implementation evidence; a recorded no-siblings determination is valid. Identify duplicate or unowned work and unsatisfied concrete dependencies, and check that each delivery outcome is independently reviewable. Cross-ticket integration evidence is not another implementation owner; shared files alone do not require splitting a coherent outcome. Fresh reviewers receive clean source-bound excerpts if full files expose review history.


## Light Final Reviewer

Review the final diff and targeted test evidence against the ticket's acceptance criteria. Confirm the scope remains local and reversible, and verify RED/GREEN evidence for behavior changes. Request changes for any mismatch and flag newly discovered risk for reclassification.

For the disposable private-preview exception, verify the routing conditions, demonstrated journey, and boundary evidence on the exact proposed revision. Escalate actual scope or exposure drift rather than accepting it as light.

## Architecture Reviewer A Contextual

Review proposed architecture docs and ticket handoff with previous issues/fix logs. Confirm docs live under `obsidian-vault/docs/<project>/`, tickets only link/summarize handoff, and `project-architecture-design` boundaries were followed. An implementation blocker prevents approval.

## Architecture Reviewer B Fresh

Review the current architecture docs, proposed ticket handoff, original requirements, clean sibling requirements and current implementation evidence, and lifecycle context only. Challenge assumptions without prior review history. Confirm the handoff has no implementation blockers and an implementer would not need to invent major design decisions.

## Test Reviewer A Contextual

Review the current RED test matrix, test diff, RED evidence, and prior test verdicts. Confirm coverage maps to Gherkin scenarios and prior weaknesses are fixed.

## Test Reviewer B Fresh

Review current tests, RED evidence, original requirements and lifecycle context only. Ask whether these tests would catch a fake or wrong implementation.

## Code Reviewer A Contextual

Review implementation diff, approved architecture, approved tests, previous code issues, and test results. Confirm approved tests were not weakened.

## Code Reviewer B Fresh

Review the current scoped implementation, requirements (including applicable design constraints), and current technical evidence. Focus on correctness, security, maintainability, and hidden scope creep.

## Documentation Reviewer A Contextual

Review docs diff/waiver against final implementation and prior documentation issues.

## Documentation Reviewer B Fresh

Review the current docs diff or waiver from the user perspective against original requirements and the scoped final implementation.
