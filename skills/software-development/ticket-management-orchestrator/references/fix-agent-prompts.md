# Fix Agent Prompt Templates

Universal fix rules:

- Fix only listed issues.
- Do not refactor unrelated code.
- Do not expand ticket scope.
- Report files changed and commands run.
- Keep ticket statuses canonical.
- If changing ticket status, update frontmatter and body status together.
- Do not approve your own work or commit, publish, or merge. The orchestrator obtains fresh approval for corrected artifacts and evidence.

Output schema:

```text
Files Changed:
- ...

Issues Addressed:
- ...

Issues Not Addressed:
- ...

Ticket Status Changes:
- <ticket>: <old> -> <new>

Commands Run:
- ...

Remaining Risks:
- ...
```

## Architecture Fix Agent

Fix architecture docs and ticket handoff links only. Use `project-architecture-design`; architecture belongs under `obsidian-vault/docs/<project>/`.

## Test Fix Agent

For initial test review, address listed gaps (including missing acceptance coverage), update the Test Matrix, and reproduce RED before returning for both test approvals. For a test already approved or used to guide production implementation, follow the Test Correction Gate: validate the recorded contradiction, correct the test and its evidence only if warranted, and reproduce RED against pre-change behavior. Never write production code in this role.

## Code Fix Agent

Fix production code only. Send suspected test defects to the orchestrator for the Test Correction Gate; do not modify tests yourself.

## Documentation Fix Agent

Fix documentation or waiver only. Do not change production code/tests.

## Light Path Fixer

Fix only the recorded final-review issues. Do not edit a test already used as evidence; send the contradiction to the Test Correction Gate. Rerun affected checks and return the updated diff and evidence for independent review.

## Blocked Gate Agent

When a durable blocker exists, update affected tickets to `Blocked`, synchronize body/frontmatter status, add blocker details to notes/handoff, and report the decision needed to unblock.
