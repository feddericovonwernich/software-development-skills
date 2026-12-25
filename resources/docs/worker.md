# Working an assignment

For a dispatched worker or reviewer, on either harness. `factory_assignment_context` returns your assignment. An author, fixer or verifier gets a task sheet: the task, its details, how to finish and where to work. It holds all you act on; open the dispatch file it names only to look up a revision, digest or binding. Examples write `$F` for the factory CLI: `.software-factory/bin/factory` in an installation, `src/bin/factory` in a source checkout ([CLI](factory-records.md#cli)).

## Produce

Producers submit Markdown and evidence with `factory_submit_outcome` or explain a blocker with `factory_report_blocker`. For early capture use `factory_capture_evidence`; pass its retained relative path in `evidence_refs`.

When the dispatch binds a check, run it with `factory_run_check` and act on its `action` ([observed checks](ticket/rounds.md#observed-checks)); when it passed, submit the `evidence` paths it returned as `evidence_refs`. Never type or copy a check's output: capture the file the run wrote.

The native tools have CLI equivalents, using retained paths:

```sh
"$F" --root "$WORKTREE" assignment context "$DISPATCH" --text
"$F" --root "$WORKTREE" assignment run-check "$DISPATCH"   # only when the dispatch binds a check; then complete with --evidence-ref for each evidence path it returned
"$F" --root "$WORKTREE" assignment complete "$DISPATCH" --body result.md --evidence check-output.txt
# Instead of completion when blocked:
"$F" --root "$WORKTREE" assignment block "$DISPATCH" --body blocker.md
```

## Stop with evidence

For an evidenced stop use `assignment block DISPATCH --disposition PARTIAL --handoff '{"category":"dependency_repair","reason":"Restore the failing storage contract before wiring the gateway"}' --body FILE --evidence LOG`. Other handoff categories are `authorized_pause` and `resource_limit`. If the work is still actionable, keep implementing; a partial result is not a successful milestone. Keep actual check logs in the assigned scratch directory, outside product paths. An implementation file may support the observation, but is not execution proof.

For a genuine impediment use `assignment block DISPATCH --body FILE --impediment '{"category":"dependency","operation":"compile","observation":"local module unavailable","impact":"cannot run assertions","resolution":"restore pinned dependency"}' --evidence LOG`. Categories: `missing_input`, `invalid_input`, `environment`, `dependency`, `access`, `authorization`, `conflicting_requirements`, `uncertain_effects`, `capability`, `unknown`, `missing_deliverable`. Never perform an unauthorized operation to get evidence. A missing deliverable or unsupported claim is no progress. Captured paths and log digests are facts, not proof of technical sufficiency.


## Review

Reviewers call `factory_review_source` with a `review_sources` ID (for example `S3`) and cite `current_evidence` IDs in `factory_submit_verdict` → `evidence_refs`. IDs apply only to that dispatch; refresh context on continuation. Evidence labels identify predecessor and candidate checks by revision. RED is expected on the predecessor, not the candidate. A shared log can have both roles; supporting evidence has no designated role. Inspect the actual results before deciding.

As the assigned reviewer, inspect the dispatch and decide independently. Publish from that dispatch, not a guessed verdict path:

```sh
"$F" --root "$WORKTREE" artifact verdict "$DISPATCH" --verdict APPROVED \
  --body findings.md --evidence-file check-output.txt
```

In a [checked round](ticket/reviews.md#checked-rounds) the dispatch says how to review and what a finding holds. Give each problem as an entry of `findings` (CLI: `--findings FILE`), not only in the body: only an entry gets a state.

Choose `APPROVED`, `REQUEST_CHANGES` or `BLOCKED`. The command derives the exact `verdict.md` destination, assignment, decision and binding, including approval fields for `APPROVED`. Supply raw `--evidence-file FILE` or retained `--evidence-ref RELATIVE_PATH` entries instead of retyping hashes. Only architecture or tests/plan review may substitute `--evidence-not-applicable REASON` for technical evidence. Stop on an invalid dispatch, evidence mismatch or collision; never redirect the verdict.

## Check

The checker of a [checked round](ticket/reviews.md#checked-rounds) reads both verdicts, the open items and the work, and gives each finding and item one state. It publishes with `factory_submit_ruling` (`body` and `items`); the dispatch lists what the ruling owes and how to sort it. The command refuses a ruling that leaves something without a state and names it. The CLI equivalent:

```sh
"$F" --root "$WORKTREE" artifact ruling "$DISPATCH" --items items.json --body ruling.md
```

A fixer whose task lists gaps from a ruling changes the tests, or gives the reason for each gap it leaves in `gap_reasons` of `factory_submit_outcome` (CLI: `assignment complete --gap-reasons JSON`).
