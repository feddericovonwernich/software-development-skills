# ADR-054: A ticket session survives more than one factory update

## Status

Accepted

## Date

2026-12-25

## Context

When the factory is updated while a ticket is being delivered, a new coordinator restarts the ticket's original session on the new build: it reserves a startup, the session acknowledges it, and one prompt is committed and sent. A committed prompt is never repeated, because nobody can prove whether the session received it: `upgrade inspect` answers `reconcile_prompt` from then on.

It answered so for good. After a second update during the same ticket, the restarted session belonged to the build before, so every one of its writes was refused, and no new startup could be reserved, because the earlier prompt still counted as uncertain. The ticket had no permitted next step. It happened in a live delivery whose first update had been received and followed by hours of recorded work.

Options considered:

- **A: One update per ticket.** Refuse to update an installation while a ticket is under way, or a second time.
  - Pros: no new rule for sessions.
  - Cons: a factory defect that stops a ticket is repaired by an update, so the second defect of a long ticket would still strand it. The installer would have to know about deliveries.
- **B: Ask for proof that the earlier prompt arrived,** such as work recorded after it, and then allow the next startup.
  - Pros: nothing uncertain is left behind.
  - Cons: a session that received its prompt and did nothing yet, or never received it, stays stranded, and those need the restart most.
- **C: A prompt is uncertain only while its build is the installed one.** After another update its session is treated like the original one.
  - Pros: no proof is needed: the session that may or may not have received the prompt can no longer write, and it is stopped before the next one starts.
  - Cons: the same session can receive two prompts to go on, one for each build.

## Decision

**C.** TicketDelivery's upgrade model answers it once (`_prompted_before` in `delivery/ticket/model/upgrade.py`): the last restart was prompted, and on another build than the installed one.

- `upgrade inspect` then answers as for a session that was never restarted: `wait` while it works, `stop_required` while it is idle, `resume` once it is gone. The operator still confirms the exact idle session before it is stopped.
- On the same build nothing changes: a committed prompt is never repeated.
- The next startup joins the same chain (`.upgrade.2.json`, ...), names the one before by its digest, and gets a prompt of its own. The history refuses a startup that follows a prompted one of its own build, so no edited record can pass for a second prompt.
- A startup that was never prompted keeps its rule on any build: its pane must be gone, since it may still be starting.

The hosts of earlier builds stay refused twice: by the build of their startup, and, once the next startup is reserved, because they are not its acknowledged host.

## Consequences

- Positive: a ticket goes on through any number of updates, each with one restart and one prompt.
- Positive: histories of earlier releases read as before; their single prompt is the last entry.
- Negative: a build from before this decision refuses a history with a second restart. Going back to one during such a ticket holds it until the factory is updated again.
- Negative: a session that received the earlier prompt late, just before it was stopped, reads two prompts to resume. Both ask it to reconcile the same delivery first, and neither starts an attempt.
