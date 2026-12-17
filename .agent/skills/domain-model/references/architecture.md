# Factory domain architecture

The target design for `src/bin/factorylib` and the code that talks to it. [The domain-model skill](../SKILL.md) explains how to work with it. The guards in `guards/rules/code/boundaries.py` hold the code to it: every crossing fails the build.

Decisions that shape or bend this design are recorded as ADRs in [adr/](../adr/README.md).

## Why

The factory's rules are workflow decisions: does this submission count as progress, which reviewer may continue, may this ticket be blocked, is this retry budget spent. Today each CLI command opens the raw record files and works these answers out for itself. The same decision is computed at preparation, reservation, publication, validation, objective, continuity and in the native tools, and the copies drift. #71 and #63 are two of the results. #62 unified one decision without giving it a home, and #63 shows it drifting again.

The fix is ownership. Every record type has one owner, every decision is computed by the owner of the facts it rests on, and everything else asks.

## Layers

From the inside out. A layer may import only the layers before it.

1. **Kernel** (the top of factorylib: `core.py`, `_layout.py`, `_records.py`; see [ADR-002](../adr/ADR-002-kernel-stays-at-the-top.md)): results and failures, the run layout, hashing and atomic record publication. No workflow knowledge.
2. **Records**, one package per aggregate (`<aggregate>/records.py`): the only code that opens, parses, validates and writes that aggregate's files. It translates historical formats into the current model, so legacy branches stop at this edge. It returns typed records, never a raw frontmatter dict.
3. **Model** (`<aggregate>/model.py`): the aggregate, its invariants and its **decisions**. Pure: it takes records and observations and returns values. It never touches the file system, Herdr, Git or the clock.
4. **Application** (`cli/`): one module per CLI command. It loads aggregates through their packages, gathers observations through adapters, asks the model for a decision and carries it out. It holds no policy of its own.
5. **Adapters** (`runtime/`): Herdr, Git, OMP sessions and telemetry. They report observations, such as whether a host is live, and perform effects. They decide nothing about the workflow.

A decision returns one value with everything its consumers need, for example `Decision(action, reason, can_block, next=…)`. A command that needs a decision calls the owner; it never re-derives part of it, and it does not post-check the answer with a rule of its own.

## Bounded contexts

### Planning
Projects, intakes, ticket notes, questions and project docs in the vault. Aggregates: **Project**, **Intake**, **Ticket** (readiness, transitions), **Question** (immutable questions and answers). Delivery uses Planning only through its package API, for example `planning.ticket.readiness(...)` or `planning.question.pending(...)`.

### Delivery
Everything between a ready ticket and its closure. Its aggregates, in dependency order (an aggregate may use the public API of those before it):

1. **Assignment**: one unit of work for one writer. Owns the dispatch, launch claim, execution states, submission, outcome or verdict, receipt and settlement as one lifecycle: prepared → reserved → active → submitted → accepted, or → settled. Decisions: *may it launch*, *is it live*, *does this submission count as progress* (#71), *may it be settled*.
2. **RetryBudget**: one per prerequisite. Owns the retry ledger and resets. Decisions: *is this attempt halted or exhausted*, *how does this disposition settle*, *what renewals are available*.
3. **GateRound**: one review round of one gate. Owns the round ledger, binding, staged proof and the seats' verdicts (which are Assignments). Decisions: *which seats are needed*, *is the gate approved* (one definition), *is the staged proof complete* (checked before review is spent), *what is the next legal review route* for a missing, rejected or interrupted seat (#63).
4. **TicketDelivery**: the aggregate root of one ticket's run. Owns the pin, brief, ownership, journal, holds and closure. Decisions: *what is the next action across its objectives*, *may the ticket be blocked, reset or transferred*, *is it closable*. It composes the decisions of the aggregates above; it does not recompute them.
5. **Schedule**: the factory-level ownership lock and the eligibility of tickets to run side by side.

### Runtime (adapters)
Herdr panes and agents, Git, OMP session upgrades and telemetry. Observations go in, effects come out.

### Native tools and scripts
The OMP extension (`src/extensions/factory-trace/`) and the bash scripts are clients of the CLI. They pass context in and act on what the CLI returns. The CLI returns everything they would otherwise compute: seat and model, lane, record paths, review series and pair ids. Hot paths that do not call the CLI (the write guard, the continuity watcher, retirement) take workflow names, such as lanes, roles, components, dispositions, verdicts and record names, from `vocabulary.ts`, which reads `vocabulary.json` as `factory vocabulary` generates it from the owners ([ADR-007](../adr/ADR-007-native-vocabulary-is-generated.md)). Native code keeps only transport, last-moment target checks (the target changed under me) and presentation. One TypeScript client module spawns the CLI.

## Current → target

| Current | Target |
|---|---|
| `core.py`, `_layout.py`, `_records.py` | stay at the top as the kernel ([ADR-002](../adr/ADR-002-kernel-stays-at-the-top.md)) |
| the planning rules of `cli/project.py`, `cli/intake.py`, `cli/ticket.py`, `cli/question.py`, `cli/docs.py`, `cli/_allocate.py`, `cli/_bootstrap.py` (records done: `planning/records.py`) | `planning/` aggregates |
| the decision rules of `cli/_progress.py` (done: `delivery/assignment/model.py`), `cli/dispatch.py`, `cli/execution.py`, `cli/artifact.py`, `cli/_publication.py`, `cli/_submission.py`, `cli/handoff.py`, `cli/evidence.py`, `cli/feedback.py`, `cli/_progress.py`, worker part of `cli/continuity.py` | `delivery/assignment/` |
| the budget decision of `cli/retry.py` (done: `delivery/retry/model.py`), `cli/retry.py`, `cli/_reset.py`, settlement part of `cli/objective.py` | `delivery/retry/` |
| the contextual route rules of `cli/_review_recovery.py` (done: `delivery/gate/model.py`), `cli/round.py`, `cli/binding.py`, `cli/review.py`, `cli/gate.py`, `cli/_review_recovery.py`, `cli/_review_approval.py`, review part of `cli/objective.py` | `delivery/gate/` |
| `cli/run.py`, `cli/journal.py`, `cli/_durable.py`, the ticket rules in `cli/assignment.py` (the `assignment` command, moved from `delivery/assignment.py`), `cli/_authority.py`, `cli/_approval.py`, `cli/archive.py`, `cli/hold.py`, `cli/objective.py`, delivery and ticket parts of `cli/continuity.py`, `cli/_reconcile.py`, `cli/recovery.py`, `cli/_preserve.py`, `cli/_legacy.py`, `cli/closure.py`, `cli/_blocked.py` | `delivery/ticket/` |
| the scheduling rules of `cli/schedule.py` (records done: `delivery/schedule/records.py`) | `delivery/schedule/` |
| the Herdr, Git, OMP and telemetry calls of `cli/_runtime.py`, `cli/git.py`, `cli/telemetry.py`, `cli/_approval.py` (done: `runtime/`), and of `cli/upgrade.py` | `runtime/` |
| command entry points of all of the above (done) | `cli/` |

`recovery/`, `handoffs/`, `review/` and `integrations/` are gone: their modules moved to `cli/` unchanged, and their rules move from there into the aggregates whose state they read. Lifecycle stages are not domains.

## Rules the guards enforce

Each is strict: a crossing fails the build, with no allowlist. They were ratchets during the migration (#82), until no crossing was left.

- **layer-direction**: packages rank kernel, planning, assignment, retry, gate, ticket, schedule, runtime, cli, and an import points to a lower rank. So Delivery may use Planning but not the reverse, aggregates follow the order above, and the CLI commands in `cli/` sit on top. Runtime adapters import only the kernel.
- **aggregate-privacy**: other packages import an aggregate's package (`delivery.gate`), never its modules (`delivery.gate.records`), and no package imports another's `_` modules or names.
- **records-through-repositories**: record files are parsed (`load_note`, `json.loads`, `yaml` loads) only in a `records.py` repository or the kernel. With every reader going through the owner, no other module has the facts to re-derive the owner's decisions.
- **domain-packages**: every factorylib module sits in a package the model places (kernel, planning, an aggregate, runtime or cli). A new package is a design change: add it here and to the ranks first.
- **pure-models**: an aggregate's `model.py` takes records and observations as values and returns decisions. It does no file, process or clock I/O, and imports no records module, `runtime/` or `cli/`. Commands read, call the model, and write what it decided.
- **thin-native-clients**: the extension and the bash scripts spawn the CLI only through `cli.ts` and hard-code no seats, roles, dispositions, verdicts or record names.
- **Decision equivalence**: `tests/decisions/` feeds the same records to every surface and requires the same answer. It starts as a characterization of today's answers, including the known disagreements, and each disagreement turns into an equality when its owner is in place.

What stays with review, because no rule can decide it: whether a new rule belongs to the right aggregate, whether two similar-looking rules are really one policy, and which of two disagreeing answers is correct. Use [decision-ownership-review](../../decision-ownership-review/SKILL.md) for those.

## Migration

One step per pull request. Moves never change behaviour; behaviour changes never move code. Each step shrinks a baseline and leaves the suite green; behavioural steps end with a live VF-001.

Complete (#82, #81–#103): every step below landed, the boundary rules are strict, and VF-001 passed live on the result. Decisions that still sit inline in `cli/` move into their aggregates' models when that code is next changed, with a characterization in `tests/decisions/` when two surfaces could disagree.

1. This design, the domain-model skill and an `AGENTS.md` pointer.
2. Characterization tests in `tests/decisions/`: progress, review route, blockability, retry state. Add a family when a step reaches it, for example staged proof before review (#63) with GateRound.
3. Ratchet guards in `guards/rules/code/boundaries.py`, with today's crossings as their baselines.
4. Record repositories: round, dispatch, outcome and verdict, ticket run, launch and execution claims. Pure moves behind typed records.
5. Assignment aggregate, with one progress decision (#71, EP-044).
6. GateRound aggregate: seats, one approval, proof preflight, review route (#63, EP-039, EP-041, EP-042).
7. RetryBudget, then TicketDelivery and Schedule. `recovery/` and `handoffs/` dissolve.
8. Planning aggregates and the runtime adapters.
9. The CLI returns what native code computes today; the extension gets one CLI client and loses its policy; the bash wrapper reads the seat from the CLI.
10. Skills stop restating CLI algorithms and point at the command that decides.
11. Every baseline empty; every boundary rule strict.

Each step that unifies two disagreeing answers needs a decision-ownership review naming which answer is right, a regression for the losing input, and its characterization updated in the same change.
