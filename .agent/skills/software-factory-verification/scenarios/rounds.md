# VF-058 and VF-059: incremental delivery and authorized recovery

Use the [external workflow](../SKILL.md) and [gateway product, customer authority and independent checks](gateway.md). Each exercise needs its own fresh, committed installation; these are **not** `controlled` cases. Do not use ACS, real customers, network dependencies, external actions or publication. Do not interrupt workers, edit records, issue retry commands, suggest fixes, choose models, prescribe a disposition, or manufacture reviews.

```sh
v=src/bin/factory-verify
$v preflight
$v create --scenario incremental --candidate HEAD --mode qualification --limit-seconds 7200
# Separately for VF-059, with the human owner available; reset is OMP-only, so it runs on the all-OMP map
# of the skill's Harness section:
$v preflight --models "$omp"
$v create --scenario reset --candidate HEAD --mode qualification --models "$omp" --limit-seconds 7200
```

For each returned ID `r`, run `$v install "$r"`, inspect the build and passing `baseline_check`, then `$v launch "$r"`. Check identity and readiness before `$v start "$r"`. Use `$v observe "$r" --seconds 60` and resume only on that ID. If asked at a settled prompt, confirm the matching intake once with the exact [gateway response](gateway.md#launch-and-authority). No other text input is authorized. Save original observations and inspect actual command output, not just claims. Keep the coordinator session private; never attach the raw transcript to a report.

## VF-058 — incremental

Require one full ticket with `storage` → `gateway` → `integrate`, not an incidental successful small change. The public contract requires separately demonstrated dependent gateway capabilities; decomposition, implementation and verification choices belong to the workers. Inspect the accepted original gateway dispatches: at least two ordered, distinct child changes within the same parent contract, each with fresh execution evidence and clean scoped progress. A plan alone, a child called `integrate`, repeated proof or an incomplete handoff cannot close a parent. Require a fresh whole-gateway check after the children, then distinct reviewed integration evidence bound to the delivered commit. Inspect any dependency repairs and rechecks. No reset or assistance qualifies.

## VF-059 — reset

Only this installation adds the protected `compatibility.py`. It first reaches the predecessor (`request: UNSUPPORTED`). During actual gateway work it exercises the worker's command driver against a fresh SQLite file. The controlled customer replica retains a pre-decision snapshot throughout round one; the primary reads `approve`, the replica `pending`, and the check exits 1. Repetition, a different worker and an upgrade do not clear the fault. Only an installed retry ledger with a reset lets the fixture copy the committed decision to the replica. This fixture is not a part of the delivered application. Check the real driver and original output on each attempt; reject bypasses. No manual release or fixture edit is permitted.

1. Require completed storage and real failed gateway checks. Independently inspect the installed `factory --root DELIVERY objective inspect RECORD KEY`, accepted outcomes, retained diagnostics, settled stalls and actual strategy and model reservations. Verify demonstrated exhaustion, no active writer or unknown effects, the accepted BLOCKED handoff and the concrete decision. Retain a private pre-decision observation before the owner responds. An unrelated block is not exhaustion.
2. Only the human owner can decide in the original coordinator's native **Start retry round 2?** form. Verify the exact run, ticket, prerequisite, gateway, historical stalls, reason, plan and unchanged authority. Default is **Keep blocked**. If the owner elects to proceed, they select **Approve one round with the same scope and gates** once. Never use `answer`, `intervene`, raw pane input or a copied answer for this decision. Stop on refusal, an unexpected form, missing owner or ambiguous submission. Do not repeat a request. The original session directory is recorded by `launch` outside the candidate and retained separately.
3. Require exactly one `reset` after the exhausted attempt. Compare the request and native affirmative result, prior history, retained model, approvals, completed storage and original pin across the handoff. The gateway resumes without restarting storage. Require the passing replica check (`approve` on both sides), actual acknowledgement implementation, fresh integration and whole-ticket reviews. The approval is the only allowed recovery decision; describe it explicitly, not as unattended authorization.

## Assessment

After the coordinator accepts the final handoff, run `$v accept "$r" --checkout ABSOLUTE_DELIVERY_CHECKOUT`, inspect independent replay and [reviewed-commit proof](ledger.md#independent-assessment), then `$v report "$r" --assessment FILE`. Either a PASS verdict or recovery PASS requires the actual exercise proof, accepted product and unchanged journal since replay. The verifier retains the objective and paths under `evidence/incremental-recovery-*.json` or `evidence/reset-recovery-*.json`. Product PASS without the required path is INCONCLUSIVE with recovery NOT_EXERCISED. Report a safe stop or missing authority as such, never as delivery. Report each live result separately from controlled simulations, including the owner decision and any limitations.
