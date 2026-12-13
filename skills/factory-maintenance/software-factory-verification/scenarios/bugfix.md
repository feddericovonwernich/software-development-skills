# VF-002: existing CSV Reports bug fix

Select `--scenario bugfix`. The installer starts with a committed Python application, README and passing tests. Before launch, check the retained `baseline_check`: empty and blank input pass, and each nonempty report includes exactly one extra row. Installation refuses a different failure. Keep this evidence private; it is not a delivery acceptance or the team's regression proof.

## Customer authority

Send only the public request through `start`. If asked, confirm the matching fix and regression test as one local, disposable POC task for CSV Reports (CSV). Preserve the documented interface and output. Use offline synthetic data and Python 3 standard library only. Allow project notes, planning, worktrees and local commits through closure. No network services, publication, push, PR, merge or deployment. Do not specify a route, suggest a fix or disclose private inputs.

## Independent assessment

- Require a confirmed ticket and evidence the team reproduced the header error at the existing executable boundary. Expect light delivery with one independent final reviewer per round and no full-path stages. If risk changes, assess the escalation separately; it cannot qualify the light path.
- Inspect the diff and run the original and delivered tests. In an isolated copy, run the new regression against the original implementation and require a failure at the intended assertion, not a setup error. Retain both results.
- Run `factory-verify accept` on the clean committed delivery. Check exact rows, columns, line endings and exit status for empty, blank, header-only, ordinary, quoted multiline, empty-field, Unicode and repeated-header data. Verify the final gate, closure, journal and planning ticket against the originals. Product success alone is insufficient.
- Record each fresh qualification separately. Require two consecutive unaided passes on the same factory revision and verifier before declaring the scenario qualified.
