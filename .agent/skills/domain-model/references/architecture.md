# Factory domain architecture

The target design for `src/bin/factorylib` and the code that talks to it. [The domain-model skill](../SKILL.md) explains how to work with it. The guards in `guards/rules/code/boundaries.py` hold the code to it: every crossing fails the build.

Decisions that shape or bend this design are recorded as ADRs in [decisions/](../../../../decisions/README.md) at the repository root.

## Why

The factory's rules are workflow decisions: does this submission count as progress, which reviewer may continue, may this ticket be blocked, is this retry budget spent. Before #82, each CLI command opened the raw record files and worked these answers out for itself. The same decision was computed at preparation, reservation, publication, validation, objective, continuity and in the native tools, and the copies drifted. #71 and #63 are two of the results. #62 unified one decision without giving it a home, and #63 shows it drifting again.

The fix is ownership. Every record type has one owner, every decision is computed by the owner of the facts it rests on, and everything else asks.

## Layers

From the inside out. A layer may import only the layers before it.

1. **Kernel** (the top of factorylib: `core.py`, `_layout.py`, `_records.py`; see [ADR-002](../../../../decisions/ADR-002-kernel-stays-at-the-top.md)): results and failures, the run layout, hashing and atomic record publication. No workflow knowledge.
2. **Records**, one package per aggregate (`<aggregate>/records.py`): the only code that opens, parses, validates and writes that aggregate's files. It translates historical formats into the current model, so legacy branches stop at this edge. It returns typed records, never a raw frontmatter dict.
3. **Model** (`<aggregate>/model.py`): the aggregate, its invariants and its **decisions**. Pure: it takes records and observations and returns values. It never touches the file system, Herdr, Git or the clock.
4. **Application** (`cli/`): one module per CLI command. It loads aggregates through their packages, gathers observations through adapters, asks the model for a decision and carries it out. It holds no policy of its own.
5. **Adapters** (`runtime/`): Herdr, Git, native agent sessions (OMP and Claude Code, one adapter per harness, [ADR-027](../../../../decisions/ADR-027-native-sessions-run-behind-a-harness-port.md)) and telemetry. They report observations, such as whether a host is live, and perform effects. They decide nothing about the workflow.

A decision returns one value with everything its consumers need, for example `Decision(action, reason, can_block, next=…)`. A command that needs a decision calls the owner; it never re-derives part of it, and it does not post-check the answer with a rule of its own.

## Bounded contexts

### Planning
Projects, intakes, ticket notes, questions and project docs in the vault. Aggregates: **Project**, **Intake** (its readiness, and whether the owner confirmed exactly this text: a private ledger of the texts confirmed, [ADR-046](../../../../decisions/ADR-046-the-owner-confirms-an-intake-once-and-the-factory-keeps-the-exact-text.md)), **Ticket** (readiness, transitions), **Question** (immutable questions and answers), **Permissions** (the owner's standing permissions: the private ledger of their answers and the project's record of them, [ADR-045](../../../../decisions/ADR-045-the-owner-s-standing-permissions-are-a-project-record-the-factory-asks.md)). **Delegation** (whom the owner lets answer for them, for what and until when, [ADR-053](../../../../decisions/ADR-053-the-owner-can-name-a-delegate-who-answers-for-them.md)). Permissions decides *may this factory do this now without asking*, and Delegation *may this answer count for the owner*; whether the thing itself is ready stays with its owner, such as TicketDelivery for a merge. Delivery uses Planning only through its package API, for example `planning.ticket.readiness(...)` or `planning.question.pending(...)`.

### Delivery
Everything between a ready ticket and its closure. Its aggregates, in dependency order (an aggregate may use the public API of those before it):

1. **Assignment**: one unit of work for one writer. Owns the dispatch, launch claim, execution states, submission, outcome or verdict, receipt and settlement as one lifecycle: prepared → reserved → active → submitted → accepted, or → settled. Decisions: *may it launch*, *is it live*, *does this submission count as progress* (#71), *may it be settled*.
2. **RetryBudget**: one per prerequisite. Owns the retry ledger and resets. Decisions: *is this attempt halted or exhausted*, *how does this disposition settle*, *what renewals are available*.
3. **GateRound**: one review round of one gate. Owns the round ledger, binding, staged proof and the seats' verdicts (which are Assignments). Decisions: *which seats are needed*, *may this round advance, and if not, who acts next* (`check_round`, one definition; for a round that a checker judges, `model/checked.py`, [ADR-051](../../../../decisions/ADR-051-a-checker-decides-what-blocks-a-review.md)), *does the last look at the finished product count now* (`model/last_look.py`, [ADR-052](../../../../decisions/ADR-052-what-a-ticket-leaves-open-gets-a-last-look-and-becomes-issues.md)), *is the staged proof complete* (checked before review is spent), *what is the next legal review route* for a missing, rejected or interrupted seat (#63).
4. **TicketDelivery**: the aggregate root of one ticket's run. Owns the pin, brief, ownership, journal, holds and closure. Decisions: *what is the next action across its objectives*, *may the ticket be blocked, reset or transferred*, *is it closable*, *is this pull request the reviewed change and may it be published* (`model/publication.py`), *did the reviewers judge each decision the factory took* (`model/decisions.py`, ADR-045), *may a ticket whose earlier delivery is over start again, and from which commit* (`model/restart.py`, ADR-047), *does everything a checked review left open have an end* (`model/leftovers.py`, ADR-051), *which issues may be filed for it, and what does each end* (`model/filing.py`, [ADR-052](../../../../decisions/ADR-052-what-a-ticket-leaves-open-gets-a-last-look-and-becomes-issues.md)). It composes the decisions of the aggregates above; it does not recompute them.
5. **Schedule**: the factory-level ownership lock and the eligibility of tickets to run side by side.

### Runtime (adapters)
Herdr panes and agents, Git, native sessions and their upgrades, telemetry and the processes of a bound check (`_process.py`). Observations go in, effects come out. A native session runs on a harness, OMP or Claude Code; the harness port (`_harness.py`) gives each its adapter (`_omp.py`, `_claude.py`) for its session identity, transcripts, Herdr reference and foreground process ([ADR-027](../../../../decisions/ADR-027-native-sessions-run-behind-a-harness-port.md)). A session reference without a harness is OMP's.

### Native tools and scripts
The native extension (`src/extensions/factory-trace/`) and the bash scripts are clients of the CLI. The extension's tools and hooks live once, harness-neutral, in `core/`; each agent harness has a registration beside it (`omp/`, `claude/`) that only maps its events, contexts and tool calls onto the core ([ADR-028](../../../../decisions/ADR-028-native-tools-and-hooks-are-a-harness-neutral-core.md)). On Claude Code the lane's MCP server holds the core for the session, and each hook forwards its event to it ([ADR-029](../../../../decisions/ADR-029-claude-code-lanes-run-the-core-in-their-mcp-server.md)). Every lane starts through `software-factory-lane`, which asks `factory runtime lane` for the seat's harness and model and execs `software-factory-omp` or `software-factory-claude`; native code learns the harness from the CLI and never reads the model map ([ADR-030](../../../../decisions/ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md)). They pass context in and act on what the CLI returns. The CLI returns everything they would otherwise compute: seat and model, lane, record paths, review series and pair ids. Hot paths that do not call the CLI (the write guard, the continuity watcher, retirement) take workflow names, such as lanes, roles, components, dispositions, verdicts and record names, from `vocabulary.ts`, which reads `vocabulary.json` as `factory vocabulary` generates it from the owners ([ADR-007](../../../../decisions/ADR-007-native-vocabulary-is-generated.md)). Native code keeps only transport, last-moment target checks (the target changed under me) and presentation. One TypeScript client module spawns the CLI.

## Where the code lives

| Package | Holds |
|---|---|
| `core.py`, `_layout.py`, `_records.py` | the kernel, at the top ([ADR-002](../../../../decisions/ADR-002-kernel-stays-at-the-top.md)) |
| `planning/` | vault records (`records.py`) and the planning decisions (`model.py`): project and lifecycle, intake, ticket readiness and transitions, questions, docs, id allocation, bootstrap and process improvement, the owner's standing permissions (`model/permissions.py`) and which changes are planning content (`model/content.py`, ADR-045), which text of an intake the owner confirms and whether they did (`model/confirmation.py`, ADR-046), and whether an answer counts for the owner, theirs or their delegate's (`model/delegation.py`, ADR-053) |
| `delivery/assignment/` | dispatches, seats, writer executions and claims, outcome submission and validation, handoffs, evidence, feedback, publication, progress and the completion requirement, observed-check receipts and their proof (`model/checks.py`, [ADR-023](../../../../decisions/ADR-023-a-check-counts-only-when-the-factory-observed-it-run.md)), whether retained evidence is execution output (`model/evidence.py`, [ADR-025](../../../../decisions/ADR-025-proof-evidence-is-execution-output-never-authored-text.md)), the findings of a verdict and the items of a ruling (`model/rulings.py`, ADR-051), what agents read of a dispatch and of an outcome (`model/sheet.py`, [ADR-050](../../../../decisions/ADR-050-agents-read-a-short-view-and-the-record-keeps-everything.md)), worker continuity |
| `delivery/retry/` | the retry ledger, its budget, settlement, upgrades and resets |
| `delivery/gate/` | rounds, bindings, reviewer seats and independence, verdicts, approval, the ruling of a checked round and its limit (`model/checked.py`) and the owner's answers to it (`model/answers.py`, ADR-051), staged proof, review routes and recovery, route history, and the retained-candidate fact (`model/retained.py`, [ADR-022](../../../../decisions/ADR-022-verifying-a-retained-candidate-is-bound-at-preparation.md)) |
| `delivery/ticket/` | the run, pin and brief, ownership, journal, holds, the objective decision, admitting and routing a retained verification (`model/verification.py`, ADR-022, [ADR-024](../../../../decisions/ADR-024-a-retained-verification-follows-the-retry-budget-routes.md)), blockability, publication and delegated decisions (ADR-045), the intake that a brief pins (`model/intake_pin.py`, ADR-046), closure and the final commit it binds (`model/checkpoint.py`, [ADR-026](../../../../decisions/ADR-026-closure-accepts-the-approved-tests-committed-over-the-reviewed-revision.md)), archive, recovery, continuity and upgrade |
| `delivery/schedule/` | the factory schedule: ownership, eligibility, write scopes and conflicts |
| `runtime/` | the Herdr, Git and telemetry adapters, the native-session harness port and its OMP and Claude Code adapters (`_harness.py`, `_omp.py`, `_claude.py`, [ADR-027](../../../../decisions/ADR-027-native-sessions-run-behind-a-harness-port.md)), GitHub (`_github.py`) and the effects of publishing (`_effects.py`), and the processes of a bound check (`_process.py`) |
| `cli/` | one module per command and the `_` modules they share, such as `_observed_check.py` (`assignment run-check`) and `_verification.py` (what a retained verification's admission rests on) |

A command in `cli/` reads records through repositories and observations through `runtime/`, asks the model, and writes what it decided. Observations a rule needs only on some branches are passed to the model as callables, so it asks for them exactly where the rule did (`retry.budget(configured_model)` is the first example). Three kinds of code stay in `cli/` on purpose, and the extraction PRs (#107–#112) list each case:
- **Filesystem and Git identity checks**: symlinks, resolution, existence, byte comparison of an original against what is about to be written. They are observations, not decisions.
- **Presentation**: prompts, approval forms and judgment texts.
- **Walks that read as they decide**: for example the review producer walk and the backward search for a test approval. They read the next record only when the previous one did not settle the answer, and their steps ask the model.

`recovery/`, `handoffs/`, `review/` and `integrations/` are gone. Lifecycle stages are not domains.

## Rules the guards enforce

Each is strict: a crossing fails the build, with no allowlist. They were ratchets during the migration (#82), until no crossing was left.

- **layer-direction**: packages rank kernel, planning, assignment, retry, gate, ticket, schedule, runtime, cli, and an import points to a lower rank. So Delivery may use Planning but not the reverse, aggregates follow the order above, and the CLI commands in `cli/` sit on top. Runtime adapters import only the kernel.
- **aggregate-privacy**: other packages import an aggregate's package (`delivery.gate`), never its modules (`delivery.gate.records`), and no package imports another's `_` modules or names.
- **records-through-repositories**: record files are parsed (`load_note`, `json.loads`, `yaml` loads) only in a `records.py` repository or the kernel. With every reader going through the owner, no other module has the facts to re-derive the owner's decisions.
- **domain-packages**: every factorylib module sits in a package the model places (kernel, planning, an aggregate, runtime or cli). A new package is a design change: add it here and to the ranks first.
- **pure-models**: an aggregate's model (`model.py`, or a `model/` package of concept modules) takes records and observations as values and returns decisions. It does no file, process or clock I/O, and imports no records module, `runtime/` or `cli/`. Commands read, call the model, and write what it decided.
- **file-size**: no source or test file over 500 lines ([ADR-015](../../../../decisions/ADR-015-files-own-one-concept.md)).
- **thin-native-clients**: the extension and the bash scripts spawn the CLI only through `cli.ts` and hard-code no seats, roles, dispositions, verdicts or record names.
- **thin-registrations**: a harness registration (`omp/`, `claude/`, the package's `index.ts`) only maps: it reads no environment, spawns nothing, calls no CLI and imports the core only through `core/index.ts`; Claude Code's hook client never loads the core, and the core names no harness API (ADR-028, ADR-029).
- **Decision equivalence**: `tests/decisions/` feeds the same records to every surface and requires the same answer. It starts as a characterization of today's answers, including the known disagreements, and each disagreement turns into an equality when its owner is in place.

What stays with review, because no rule can decide it: whether a new rule belongs to the right aggregate, whether two similar-looking rules are really one policy, and which of two disagreeing answers is correct. Use [decision-ownership-review](../../decision-ownership-review/SKILL.md) for those.

## Migration

One step per pull request. Moves never change behaviour; behaviour changes never move code. Each step shrinks a baseline and leaves the suite green; behavioural steps end with a live VF-001.

Complete (#82, #81–#103): every step below landed, the boundary rules are strict, and VF-001 passed live on the result. The decisions then left inline in `cli/` moved into the models (#107–#112). The extraction found surfaces that answered one question differently, and ADR-009 to ADR-014 settle them.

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
