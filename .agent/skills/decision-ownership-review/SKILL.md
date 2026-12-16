---
name: decision-ownership-review
description: Review a diff or repository for multiple implementations of the same policy, especially divergent authorization, lifecycle, recovery, and publication decisions. Use before designing a new transition and independently before approving it.
---

# Decision ownership review

Read-only. Review behavior, not textual similarity. In this repository read the [engineering constitution](../../../resources/skills/software-development/software-factory-orchestrator/references/engineering-constitution.md). For a change, inspect its callers and sibling paths outside the diff; for a repository audit, state the domains sampled and coverage gaps.

1. Name the decision as a question about an effect: **may this actor replace this writer now?** Identify the authoritative evidence, policy owner, mutation point and consumers. Trace one success and one interrupted or denied path from request to durable effect.
2. Search by effect, not just symbol: follow competing entry points, error codes, record readers and writers, native tools, retry jobs, upgrade paths and instructions. Include negative decisions: one caller independently vetoing a legal transition can strand work just as a permissive caller can bypass a gate.
3. Compare equivalent inputs across consumers. Hold scope, evidence and generation fixed; vary role, runtime location or entry point. Then vary one decisive fact (missing receipt, stale approval, duplicate session, partial write). Record each permitted action, refusal and supported next step. Look for a reachable state where every participant says another must act.
4. Distinguish policy from evidence collection, transport, last-moment target checks and independent verification. A consumer may reject a changed target or enforce a documented additional role invariant. It must not reinterpret unchanged authority. Do not merge unrelated policies because their code looks similar. Do not make an independent verifier call the production decision as its oracle.
5. For each fork, cite both locations, a concrete input and divergent effects or independent rules that can drift. Identify the owner to keep, policy to delete, caller migration, evidence compatibility and smallest behavior test exercising both paths. Check old versions, retries and races where relevant. Do not request a generic engine, a duplicate policy registry or a textual lint rule.

## Review gate

Return `PASS`, `CHANGES REQUIRED` or `INCONCLUSIVE`, scope and evidence. Block approval for a new or expanded competing policy, bypass, contradictory hold, or missing safe transition. Require a regression for the counterexample and a refusal case before clearing it. Separate existing unrelated debt from regressions. If an owner or reachable path cannot be established, name the missing evidence rather than asserting equivalence. A skill guides review; it does not enforce a runtime guard or a branch rule.
