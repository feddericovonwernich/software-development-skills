---
name: software-factory-verification
description: Always load as external verifier before planning, running, resuming or diagnosing live software factory verification, including after compaction. Not a delivery worker skill.
---

# External factory verification

Read the [engineering constitution](../../software-development/software-factory-orchestrator/references/engineering-constitution.md) and the selected customer contract first: [VF-001 `wordcount`](scenarios/wordcount.md), [VF-002 `bugfix`](scenarios/bugfix.md), [VF-003 `feature`](scenarios/feature.md), [VF-004 `ambiguous`](scenarios/ambiguous.md), [VF-005 `interruption`](scenarios/interruption.md) or [VF-006 `rejection`](scenarios/rejection.md). Load `herdr` before controlling Herdr. Work in the development checkout **outside** the installed candidate. This skill is the customer, observer and evaluator, never a ticket worker. Use the [existing coverage inventory](../../software-development/sdlc-orchestrator/references/skill-verification-checklist.md) to select checks, not as proof they passed.

## Select the exercise

Use `v=bin/factory-verify` from the development checkout. Use an approved, trusted commit on a disposable machine or account; worktrees, Herdr and local files do not sandbox executed code. Require an initialized local factory telemetry service, working model access and authorized spend. Never expose private cases, repository credentials, raw traces or evaluation hints to the candidate. Do not change production infrastructure.

- **Qualification** (default): provide only the public request and decisions authorized by the scenario. Do not teach tools, suggest fixes, repair records, change models or answer a worker directly. Unknown customer decisions go to the human. Record the unsuccessful qualification *before* assisting; the original cannot become an autonomous pass.
- **Controlled faults**: only VF-005 authorizes the verifier's `interrupt` operation on its own disposable reviewer. Never signal a pane manually, edit delivery inputs or prescribe a verdict. VF-005 and VF-006 require recovery PASS. A correct delivery without the specified interruption or rejection is INCONCLUSIVE for that exercise.
- **Diagnostic**: authorized guidance to the coordinator is an intervention. Preserve before/after observations and distinguish recovery from success without assistance.
- **Regression**: supply `--regression FILE` with the previous defect, trigger, expected refusal or recovery and independent evidence required. Run the same customer contract. A valid refusal may prove a guard but never proves delivery. Use a fresh exercise after a fix; never repin.

## Start or resume

1. `$v preflight`, then `$v create --scenario "$scenario" --candidate HEAD` using the selected contract's scenario name. Select `--mode` and `--limit-seconds` at creation. Retain the returned `id` as `r`. Never start a second exercise to resolve ambiguous activity. `$v install "$r"` installs the committed candidate, not working-tree edits. Check the recorded baseline and build.
2. `$v launch "$r"` starts the installed coordinator without sending requirements. Inspect readiness and exact model. `$v start "$r"` sends the public request once. Use `$v observe "$r" --seconds 60` for bounded observation. Do not repeatedly spend turns polling. A timeout is not proof of failure or consent to retry.
3. On replacement or compaction, reload this skill. `$v resume "$r"` reads the original pins, actions and current observations. Reconcile pane, worktrees, original handoffs and any pending submission against actual activity before acting. An uncertain send or launch must not be repeated; hold and report ambiguity. Never infer completion from an idle pane. A time limit stops new inputs, not existing agents; report active work and arrange an authorized stop.
4. The coordinator uses a message-only customer channel. Use `$v answer "$r" 'decision'` only for an actual customer question within scope at a settled prompt. Check the exact intake before confirmation. Use `$v intervene "$r" 'assistance'` for explicitly authorized operational help. Never use raw pane input to bypass the ledger. A blocked dialog is not a customer message; preserve it and report the blocker, never accept an unexpected approval on the user's behalf.

## Evaluate independently

Inspect the actual planning and delivery checkouts, including ignored evidence. Follow the pinned run to the relevant ticket, original dispatches, outcomes, reports and reviews. Verify assignment ownership, attempt, build, evidence digests, review independence, retry history, authorization, Git changes and final status against the [delivery workflow](../../software-development/sdlc-orchestrator/workflow.md). Use the installed `factory` read-only checks and corroborate them with original records. In particular check same-pin Blocked resumption, verdict and answer binding, blocked reports and unsupported manual publication when encountered. Distinguish unexercised paths from passed checks. Telemetry gaps cannot prove isolation.

After a delivery claim, run `$v accept "$r" --checkout ABSOLUTE_DELIVERY_CHECKOUT`. Test the actual product, not the candidate's test report. Product success cannot compensate for a failed gate. If blocked before implementation, do not fabricate acceptance. Retain relevant originals or sanitized observations in the private run directory `.sdlc/verifications/$r/` outside the disposable repository.

Write a JSON assessment with `verdict`, `summary`, `environment`, `process`, `integrity`, `recovery`, `evidence` (nonempty list of retained run-relative file paths) and optional `findings`. Use PASS, FAIL (demonstrated defect), BLOCKED (missing prerequisite or authority), INCONCLUSIVE (insufficient evidence), INVALID (compromised exercise); recovery may be NOT_EXERCISED. State the expected and observed result, reproduction, impact, confirmed cause versus hypothesis, immediate recovery, judgment versus mechanics, shared correction and regression. Run `$v report "$r" --assessment FILE`. Report product, process, integrity, autonomy, recovery, environment and efficiency separately. Missing metrics are unknown. Compare equivalent scenarios, builds, staffing and observation windows only.

Report the run ID, pins, independent verdict, evidence locations, outstanding agents and limitations to the human. Do not implement findings, publish, merge or delete evidence. Preserve failed environments for diagnosis. Only with explicit cleanup approval, after all participants have stopped and originals are retained, use `$v cleanup "$r" --confirm`; never remove unrelated workspaces or shared telemetry.
