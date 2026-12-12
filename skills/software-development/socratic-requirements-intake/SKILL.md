---
name: socratic-requirements-intake
description: Use when a user request has unclear scope, actors, constraints, or acceptance criteria, or when a request needs confirmed intake before an epic or ticket can be Ready.
version: 1.3.0
license: MIT
---

# Socratic Requirements Intake

## Overview

Use this skill to run a structured, Socratic intake conversation that turns fuzzy user intent into actionable requirements artifacts.

The flow has four outputs:
1) Requirement atoms from conversation
2) Request Intake draft/confirmation aligned to `obsidian-vault/tickets-system/templates/request-intake-template.md`
3) Epic and/or ticket drafts aligned to project templates
4) Readiness checks and gap flags

Core atom used throughout:
[What the system does] + [Actors] + [Constraints/Assumptions]

## Mandatory Context Load (before intake)

Before asking discovery questions or drafting artifacts, read these files from the target repo:
- `obsidian-vault/tickets-system/REQUIREMENTS-CONSTITUTION.md`
- `obsidian-vault/tickets-system/TICKETS-CONSTITUTION.md`
- `obsidian-vault/tickets-system/OBSIDIAN-USAGE.md`
- `obsidian-vault/tickets-system/templates/request-intake-template.md`
- `obsidian-vault/tickets-system/templates/epic-template.md`
- `obsidian-vault/tickets-system/templates/ticket-template.md`
- Target project `obsidian-vault/tickets-system/<project>/project.md` and the [application lifecycle policy](references/application-lifecycle-policy.md)

Before planning, establish the recorded stage, core outcome and operating boundaries. If the stage is absent, ask the user rather than assuming POC. Record agreed context in the project note and confirmed intake; review applicable deferrals when the stage changes.

Purpose:
- Use constitutions for governance/policy and traceability rules.
- Use templates for schema/field structure.
- Use OBSIDIAN-USAGE for authoring/linking conventions only.

If a required constitution or template is missing, record the gap and keep working on discovery and drafts, but do not mark artifacts `Ready` against assumed policy or schema.

## When to Use

Use when:
- The user says things like "I need X" but scope, actors, constraints, or success criteria are unclear.
- You need to transform discussion into epics/tickets.
- The team wants consistent requirement quality and traceability.

Do NOT use when:
- Work is already fully specified in approved artifacts.
- The user asks for implementation only (no discovery/intake needed).

## Intake Principles

1. Ask at most one high-leverage question per turn, including confirmation turns. Prefer concrete tradeoff questions over questionnaires.
2. Check your understanding after every 2–3 answers and state assumptions explicitly.
3. Ask only for unresolved details that affect readiness. Once the readiness criteria are met, stop asking questions.

## Intake Workflow

### Phase 1: Problem Framing

Collect:
- Problem/opportunity statement
- Primary actor and optional secondary actors
- Desired outcome (what changes if this works)

Prompt style:
- "At what exact moment does the primary actor get blocked?"
- "What outcome should improve, and by how much?"

### Phase 2: Requirement Atom Extraction

For each candidate requirement, produce:
- What the system does
- Actors
- Constraints/Assumptions

Normalize language:
- Replace vague verbs ("improve", "optimize") with observable behaviors.
- Replace generic actors ("user") with role-specific actors.
- Convert hidden assumptions into explicit bullets.

### Phase 3: Scope Decision (Epic vs Ticket)

Start decomposition with the next demonstrable increment from the lifecycle policy. Prefer one standalone ticket when eligible. Keep the journey and its integrated proof together; split only when concrete dependencies or approved ownership require it. If the first planned revision cannot show an outcome, narrow the journey before adding implementation tickets.

Read **Choosing Epic vs Ticket** and **Traceability Modes (Tickets)** in `REQUIREMENTS-CONSTITUTION.md`. Apply its Epic and Epic-Linked rules and current small-change threshold; record the rationale for the selected decomposition and traceability mode.
Compare proposed acceptance behaviors with relevant sibling tickets and existing implementation. Map each required behavior or invariant to one implementation owner; identify shared components and concrete dependencies. Split independently deliverable outcomes, not merely files or layers. Use a separate integration checklist to collect cross-ticket evidence without another implementation assignment; retain every accepted requirement with an owner or an explicit deferral.


### Phase 4: Draft and Confirm Request Intake

Draft the Request Intake first using `obsidian-vault/tickets-system/templates/request-intake-template.md`. When filing it, even as Draft, route numbering through the authoritative coordinator under **Request Intake IDs** in `obsidian-vault/tickets-system/REQUIREMENTS-CONSTITUTION.md`. Preserve existing IDs and paths; if allocation is blocked, keep the draft unfiled and unnumbered.

Apply the [factory artifact provenance contract](../sdlc-orchestrator/references/artifact-provenance.md) to each new intake and any derived epic or ticket. Use your own session's build or `unknown`; do not rewrite provenance on existing notes.

Before presenting proposed scope for confirmation, apply and record the [lifecycle disposition](references/application-lifecycle-policy.md#decide-before-expanding-design) of proposed prerequisites in the draft intake. Keep agreed behavior and safeguards; show safe deferrals separately, not as acceptance criteria or dependencies. Resolve ambiguous commitments before asking for scope confirmation. Do not silently defer an explicit commitment.

Until the interpretation is confirmed, present the intake as `Draft` (`Unconfirmed`, decomposition `Not Ready`) with its unresolved questions. List those gaps as notes and ask only the highest-priority question in the current turn; if only confirmation remains, ask for it. Optional downstream drafts are `Draft`, never `Ready`, even when the user asks for a ready ticket immediately. A request to file a ticket does not confirm the interpretation.

Before recording `Confirmed`, preserve the explicit confirming phrase/event or compact Q&A showing that the user confirmed the interpreted scope. Accepting an assumption or resolving the last open question is not scope confirmation. Capture constraints, non-goals and testable requirement atoms; resolve or record explicit acceptance of behavior-affecting assumptions. Set decomposition to `Ready` only when its readiness criteria are met.

Use `project-workspace-bootstrap` if a new project scaffold is needed. Follow `TICKETS-CONSTITUTION.md` for allocation of derived ticket and epic IDs.

### Phase 5: Draft Downstream Artifacts (Epic/Ticket)

After intake confirmation, produce artifacts in this order:
1) Epic draft(s), if needed
2) Ticket draft(s)
3) Traceability mapping (Epic-Linked or Standalone)

After confirmation, file or link the recorded safe deferrals using the existing ticket template and allocator. Do not link them as current-work dependencies or revisit confirmed commitments without a new scope decision.

Traceability requirements:
- Every derived epic/ticket, including any saved draft, must link back to the source intake note (e.g., `Source intake: [[...]]`).
- Epic-Linked tickets must retain canonical `epic:` frontmatter linkage.

Ticket format requirements:
- User story: As a [ACTOR], I want [WHAT THE SYSTEM DOES], so that [OUTCOME].
- Gherkin AC includes:
  - 1 happy path scenario minimum
  - 1 edge/failure/constraint scenario minimum
  - Observable preconditions, action, and outcome in each scenario

### Phase 6: Readiness Check

Before finalizing artifacts, verify:
- Atom completeness: behavior + actors + constraints/assumptions
- Intake gate: `Source intake` links to a `Confirmed` intake with recorded explicit user confirmation of the scope.
- Measurability: baseline/target/time-window where applicable
- Testability: Gherkin steps are observable and unambiguous
- Scope boundaries: out-of-scope and constraints are explicit
- Scope and ownership: challenge whether each delivery ticket has one coherent outcome, clear exclusions and independently reviewable evidence, and whether any sibling duplicates its implementation ownership.
- Demo contract: confirm the actor, observable result, replay, verification target and exposure, decision, and checkpoint. Confirm a target that permits safe replay before the applicable review gate; a release target may separately require prior approval. In decomposition name exactly one replay owner before making any prerequisite Ready. Link to the contract from the ticket and choose the failure or constraint scenario most relevant to the journey and its boundaries.

Use the constitution and template checklists before setting `Ready`. If a gap remains, keep the artifacts non-ready and ask one targeted follow-up; if ready, finalize without further questions.

### Git handoff

Before saving confirmed artifacts, use [git-workspace-delivery](../git-workspace-delivery/SKILL.md) to choose the planning or delivery branch. After the readiness check, hand off the confirmed intake, derived work items, and any ticket-number update as one scoped checkpoint. Report the commit or why the checkpoint is uncommitted, and whether a separate planning PR must land before development. A Git commit or PR does not substitute for user confirmation.

## Standard Question Bank

Choose only one prompt per turn for the most important unresolved gap. Stop when enough evidence exists.

1) Problem and actor
- "Who experiences the problem most often?"
- "What exactly happens today that should not happen?"

2) Outcome and value
- "What business/user outcome should improve if this works?"
- "How would we measure success in 2-6 weeks?"

3) Constraints and assumptions
- "What hard constraints must hold (latency, legal, platform, rollout, retention)?"
- "What assumptions are we making that could be wrong?"

4) Scope boundaries
- "What is explicitly out of scope for this iteration?"
- "What can we defer without harming the outcome?"

5) Validation
- "What failure outcome must the actor be able to observe?"

## Output Contract

When asked to generate requirements, return sections in this exact order:
1) Summary of understood goal (3-5 lines)
2) Extracted requirement atoms (numbered)
3) Request Intake content, with interpretation status and decomposition decision; include the confirming evidence if confirmed
4) Readiness decision and unresolved questions, if any
5) Decomposition plan and downstream artifacts, if applicable (optional `Draft` artifacts until confirmation)

## Quality Bar

Reject or revise drafts that include:
- Generic actor labels without role context
- Vague outcomes without measurable targets
- Missing constraints/assumptions
- Tickets without failure/edge scenarios
- Epics with implementation detail instead of outcome framing

## Common Pitfalls

1. Asking too many open questions early.
Fix: Ask constraint-driven questions with choices when possible.

2. Writing tickets before actors and constraints are clear.
Fix: Complete requirement atoms first.

3. Over-linking every small task to epics.
Fix: Use standalone tickets for truly small, self-contained requirements.

4. Confusing solution details with requirement intent.
Fix: Keep epics outcome-oriented; put implementation in tickets/tasks.

## Verification Checklist

- [ ] Constitutions/templates were read before intake
- [ ] Request intake template was loaded and used
- [ ] Requirement atoms captured for each requested capability
- [ ] Request intake interpretation status is Confirmed before marking downstream artifacts Ready
- [ ] Confirmation Evidence includes the confirming phrase/event or compact Q&A confirmation summary for Confirmed intakes
- [ ] New project scaffolds and numbering follow their governing policy
- [ ] Epic vs standalone decision explicitly justified
- [ ] Every derived epic/ticket links back to source intake note
- [ ] Ticket includes user story + Gherkin happy/edge scenarios
- [ ] Constraints/assumptions explicitly listed
- [ ] Metrics are observable and time-bounded where relevant
- [ ] Open questions are listed only if blocking readiness
