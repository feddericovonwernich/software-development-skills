# Review Verdict

Write `verdict.md` to the exact seat attempt path in the dispatch. Do not edit the reviewed artifact, evidence, round record or other outcomes or feedback. Light uses this same template with one independent reviewer per round.

Run / Ticket / Gate / Scope / Round / Seat / Assignment / Attempt: `<copy the recorded dispatch values>`

Author: `<independent reviewer identity and role>`

Factory Build: `<reviewer's build from SOFTWARE_FACTORY_BUILD, or unknown>`
Factory Source Revision: `<reviewer's SOFTWARE_FACTORY_SOURCE_REVISION, or unknown>`

Status: `COMPLETE | BLOCKED`

Decision and binding: `<decision named in the dispatch, criteria, and exact bound requirements, artifact and technical evidence reviewed>`

Artifact: `<exact reviewed commit SHA and scope, or reviewed snapshot/diff paths and digests; if unavailable, none + reason>`

Evidence: `<reviewed technical evidence paths and hashes, or none + reason>`

Blockers: `<what prevents review from completing, or none>`

Verdict: `APPROVED | REQUEST_CHANGES | BLOCKED`

Approved content: `<decision and exact binding above, only for APPROVED; otherwise none>`

`COMPLETE` with `REQUEST_CHANGES` records a completed review, not approval. Use `BLOCKED` for both fields if missing or insufficient inputs prevent a verdict on the merits.

## Findings

- `<finding ID>` — `<critical | important | minor | question>`: `<observation and concrete location or evidence>`.

## Required fixes

For a proposed blocker, name the exact criterion, demo step, gate or safeguard, the concrete harm or false result within the approved exposure, and the earliest milestone it would block. Surface unresolved scope rather than narrowing a commitment. Record safe out-of-scope concerns as nonblocking findings.

- `<finding ID; criterion, gate, or safeguard; what cannot advance; required correction and observable result that resolves it, or none>`.

Ticket status recommendation: `<keep In Progress | mark Blocked | ready for next gate or closure>`
