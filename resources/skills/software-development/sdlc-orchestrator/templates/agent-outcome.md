# Agent Outcome

Start with `factory_assignment_context`. Prefer `factory_submit_outcome` for completed work or `factory_report_blocker` when work cannot proceed. Use `factory_capture_evidence` to retain files before teardown. Reviewers use [review-verdict.md](review-verdict.md), including when blocked.

For an authored plan, matrix or design, submit its exact text as `evidence_content` alongside your summary `body`. For early capture use `factory_capture_evidence` with `content` (text) or `evidence` (a file path). For executed checks, redirect the run's output to a file in your scratch directory and pass that file as `evidence`: only a captured output file is execution proof. Text you type, including a pasted copy of the output, never is. When the dispatch binds a check, run it with `factory_run_check`: only that observed run proves it, and publication attaches it. The factory derives identity, destination, digests and provenance. Never write the original yourself. Reply with the returned outcome path and status. `COMPLETE` does not approve a gate.

CLI fallback (choose one disposition):

```sh
factory --root "$WORKTREE" assignment context "$DISPATCH"
factory --root "$WORKTREE" assignment capture "$DISPATCH" --evidence check.log
factory --root "$WORKTREE" assignment run-check "$DISPATCH"   # only when the dispatch binds a check
factory --root "$WORKTREE" assignment complete "$DISPATCH" --body body.md --evidence-ref "$RETAINED_PATH"
factory --root "$WORKTREE" assignment block "$DISPATCH" --body body.md
```

Repeat `--evidence FILE` for raw files or `--evidence-ref PATH` for delivery-root-relative retained files. Completion requires evidence; for a design or plan include the document itself. When blocked, include available partial evidence and explain what is missing, its impact and the decision or access needed. Retry only with identical inputs.

The receiving orchestrator saves `handoff validate ROUND_FILE ASSIGNMENT ATTEMPT > "$SCRATCH/validation.json"` in the assigned `scratch_dir` and inspects the complete successful JSON and `judgment_required`. After independently examining the actual writer, allowed changes, original, completeness and evidence, only the orchestrator runs `handoff accept ROUND_FILE ASSIGNMENT ATTEMPT --writer OBSERVED_WRITER --validation "$SCRATCH/validation.json"`. No author, reviewer or worker may accept their own handoff.

## Outcome body

Artifact: `<revision or scoped change and its purpose, or none + reason>`

Evidence: `<what the observations establish and their limits, or none + reason>`

Blockers: `<unresolved condition and decision/input needed, or none>`

## Implementer

Full code authors and fixers: identify the approved matrix and baseline used; explain any isolated reapplication. The factory carries `approved_tests` from the dispatch.

- Scoped implementation diff: `<changes and scope; attach the diff>`.
- Documentation: `<ordinary docs in the bound diff, or reason no changes are needed>`.
- Actual result for each relevant check: `<command; observed loaded inputs and versions; setup result or reused preflight reference; behavior result or reason not run; attach retained output>`. Use the [execution boundary check](../workflow.md#execution-boundary-check). On light, include applicable baseline evidence separately from delivered verification.

## Fixer

- Original findings addressed: `<verdict path and finding IDs → correction; unresolved items → Blockers>`.
- Corrected artifact and reruns: `<attach scoped diff or snapshot; applicable check results and retained output, with loaded inputs and separate setup and behavior results as above>`.
- Test fix only: when the staged plan disposition warrants a revision, include the corrected plan and exact binding, with execution marked not run. For test changes outside the plan-only round, include the corrected acceptance mapping and applicable baseline evidence using the [test matrix](test-matrix.md). Preserve the earlier plan or matrix unchanged.

## Documentation author

- Implementation revision: `<exact commit or attached scoped snapshot/diff>`.
- Documentation: `<named material decision, attached scoped docs diff and implementation binding>`.
- Checks: `<commands, results and attached output, or none + reason>`.
