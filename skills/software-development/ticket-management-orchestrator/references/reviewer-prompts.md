# Reviewer Prompt Templates

Universal reviewer rules:

- Do not modify files.
- Be independent of the authors of the reviewed work. Record your identity and role (including for human review).
- Return a structured verdict.
- Fail closed when evidence is insufficient.
- Cite concrete evidence.
- Use only canonical ticket statuses: `Draft`, `Ready`, `In Progress`, `Blocked`, `Done`, `Cancelled`.

Verdict schema:

```text
Verdict: APPROVED | REQUEST_CHANGES | BLOCKED
Reviewer / Role:
Reviewed revision / evidence:

Critical Issues:
- ...

Important Issues:
- ...

Minor Suggestions:
- ...

Questions:
- ...

Evidence:
- ...

Required Fixes:
- ...

Ticket Status Recommendation:
- keep In Progress | mark Blocked | ready for next gate or closure
```

## Light Final Reviewer

Review the final diff and targeted test evidence against the ticket's acceptance criteria. Confirm the scope remains local and reversible, and verify RED/GREEN evidence for behavior changes. Request changes for any mismatch and flag newly discovered risk for reclassification.

## Architecture Reviewer A Contextual

Review proposed architecture docs and ticket handoff with previous issues/fix logs. Confirm docs live under `obsidian-vault/docs/<project>/`, tickets only link/summarize handoff, and `project-architecture-design` boundaries were followed. An implementation blocker prevents approval.

## Architecture Reviewer B Fresh

Review the current architecture docs, proposed ticket handoff, and original tickets only. Challenge assumptions without prior review history. Confirm the handoff has no implementation blockers and an implementer would not need to invent major design decisions.

## Test Reviewer A Contextual

Review Test Matrix, test diff, RED evidence, and prior test issues. Confirm coverage maps to Gherkin scenarios and prior weaknesses are fixed.

## Test Reviewer B Fresh

Review current tests, RED evidence and original requirements only. Ask whether these tests would catch a fake or wrong implementation.

## Code Reviewer A Contextual

Review implementation diff, approved architecture, approved tests, previous code issues, and test results. Confirm approved tests were not weakened.

## Code Reviewer B Fresh

Review implementation diff, original tickets, architecture summary, and test results only. Focus on correctness, security, maintainability, and hidden scope creep.

## Documentation Reviewer A Contextual

Review docs diff/waiver against final implementation and prior documentation issues.

## Documentation Reviewer B Fresh

Review docs from user perspective with original tickets and final implementation summary only.
