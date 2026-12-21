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
- `block-ticket` asks the rule before it publishes anything (`blocked_status`), and again before it finishes a report linked by an interrupted run. `require_resumable_status`, behind every resumption, asks the same rule. A reset request or apply asks it too, so the owner's approval is never spent on a ticket that cannot resume. An already applied reset still replays as before.
- `ticket reconcile-blocked SLUG ID --authorize --reason TEXT` is the scheduling owner's operation for a handoff that an earlier build left In Progress.
  - `blocked_status_repair` decides it from facts the factory already accepted. It needs:
    - the latest journal attempt's accepted BLOCKED handoff;
    - a report recorded after start;
    - an In Progress ticket. A Blocked ticket returns `changed: false`.
  - The command then reverifies the originals against the journal (`journal._handoff`). It requires the owner's execution closed and the transfer decision `proceed` (writers, pending retries, unresolved effects). It applies the same transition admission and ticket identity checks as `ticket transition --to Blocked`, `--allow-pi` included. Then it writes only the status scalar.
  - It does not ask the current objective. The objective already allowed blocking when the handoff was published, and the accepted handoff records that.
- Ticket drift since the planning checkout's last commit is reported, not refused. Changes to the status and to the Implementation Handoff or Notes blocker note are allowed; anything else is listed (owner's choice). A blocker note therefore cannot carry unrelated changes in unnoticed.
- `ticket transition` on a closed owner, and `schedule check` on an In Progress ticket, name the repair. Execution authority still makes the refusal by itself: `execution.fenced` only adds the next action the command names (`_authority.refused`).

## Consequences

- No new handoff can strand its ticket. An owner that forgets the transition gets a refusal while it can still act.
- Fixtures that blocked before transitioning (tests and `src/verification/fixtures`) now transition first, as the workflow says.
- Stranded installations recover without new runs, rewritten originals, a repeated reset or manual edits. The repair rewrites no journal entry or pin, so a pending reset request stays fresh. The coordination history archives the ticket, outcome and report bytes under `ticket reconcile-blocked`.
- The transition to Blocked shares the delivery lock with `block-ticket`. A Blocked to In Progress transition takes only the planning lock, so it is not serialized with a concurrent `block-ticket` of the same owner. Only that owner could race itself; publication rechecks the status before its outcome on any replay.
- No guard rule: the missing check was a workflow invariant, now enforced where the state changes, not a textual pattern.
