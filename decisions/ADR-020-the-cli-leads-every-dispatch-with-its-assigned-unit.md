# ADR-020: The CLI leads every dispatch with its assigned unit

## Status

Accepted

## Date

2026-12-17

## Context

In #63 (ACS-T-002, step 5) the coordinator's prose for the next implementation dispatch asked for integration, while the CLI had selected a storage recheck. `dispatch prepare` wrote the coordinator's body first and appended the selected checkpoint after it, as one line: `Checkpoint: storage. Parent acceptance: …`, then `Write only …` and `Verify: …`. A worker reading top-down met the parent goal first and the assigned unit last, with nothing to say which one governed. The selected checkpoint already had one owner, the objective (`select_checkpoint`, `next_milestone` and `recheck_after` in `delivery/ticket/model/objectives.py`), and its write scope was already enforced by the progress baseline. What drifted was how the decision was presented: a parent acceptance competed with the unit, and storage proof could be read as integration.

## Options

- **Tell coordinators, in the skills, not to write integration goals into checkpoint bodies.**
  - Pros: no code change.
  - Cons: a second copy of the checkpoint decision in prose. The coordinator cannot always know which unit the CLI will select before preparing, so it would have to re-derive it.
- **Parse the coordinator's prose and refuse a body that conflicts with the selected unit.**
  - Pros: catches the conflict at its source.
  - Cons: prose parsing is judgment, not a rule. It would refuse harmless context and miss reworded conflicts.
- **Have the CLI lead the body with the unit it selected, and label everything else as context.**
  - Pros: the worker reads the owner's answer first. The coordinator's notes stay unchanged and visible, but cannot be mistaken for the assignment. The same answer returned as JSON lets the coordinator see what was assigned without reading the body.
  - Cons: the dispatch body's layout changes for every checkpoint dispatch. Historical dispatches keep their old layout.

## Decision

The CLI leads every checkpoint dispatch with its assigned unit.
- `assignment_brief(metadata)` in `delivery/ticket/model/units.py`, a pure TicketDelivery function, derives the unit from the checkpoint fields the objective already bound: unit id, kind (`implement`, `recheck`, `milestone` or `integrate`), write scope, verification, `integration`, and the ordered later units (`downstream`) that still have to pass, each in its own assignment. Only an `integrate` checkpoint itself has `integration: true`. A storage or other component checkpoint, a recheck of one, and every milestone (including a child of `integrate`) have `integration: false`.
- `dispatch_body(metadata, notes)` writes the body in a fixed order: `## Assigned unit` first, then `## Context only (not this assignment)` with the gate decision, the parent checkpoint's acceptance for a milestone and the integrated behavior as a later assignment, then `## Coordinator notes` with the coordinator's body unchanged. A dispatch without a checkpoint keeps today's body.
- `dispatch prepare` returns the unit as `assignment` (null without a checkpoint). `cli/dispatch.py` makes one call; it no longer composes the checkpoint text.
- No prose is parsed. The coordinator's notes are never checked against the unit.

Scoped out: parsing coordinator prose for conflicts, and projecting the unit into native tools. The extension does not read the dispatch body's structure; the worker reads it through `factory_assignment_context` as before.

## Consequences

- Positive: a worker reads the assigned unit, its scope and its verification before any parent goal. Storage and recheck proof is labelled as not integration in the dispatch, matching `require_integration`, which already credits only a completed `integrate` checkpoint with fresh evidence.
- Positive: VF-117 (`tests/delivery/test_assigned_unit.py`) prepares a storage recheck under an integration-worded coordinator body through the CLI, and requires one header, the storage scope, `integration: false`, `integrate` as the next unit and no integration credit after the recheck completes.
- Negative: checkpoint dispatch bodies differ from the previous release, so a dispatch prepared again from the same inputs has a different digest. Registered dispatches are originals and are never re-rendered; nothing reads the old layout.
- Follow-up: none. The workflow, the orchestrator skills, the dispatch template, the code reviewer prompts and the gateway scenario now say that the header is the assignment and the rest is context.
