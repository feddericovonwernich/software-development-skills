# ADR-013: A record is valid by one check

## Status

Accepted

## Date

2026-12-17

## Context

Moving the Assignment and TicketDelivery decisions into their models showed several records that two readers validate differently:

- **Writer ledger.** `handoff` asked `writer_ledger_valid`: the round ledger of the writer history needs its record, an integer round, a string gate and scope, and a list of mapping entries ("Malformed writer history"). `dispatch` asked `check_writer_ledger`, which checked only the record and the list ("Invalid writer ledger"). A ledger without a round or gate passed reservation and failed handoff.
- **Launch claim.** `dispatch` asked `check_launch_claim`: the claim's dispatch, outcome, assignment and name must match the dispatch. `execution` asked `check_execution_claim`, which checked only that the claim was a mapping without an unknown state. A claim without an execution id was then a `legacy` launch of the dispatch, whatever writer it named.
- **Ticket launch claim.** The first reservation (`assignment reserve-ticket`) writes the ticket claim with its `feedback` path, and submission, continuity and reconciliation expect it. `block-ticket` built its expected claim without `feedback`, so it accepted a claim naming another feedback ledger that submission refused.
- **Messages.** `invalid_digest` read "Digest must be a lowercase SHA-256" for an attested digest and "SHA-256 must be 64 lowercase hexadecimal characters" for evidence. `outcome_digest` read "Accepted outcome digest changed" in validation and "Accepted outcome cannot be replaced" in acceptance. The same failure had two texts.

Historical launch claims come in two shapes (`tests/support/review.py`, `tests/support/closure_ownership.py`, `tests/support/journal.py`, `src/verification/delivery.py`). Worker claims written by the extension before the execution protocol carry `dispatch`, `outcome`, `name` and `assignment`. Ticket claims of the same age carry `dispatch`, `record`, `outcome` and `name`, sometimes `dispatch_sha256`, but never `assignment`.

## Options

- **Keep each reader's check and document the difference.**
  - Pros: no behaviour change.
  - Cons: a record that one surface accepts and another refuses can strand work between them, and every new reader picks a side. The lenient execution check lets a claim for another writer count as this dispatch's launch.
- **Keep the lenient checks everywhere.**
  - Pros: nothing that passes today is refused.
  - Cons: it removes guarantees handoff and dispatch rely on, such as an integer round for ordering and a matching writer name for authority.
- **One strict check per record, owned by its aggregate, asked by every reader.**
  - Pros: a record is valid or not, everywhere, with one code and message. Legacy claims stay readable as far as they carry identity.
  - Cons: a few inputs that one surface accepted are now refused there: a ledger missing its round, gate or scope at reservation; a legacy claim naming another writer, outcome or assignment at execution; a ticket claim naming another feedback path at blocking. Each was already refused by another surface.

## Decision

One strict check per record, owned by its aggregate:

- **Writer ledger:** Assignment's `check_writer_ledger` is the full check, refusing with `invalid_round` "Malformed writer history". `dispatch` and `handoff` ask it; `writer_ledger_valid` is gone.
- **Launch claim:** Assignment's `check_launch_claim(claim, launch_identity(dispatch, fields))` refuses a claim that is no mapping or has an unknown state ("Malformed or unknown launch claim"), or whose dispatch, outcome, assignment or writer name differs ("Launch identity differs from the dispatch"), both `launch_claim_invalid`. `dispatch` and `execution` ask it for every claim, legacy included. Legacy ticket claims never recorded an assignment, so a ticket claim without an execution id may omit it; every other field they carry is checked. `check_execution_claim` is gone.
- **Ticket launch claim:** TicketDelivery's `ticket_claim(ticket, name, digest)` builds the claim, `feedback` included. The first reservation writes it; submission, `block-ticket`, continuity and reconciliation expect it. A claim without `feedback` (legacy, or reserved by `run handover`) still matches, as `launch_claim` already allowed; one naming another feedback path does not.
- **Messages:** `require_sha256` serves attested and evidence digests with "Digest must be a lowercase SHA-256", and the hold evidence path uses the same text. `require_accepted_digest(accepted, digest)` serves validation and acceptance with "Accepted outcome digest changed"; `require_unreplaced` and `require_evidence_digest` are gone. Violation lists that name the offending entry (`binding check`, gate manifests) keep their specific text.

## Consequences

- Positive: a record passes or fails the same way on every surface. `tests/decisions/test_launch_claim_decision.py` shows a legacy claim for another writer, outcome or assignment is now `uncertain` to `execution inspect`, and `tests/decisions/test_ticket_claim_decision.py` shows submission and blocking both refuse a claim for another feedback path.
- Negative: a legacy ticket claim naming another writer now makes the execution `uncertain`, so the caller's process check refuses submission with `execution_stale` before the launch claim check would answer `launch_claim_invalid`. `tests/delivery/test_assignment.py` was updated to expect that.
- Stored history is unchanged; only readers changed.
