# Rounds and dispatch

For the ticket orchestrator: pin a run, bind inputs and prepare dispatches. Examples write `$F` for the factory CLI: `.software-factory/bin/factory` in an installation, `src/bin/factory` in a source checkout ([CLI](../factory-records.md#cli)).

## Pin, bind, and dispatch

For `round create`, supply `--inputs DRAFT` for production or `--review-inputs DRAFT` for review instead of `--binding` and `--manifest`. Write the draft in assigned scratch space. Choose ordered retained paths relative to the delivery root and any decision-specific fields (snapshot, revision, proof, slices, technical artifact). For example:

```json
{"requirements":["inputs/round-01/evidence/ticket.md"],"artifact":["architecture/round-01/evidence/design.md"],"technical_artifact":"architecture/round-01/evidence/design.md","evidence":[]}
```

Omit `producers`. The CLI verifies the selected files and retains `binding.json` beside the round. Review creation includes the accepted producer originals in brief order. Use the returned `binding` and review `manifest` to check the gate and close the ticket. For preflight capture before inputs exist, create an `inputs` round with an empty selection (`requirements`, `artifact` and `evidence` each `[]`).

Prepare the required files under the pinned delivery root before hashing. A binding manifest has ordered lists of retained `{ "path": "relative/to/delivery-root", "sha256": "lowercase SHA-256" }` objects:

```json
{"requirements":[{"path":"evidence/requirements.md","sha256":"<64-hex>"}],"artifact":[{"path":"code.patch","sha256":"<64-hex>"}],"evidence":[{"path":"code/round-01/evidence/test.log","sha256":"<64-hex>"}]}
```

Optional `revision` and `baseline_revision` identify exact commits or scoped snapshot digests; both participate in the binding digest when present. Inspect validates each retained original and returns `.data.binding`:

```sh
F="$PWD/.software-factory/bin/factory" # source checkout: src/bin/factory
"$F" --root "$PWD" run init RUN-ID TICKET-ID
"$F" --root "$PWD" run route RECORD --mode full --predecessor present --reason 'Shared interface change'
"$F" --root "$PWD" binding inspect RECORD MANIFEST.json
# After architecture and whole-ticket test gates pass, with a non-owner author:
"$F" --root "$PWD" round create RECORD code 1 --scope ticket --mode full \
  --decision 'Does the implementation satisfy the agreed criteria?' --binding BINDING_SHA
"$F" --root "$PWD" dispatch prepare ROUND_FILE author \
  --prerequisite compile --assignment author-1 --attempt 1 --body dispatch.md
"$F" --root "$PWD" dispatch inspect DISPATCH.md
```

Use the returned pinned record, round and dispatch paths. `round create` records a decision and digest; it does not decide whether either is adequate. `dispatch prepare` immutably registers the assignment and exact outcome destination, and names the session that runs it (`writer`, see [session names](../factory-records.md#session-names)). `dispatch inspect` verifies identity against the round ledger. For post-author review pass `--manifest MANIFEST` to `round create` with the accepted `producers` references; see [gates](gates.md) for snapshot and staged proof contracts and [closure](../factory-closure.md) for the report.

Increase round numbers within each gate and scope, including producer rounds. Gaps are allowed; backfilling is not. A review's `prerequisites` maps each earlier review path to its binding and ordered verdict digests at creation. A later acceptance does not rewrite this snapshot; renew stale dependent reviews. Malformed references or decreasing ordinals stop resume with `invalid_round`. Decisions pinned by correction or drift and replacement approvals pinned at escalation are frozen: no new assignment, reservation or acceptance.

Verdict digests follow assignment order, not acceptance time. A late earlier attempt may insert a digest between retained approvals. Keep all of them for provenance, but count only the latest attempt per seat for approval and correction routing. Resume preserves historical `approved_inputs` and `approved_tests` if their bindings and ordered digests still match the retained originals. New production and advancement require the exact current approvals; renew affected work without rewriting history.

## Observed checks

`dispatch prepare --check FILE` binds a check to an implementation dispatch: `{"setup": ARGV or null, "test": ARGV, "report": {"format": "junit", "path": RELATIVE_PATH}, "timeout_seconds": N}`. The test command must name an approved test path, as an argument or `path::selector`; any report format but `junit` is refused as `unsupported_runner`. The worker runs it with `factory_run_check` (`assignment run-check DISPATCH`). The factory runs setup, then the test, in the worktree with no shell and the bound timeout per phase. It retains their output and the report, removes the report from the worktree, and writes a check receipt beside the dispatch. Receipts are numbered and never edited; a later run adds one. Runs of one dispatch share the report path, so they take turns: a second `run-check` waits on the run lock `<dispatch>.check.lock` until the first has published, then runs and takes the next number.

The Assignment decides whether the latest receipt is fresh proof, and `run-check` returns the same answer for the run it just made: `passed`, `cause`, `action` and `reason`. Any implementation dispatch that binds a check completes only on a fresh receipt, and publication attaches its retained output to the outcome. An authored log, a copied or renamed report, a receipt of another dispatch, attempt or execution, and a repeated receipt never count. Act on `action`:
- `run_check`: no fresh run for the current bytes, for example after a product change. Run the check again.
- `implement`: the test command failed or the report shows failures or errors. Fix the implementation, or report `NO_PROGRESS` citing the retained output.
- `repair_setup`: setup failed, no readable report, no test case, or every case skipped. Repair the setup or the binding, or report the impediment.
- `restore`: the approved tests changed, or the run changed product files. Restore them; a run with ambiguous effects is never proof.

A receipt has the trust of the delivery root it sits in, and the factory cannot observe effects outside the worktree.
