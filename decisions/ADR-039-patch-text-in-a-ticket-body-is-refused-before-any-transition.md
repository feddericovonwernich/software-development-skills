# ADR-039: Patch text in a ticket body is refused before any transition

## Status

Accepted

## Date

2026-12-21

## Context

A ticket reached Done with two lines of patch text in its Notes: `+- Blocker: ...` and a lone `+` (#183). An agent had recorded its blocker by writing a diff hunk into the ticket verbatim. Markdown reads `+- Blocker:` as a paragraph, not a list item, and neither does the factory's field reader. No command looked at the ticket body for this, so the lines went through the Blocked transition and closure unchanged.

Options considered:

- **A: Report it for a person to judge** (`judgment_required`). The transition would still happen, and the same text could pass every later step, as it did here.
- **B: Refuse every line that starts with `+` or `-`.** `- item` is ordinary Markdown, and `+1 from review` or `+text` could be meant. That rule would refuse correct notes.
- **C: Refuse only diff markers that Markdown never produces, at the one gate every transition passes.**

## Decision

**C.**

- **The rule is `patch_text`, in Planning's note bodies (`planning/model/bodies.py`).** Outside fenced code blocks, it refuses:
  - a line that is only `+`;
  - a line starting with `+- `, `+* ` or `+` and a heading marker;
  - a hunk header (`@@ -n,m +n,m @@`), a file header (`--- a/`, `+++ b/`, `/dev/null`), or `diff --git`.

  A diff quoted in a fenced code block stays allowed.
- **`admit_transition` refuses such a body with `patch_text`, naming the first lines.** Every status change asks it: `ticket transition` to In Progress, Blocked or Done, and the coordinator's `ticket reconcile-blocked` ([ADR-036](ADR-036-a-blocked-handoff-pairs-with-its-planning-status.md)). It runs before anything is written, so a refused transition leaves the ticket as it was.
- **Ticket readiness (`ticket validate`) reports the same answer as a violation,** so a draft is caught before it is Ready.

## Consequences

- A ticket that already holds patch text cannot change status until its note is fixed: remove the markers, or quote the diff in a fence.
  - A line the blocker note gained after the start is still a note addition once fixed.
  - Fixing a line that was there at the start is drift. When the ticket resumes, a person confirms it, as for any other change outside the note.
- A plain line starting with `+` (`+text`) is not refused: whether it is a diff or prose cannot be decided from the line alone.
- Whether closure should also flag a `Blocker:` note left on a ticket that reaches Done is still open (#183). This record does not decide it.
