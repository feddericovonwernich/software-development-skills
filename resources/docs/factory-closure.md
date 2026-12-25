# Closure checks

Run `factory --root DELIVERY closure check MANIFEST` before `factory --root PLANNING ticket transition SLUG ID --to Done --authorize --reason TEXT --manifest MANIFEST`. The latter rechecks closure. The ticket lives under the pinned planning root; Git content and evidence come from the pinned delivery checkout. A factory pin derives planning from `factory-run.md`; standalone `run init RUN TICKET --planning-root /canonical/planning` defaults to delivery when omitted. Neither command grants Git, replay or deployment permission. Validate readiness, scope, authorship, coverage, safety, actual effects and user authorization independently.

The gates, bindings and proofs that closure checks are in [gates and reviewed content](ticket/gates.md). `closure check` validates structure, pinned revisions, retained inputs, and selected current rounds; it does not authorize `Done`, judge semantic coverage, or prove caller attestations. Ticket transition and Git publication are separate; [standing permissions](factory-records.md#the-owners-standing-permissions) govern the second.

## Closure JSON and retained report

After reviewing the actual results, give the CLI a Markdown narrative and the final bound evidence path for each check you judged passed. Include `--passed replay PATH` when required. Omit baseline for checklists. For light delivery without an approved baseline classification, add `--baseline red` or `--baseline existing` as supported by the observations.

```sh
factory --root WORKTREE closure prepare RECORD --body FINDINGS \
  --passed baseline BASELINE_LOG --passed setup SETUP_LOG \
  --passed behavior BEHAVIOR_LOG --passed replay REPLAY_LOG
```

The CLI derives the approved route, current decisions, reviewed revisions, slice proofs, renewal history and report identity. It verifies the selected evidence and publishes an immutable manifest and matching report. Reuse the returned `manifest` path for `closure check` and the separately authorized Done transition. Repeating the same submission returns the original. Do not mark an unrun check passed or manufacture RED for missing setup.

When a review of the ticket was a [checked round](ticket/reviews.md#checked-rounds), closure also refuses while something it found has no ruling, still blocks or waits for the owner's answer. If the reviews left items open, it needs a [last look](ticket/reviews.md#leftovers) at the finished product that still counts, and binds it as `last_look: {round, sha256}`. A delivery from before the last look needs an [end](ticket/reviews.md#close-item-by-item) for each item instead.

When the factory took [decisions itself](../skills/software-development/sdlc-orchestrator/workflow.md#decisions-the-factory-may-take-itself), closure binds each ADR and the report lists it. It refuses a decision recorded, replaced or withdrawn after the last review was opened, and one whose ADR is not in the reviewed change, is not `Accepted`, or lacks its context, decision, a rejected alternative or a negative consequence.

For inspection, the retained closure JSON contains:

- `ticket`, absolute `record`, `mode` (`light`, `full`, `checklist`; checklist also needs `review_mode` light or full), `revision` (approved commit or its test checkpoint, which `closure prepare` binds as the checkout HEAD; snapshot digest or subsequent equivalent HEAD).
- Explicit booleans `replay_required`, `staged`, `architecture_drift`, `test_correction`; optional `docs_required`. Implementation requires `baseline` and `baseline_revision`; `not_applicable` is only for full staged work.
- `rounds`: exactly the current required decisions, each `{path, binding, manifest}` with absolute round and manifest paths. Code and final entries additionally specify `revision` **as reviewed**, not a later checkpoint. For staged work copy `slices` and supply `slice_proofs` keyed by slice, combining both approved proof objects plus `baseline_revision` and `revision`. For drift or test correction include `superseded_rounds` with `{path, binding}` for each affected earlier linked decision.
- `checks`: nonempty list of `{name, status, revision, evidence}`. Require `setup`, `behavior`, `baseline` for implementation, and `replay` when required. All must be `passed` on the closure revision (baseline uses baseline revision), citing paths in final bound evidence. An unresolved effect hold or pending retry blocks closure. Authorized hold resolution is not successful replay.

`closure prepare` publishes the report itself: `final-verification-report.md`, with `writer` (the brief owner), `status: COMPLETE`, `closure_sha256` of the exact JSON bytes, the matching `revision` and `checks`, and your findings, commands and results as the body. Do not publish it again with `artifact publish`. To recover an interrupted publication, repeat the identical `closure prepare`; never edit the original. Use `artifact publish` only for a standalone run's blocker, with `status: BLOCKED`, its evidence and reason. Each renewal uses the next immutable name `final-verification-report-02.md`, `-03.md`, etc., and each revision's writer must match the ticket owner at its own publication (standalone default `orchestrator`). Publication appends a path and digest to the brief's `reports`. Only the last report controls disposition, but publication, resume and closure verify every revision and its attachments. `run resume-check` verifies links, retained bindings, holds and handoffs; reconcile live state separately. Preserve older runs on their original protocol.

For a blocked factory ticket the current owner runs `factory --root WORKTREE assignment block-ticket RECORD --attempt N --body FILE [--evidence FILE]` instead. Supply the blocker and needed decision, plus a JSON array of capture records (default `[]`). The report must be published and linked before the planning outcome. On failure preserve any report and [reconcile the partial handoff](factory/tickets.md#blocked-ticket-handoff); never write a bare outcome. Neither record closes the ticket or authorizes replacement.
