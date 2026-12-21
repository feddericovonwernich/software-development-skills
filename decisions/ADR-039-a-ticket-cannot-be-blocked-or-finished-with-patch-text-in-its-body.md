# ADR-039: A ticket cannot be blocked or finished with patch text in its body

## Status

Accepted

## Date

2026-12-21

## Context

A ticket reached Done with two lines of patch text in its Notes: `+- Blocker: ...` and a lone `+` (#183). An agent had recorded its blocker by writing a diff hunk into the ticket verbatim. Markdown renders `+- Blocker:` as a paragraph, not a list item, and the factory's field reader does not find the field. No command looked at the ticket body for this, so the lines went through the Blocked transition and closure unchanged.

A ticket's bytes can also be bound. A BLOCKED handoff published before production binds the Ready ticket as it is, and only those exact bytes resume ([ADR-036](ADR-036-a-blocked-handoff-pairs-with-its-planning-status.md)).

Options considered:

- **A: Only report it for a person to judge** (`judgment_required`). The transition would still happen, and the same text could pass every later step, as it did here.
- **B: Refuse every line that starts with `+` or `-`.** `- item` is ordinary Markdown, and `+1 from review` or `+text` could be meant. That rule would refuse correct notes.
- **C: Refuse narrow diff markers at every transition.** Starting a ticket whose bytes a handoff binds would be refused, and fixing the note would break the binding, so the ticket could never resume. Review of the first version of this change found this.
- **D: Refuse narrow diff markers where a transition records the owner's note, to Blocked and to Done, and report them at readiness.**

For D, where a marker counts:

- **D1: Outside fenced code, read as CommonMark reads it.** A diff quoted in a fence at the margin would stay allowed. Four rounds of review each found input where a reader that goes a line at a time misread a fence and hid the incident's own lines: a fence that outlived its list item or block quote, a quoted fence line that closed a fence at the margin, a fence inside an HTML comment that paired with a later one. Each fix found the next. Only a full CommonMark parser reads every case, and the factory ships none.
- **D2: At the margin, wherever it is.** No fence is read, so nothing can hide a marker. A diff is quoted indented instead, as in a fence under a list item, where no line starts at the margin.

## Decision

**D, with D2.**

- **The rule is `patch_text`, in Planning's note bodies (`planning/model/bodies.py`).** It reads no Markdown structure. At the margin, it finds:
  - a line starting with `+-` or `+*` and a space or tab, or with `+` and an ATX heading marker with its space or tab;
  - a hunk header (`@@ -n,m +n,m @@`), a file header (`--- a/`, `+++ b/`, `/dev/null`), or `diff --git`;
  - a lone `+`, an added blank line, but only when the body also holds one of the above: in Markdown it is also an empty list item. The refusal names those other markers first.

  An indented line is never read, so a diff quoted indented stays allowed: in a fenced code block under a list item, in an indented code block, or in a block quote.
- **`admit_transition` refuses such a body with `patch_text`, naming the first lines, when the ticket moves to Blocked or Done.** Every such status change asks it, through `ticket transition` and through the coordinator's `ticket reconcile-blocked` (ADR-036). It runs before anything is written, so a refused transition leaves the ticket as it was.
- **Starting the ticket, from Ready or Blocked to In Progress, does not judge the body.** It reads what was recorded, and a handoff may bind those bytes. A consumer does not reinterpret what an accepted record binds (see [decision-ownership-review](../.agent/skills/decision-ownership-review/SKILL.md)).
- **Readiness (`ticket validate`) reports it in `judgment_required` and refuses nothing.** Starting and checking a resume run the same readiness, so a planner sees the problem before the ticket is Ready, and no resume is refused for it.

## Consequences

- A ticket that holds patch text can start and resume, but nobody can block or finish it until its note is fixed: remove the markers, or quote the diff indented.
  - A line the blocker note gained after the start is still a note addition once fixed.
  - Fixing a line that was there at the start is drift. When the ticket resumes, a person confirms it, as for any other change outside the note. On the way to Done nobody confirms it, as for any edit an owner makes before finishing; turning `+- X` into `- X` changes only the marker.
- A line written as `+- ` at its start is refused even where it means plus-minus: write `±`.
- A diff in a fenced code block at the margin is refused, although it renders as code: indent the fence under a list item. The same holds for a marker inside an HTML comment.
- Some lines are not refused, because Markdown writes them or because the line alone cannot tell a diff from prose: `+text`, `+-5%`, `+1. item` and `+> quote`.
- Whether closure should also flag a `Blocker:` note left on a ticket that reaches Done is still open (#183). This record does not decide it.
