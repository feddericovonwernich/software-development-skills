# Scheduling

For the factory orchestrator: select tickets and keep the coordinator journal. Examples write `$F` for the factory CLI: `.software-factory/bin/factory` in an installation, `src/bin/factory` in a source checkout ([CLI](../factory-records.md#cli)).

## Schedule a selected set

The scheduling manifest requires `limit`, `tickets`, and `holds`. For each fresh candidate give the `project` slug and ticket `id`. The CLI reads status, queue and confirmation and compares the ticket, intake and project note with the planning checkout's HEAD. `prepare-ticket` repeats this even if the project was omitted, and refuses a new ticket without `next-ticket` or without [a confirmed intake](../factory-records.md#the-confirmed-intake). It records the dependencies and the source intake's ID in the dispatch: a merge needs both. Check approval and any required merge proof separately. Supply Boolean `active`, `pi_authorized`, plus `dependencies`, `writes`, and `effects` lists. Dependency entries are `{ "id": "...", "verified": true }`; `writes` are absolute literal paths. Holds are `{ "attempt": "...", "effects": [...], "state": "unknown|resolved" }`. For external state or blocked recovery without `project`, provide the reconciled `status`, `queue`, `confirmed` and `planning_verified` values.

```json
{"limit":2,"tickets":[{"project":"demo","id":"DEM-T-001","active":false,"pi_authorized":false,"dependencies":[],"writes":["/work/a"],"effects":["preview-a"]}],"holds":[]}
```

```sh
"$F" --root "$PWD" schedule inspect schedule.json
"$F" --root "$PWD" schedule check schedule.json --ticket DEM-T-001
```

`inspect` reports candidates and conflicts; `check` validates only the supplied selected set. Neither chooses a business objective. Independently verify confirmation, planning evidence, scope, effect holds, priority, and every `judgment_required` item.

## Coordinator journal

If initialization is interrupted, retry `journal init` with the same body. Publication leaves either no index or one complete index. Stop on unexpected files or extra links; never remove them to force initialization. For managed runs, `assignment inspect-ticket --launch` requires the current unaccepted pin and exact dispatch bytes, including for replacements.

Only the `schedule acquire` owner in the planning checkout can use `journal`. Keep distinct saved results per attempt in ignored coordinator scratch. Supply a Markdown body without frontmatter describing the approved checkpoint, scope, constraints and external-effect authorities. Whether the factory may commit, push, open or merge is not written there: [`permission check`](../factory-records.md#the-owners-standing-permissions) answers it. Initialize only a new run. Never overwrite a prior index; continue its existing `assignment reconcile-ticket` procedure with independently retained digests.

```sh
"$F" --root "$PLANNING" journal init --body "$SCOPE"
# Save successful assignment prepare-ticket or prepare-replacement stdout as PREPARED.
"$F" --root "$PLANNING" journal pin "$PREPARED"
# Only now reserve and launch. After the original arrives:
"$F" --root "$PLANNING" journal inspect "$ID" --attempt "$ATTEMPT" > "$INSPECTION"
# Read the snapshot and independently verify authorship, meaning, rounds, report and evidence.
"$F" --root "$PLANNING" journal accept "$INSPECTION" --accept
"$F" --root "$PLANNING" journal reconcile "$ID" --attempt "$ATTEMPT" > "$RECONCILIATION"
```

Stop on any failure. Pinning compares the original against the saved preparation before recording its identity, paths and digest. Inspection does not accept anything. Acceptance rechecks the saved observation against the pinned dispatch, claim, delivery locator, brief, linked report and outcome. Reconciliation uses the retained digests and returns the `assignment reconcile-ticket` result for blocked replacement. Neither acceptance nor reconciliation frees capacity, resolves effects or authorizes further work. Retry unchanged inputs only; never replace a pin or refresh a suspect observation to make it match.
