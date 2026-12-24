---
name: socratic-requirements-intake
description: Use when a request has unclear scope, actors, constraints or acceptance criteria, or needs confirmed intake before an epic or ticket can be Ready.
version: 1.3.0
license: MIT
---

# Socratic Requirements Intake

Turn uncertain user intent into confirmed, testable requirements and, when appropriate, downstream drafts. The requirement atom is **observable behavior + actors + constraints/assumptions**.

## Use

Use for discovery, intake, decomposition or readiness work. Do not use when approved artifacts fully specify the work or the user requests implementation only.

## Factory CLI

In examples, `factory` means `.software-factory/bin/factory` from the project root or `<factory-source>/src/bin/factory` from source. Invoke that path directly; do not assume it is on `PATH`. Put `--root ROOT` before the domain. Commands return JSON with `ok`, `violations`, `judgment_required`, and `data`; exit codes are 0 (no violations), 1 (failure/violations), and 2 (usage). Structural success is not confirmation or semantic approval.

## Mandatory context

Before discovery or drafting, read from the target repository:
- `REQUIREMENTS-CONSTITUTION.md`, `TICKETS-CONSTITUTION.md`, `OBSIDIAN-USAGE.md`;
- request-intake, epic and ticket templates;
- `tickets-system/<project>/project.md` and [application lifecycle policy](references/application-lifecycle-policy.md).

Use constitutions for policy, templates for schema, and Obsidian guidance for links and authoring. If a required source is absent, record the gap; do not mark artifacts Ready against assumed policy. Establish the recorded stage, core outcome and operating boundaries. If stage is missing, ask; do not assume POC.

## Discovery and decomposition

Ask at most one high-leverage question per turn, including confirmation turns. After two or three answers, restate understanding and assumptions. Stop when readiness questions are resolved. Gather:
- the problem/opportunity, primary actor and desired outcome;
- for each requirement: behavior, actors, constraints and assumptions;
- observable success measures and relevant time window;
- explicit scope exclusions, failure boundaries and demo/replay target.

Replace vague verbs with observable behavior and generic actors with role-specific actors. Surface behavior-affecting assumptions rather than silently deciding them.

Start decomposition with the next demonstrable increment under the lifecycle policy. Read the constitution's Epic-vs-Ticket and traceability rules, including the current small-change threshold. Prefer one standalone ticket when eligible; retain the journey and integrated proof together. Split only for concrete dependencies or approved ownership, not by file or layer. Compare siblings and implementation, assign one owner per behavior/invariant, and keep integration evidence in a verification-only checklist when appropriate. Preserve every accepted requirement with an owner or explicit deferral.

Before scope confirmation, apply and record lifecycle disposition for proposed prerequisites. Keep accepted behavior and safeguards; list safe deferrals separately. Never silently defer an explicit commitment. Name exactly one replay owner (delivery ticket or verification-only integration checklist) before making a prerequisite Ready.

## Filing and confirmation

Draft the Request Intake first from `request-intake-template.md`. Until the user explicitly confirms the interpreted scope, keep it `Draft`, interpretation `Unconfirmed`, decomposition `Not Ready`, with unresolved questions. Write the interpreted scope in the note itself, safe deferrals under `Scope excluded`: the user confirms that text, not a summary of it. Ask one question, or only confirmation if that is the sole gap. Optional downstream drafts remain Draft, never Ready.

For filing, use the authoritative allocator only after a complete compatible inventory. Existing IDs and paths are preserved. The command's `--authority` must be the project root and `--compatible` attests that the inventory is complete; repeat `--issued ID` for known externally issued IDs. If allocation is unsafe or blocked, keep the draft unfiled and unnumbered. To assign an ID to an existing unnumbered intake, pass `--existing PATH`.

```sh
factory --root "$ROOT" intake create SLUG "Intake title" --authority "$ROOT" --compatible [--issued EXISTING-ID] [--existing PATH]
```

The CLI allocates an ID, renders the Draft template, and returns its path; it does not discover requirements, confirm scope or mark the intake Ready. Fill the draft with the conversation evidence and constraints. Accepting an assumption or resolving the last question is not confirmation.

**In a factory,** the coordinator asks for the confirmation on the native form, once no question is open, and not also in the conversation:

```sh
factory --root "$ROOT" intake confirm-request SLUG INTAKE-ID [INTAKE-ID ...]
factory --root "$ROOT" intake confirm-apply SLUG --request SHA
```

Present each of `data.asks` in order, as [the confirmed intake](../../../docs/factory-records.md#the-confirmed-intake) says; `data.lacking` names what the scope still lacks. Then put the returned `evidence` line under Confirmation Evidence and set the note `Confirmed`. If the user corrects something, correct the note and make a new request. Any later change to the scope needs its own confirmation; adding tickets, links or the status does not.

**Without a factory,** ask in the conversation, and preserve the explicit confirming phrase/event or compact Q&A (question, user answer, confirmed interpretation) before `Confirmed`.

After confirmation, file derived artifacts only as needed, linking every epic/ticket to the source intake. Use the allocator rather than editing counters or numbering manually:

```sh
factory --root "$ROOT" ticket create SLUG "Artifact title" --authority "$ROOT" --compatible --type TYPE [--issued EXISTING-ID] [--evidence PI-EVIDENCE.json]
```

`--type` must be a configured ticket type. Use `--evidence` only for sanitized PI proposal fields. Complete the generated Draft from its project template, including canonical `epic:` linkage when Epic-Linked, source-intake link, ownership, constraints and Gherkin happy-path plus edge/failure scenarios. Allocation is not approval or readiness.

Use structural checks and interpret them alongside the policy and user evidence:

```sh
factory --root "$ROOT" intake validate SLUG INTAKE-ID
factory --root "$ROOT" ticket validate SLUG TICKET-ID [--resume] [--allow-pi]
factory --root "$ROOT" project inspect SLUG
```

`intake validate` checks a Confirmed/Ready intake, and its `confirmation` says whether the owner of a factory confirmed exactly this text. `ticket validate` checks a Ready ticket or an authorized resume state. Read every violation and `judgment_required` item; these tools do not confirm user intent, resolve semantic gaps, authorize a transition, or establish ticket readiness on their own. Do not use unavailable commands to edit status or counters.

## Readiness and handoff

Before finalizing, verify:
- complete behavior/actor/constraint atoms, explicit exclusions and measurable outcomes where applicable;
- explicit confirmation evidence before any derived artifact is Ready;
- observable, unambiguous Gherkin happy path and edge/failure case;
- source intake traceability, canonical epic linkage and coherent single-owner scope;
- demo contract: actor, observable result, approved verification target/exposure, replay steps, decision, first checkpoint and one replay owner;
- constitution and template checklists; unresolved blockers keep work non-ready.

Use `git-workspace-delivery` for branch/checkpoint handoff. After readiness, hand off the confirmed intake, derived artifacts and any numbering change as one scoped checkpoint. Report commit state and whether a separate planning PR must land before development. A commit or PR never substitutes for user confirmation.

## Questions and output

Ask only the highest-priority unresolved question. Useful prompts:
- Who is blocked, and at what exact moment?
- What observable outcome should improve, and how will it be measured?
- Which constraint or assumption could change the decision?
- What can safely be deferred without breaking an explicit commitment?

When asked to generate requirements, return in this order:
1. Understood goal (3–5 lines).
2. Numbered requirement atoms.
3. Request Intake with interpretation/decomposition status and confirmation evidence if confirmed.
4. Readiness decision and unresolved questions.
5. Decomposition and optional Draft downstream artifacts.

Keep intake interpretation confirmed only by explicit user evidence. Keep assumptions, safe deferrals, and implementation choices distinct.
