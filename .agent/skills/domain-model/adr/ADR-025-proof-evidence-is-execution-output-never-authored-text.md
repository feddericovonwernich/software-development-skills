# ADR-025: Proof evidence is execution output, never authored text

## Status

Accepted

## Date

2026-12-17

## Context

#71 (EP-046) says that a declared exit status, an authored log or a renamed copy is not proof that a check ran. The VF-118 live run on `bc52448` delivered a correct product, but its code/slice-01 binding cited, as `proof.setup_evidence` and `proof.behavior_evidence`, `code/slice-01/round-01/evidence/authored/<digest>/evidence.md`. That file is an authored capture: text the worker typed through the evidence tool, with literal `\n` sequences. The real run output existed only in a coordinator note, `candidate-resume.txt`. `round create`, the reviewers' `dispatch prepare` and `reserve`, `review check` and `gate check` all accepted the binding. Only the scenario verifier refused it.

Two rules answered the same question, "is this retained evidence execution output?", and disagreed:
- **Progress** (`cli/_publication.execution_proof`) credits only a non-authored capture under `evidence/<digest>/`. It refuses an authored capture, a second capture of the same authored bytes, a worktree snapshot and blank output. Since ADR-023, an observed check's retained outputs are the strongest form of that proof.
- **Staged proof** (`delivery/gate/model/preflight.py`, `proof_findings`, ADR-018) accepted any path bound in the round.

The VF-001 live run showed a second shape. The coordinator saved its own replay output with `factory evidence capture RECORD SOURCE <round>/evidence/replay.txt`. That is a file it chose the name for, not filed under its digest. Its code rounds were cumulative, whose proof the staged preflight does not check. But its slice tests round cited `tests/slice-01/round-02/evidence/predecessor.txt`, written the same way, as baseline proof.

## Options

### Where the predicate lives

- **Copy the progress check into the gate.**
  - Pros: no new module.
  - Cons: two copies of one rule, the shape behind #63 and #71.
- **One pure predicate in Assignment's model, which owns evidence and progress. The CLI observes the facts, and both progress and the gate proof ask it.**
  - Pros: one answer. GateRound may use Assignment's API (layer order).
  - Cons: the CLI has to observe facts for every evidence path the review walk sees.

### How records replay (ADR-006)

- **Apply the rule to every binding.**
  - Pros: one answer everywhere.
  - Cons: rounds a previous release created and reviewers approved would fail `gate check` and closure. VF-118's own history is one of them.
- **Apply it only to bindings created after a release date or build.**
  - Cons: the round records no reliable creation build, and the clock is not a model input.
- **Have round create stamp the rule on the review round; unstamped rounds keep their answer.**
  - Pros: explicit and replayable. A missing field means the old rule, so the field is optional on read.
  - Cons: a round with a hand-edited stamp would change its answer. Records are guarded like every other original.
- **Stamp it inside the binding (`binding.json`) instead of the round record.**
  - Cons: the binding's digest is what reviewers and `gate check` are pinned to. With `--manifest`, the coordinator computes that digest before round create runs, so round create cannot add the field without changing the binding.

### A capture under a chosen name (VF-001)

- **Accept any capture that is not in `authored/`.**
  - Pros: VF-001's coordinator replays pass as they are.
  - Cons: VF-118's coordinator note `candidate-resume.txt` was captured exactly that way. The factory cannot tell a replay saved under a chosen name from a note, so this would accept the incident's note. It would also differ from progress, which never credited such a capture.
- **Refuse it, and make the legitimate route as short: capturing into the evidence directory itself files the output under its digest.**
  - Pros: one standard with progress. The coordinator keeps the same command, naming the directory instead of a file.
  - Cons: a coordinator who saves a replay under a name must capture it again before binding it as proof.

## Decision

- `delivery/assignment/model/evidence.py` owns `execution_output(path, digest, *, authored, empty)`. It returns `None` for execution output, or the reason it is not:
  - `authored`: under `evidence/authored/`, or an authored capture of the same bytes sits beside it;
  - `not_captured`: not `<round>/evidence/<digest>/<name>`. This covers a worktree snapshot, a capture under a chosen name, and another digest;
  - `empty`: blank bytes.

  Execution output is therefore a run's output file captured under its digest: a worker's `--evidence` capture, `factory_capture_evidence` with a file, the outputs `factory_run_check` retains (ADR-023), or a coordinator's `evidence capture RECORD FILE <round>/evidence`. `cli/_publication.evidence_facts` observes the two facts. Progress (`execution_proof`) asks the predicate and also requires the dispatch's own round. Its answers are unchanged.
- GateRound asks the same predicate in `proof_findings` for every `*_evidence` field of a bound `proof`. These are the baseline setup and baseline fields of a tests decision, and the setup and behavior fields of GREEN. All of them claim an observation. A field that is not output gets the finding `{code: 'evidence_authored', field, reason, remedy: 'new_proof'}`, whose reason names the cause. It is a proof finding, so `check_proof`, `renewed` and `verify_sequence` refuse with its message, and round create, reviewer prepare, inspect and reserve, `review check` and `gate check` agree (ADR-018). The review producer walk passes the facts to the model as `evidence_origins`, for every evidence path it observes.
- `round create` stamps `proof_rule: 2` (`PROOF_RULE`) on each review round it creates. `proof_outputs(current)` applies the rule only to a stamped round. An unstamped round, which an earlier release created, keeps its earlier answer at `gate check` and closure.
- `factory evidence capture RECORD SOURCE <round>/evidence` names the evidence directory and retains the file under its digest. This is the coordinator's route for a check it ran.
- Cumulative code rounds and checklist evidence are outside the staged proof, so they are not asked. VF-001's cumulative replays under chosen names are unaffected.

## Consequences

- Positive: VF-118's binding is refused at round create with `evidence_authored` on both GREEN fields, before any review is spent. A historical unstamped round with that binding still passes `gate check`. Both cases, and a coordinator replay that is refused under its chosen name and accepted from the evidence directory, are in `tests/decisions/test_proof_evidence_decision.py`. The predicate is in `tests/delivery/test_assignment_evidence.py`, and the findings are in `tests/delivery/test_gate_preflight.py`.
- Positive: the worker packet, the outcome template, the shared workflow, the Herdr orchestrator skill and the closure doc say that check output is captured from the run's output file, never typed. The VF-118 verifier's `_passed` keeps refusing typed text, and a regression covers the escaped-newline form.
- Negative: `review check` and `gate check` output gains `evidence_origins`. The review walk reads the start of each observed evidence file.
- Negative: a coordinator who binds a note or a capture under a chosen name as staged proof must capture the run's output file again and open a new round. The fixtures that captured logs under chosen names now capture into the evidence directory (`tests/support/closure_reviews.py`).
- Limit: like progress, the factory cannot tell a file's origin. A writer who saves typed text to a file and captures it as a file passes the predicate. Only an observed check (ADR-023) proves that the factory saw the run.
