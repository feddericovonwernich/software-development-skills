# Application lifecycle planning policy

Apply this policy using the project stage, core outcome, operating boundaries and explicit commitments recorded in `obsidian-vault/tickets-system/<project>/project.md` and confirmed intake. If the stage is missing or unclear, ask the project owner; never assume POC. Ask for any boundary needed to decide safely. Stages describe current context, not mandatory progression or permission to discard commitments.

| Stage | Planning default |
| --- | --- |
| POC | Prove the smallest agreed end-to-end outcome. Default to trusted users, test data and a controlled environment. Real users, sensitive data or external exposure require explicit agreement and appropriate safeguards. |
| Pilot | Support the agreed bounded group and deployment; address risks arising from that exposure. |
| Production | Meet the agreed operational, security and reliability requirements for general use. |
| Mature | Evolve requirements around established usage, scale and commitments. |

## Plan the next deliverable

Confirm one actor doing one thing and observing one result on an approved target in the intake's **Demo contract**. Choose the smallest safely runnable slice that answers the agreed question, not the smallest component to finish. A reproducible operator or developer scenario counts; no new UI is required. Green component tests, architecture, and setup can be prerequisite evidence, not substitutes for observing the result.

Default to a same-day show-or-rescope checkpoint for a POC unless agreed otherwise. At the checkpoint, show the result or report what was verified and propose the smallest safe change that would let the owner try it. If an essential safeguard is too costly for this slice, remove the capability from the proposal rather than waive the safeguard. Confirm changes to commitments or exposure before acting. Treat future increments as hypotheses until the owner chooses what to pursue after seeing the result.

## Decide before expanding design

Apply one of the dispositions below during intake, staged-plan review, and before a later finding or proposed check becomes a new prerequisite. In the existing intake, plan, or review round, record the exact affected commitment, acceptance criterion, demo step or safeguard (or why none applies), the concrete harm or misleading result at the approved exposure if the work waits, and the earliest milestone it must block (or none). A technical finding alone is not a new dependency.

- **Required now:** necessary for the core outcome, an explicit commitment, legal obligation, or safeguard required within the agreed boundaries. Specify the appropriate implementation or evidence gate.
- **Defer automatically:** not required now and safe to exclude within those boundaries. Record the limitation, risk, available evidence, owner and revisit trigger without designing the later solution beyond what is needed to understand the limitation. Keep it out of current-work dependencies. Do not ask the user to approve each deferral already covered by agreed boundaries.
- **Ask or block:** the decision would change a commitment, cross a boundary, or cannot be made safely with available information. Ask the owner one bounded scope question through the user-facing coordinator. Keep the affected requirement unresolved and hold dependent work; continue already authorized independent work. Do not claim an unproven capability is safe or complete. Confirm any scope change explicitly before revising the plan and renew affected approvals before proceeding.

Use the existing ticket template and allocation rules for deferrals: Tech Debt for hardening, Feature or Enhancement for deferred capabilities, as appropriate. Link the originating intake or ticket and record the limitation, risk, evidence, owner and trigger in existing fields. If allocation is unavailable, preserve an unnumbered draft and report it; do not invent a number. A stage change prompts review and prioritization of applicable deferrals, not automatic scheduling or completion.

Separate decisions needed before implementation from proof needed before Done or enabling a sensitive capability. Keep the capability disabled until its safeguards are proven. No stage waives explicit requirements, security or data-loss safeguards, or legal obligations.
