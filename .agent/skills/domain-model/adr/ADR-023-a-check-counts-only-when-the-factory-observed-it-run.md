# ADR-023: A check counts only when the factory observed it run

## Status

Accepted

## Date

2026-12-17

## Context

#71 (EP-046). On ACS-T-002 the worker ran the pinned test, which passed. It reported the pass and retained the log. Nothing the factory kept could tell that log from an authored file, a copy of an earlier run, a renamed report or a build that ran no test. Execution proof (`_publication.execution_proof`) asks only that a retained file is nonempty, captured under its digest, not authored, and not a copy of changed product bytes. That is enough to refuse prose, but not to show that the approved test ran on this candidate and passed. #71 asks for the minimum factory-observed execution receipt:
- It binds the attempt, the approved invocation and inputs, the candidate and the observed results.
- It refuses a declared status, an authored log, a renamed copy, a build-only pass and a skipped or empty suite.
- It tells a genuinely new run with identical output from a replay.
- It never runs an unapproved command, and never grants write permission.

The proof decision has to be one the later steps can ask unchanged: ADR-021's completion requirement (`proof: observed_check`) and the verification of a retained candidate (ADR-022).

## Options

- **Parse the worker's retained output for a pass.**
  - Pros: no new command or record.
  - Cons: the worker chooses what to retain, so it can author, copy or rename anything. This is the evidence that already failed in #71.
- **Have the worker declare the command and its exit status, and check the declaration.**
  - Pros: small.
  - Cons: still a claim. The factory never saw the run, so it cannot tell a replay from a new run.
- **Bind the check at dispatch, run it in the factory, and keep a receipt the Assignment judges.**
  - Pros: the coordinator binds the command before execution, and the CLI checks that it names an approved test. The factory starts the processes, observes their exit status and reads the report itself. The receipt binds the dispatch, the execution, the tests and the candidate before and after the run, so a copy, a replay or another attempt's run is refused. One decision answers for `run-check`, checkpoint publication and the steps that follow.
  - Cons: a new command, record and native tool. Only runners that write JUnit XML are supported. A run is a real process with a timeout, so the native call has no short default limit.

## Decision

Bind, run and judge.

- **Binding.** `dispatch prepare --check FILE` binds `{setup: argv | null, test: argv, report: {format: 'junit', path}, timeout_seconds}` to an implementation dispatch (author or fixer, code or final). `check_binding` in `delivery/assignment/model/checks.py` refuses:
  - another lane or gate;
  - any field other than those four;
  - an argv that is not a nonempty list of strings;
  - a report path that is not relative, or that is an approved path;
  - a timeout outside 1 s to 6 h;
  - a test command that names no path the dispatch protects as approved, as an argument or as `path::selector`.

  Any format other than `junit` is `unsupported_runner`. The dispatch body gains an `## Observed check` section that tells the worker to use `factory_run_check`.
- **Running.** `factory assignment run-check DISPATCH` (`cli/_observed_check.py`) checks the worker's authority as every submission does. It refuses a dispatch with no check (`no_check`), and a report path that is tracked or passes through a symlink. Then it:
  1. clears an earlier report;
  2. digests the bound approved tests and the candidate;
  3. runs setup, then test, through the runtime adapter `runtime/_process.py`: no shell, stdin closed, its own process group, the bound timeout for each phase;
  4. retains each phase's output and the report as evidence, and removes the report from the worktree;
  5. digests the candidate again;
  6. under the execution fence, publishes the next receipt `<dispatch>.check.NNNNNN.json`, and retains a copy of it as evidence.

  It returns the decision on the run it just made.
- **The receipt** is Assignment's record. `records.py` writes and reads it (`check_receipt_text`, `check_receipt_sequences`, `read_check_receipt`). Its fields are exactly:
  - `dispatch_sha256`, `execution_id`, `generation`, `sequence` and `nonce`;
  - `check`, the binding it ran;
  - `candidate_before` and `candidate_after`: HEAD and every product path that differs from it, uncommitted and untracked included, the report path excluded;
  - `tests_sha256`;
  - `phases`, each with its argv, exit code, whether it timed out, and its retained output;
  - `report`, with its retained copy and its `junit_summary`.
- **The decision.** `check_receipt_proof(dispatch, receipt, observed)` judges the latest receipt against what the caller observes now:
  - the dispatch digest;
  - the execution;
  - the current candidate;
  - the nonces of earlier receipts;
  - the current digests of the retained outputs;
  - the summary recomputed from the retained report;
  - the retained copy of the receipt.

  The receipt is fresh proof only when all of these hold:
  - its sequence and nonce are its own, and its dispatch and execution match;
  - its check is the bound check, and its tests digest is that of the protected approved bytes;
  - its retained outputs are unchanged;
  - every phase exited 0 without a timeout;
  - `candidate_before == candidate_after ==` the current candidate;
  - the JUnit report shows `tests >= 1`, `failures == 0`, `errors == 0` and `skipped < tests`.

  `junit_summary` counts test cases rather than trusting attributes. It keeps a suite's declared failures and errors when they are higher, and refuses DTDs. Otherwise the decision returns the cause and the next action:
  - `run_check`: `missing_receipt`, `invalid_receipt`, `replayed`, `other_dispatch`, `other_execution`, `wrong_invocation`, `outputs_changed`, `stale_candidate`.
  - `restore`: `tests_changed`, and `effects`, a run that changed the candidate.
  - `repair_setup`: `setup_failed`, `report_missing`, `no_tests`, `all_skipped`, `unsupported_runner`.
  - `implement`: `test_failed`, `tests_failed`.

  A fresh decision returns the digests that prove execution (the receipt copy, the outputs and the report) and the evidence references the outcome carries.
- **Crediting.** `progress_decision` asks `check_receipt_proof` in one place. When a checkpoint that binds a check advances, the receipt replaces worker-chosen execution proof. A refusal is `continuation_required` with the decision's reason. A fresh receipt sets `execution_proof` to its digests, records `check_receipt` in the outcome's progress, and publication attaches the receipt's evidence to the outcome. `NO_PROGRESS` and `PARTIAL` keep their diagnostic contract. They may cite a failed run's retained output.
- **Native.** `factory_run_check` is a producer tool with no parameters. It passes the tool's abort signal and no default call timeout: the bound check's own timeout bounds the run. It knows no record name or rule. `factory_submit_outcome` says that a bound check is proven only through it.

## Consequences

- Positive: an authored, copied or renamed report never proves a bound checkpoint. The same holds for a receipt of another dispatch, attempt or execution, a replayed receipt, a changed invocation, a build that ran no test, an empty or skipped suite, a nonzero test or wrapper, a failed setup and a run that changed the product. A second genuine run with byte-identical output gets a new nonce and receipt, and is credited. VF-122 (`tests/delivery/test_observed_check.py`) exercises each through the CLI. `tests/decisions/test_check_receipt_decision.py` varies one fact at a time and checks that `run-check` and publication agree.
- Positive: ADR-021 and ADR-022 ask `check_receipt_proof` as it is. A completion requirement of `observed_check`, or a verification of a retained candidate, supplies its own bound candidate in `observed`.
- Limit: a receipt has the trust of the delivery root it sits in. A writer that can bypass the write guard and edit the delivery root can forge one consistently. The retained copy and the recomputed summary refuse a careless edit, not a determined one.
- Limit: the factory observes the processes it starts, their output, the report and the worktree's product bytes. It cannot observe effects outside the worktree, such as network calls, services or files elsewhere. A check that relies on them proves only what its report shows.
- Limit: JUnit XML is the only supported report in this version. Other runners are refused as `unsupported_runner`; adding one is a new decision.
- Negative: on an ordinary (non-checkpoint) implementation dispatch, this release retains receipts and returns their decision, but publication does not yet require them. The completion requirement (ADR-021) and verification (ADR-022) make that dispatch-wide.
- Negative: the run takes as long as the check. The native call has no default timeout, and `run-check` holds the execution fence only while it publishes the receipt.
- Amended: runs of one dispatch are serialized. Every run of a dispatch writes the same bound report path, so a second run that cleared it, or removed it after retaining it, could delete or take the first run's report before the first had read it; under load VF-124's concurrent runs then failed with `filesystem_error`. `run-check` now holds a blocking run lock, `<dispatch>.check.lock` beside the dispatch, from clearing the report through execution, retention, the report's removal and publication. A second run waits, then runs and takes the next sequence. The lock is its own file, not the execution fence: it is always taken first, and the fence only inside it to publish, so a run never waits on a fence while holding what the fence holder needs. Runs of different dispatches still run in parallel.
- Unchanged: a checkpoint without a check keeps its execution-evidence contract, and historical dispatches and outcomes replay as before. `check` and `check_receipt` are new optional fields.
