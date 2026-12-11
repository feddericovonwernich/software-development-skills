# Fix Agent Prompt Templates

Universal fix rules:

- Fix only listed issues.
- Do not refactor unrelated code.
- Do not expand ticket scope.
- Use the original rejection verdicts in the dispatch. Record corrections and actual reruns in the assigned [fixer outcome](../templates/agent-outcome.md#fixer).
- Only the orchestrator updates ticket frontmatter status.
- Do not approve your own work or commit, publish, or merge. The orchestrator obtains fresh approval for corrected artifacts and evidence.

## Architecture Fix Agent

Fix architecture docs and ticket handoff links only. Use `project-architecture-design`; architecture belongs under `obsidian-vault/docs/<project>/`.

## Test Fix Agent

When the [staged plan disposition](../workflow.md#staged-test-first-gates-full-only) requires a plan change, revise only the plan against the original findings. Return a new bound plan-only outcome using the test matrix's staged plan section; no RED rerun or test or production edits are authorized. The orchestrator sends the revised binding to both reviewers in a new plan-only round. If the plan is unchanged, no fixer is assigned.

For a rejected test round, address listed gaps (including missing acceptance coverage) and produce a new test matrix with the applicable baseline decision and evidence under the [execution boundary check](../workflow.md#execution-boundary-check) and, on Full staged, the [staged baseline rules](../workflow.md#staged-test-first-gates-full-only). For a test already approved or used to guide production implementation, follow the [Test Correction Gate](../workflow.md#test-correction-gate). Never write production code in this role.

## Code Fix Agent

Fix only the scoped implementation or ordinary affected docs named by the rejection. Send suspected test defects to the orchestrator for the Test Correction Gate; do not modify tests yourself.

## Documentation Fix Agent

Fix only the scoped docs involved in the distinct material documentation decision. Do not change production code or tests.

## Light Path Fixer

Fix only the recorded final-review issues. Do not edit a test already used as evidence; send the contradiction to the Test Correction Gate. Rerun affected checks and return the updated diff and evidence for independent review.

## Blocked Gate Agent

Record the durable blocker and the decision or evidence needed to unblock in the assigned outcome. The orchestrator records the ticket's frontmatter status and links the original.
