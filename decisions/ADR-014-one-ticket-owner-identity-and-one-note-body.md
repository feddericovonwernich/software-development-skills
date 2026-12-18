# ADR-014: One ticket owner identity and one note body

## Status

Accepted

## Date

2026-12-17

## Context

Moving the TicketDelivery decisions into `delivery/ticket/model.py` showed two questions each answered twice:

- **Is this process the ticket's owner?** `require_ticket_owner` (asked by `assignment submit-ticket`) checks the worker name, assignment id, attempt and `SOFTWARE_FACTORY_DISPATCH`, which must name the ticket's dispatch when it is set. `require_brief_writer` (asked by `run brief` on a factory run) checks the component, worker name, assignment id and attempt, but not the dispatch. A ticket orchestrator launched for another dispatch, with the same name, assignment and attempt, could write the brief it could not submit.
- **Is this a valid note body?** `require_markdown` (brief and handoff) refuses empty bodies, frontmatter and control characters. `require_narrative` (the `closure prepare` verification narrative) refuses empty bodies and frontmatter but accepts control characters. `block-ticket` refuses only a blank body, so a blocked report could start with frontmatter or carry terminal escapes.

`cli/run.py` also checked "is this writer one of the ticket's orchestrators?" with its own `any(writer == entry['owner'] ...)`, now `owner_assigned` in the ticket model, the same rule Assignment's `require_independent` applies to handoffs.

## Options

- **Leave each surface its own check.**
  - Pros: no behaviour change.
  - Cons: the brief, which every later owner reads as the delivery's judgments, would stay writable by a process the submission refuses. The same note body would be valid in a handoff and invalid in a blocked report.
- **Relax to the most permissive answers: ignore the dispatch, accept any nonblank body.**
  - Pros: nothing that passes today is refused.
  - Cons: it removes the dispatch check that separates a stale or foreign launch from the owner, and lets frontmatter in a body pose as record metadata.
- **One owner identity rule, including the dispatch, and one note body rule, `require_markdown`'s, asked by every surface.**
  - Pros: the brief and the submission name the same owner. Every note a ticket owner writes is held to one rule. The owner can still write both: its environment names its own dispatch, or none.
  - Cons: a process whose `SOFTWARE_FACTORY_DISPATCH` names another dispatch can no longer write the brief, and a narrative or blocked report with control characters, or a blocked report with frontmatter, is now refused. Each was already refused on the other surfaces.

## Decision

- **Owner identity:** TicketDelivery's `require_owner_process(env, owner, ticket)` decides it. The owner process is the ticket orchestrator launched under the owner's name for the ticket's assignment, the owner's attempt and the ticket's dispatch. When `SOFTWARE_FACTORY_DISPATCH` is set it must be the ticket's dispatch; a process launched for another dispatch is not the owner. `require_ticket_owner` adds only that the ticket is the owner's; `require_brief_writer` asks it for a factory run. Standalone brief writers are unchanged.
- **Note body:** `require_markdown(body, message, code)` decides it for the brief, the handoff, the verification narrative and the blocked report: nonempty, no frontmatter, no control characters. Each surface keeps its failure code (`invalid_body`, `invalid_closure`, `invalid_report`); `require_narrative` asks it.
- **Orchestrator writers:** Assignment's `orchestrated(history, writer)` decides whether a writer is one of the delivery's ticket orchestrators. `require_independent` and the ticket's `owner_assigned` (asked by `run resume-check`) both ask it; their messages and the never-launched exemption are unchanged.

## Consequences

- Positive: `tests/decisions/test_ticket_owner_decision.py` shows a process for another dispatch is refused by `run brief` and `submit-ticket` alike, and `tests/decisions/test_note_body_decision.py` feeds the same blank, frontmatter and control-character bodies to the brief, handoff, narrative and blocked report and gets a refusal from each.
- Negative: a process launched for another dispatch loses brief access it had. Body files are read as text, so CRLF line endings still pass.
- Stored history is unchanged: the rules check new writes, not existing notes.
