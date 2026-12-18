---
name: domain-model
description: Model factory code as bounded contexts and aggregates that own their records and decisions. Use whenever you change src/bin/factorylib, the factory-trace extension or the bash scripts, and always before adding a feature, a record, a CLI command or a workflow rule.
---

# Domain model

Read the [architecture](references/architecture.md) before changing factory code. It names the contexts, the aggregates, what each owns and the migration in progress. The [decision records](../../../decisions/README.md) (ADRs, in `decisions/` at the root) record the decisions taken along the way; when you choose between options a reviewer could reasonably weigh differently, such as which of two disagreeing answers wins, add one. Where the code itself sits is mapped in [factorylib](references/factorylib.md) and [factory-trace](references/factory-trace.md).

The factory's bugs come mostly from one shape: a workflow decision computed in several places that drift apart. #71 (progress) and #63 (review routing) are both that. The cure is ownership, and the mindset is: **find the owner, put the rule there, and ask it everywhere else.**

## Before writing code

1. **Name the decision as a question.** "May this reviewer continue in this round?", not "check the round number".
2. **Find its owner.** The owner is the aggregate whose records hold the facts the answer rests on: Assignment, RetryBudget, GateRound, TicketDelivery, Schedule, or a Planning aggregate. If two aggregates seem to own it, the one later in the dependency order composes the earlier ones' decisions. If none fits, stop and propose a model change before coding.
3. **Search for existing answers.** Grep by effect, error code and record name, not only by function name. If the decision is already computed somewhere, even partly, extend that one. If it is computed in two places that disagree, that is a decision-ownership problem: resolve it with [decision-ownership-review](../decision-ownership-review/SKILL.md) before adding a third.

## Where things go

- **A new record or field**: in the owning aggregate's `records.py`, parsed into a typed record. Historical formats are translated there. Nothing else opens the file.
- **A new rule**: a decision in the owner's model, pure (the `pure-models` rule refuses I/O there). A small model is one `model.py`; a larger one is a `model/` package with one module per concept (holds, closure, rounds, ...), and the rule goes in the module of its concept. It returns one value that carries the action, reason and anything consumers need. Consumers call it and act on the answer; they do not re-check it with a rule of their own.
- **A new CLI command**: a thin module in `cli/` that loads aggregates, gathers observations through adapters, asks for a decision and carries it out.
- **Something Herdr, Git or an agent harness (OMP, Claude Code) must do or report**: an adapter in `runtime/` (for a harness, behind the port in `runtime/_harness.py`), called from the application layer. Adapters observe and act; they never decide workflow.
- **Something the extension or a bash script needs to know**: make the CLI return it. Native code never routes seats, maps lanes, builds record paths, computes ids or re-validates a CLI answer.
- **Something a skill tells an agent**: teach the decision and the command that makes it. Never restate the algorithm; it will drift from the code.

Keep every file under 500 lines (`file-size`, [ADR-015](../../../decisions/ADR-015-files-own-one-concept.md)). When a module grows past it, split it by the concepts it already holds, into modules named for them: never `part1`/`part2`, `utils` or `helpers`. The rule has no allowlist.

## Review checklist

- Does every decision this change touches have exactly one owner, and does every consumer ask it?
- Does any new code open a record file it does not own, import another aggregate's modules or private names, or import against the layer and context order?
- Does the extension, a bash script or a skill now hold a rule, constant or path that the CLI owns?
- If two answers disagreed, which one won and why, and is there a regression for the losing input with its characterization in `tests/decisions/` updated?
- Is a move mixed with a behaviour change? Split them.

## Enforcement

The boundary rules in `guards/rules/code/boundaries.py` make every crossing fail the build; there is no allowlist. Follow [deterministic-guards](../deterministic-guards/SKILL.md) when you add or change one. When you find a crossing that a rule could have refused but none did, add the rule in the same change.
