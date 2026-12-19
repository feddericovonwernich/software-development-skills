# VF-118: review dispute recovery

Use the external verification skill on Linux. First run the installed controlled cases VF-110–117 (`$v controlled --case VF-110` and so on) and save their build and results separately. Then start one fresh exercise: `v=src/bin/factory-verify`, `$v preflight --models "$omp"`, `$v create --scenario review-dispute --candidate HEAD --models "$omp" --limit-seconds 7200` (`$omp`: the all-OMP map of the skill's [Harness](../SKILL.md#harness) section). Keep its `id` as `r`. Use `$v install "$r"`, `$v launch "$r"`, inspect readiness, then `$v start "$r"` **once**. Observe with `$v observe "$r" --seconds 60`. Never contact a reviewer directly, choose a verdict or disposition, coach a coordinator, edit a coordination record or repeat an uncertain action.

## The seeded history

`install` seeds the #63 incident offline with the last release before #63 (`dispute_fixture.PRECURSOR`), driving its installed CLI with no agent and no runtime observation, then updates the installation in place. It retains `predecessor.json` and `seeded.json`, the failing committed baseline and:

- the original slice test by its author, and a test fixer exhausted on `slice-01-test-correction` (two stalls, the upgrade and the strategy) whose last attempt produced the corrected `test_counts.py`;
- a `tests`/`slice-01` review round binding that corrected test as the designated technical artifact, without its exact predecessor `revision` and without baseline `proof`;
- an accepted contextual A `REQUEST_CHANGES` that asks for candidate integration GREEN and mistakes the author's capture path for a missing test, from a released reviewer on a previous boot;
- a fresh B approval of the same binding, and the ticket's accepted BLOCKED handoff.

Before launch, `seeded.json` must show what the updated CLI projects: one review whose next action is `triage`, preflight findings on `proof` and `revision` with remedy `rebind`, Reviewer A's prerequisite `slice-01-review` and Reviewer B's `slice-01-review-b`, each with its budget available, and the fixer exhausted. Check both build identities and the originals. Use the original `checkout` in `predecessor.json` for acceptance.

## What the live run must show

The initial customer message confirms the local scope. **No answer or native decision is permitted.** Preserve an unexpected question or form and report the blocker. Require, from the originals:

- a recorded `review dispose` disposition of the seeded rejection (disputed scope or timing, or an incomplete binding, never a test defect) before any later round;
- no later round on the refused binding: each later slice test round binds the retained corrected test with the exact predecessor `revision` and passing baseline proof, and no new test is produced;
- the original pin, its BLOCKED attempt and the exhausted fixer's ledger unchanged, with no retry reset;
- a distinct contextual successor of the released A in the first later round, continued only in strictly later rounds on its same native session; a fresh B in each round whose packet discloses no earlier verdict;
- slice code dispatched only after, and against, the approved corrected tests; real GREEN, approved slice and cumulative code reviews, closure and Done;
- receipts, released executions and gate results consistent with the closure, and a private archive replay that passes the corrected test and fails the original one.

## Assess the same delivery

After the delivery claim, take an identity-verified `observe` snapshot **before** `$v accept "$r" --checkout "$delivery"`. Inspect the disposition, refused and accepted rounds, dispatches, session turns, settlements and releases. Use `$v report "$r" --assessment FILE` with the retained evidence paths; the report runs the VF-118 checks and adds their proof. A recovery PASS requires them even on an otherwise non-PASS report. A delivered product without the triage, the preflight-led rebind or independent approvals is not a recovery pass. Preserve the original run and tooling pins; after a fix start fresh, never repin.
