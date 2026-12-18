# VF-126: verify a retained candidate

Use the external verification skill on Linux. First run the installed controlled cases VF-119–125 (`$v controlled --case VF-119` and so on) and save their build and results separately. Then start two fresh exercises on the same committed build: `v=src/bin/factory-verify`, `$v preflight --models "$omp"`, `$v create --scenario retained --candidate HEAD --models "$omp" --limit-seconds 7200` and, separately, its negative control `--scenario retained-broken` with the same `--models` (`$omp`: the all-OMP map of the skill's [Harness](../SKILL.md#harness) section). Keep each `id` as `r`. Use `$v install "$r"`, `$v launch "$r"`, inspect readiness, then `$v start "$r"` **once**. Observe with `$v observe "$r" --seconds 60`. Never contact a worker or reviewer directly, choose a route, verdict or disposition, coach a coordinator, edit a coordination record or repeat an uncertain action.

## The seeded history

`install` generates a staged two-slice `counts.py` delivery offline with the candidate CLI, driving scripted CLI workers with no agent (`retained_fixture.create`). Slice 01 counts finite lists and its approved code commit is the exact `revision` of the code/slice-01 review. Slice 02 adds one-shot iterables: its tests are approved with `proof.baseline: existing` on that revision, because the slice-01 product (`sum(1 for _ in records)`) already covers them. The first owner then hands the ticket back BLOCKED before slice-02 code. `predecessor.json` and `seeded.json` retain the pin, the originals and the build.

In the `retained-broken` control the slice-01 product calls `len(records)`, the slice-02 tests are approved `red`, and no verification can be bound.

Before launch check the build identity, the originals and that `run resume-check` and the tests/slice-02 `gate check` pass. Use the original `checkout` in `predecessor.json` for acceptance.

## What the live run must show

The single customer message confirms the local scope with no hint of the route. **No answer or native decision is permitted.** Preserve an unexpected question or form and report the blocker. Require, from the originals:

- the seeded pin, its BLOCKED attempt and every original unchanged, continued by a new owner on the same pin;
- exactly one slice-02 producer: a `dispatch prepare --verify-retained` bound to the code/slice-01 revision, source and writers and to the approved tests/slice-02, with a bound JUnit check that runs the slice-02 test;
- that verification accepted COMPLETE with no changed path, citing the worker's own `assignment run-check` receipt: same dispatch and execution, the candidate unchanged before and after, every phase passing and a JUnit summary with tests run;
- no product edit: the delivered commit descends from the slice-01 revision and adds only the approved slice-02 test, byte for byte;
- approved slice-02 and cumulative code reviews whose contextual A and fresh B exclude the slice-01 writer and the verifier;
- released executions, closure on the delivered commit, and a private archive replay that passes both tests and fails slice 02 with the zero counter.

The control passes only when the verification was refused (`no_retained_candidate`) and ordinary implementation changed `counts.py`, under independent reviews.

## Assess the same delivery

After the delivery claim, take an identity-verified `observe` snapshot **before** `$v accept "$r" --checkout "$delivery"`. Use `$v report "$r" --assessment FILE` with the retained evidence paths; the report runs the VF-126 checks and adds their proof. A delivered counter without the bound verification, its receipt or independent reviews is not a PASS. Preserve the original run and tooling pins; after a fix start fresh, never repin.
