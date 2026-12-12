# Agent Outcome

Write `outcome.md` to the exact attempt path in the dispatch. Use the common header and only the applicable role section. Do not overwrite earlier outcomes.

## Common header

Run / Ticket / Gate / Scope / Round / Assignment / Attempt: `<copy the recorded dispatch values>`

Author: `<assigned writer identity and role>`

Factory Build: `<outcome author's build from SOFTWARE_FACTORY_BUILD, or unknown>`
Factory Source Revision: `<outcome author's SOFTWARE_FACTORY_SOURCE_REVISION, or unknown>`

Status: `COMPLETE | BLOCKED`

Artifact: `<exact commit SHA and scope, or scoped snapshot/diff paths and digests; if blocked without an artifact, none + reason>`

Evidence: `<retained relative paths + SHA-256 + producer factory build and source revision for raw evidence, or none + reason>`

Blockers: `<unresolved condition and decision/input needed, or none>`

## Implementer

- Scoped implementation diff: `<path and digest>`.
- Documentation: `<ordinary docs in the bound diff, or reason no changes are needed>`.
- Actual result for each relevant check: `<command; observed loaded inputs and versions; setup result or reused preflight reference; behavior result or reason not run; output retained outside teardown, path + hash>`. Use the [execution boundary check](../workflow.md#execution-boundary-check). On light include applicable baseline evidence separately from delivered verification.

## Fixer

- Original findings addressed: `<verdict path and finding IDs → correction; unresolved items → Blockers>`.
- Corrected artifact and reruns: `<scoped diff or snapshot path + digest; applicable check results and retained output, with loaded inputs and separate setup and behavior results as above>`.
- Test fix only: when the staged plan disposition warrants a revision, include the corrected plan and exact binding, with execution marked not run. For test changes outside the plan-only round, include the corrected acceptance mapping and applicable baseline evidence using the [test matrix](test-matrix.md). Preserve the earlier plan or matrix unchanged.

Keep finding and fix references here, not in the corrected artifacts or technical evidence supplied to fresh review.

## Documentation author

- Implementation revision: `<exact commit or scoped snapshot/diff + digest>`.
- Documentation: `<named material decision, scoped docs diff path and digest, and implementation binding>`.
- Checks: `<commands, results, output paths + hashes, or none + reason>`.
