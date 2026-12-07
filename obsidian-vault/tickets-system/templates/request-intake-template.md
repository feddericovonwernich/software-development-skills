---
entity: request-intake
version: 1.1
status: Draft
tags: [tickets-system, intake]
projectKey:
created:
source:
---

Request Intake ID: <projectKey>-R-<paddedNumber>
Title:
Status (must match frontmatter `status`): Draft | Confirmed | Superseded | Cancelled
Owner:

Project Note: [[...]]
Related Notes (optional):
- [[...]]

Conversation Context:
- Source channel/session:
- Participants:
- Date window:

Conversation Evidence:
- Key user statements:
  - "..."
  - "..."
- Explicit constraints/preferences from user:
  - ...
  - ...
- Explicit non-goals from user (if any):
  - ...

Confirmation Evidence (required when Interpretation status is `Confirmed`):
- Confirming phrase/event: "..."
- Or compact Q&A confirmation summary:
  - Question asked: ...
  - User answer: ...
  - Confirmed interpretation: ...
- Confirmation timestamp/session reference (if available): ...

System Understanding:
- Problem statement:
- Desired outcomes:
- Scope included:
- Scope excluded:

Requirement Atoms (draft):
- [WHAT THE SYSTEM DOES] + [ACTORS] + [CONSTRAINTS/ASSUMPTIONS]
- [WHAT THE SYSTEM DOES] + [ACTORS] + [CONSTRAINTS/ASSUMPTIONS]

Assumptions to Validate:
- ...
- ...

Open Questions / Ambiguities:
- ...
- ...

Demo contract (for delivery intake):
- Actor, action, and observable result:
- Approved verification target and exposure (usable before the review gate; separate from release target if needed):
- Steps or command to replay:
- Decision the result informs:
- First show-or-rescope checkpoint:
- Replay owner (one delivery ticket or verification-only integration checklist in the decomposition):

Decomposition Proposal:
- Recommended path: Epic + Tickets | Standalone Ticket(s)
- Proposed Epic Candidates:
  - ...
- Proposed Ticket Candidates:
  - ...

Traceability Plan:
- Candidate Epic(s) must link back to this intake note.
- Candidate Ticket(s) must link back to this intake note.
- Evidence-to-requirement mapping:
  - Evidence: "..." -> Requirement atom: ...

Readiness for Decomposition:
- Interpretation status: Unconfirmed | Confirmed
- Confirmation method: User explicit confirmation | Inferred with no open questions
- Decomposition decision: Not Ready | Ready

Notes (optional):
- ...

## Definition of Ready Checklist
- [ ] Conversation evidence includes direct user statements.
- [ ] Confirmation Evidence preserves the confirming phrase/event or compact Q&A confirmation summary when Interpretation status is `Confirmed`.
- [ ] Explicit constraints/preferences are captured.
- [ ] Problem statement and desired outcomes are written in system language.
- [ ] Requirement atoms are present and testable.
- [ ] Open questions are resolved or explicitly accepted.
- [ ] Interpretation status is Confirmed before creating Ready epics/tickets.
- [ ] The delivery increment's Demo contract is confirmed before marking its tickets Ready.
- [ ] Decomposition proposal identifies Epic vs Standalone path with rationale.
