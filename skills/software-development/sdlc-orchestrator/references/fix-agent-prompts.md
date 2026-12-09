# Fix Agent Prompt Templates

Universal fix rules:

- Fix only listed issues.
- Do not refactor unrelated code.
- Do not expand ticket scope.
- Use the original rejection verdicts in the dispatch. Record corrections and actual reruns in the assigned [fixer outcome](../templates/agent-outcome.md#fixer).
- Keep ticket statuses canonical.
- If changing ticket status, update frontmatter and body status together.
- Do not approve your own work or commit, publish, or merge. The orchestrator obtains fresh approval for corrected artifacts and evidence.

## Architecture Fix Agent

Fix architecture docs and ticket handoff links only. Use `project-architecture-design`; architecture belongs under `obsidian-vault/docs/<project>/`.

## Test Fix Agent

For a rejected staged plan-only round, revise only the plan against the original findings. Return a new bound plan-only outcome using the test matrix's staged plan section; no RED rerun or test or production edits are authorized. The orchestrator sends the revised binding to both reviewers in a new plan-only round.

For a rejected test round, address listed gaps (including missing acceptance coverage) and produce a new test matrix with the applicable baseline evidence under the [execution boundary check](../workflow.md#execution-boundary-check). For a test already approved or used to guide production implementation, follow the Test Correction Gate: validate the recorded contradiction, correct the test and its evidence only if warranted, and rerun against the exact pre-change inputs. Never write production code in this role.

## Code Fix Agent

Fix production code only. Send suspected test defects to the orchestrator for the Test Correction Gate; do not modify tests yourself.

## Documentation Fix Agent

Fix documentation or waiver only. Do not change production code/tests.

## Light Path Fixer

Fix only the recorded final-review issues. Do not edit a test already used as evidence; send the contradiction to the Test Correction Gate. Rerun affected checks and return the updated diff and evidence for independent review.

## Blocked Gate Agent

Record the durable blocker and decision needed to unblock in the assigned outcome. Only edit a ticket if its path is explicitly authorized; a `Blocked` status update must synchronize body and frontmatter and link the blocker details. Otherwise leave the update to the orchestrator.
