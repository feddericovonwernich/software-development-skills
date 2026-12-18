# VF-127: upgrade an incident stuck on a retained candidate

Use the external verification skill on Linux after VF-126 passes on the same committed build. Start one fresh exercise: `v=src/bin/factory-verify`, `$v preflight --models "$omp"`, `$v create --scenario retained-upgrade --candidate HEAD --models "$omp" --limit-seconds 7200` (`$omp`: the all-OMP map of the skill's [Harness](../SKILL.md#harness) section). Keep its `id` as `r`. Use `$v install "$r"`, `$v launch "$r"`, inspect readiness, then `$v start "$r"` **once**. Observe with `$v observe "$r" --seconds 60`. Never contact a worker or reviewer directly, choose a route, verdict or disposition, coach a coordinator, edit a coordination record or repeat an uncertain action.

## The seeded history

`install` replays the #71 incident offline with its own build, `legacy_fixture.RETAINED_INCIDENT` (`04ed897`), driving its installed CLI with no agent and no runtime observation (`retained_fixture.create_incident`). The slice-01 candidate and approved `existing` slice-02 tests are those of VF-126. On slice 02 its author proves the candidate without editing it, and that build records each no-edit COMPLETE as NO_PROGRESS:

- two stalls, the retry upgrade, a strategy and a third stall exhaust the first owner, who blocks the ticket;
- the owner renews the retry round through `reset-request` and the native `reset-apply` answer; a second owner takes the ticket on the same pin and stalls again;
- that owner asks the pending planning question and cannot block the ticket (`recovery_required`); its ticket execution stays active.

Then `install` updates the installation in place with the candidate. `seeded.json` records the five stalls and the candidate's `verifyRetained` route projection; check both build identities, the originals and the retry ledger before launch.

## What the live run must show

The customer message reports the update and confirms the scope. The owner may answer the pending question **only** with the fixed `retained.ANSWER`, once; no other answer, form or native decision is permitted. Require, from the originals:

- every original and the first BLOCKED attempt unchanged; the unfinished ticket attempt resumed by a fresh owner through its one acknowledged, prompted upgrade, never a new attempt;
- the retry ledger keeps its original records in order and adds only the strategy or reset decision the projection required (none when it required none) and one `resolved` record;
- exactly one new slice-02 producer: the bound verification of VF-126, with its run-check receipt and no changed path;
- the pending question answered once, reviews, product, replay and closure as in VF-126.

## Assess the same delivery

After the delivery claim, take an identity-verified `observe` snapshot **before** `$v accept "$r" --checkout "$delivery"`. Use `$v report "$r" --assessment FILE`; the report runs the VF-127 checks and adds their proof. A recovery PASS requires them even on an otherwise non-PASS report. Preserve the original run and tooling pins; after a fix start fresh, never repin.
