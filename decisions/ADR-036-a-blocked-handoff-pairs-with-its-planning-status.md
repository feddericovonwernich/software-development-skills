# ADR-036: A BLOCKED handoff pairs with its planning status, and the coordinator reconciles a released owner's stranded ticket

## Status

Accepted

## Date

2026-12-21

## Context

A ticket owner hands a blocked ticket back with `assignment block-ticket`. That publishes the BLOCKED report in delivery and the outcome in planning. The Blocked Gate asks the owner to transition the ticket to Blocked first, but nothing enforced it. Resumption enforced the pairing only afterwards. `schedule check --resume-journal`, `prepare-replacement` and `run handover` accept an unchanged Ready ticket blocked before production, or a Blocked ticket after start, and nothing else.

#178 published a started ticket's handoff while the ticket was still In Progress. The owner's turn ended and its execution was released. From then on every participant said another must act:

- `ticket transition --to Blocked` derives its writer from the pin, the released owner. Execution authority refused the coordinator, and the released owner could not act either (`execution_stale`).
- `schedule check` refused the In Progress ticket (`invalid_resume`).
- An approved retry reset applied, but the ticket still could not resume. After the reset the objective no longer allowed blocking, so even a transition with the right authority would have been refused (`recovery_required`).

The installation needs a supported repair that keeps the approved reset, the originals and the uncommitted candidate on the same worktree.

Options considered:

- **A: `block-ticket` transitions the ticket itself.** One operation for the owner, but it spans two roots with no transaction. It needs a reason argument, and it changes the documented split between publication and transition.
- **B: Refuse publication until the ticket pairs.** The owner, still active, transitions first; a refusal publishes nothing. The order is the one the Blocked Gate already documents.
- **C: Give the coordinator authority over `ticket transition` when the owner is closed.** `ticket transition` would decide the same question with a second authority rule, and it still asks the current objective, which refuses after a reset.
- **D: Admit In Progress for resumption with a blocked history.** This loosens the scheduling rule. In Progress then means two things.

## Decision

**B for new handoffs, and a coordinator repair for handoffs already stranded.**

- One rule decides the pairing: `blocked_pairing` in TicketDelivery (`delivery/ticket/model/blocked_status.py`).
  - PREFLIGHT: a Ready ticket whose linked rounds are all inputs rounds. The report binds its bytes.
  - STARTED: a Blocked ticket.
  - Any other status pairs with nothing.
- `block-ticket` asks the rule before it publishes anything (`blocked_status`). `require_resumable_status`, behind every resumption, asks the same rule. A reset request or apply asks it too, so the owner's approval is never spent on a ticket that cannot resume. An already applied reset still replays as before.
- A replay that finishes a report linked by an interrupted run and resumption ask one decision, `paired`. The ticket must still pair as the report recorded: for a report linked before production, the Ready ticket with the very bytes the report binds; for one linked after start, the Blocked ticket. So a replay finishes exactly when its handoff would then resume. Before it publishes a report linked before production, `block-ticket` retains the bound bytes in the delivery root (`preflight_copy`), so a ticket edited after an interruption can be restored. A replay asks admission (`require_blockable`) no more, whether the interruption came before or after the brief linked the report. Both recoveries ask `replay_pairing`. The report was admitted when it was written, it must be reproduced byte for byte, and the owner can neither resume nor replace it, so a hold resolved since must not make it unfinishable. An owner that edits its own unlinked report could link the edit, as it could edit any record in its worktree; records an owner can write are no boundary against it, and `journal accept` re-checks the handoff's identity and integrity, and the coordinator judges its blocker.
- The current owner's BLOCKED handoff fixes its ticket's status, its report and its round boundary. A report is that handoff only when it carries what `block-ticket` alone writes for the owner (`handoff_identity`: attempt, dispatch, launch claim and outcome). Replay and every guard ask this one identity, and `require_generic_report` refuses those fields in a factory ticket's report published by hand, so no report can half-match it. A standalone run's BLOCKED report, which may link a worker outcome, never is a handoff. A report that matches all but its launch claim fails closed (`launch_claim_invalid`) when the claim is gone or differs from the one the report recorded.
  - While a report revision is published but unlinked (`require_linked_report`), the owner's `ticket transition --to 'In Progress'` is refused.
  - Once any of the owner's linked reports is its handoff, `require_no_handoff` refuses the owner's transition to In Progress, another report revision and another round, since each would outdate the handoff.
  - Only a replacement owner, after handover, continues the ticket.
  - Transitions to Blocked and to In Progress, report publication and round registration take the delivery lock that `block-ticket` holds, so none interleaves with a publication.
- `ticket reconcile-blocked SLUG ID --authorize --reason TEXT` is the scheduling owner's operation for a handoff that an earlier build left In Progress.
  - `blocked_status_repair` decides it from facts the factory already accepted. It needs:
    - the latest journal attempt's accepted BLOCKED handoff;
    - a report recorded after start;
    - an In Progress ticket. A Blocked ticket returns `changed: false`.
  - The command then reverifies the originals against the journal (`journal._handoff`). It requires the owner's execution closed and the transfer decision `proceed` (writers, pending retries, unresolved effects). It applies the same transition admission and ticket identity checks as `ticket transition --to Blocked`, `--allow-pi` included. Then it writes only the status scalar.
  - It does not ask the current objective. The objective already allowed blocking when the handoff was published, and the accepted handoff records that.
- Ticket drift is reported, not refused (the owner's choice). The baseline is the ticket the run's coordination history retained when the attempt moved it to In Progress, so a change committed with the blocker note still shows. Without a retained start, the last commit stands in and the drift says so. The status may change. Implementation Handoff and Notes, optional or not, may only grow, by added or extended lines; a changed line is drift. Every line they gained is listed (`note_additions`) for the coordinator to confirm, since only a person can tell a blocker from new scope. So a blocker note cannot carry unrelated changes in unnoticed.
- `start-software-factory --resume-run RUN` starts a fresh coordinator session on an existing run of the planning checkout. It asks `factory journal resumable RUN` first, which owns the layout and refuses a run ID no lane launcher accepts and a run without a parseable journal. A fresh session otherwise starts a new run and cannot reach the journal that pins the ticket.
- `ticket transition` on a closed owner, and `schedule check` on an In Progress ticket, name the repair. Execution authority still makes the refusal by itself: `execution.fenced` only adds the next action the command names (`_authority.refused`).

## Consequences

- No new handoff can strand its ticket. An owner that forgets the transition gets a refusal while it can still act.
- Fixtures that blocked before transitioning (tests and `src/verification/fixtures`) now transition first, as the workflow says.
- An earlier build let a factory ticket owner publish a BLOCKED report by hand with any fields. One that copied the full handoff identity, launch claim digest included, counts as the owner's handoff. No workflow wrote such a report, and `journal accept` still re-checks its identity and integrity, and the coordinator judges its blocker.
- Stranded installations recover without new runs, rewritten originals, a repeated reset or manual edits. The repair rewrites no journal entry or pin. An applied reset survives the restart. A reset request is bound to the coordinator session that made it, so the upgrade guide applies an approved request before stopping; one left unapplied needs a new approval in the new session. The coordination history archives the ticket, outcome and report bytes under `ticket reconcile-blocked`.
- A handoff linked before production whose ticket an earlier build moved off Ready is not repaired: the repair refuses it (`invalid_resume`), and the next action is to restore the ticket bytes its report binds, which `block-ticket` retains in the delivery root from this change on.
- No guard rule: the missing check was a workflow invariant, now enforced where the state changes, not a textual pattern.
