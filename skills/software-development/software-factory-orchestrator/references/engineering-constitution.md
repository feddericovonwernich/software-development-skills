# Software Factory Engineering Constitution

**Agents own reasoning and substantive work. The factory owns workflow mechanics, state, integrity and enforcement.**

Apply this principle when designing, changing or reviewing the factory and when diagnosing operational friction. It governs how to build the factory. The [shared delivery workflow](../../sdlc-orchestrator/workflow.md) governs how to deliver a ticket. This document neither grants authority nor claims that every safeguard described here is implemented.

## Put each decision in the right place

| A person or model decides | The factory executes and checks |
|---|---|
| What the user needs, what is in scope and which decision requires user confirmation | Allocate identifiers, link records and check that required confirmation is recorded for the applicable scope |
| How to design, implement and test the change | Resolve the assigned checkout, capture observations and bind them to the candidate |
| Whether the evidence is sufficient and what verdict to give | Derive reviewer identity and destination, verify the binding, retain the verdict and enforce independent review gates |
| Why work is blocked, what could resolve it and whether another attempt is justified | Record the blocker, preserve originals, reconcile claims, enforce retry limits and execute permitted transitions |

Split hybrid tasks at the decision. A reviewer should supply a verdict, findings and relevant evidence, not transcribe a digest or compute a destination. A matching digest proves which bytes were retained, not whether a test was meaningful. A successful command does not establish consent, authorship, approval or permission to publish.

## One owner per workflow decision

Trace the effect to its existing owner before adding a transition. The CLI owns workflow policy: runtime discovery supplies observations, execution and reconciliation govern writer authority, review binds the independent seats to the candidate, and objective recovery determines the next legal action and ticket blockage. The scheduling owner obtains decisions; the CLI checks their provenance. An assignment ending does not necessarily end its host session.

A native tool may refuse to act if its verified target changes. It must not grant or veto the same transition using a second policy. A skill explains the decision, not a parallel algorithm. Reuse the owner's result at observation and mutation, rechecking changed evidence before the effect. Keep independent verification independent.

Review equivalent inputs through every affected role, including historical and interrupted work. Require a regression showing the same authority result and an explicit next step for refusals. A stricter role-specific requirement, such as keeping reviewer B isolated, must be named and tested separately.

## Make the correct operation the easiest one

- Give each role an operation named for its intent. Derive everything already known from authoritative records. Ask only for missing information or judgment. Reject contradictions rather than guessing.
- Implement a rule once in the CLI or its shared library. Native agent tools should supply verified context and invoke that same operation. Skills should teach objectives, decision criteria, available capabilities and escalation, not reproduce algorithms or file transactions.
- Enforce invariants where state changes and where another actor relies on it. Use role restrictions, schemas, write guards and publication checks as appropriate. A tool hook can prevent common mistakes; it is not a filesystem sandbox. Do not infer trusted publication from a well-formed file alone.
- Keep routine operations reliable across models. Reserve stronger models for harder reasoning. A model upgrade is not a fix for a path calculation, a copied identifier or a missing state check.

## Design the failure path with the success path

Assume interruptions, duplicate requests, invalid outputs, context loss and unavailable writers. Before introducing a state change, identify its owner, the evidence of completion and what a retry can safely do after each partial write. Preserve originals and make conflicts explicit. Provide a supported way to reconcile, reject or resume on the same verified inputs without manual ledger edits or duplicate effects.

When ownership, submission or external effects are uncertain, hold the affected work. Never invent evidence, silently bless an unsupported artifact, weaken review or repeat an uncertain action to clear a blocker. State what is known, what remains uncertain and who can resolve it.

## Diagnose the class of failure

For each observed blocker, separate the immediate safe recovery from the durable fix. Ask:

1. Which step required judgment, and which was bookkeeping?
2. What did the factory already know, and which record was authoritative?
3. Could one role-specific operation replace the manual steps?
4. Where could the invalid action be prevented or detected before another actor relied on it?
5. If the operation stopped halfway, how could an authorized actor recover without losing evidence or repeating work?
6. Which other roles, gates or delivery paths share the same failure mode?

For example, if a worker manually writes an outcome that looks valid but cannot be trusted or retired, address publication **and** recovery. Let the worker describe the result, let the factory capture and bind evidence, and provide an explicit way to preserve and reject an unsupported original. Another warning in a prompt would leave the same failure possible.

Use the smallest shared fix that covers the observed class. Clarify a skill when the missing information is genuinely a decision rule. Escalate missing authority to its owner. Record only observed friction through [feedback and resume](../SKILL.md#feedback-and-resume); a proposed improvement is not authorization to implement it.

## Verify the result in operation

Turn the observed failure into a regression case. Demonstrate both rejection of invalid work and successful completion or safe recovery of legitimate work. Check that independent review, provenance and authorization remain intact.

For workflow changes, exercise the installed factory on a representative disposable project with actual orchestration, workers and review. Independently check retained state and the requested user-visible behavior. Report separately what automated tests proved, what ran live and what remains blocked. A safe stop is evidence of a working guard, not a successful delivery. Compare retries, interventions, model usage and elapsed time on equivalent work before claiming efficiency gains.
