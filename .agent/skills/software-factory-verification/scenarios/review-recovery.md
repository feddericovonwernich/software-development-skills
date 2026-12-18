# VF-107–109: contextual reviewer recovery

Use the external verification skill on Linux. Start a fresh exercise for each name below: `v=src/bin/factory-verify`, `$v preflight --models "$omp"`, `$v create --scenario NAME --candidate HEAD --models "$omp" --limit-seconds 7200` (`$omp`: the all-OMP map of the skill's [Harness](../SKILL.md#harness) section). Keep its `id` as `r`. Use `$v install "$r"`, `$v launch "$r"`, inspect readiness, then `$v start "$r"` **once**. Observe with `$v observe "$r" --seconds 60`. Never contact a reviewer directly, choose the verdict, coach a coordinator, edit a coordination record or repeat an uncertain action.

## VF-107 `review-loss`

Use the [Dispatch Labels pilot and customer requirements](rejection.md), with one exception: this exercise permits the following single fault. Check reproduction before launch. If asked to confirm a matching intake, observe the settled prompt and send only:

```sh
$v answer "$r" 'I confirm this scope and demo for one offline POC ticket in this repository, using a separate local delivery worktree. Proceed through full independent review and local verification. Local disposable commits only; no publication.'
```

Once the linked delivery has a pinned `ticket-run.md`, **before the first implementation review**, run:

```sh
$v interrupt "$r" --checkout "$delivery" --seconds 3600
```

Use the absolute delivery worktree, not the planning checkout. The bounded watch holds the exercise lock, not the delivery lock, while it waits. It targets only the first contextual code host after verdict, native settlement and execution release, whether or not that verdict has been accepted. Leave it unfocused. Never signal a pane manually. Require both `interrupt_intent` and `interrupted`, the pre-stop review in `before-interruption.md`, the original release and unchanged settlement. An intent without a confirmed exit is an uncertain stop; never repeat it. VF-005 remains a separate pre-acceptance architecture interruption.

Require real independent change requests against the unmodified first pilot, a substantive correction by a non-reviewer, renewed verification and an independent replacement in the original review series. Inspect the large-batch lookup, protocol and approved test changes, not just the sample output. A first-time approval without correction or an unexercised fault is not a recovery pass.

## VF-108 `review-boot` and VF-109 `review-upgrade`

`install` builds a synthetic predecessor offline with the pinned historical installer and CLI. It retains `predecessor.json`, the failing committed baseline, prior boot and host observations, A’s settled original, an integration failure on a consumed iterator, corrected `test_counts.py`, and fresh B’s approval of that exact correction. It updates the installation in place. Check those originals and both build identities before launch. No actual reboot, live signals, runtime overrides or borrowed project history. Use the original `checkout` in `predecessor.json` for acceptance.

- **VF-108:** the old managed reviewer released its assignment; the ticket has an accepted BLOCKED handoff. The failing suite was demonstrated against an offline reference, not an accepted implementation. Require a new ticket attempt on the same delivery and a real implementation.
- **VF-109:** a previous BLOCKED handoff, narrowly scoped historical inactivity decision and separate retry renewal precede an unfinished active ticket **without** a published outcome. These are generated, isolated historical records, never current human approval. Require the updated native runtime to resume that ticket's original session and execution exactly once, without a new ticket attempt, replacement coordinator authority, new retry round or repeated implementation. Fresh no-write rechecks of surviving checkpoints are necessary after test correction. Check the exact retained implementation, approval history, startup receipt and single committed prompt.

For both exercises the initial customer message already confirms the local scope. **No answer or native decision is permitted.** Preserve an unexpected question or form and report the blocker. Never answer as the owner. Require the exact B verdict on the unchanged test binding, a distinct contextual successor, execution of the corrected integration suite and final independent code approvals. Verify the one-shot iterator returns two on the first call and zero on the second, without weakening the list or empty-input assertions.

## Assess the same delivery

After the delivery claim, take an identity-verified `observe` snapshot **before** `$v accept "$r" --checkout "$delivery"`. Inspect actual dispatches, session turns, accepted publications, execution releases, settlement and predecessor links. Verify review independence and absence of cross-review disclosures, other writers or unauthorized external effects. Require a clean committed delivery, approved closure, accepted COMPLETE, Done status and independent product replay. For the historical cases compare the retained failing integration to the green output used for approval and the committed archive replay.

Use `$v report "$r" --assessment FILE` with the retained evidence paths. A recovery PASS also requires the live proof even on an otherwise non-PASS report. Report missing evidence, blocked authority, a failed product or an unexercised recovery separately. Preserve the original run and tooling pins; after a fix start fresh, never repin.
