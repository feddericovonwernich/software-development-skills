# Guard history

Every deterministic guard rule in `guards/rules/`, why it exists, and how to comply. `guards/run.py` enforces all of them on every run, and CI runs it on every pull request and every push to `main`. A test (`guards/tests/test_guards_history.py`) fails when a rule has no entry here, or an active entry has no rule.

To add a rule, follow [deterministic-guards](../.agent/skills/deterministic-guards/SKILL.md). Entries are append-only. A retired rule moves to **Retired** with the reason and the PR that retired it; it is never deleted.

Each entry gives:
- **Scope**: `tests` and `code` rules check sources before any test runs; `runtime` rules check each test while it runs.
- **Added**: the PR and date.
- **Prevents**: the slop the rule makes impossible.
- **Incident**: what happened that made the rule worth having.
- **Comply**: what to do instead, and how to declare an exception if one is allowed.

## Active

### factorylib-foundations
- **Scope:** code
- **Added:** #64, 2026-12-16
- **Prevents:** new modules dropped at the top of `bin/factorylib` instead of in their domain package.
- **Incident:** factorylib had grown into a flat list of modules that agents and humans could not navigate. #64 grouped it into domain packages; this rule keeps it from flattening again.
- **Comply:** put the module in `planning`, `delivery`, `handoffs`, `review`, `recovery` or `integrations`. Only `__init__`, `commands`, `core`, `_layout` and `_records` live at the top.

### factorylib-commands
- **Scope:** code
- **Added:** #64, 2026-12-16
- **Prevents:** public domain modules that are not a CLI command, and commands whose module has another name.
- **Incident:** introduced with the #64 layout, where each public module is the command of the same name, so the CLI registry and the file tree tell the same story.
- **Comply:** register a public module in `COMMANDS` under its own name, or prefix a helper module with `_`. A package's record repository, `records.py`, is not a command; `records-through-repositories` requires that name. Nor is its model, `model.py`, which `pure-models` holds by that name.

### home-from-core
- **Scope:** code
- **Added:** #64, 2026-12-16
- **Prevents:** paths computed from `__file__` outside `factorylib/core.py`.
- **Incident:** `retry.py` located `factory-models.json` with `Path(__file__).parents[1]`. When #64 moved it into a package, the path pointed at the wrong directory.
- **Comply:** resolve factory files from `core.HOME`.

### authority-handlers-resolve
- **Scope:** code
- **Added:** #65, 2026-12-16
- **Prevents:** authority checks in `cli/_authority.py` that name a handler which does not exist.
- **Incident:** #65 loads only the requested command, so `_authority` identifies handlers by module and function name instead of importing them. A misspelt or renamed handler would silently stop matching, and its authority check would no longer apply.
- **Comply:** keep every `_is(handler, module, *names)` pointing at functions the module defines; rename both together.

### locks-open-validation-pass
- **Scope:** code
- **Added:** #67, 2026-12-16
- **Prevents:** locks that reuse Git membership observations made before the lock wait.
- **Incident:** #67 shares run-root Git checks across one command (`validation_pass`), cutting thousands of Git calls. Another process may change the run while a command waits for a lock, so observations must be taken again after every lock.
- **Comply:** open `validation_pass()` right after acquiring the lock. A file whose locked sections never resolve a layout can be listed in `NO_LAYOUT_LOCKS` in `guards/rules/code/locks.py`; the rule fails if that file later mentions layouts.

### install-working-tree
- **Scope:** tests
- **Added:** #67 (as a test), moved to the guards in #68; 2026-12-16
- **Prevents:** upgrade fixtures that install `candidate='HEAD'`.
- **Incident:** the upgrade fixtures installed the last commit, so a branch's uncommitted changes, and in CI the branch under review, were never what the upgrade tests exercised.
- **Comply:** install `worktree.revision()`, a snapshot of the files on disk.

### no-real-factory-processes
- **Scope:** runtime
- **Added:** #68, 2026-12-16
- **Prevents:** tests that start real `bin/factory` processes without a declared reason.
- **Incident:** the suite took about 38 minutes serially, most of it starting a Python process for every CLI call. #66 ran the CLI inside the test process; new tests kept the old habit.
- **Comply:** call `factory_process.run`, or `factory_process.routed(module)` for a helper module. Where the process itself is the subject, declare `@process_policy.real_processes(reason)` with `entry-point`, `concurrency`, `crash-injection` or `equivalence`.
- **Amended:** #130 (EP-055 review), 2026-12-17: `claude` joins the external tools. A test that runs an installed Claude Code starts a real, billed model session under the user's account, so it must declare `@external_tools('claude', reason=...)` like `omp`.

### no-installed-tools
- **Scope:** runtime
- **Added:** #68, 2026-12-16
- **Prevents:** tests that run an installed `herdr`, `omp`, `docker`, `gh` or `curl`.
- **Incident:** the OMP discovery test ran the developer's own `omp`, so its result depended on the machine. In #69 CI found `test_launcher_focuses_factory_workspace` passing only where `omp` is installed. The launcher only checked `command -v omp` and never ran it, which this rule cannot see.
- **Comply:** put a stub first on `PATH` in a temporary directory, or declare `@process_policy.external_tools(name, reason=...)`.

### cli-call-budget
- **Scope:** runtime
- **Added:** #68, 2026-12-16
- **Prevents:** tests that make more than 200 CLI calls without a declared budget.
- **Incident:** the longest test, a legacy history across two upgrades, makes about 280 calls and sets the suite's wall time. Long tests hide what they check and slow every run.
- **Comply:** test less per case, or declare `@process_policy.cli_budget(calls, reason=...)`.

### no-inherited-state
- **Scope:** runtime
- **Added:** #190, 2026-12-22
- **Prevents:** tests that reach `software-factory/` in the state folder of whoever runs the suite, which holds a real Langfuse's credentials and locks.
- **Incident:** the tests of `factory-sandbox` replaced Docker and Langfuse but inherited `XDG_STATE_HOME`. On a machine with a factory they took its real lock; on a clean one, such as CI, there was no folder to open.
- **Incident:** #192's test of the trust that a container's launcher records changed `HOME` but inherited `CLAUDE_CONFIG_DIR`. For somebody who sets that, it would have written to their real Claude Code configuration.
- **Comply:** give the program under test an `XDG_STATE_HOME` and, if it touches Claude Code's configuration, a `CLAUDE_CONFIG_DIR` in a temporary directory, or remove the latter and set `HOME`. The runner sets both to a path that cannot exist, so a test without its own fails.

### no-sleep
- **Scope:** tests
- **Added:** #68, 2026-12-16
- **Prevents:** `time.sleep` in tests.
- **Incident:** preventive. The suite had no sleeps when the rule was added, and sleeps are the usual way agents make timing-dependent tests pass, slowly and flakily.
- **Comply:** wait for the condition itself: a file, a lock, a process exit.

### no-test-named-helpers
- **Scope:** tests
- **Added:** #69, 2026-12-16
- **Prevents:** helper methods named `test*` that take arguments.
- **Incident:** while repairing the closure tests, a helper named `tested()` was collected and run by unittest as a test, and failed.
- **Comply:** name helpers so they do not start with `test`. Arguments injected by `@patch` decorators are allowed.

### fixtures-in-support
- **Scope:** tests
- **Added:** #72, 2026-12-16
- **Prevents:** test modules that import other test modules, and `test_*` methods defined in `tests/support/`.
- **Incident:** 43 of 59 test modules imported other test modules for their fixtures. They assigned methods from foreign test classes (`setUp = FactoryRoundTest.setUp`) or instantiated them (`FactoryClosureTest()`). Changing one test file could break dozens of others, and the suite could not be reorganized. #72 moved every shared fixture into `tests/support/`. A test method in a support class would run again in every module that imports it, because unittest collects imported `TestCase` classes.
- **Extended:** #73, 2026-12-16. It now also checks `verification/`. `review_fixture.py` imported `agent`, `StructuredHerdr` and `authority` from test modules after #72 had moved them. It kept working only because those test modules import the names back from support. The rule also catches package-qualified test modules such as `delivery.test_dispatch`.
- **Comply:** put shared fixtures and helpers in `tests/support/` and import them from there. Keep `test_*` methods in test modules.

### test-paths-from-root
- **Scope:** tests
- **Added:** #72, 2026-12-16
- **Prevents:** paths in tests computed from `__file__`, outside `tests/support/__init__.py`.
- **Incident:** moving the shared fixtures one directory deeper in #72 silently pointed every `Path(__file__).parents[1]` at the wrong directory. Tests then failed to import `factorylib`. This is the test-side twin of `home-from-core`.
- **Comply:** resolve repository paths from `support.ROOT` in `tests/` and from `guards.rules.ROOT` in `guards/`.

### tests-mirror-domains
- **Scope:** tests
- **Added:** #74, 2026-12-16
- **Prevents:** test modules at the top of `tests/`; test packages that are neither a factorylib domain nor one of `cli`, `decisions`, `harness`, `sandbox` or `verify`; packages without `__init__.py`, which discovery skips silently; nested packages, and helpers inside test packages; a `test_<command>.py` outside the package that owns the command in `COMMANDS`.
- **Incident:** 60 test modules sat at the top of `tests/` with a `test_factory_` prefix, so neither agents nor people could tell where a test belonged or where to add one. #74 moved them into one package per factorylib domain.
- **Comply:** put a test module in `tests/<domain>/` for the factorylib package it tests. Name it `test_<command>.py` when it tests one command (a command in `cli/` keeps its test with the domain it exercises), and keep shared code in `tests/support/`. A new top-level package needs an entry in `EXTRA_PACKAGES` with its reason.

### bin-holds-programs
- **Scope:** code
- **Added:** #75, 2026-12-16
- **Prevents:** configuration and other non-executable files in `bin/`, and folders other than `factorylib`. Runtime data the installed CLI reads from beside itself must be listed, with its reason, in `BIN_DATA`; today that is only `factory-models.json`.
- **Incident:** the OMP wrapper's two configuration overlays sat in `bin/` next to the programs. Nothing distinguished programs from data, so a reader of `bin/` could not tell what runs. #75 moved them to `deploy/omp/`.
- **Comply:** put configuration in `deploy/<tool>/`, which the installer ships too. List data that must stay beside the CLI in `BIN_DATA` with its reason.
- **Extended:** #79, 2026-12-16. Checks `src/bin/`. `factory-models.json` moved to `resources/` (installed at `bin/factory-models.json` through `SOURCE_FILES` in the installer), so `BIN_DATA` is gone and data goes to `resources/`.

### docs-are-installed-guides
- **Scope:** code
- **Added:** #75, 2026-12-16
- **Prevents:** documents in `docs/` that the installer does not ship (`GUIDES` in `bin/install-software-factory`).
- **Incident:** a finished implementation plan (`IMPLEMENTATION-PLAN.md` at the top of the repository), the audit behind it, its results and a superseded verification plan stayed next to the runtime guides after the work had landed in #48. Readers could not tell current guidance from history, and the verification plan restated rules that the verification skill now owns. #75 deleted them.
- **Comply:** add a document to `GUIDES` if installed factories need it. Put contributor guidance in `AGENTS.md` or a skill. Keep plans and audits in the PR or issue that uses them.
- **Extended:** #79, 2026-12-16. Checks `resources/docs/` against `GUIDES` in `src/bin/install-software-factory`.

### verifier-private-helpers
- **Scope:** code
- **Added:** #76, 2026-12-16
- **Prevents:** a module in `verification/` or `bin/factory-verify` using another verifier module's private helper (`module._name`, or `from verification.module import _name`), including through an alias.
- **Incident:** scenarios had grown into one another. Thirty-one private helpers were borrowed across ten modules: `executions`, `legacy` and `review_recovery` used `live._herdr`, `ledger._git` and `rejection._seats`. Changing one scenario could silently break another, and no folder layout could separate them. #76 moved the shared helpers into `processes` and `qualify`, and gave deliberately reused scenario steps public names.
- **Extended:** #77, 2026-12-16. Follows modules into `verification/scenarios/` and `verification/fixtures/` by their dotted names.
- **Comply:** put a primitive several modules need in `verification/processes.py` (commands on the host) or `verification/qualify.py` (checks that a run qualifies). When one scenario deliberately builds on another, give that step a public name in its module. Tests may still test a module's private helpers.

### verifier-layout
- **Scope:** code
- **Added:** #77, 2026-12-16
- **Prevents:** scenario or fixture modules at the top of `verification/`. Also catches packages other than `scenarios/` and `fixtures/`, packages without `__init__.py`, nested packages, and modules in `scenarios/` that `exercise.SCENARIOS` does not register. The framework may import scenarios or fixtures only where `FRAMEWORK_USES` lists the dependency with its reason.
- **Incident:** `verification/` held 23 modules in one folder. Nothing told a reader which ones made up the exercise framework, which were customer scenarios, and which generated offline history. #77 split them into the framework at the top, `scenarios/` and `fixtures/`. It also made the tooling fingerprint cover the subpackages: it had hashed only `verification/*.py`, so the move would otherwise have taken every scenario out of the fingerprint that identifies the verifier's tooling.
- **Comply:** put a new scenario in `verification/scenarios/` and register it in `exercise.SCENARIOS`. Put generators of historical predecessor state in `verification/fixtures/`, and code shared by several modules in a framework module. A new framework-to-scenario dependency needs an entry in `FRAMEWORK_USES` with its reason.

### source-layout
- **Scope:** code
- **Added:** #79, 2026-12-16
- **Prevents:** anything at the top level besides `src/`, `resources/`, `tests/`, `guards/`, `README.md`, `AGENTS.md` and dot-folders; folders in `src/` and entries in `resources/` that the installer does not map (`SOURCES` and `SOURCE_FILES` in `src/bin/install-software-factory`, plus `UNSHIPPED_CODE`); and skill collections in `resources/skills/` besides the shipped ones.
- **Incident:** code, shipped resources, repository-only skills and test tooling sat side by side at the top level, so neither agents nor people could tell what runs, what installations receive and what only serves this repository. Maintenance skills sat in `skills/` next to the shipped ones, kept out of installations only by an exception in the installer. #79 moved code to `src/`, shipped resources to `resources/` and the maintenance skills to `.agent/skills/`.
- **Comply:** put code in `src/`, what installations receive in `resources/` with its installed path in the installer's `SOURCES` or `SOURCE_FILES`, and skills for agents working on this repository in `.agent/skills/`. Code installations never receive goes in `UNSHIPPED_CODE` with its reason.
- **Amended:** #168, 2026-12-18. The top level also holds `decisions/`, the architecture decision records, which had lived in the domain-model skill (`.agent/skills/domain-model/adr/`) although most of them decide harness, lane, verification and recovery questions, and AGENTS.md, the handbook, the guard history and other skills all link to them. A skill is instructions that change as practice changes; the records are append-only and belong to the whole repository. Like `handbook/` (#162) and `CLAUDE.md`, it is never installed; `TOP_LEVEL` in `guards/rules/code/repository.py` lists every allowed entry. `programs-by-current-path` covers `decisions/` as it covered the records in `.agent/`.

### resources-through-resolver
- **Scope:** code
- **Added:** #79, 2026-12-16
- **Prevents:** factory code in `src/bin/` or the extension that reaches `skills/`, `deploy/`, `docs/` or `bin/factory-models.json` from the runtime root (`HOME /`, `$root/`, `${root}`).
- **Incident:** installations keep resources beside the code, but since #79 a checkout keeps them in `resources/` beside `src/`. Every `HOME / 'skills/…'`, `$root/deploy/…` and `${root}bin/factory-models.json` worked when installed and broke from a checkout, where the tests and the verifier run.
- **Comply:** use `core.resource(name)` in factorylib, `$resources` or `$models` in the `bin/` scripts, and `resources` or `models` in the extension. Each takes the installed path and resolves it in either layout.

### agent-skills-discoverable
- **Scope:** code
- **Added:** #79, 2026-12-16
- **Prevents:** a skill in `.agent/skills/` without a `SKILL.md` or without its `.omp/skills/<name>` link, and links in `.omp/skills/` that are stale or point outside `.agent/skills/`.
- **Incident:** moving the maintenance skills out of `skills/factory-maintenance/` in #79 left `.omp/skills/software-factory-verification` dangling. OMP agents in this repository would have lost the verification skill silently; only a test that copies the repository noticed. The other two maintenance skills were never linked at all.
- **Comply:** put skills for agents working on this repository in `.agent/skills/<name>/` and link each with `ln -s ../../.agent/skills/<name> .omp/skills/<name>`.
- **Extended:** #162, 2026-12-18: the same link is required in `.claude/skills/`. Until then, Claude Code sessions in this repository found none of these skills and never loaded AGENTS.md (#163); link each with `ln -s ../../.agent/skills/<name> .claude/skills/<name>`.

### relative-links-resolve
- **Scope:** code
- **Added:** #79, 2026-12-16
- **Prevents:** relative Markdown links, in the repository's documentation and skills, to files or folders that do not exist. Links in other dot-folders (tool state, local verification evidence) are not checked.
- **Incident:** moving code to `src/`, resources to `resources/` and the maintenance skills to `.agent/skills/` in #79 broke 25 relative links in `AGENTS.md`, `README.md` and the moved skills, where `main` had none. Nothing failed; agents following those links would have found nothing.
- **Comply:** point the link at the file's current location, relative to the linking file.

### programs-by-current-path
- **Scope:** code
- **Added:** #80, 2026-12-16
- **Prevents:** naming a factory program by its old `bin/<program>` path in the repository's Markdown: `AGENTS.md`, `README.md`, the handbook, `.agent/`, the code and test READMEs, and the shipped skills and guides in `resources/`. The program must be named `src/bin/<program>` (run from this checkout) or `.software-factory/bin/<program>` (an installation).
- **Incident:** after #79 moved the programs to `src/bin/`, the verification skill still told agents to run `bin/factory-verify controlled`. That path no longer exists, and `relative-links-resolve` cannot see it because it is a command, not a link.
- **Comply:** write `src/bin/<program>` for commands run from this checkout and `.software-factory/bin/<program>` for installations.
- **Extended:** #162, 2026-12-18: also the handbook and the shipped skills and guides in `resources/`. Eleven shipped skills still told agents to run `<factory-source>/bin/factory`, which fails from a checkout root since #79, and the run-layout reference resolved the helper by a path that only exists in an installation.
- **Extended:** #168, 2026-12-18: also `decisions/`, where the architecture decision records moved from `.agent/skills/domain-model/adr/`, so they keep the coverage they had under `.agent/`.

### aggregate-privacy
- **Scope:** code
- **Added:** #83, 2026-12-16
- **Prevents:** importing a module or name prefixed with `_` from another factorylib package, which couples a caller to another aggregate's internals so that its rules cannot change in one place.
- **Incident:** the same workflow decisions were re-derived in every CLI stage, the native tools and the skills, and the copies drifted (#71, #63; #62 unified a decision without giving it an owner, and it drifted again). Every factorylib package imported every other. #82 moves the code to a domain model where each record and decision has one owner; this rule holds each boundary while it does.
- **Comply:** import what the owning package exposes. A crossing is a dependency: importing the same name again elsewhere in the file counts once. The kernel's `_layout` and `_records` are its API ([ADR-002](../decisions/ADR-002-kernel-stays-at-the-top.md)), not internals. If the caller needs a private rule, the decision belongs to the owner: add it to the owner's public API and call that. The rule is strict: every crossing fails.

### layer-direction
- **Scope:** code
- **Added:** #83, 2026-12-16
- **Prevents:** imports against the order kernel, planning, assignment, retry, gate, ticket, schedule, runtime adapters, CLI commands (`cli/`); and runtime adapters that import anything but the kernel. Packages from before the model (`delivery`, `handoffs`, `review`, `recovery`, `integrations` at their top level) rank as application code, so nothing in the model may import them, and imports among them count.
- **Incident:** the same workflow decisions were re-derived in every CLI stage, the native tools and the skills, and the copies drifted (#71, #63; #62 unified a decision without giving it an owner, and it drifted again). Every factorylib package imported every other. #82 moves the code to a domain model where each record and decision has one owner; this rule holds each boundary while it does.
- **Comply:** move the rule the caller needs into the lower aggregate that owns its facts, or move the caller up. A crossing is a dependency: importing the same name again elsewhere in the file counts once. Adapters report observations and perform effects; the application layer passes them to the domain. The rule is strict: every crossing fails.

### records-through-repositories
- **Scope:** code
- **Added:** #83, 2026-12-16
- **Prevents:** parsing record files (`load_note`, `json.loads`, `yaml` loads) outside a `records.py` repository or the kernel. Each record type gets one parser and validator, so every reader sees the same record. Runtime adapters (`runtime/`) parse the output of external systems, which is not a record; `layer-direction` limits them to the kernel.
- **Incident:** the same workflow decisions were re-derived in every CLI stage, the native tools and the skills, and the copies drifted (#71, #63; #62 unified a decision without giving it an owner, and it drifted again). Every factorylib package imported every other. #82 moves the code to a domain model where each record and decision has one owner; this rule holds each boundary while it does.
- **Comply:** read the record through its owning aggregate's `records.py`, adding the field or query there if it is missing. JSON that is not a record has its own named exits: a CLI argument or a file an argument names goes through `core.parse_input`, the installation's model routing through `core.configured_models`, and the output of an external system through its adapter in `runtime/`. The rule is strict: every crossing fails.

### thin-native-clients
- **Scope:** code
- **Added:** #83, 2026-12-16
- **Prevents:** the factory-trace extension and the bash scripts spawning processes outside `cli.ts` (the factory CLI client) and `runtime.ts` (the Herdr adapter), or hard-coding workflow vocabulary: seats and roles, dispositions and verdicts, record file names and suffixes.
- **Incident:** the same workflow decisions were re-derived in every CLI stage, the native tools and the skills, and the copies drifted (#71, #63; #62 unified a decision without giving it an owner, and it drifted again). Every factorylib package imported every other. #82 moves the code to a domain model where each record and decision has one owner; this rule holds each boundary while it does.
- **Comply:** have the CLI return what native code needs (seat, model, lane, record paths, ids) and act on its answer. Spawn the CLI through the client module. Vocabulary that a hot path needs without asking the CLI comes from `vocabulary.ts`, the one module that reads the generated `vocabulary.json` ([ADR-007](../decisions/ADR-007-native-vocabulary-is-generated.md)); the rule counts its literals too. The rule is strict: every crossing fails.
- **Extended:** #148, 2026-12-17. The extension is a harness-neutral core and one registration per harness ([ADR-028](../decisions/ADR-028-native-tools-and-hooks-are-a-harness-neutral-core.md)). The rule covers every directory of the package, and the spawners are named by path: only `core/cli.ts` and `core/runtime.ts`, so a registration's file named `cli.ts` may not spawn.

### native-vocabulary-generated
- **Scope:** code
- **Added:** #100, 2026-12-16
- **Prevents:** a `src/extensions/factory-trace/vocabulary.json` that differs, byte for byte, from what `factory vocabulary` prints as data: lanes, roles, components, dispositions and record names from `delivery.assignment`, verdicts from `delivery.gate`.
- **Incident:** preventive, with [ADR-007](../decisions/ADR-007-native-vocabulary-is-generated.md). The extension hard-coded 64 workflow names that Python also listed, in several places of its own; a rename in one place left the others on the old name, the drift behind #71 and #63. The extension now reads them from a generated file, and only this rule keeps that file equal to its owners.
- **Comply:** change the name in its Python owner, then regenerate the file with `src/bin/factory vocabulary | jq .data > src/extensions/factory-trace/vocabulary.json` and commit both. Never edit the file by hand. Native code reads it only through `vocabulary.ts`.
- **Extended:** #148, 2026-12-17, with [ADR-028](../decisions/ADR-028-native-tools-and-hooks-are-a-harness-neutral-core.md). A second registration beside the OMP one could ship or read a copy of its own, which nothing would keep equal. The rule also refuses any other `vocabulary.json` in the package, and any native module other than `core/vocabulary.ts` that imports or reads it; a registration takes names from the core.

### thin-registrations
- **Scope:** code
- **Added:** #148, 2026-12-17
- **Prevents:** a native registration (`src/extensions/factory-trace/index.ts` and every directory of the package other than `core/`) that reads the environment, exits, spawns a process or the CLI, imports a core module other than `core/index.ts`, or imports another registration; and a core module that names a harness API (`@oh-my-pi/`, `ExtensionAPI`, `ExtensionContext`, Claude Code's or MCP's SDK) or imports a registration. Since #130 EP-052, also a hook client (`claude/hook.ts`, run as its own process for each Claude Code hook event) that loads, directly or through its registration's modules, anything but node's built-ins and those modules: no core module and no package.
- **Incident:** preventive, with [ADR-028](../decisions/ADR-028-native-tools-and-hooks-are-a-harness-neutral-core.md) (#130, EP-051). A lane may run on OMP or Claude Code. If a registration took a decision of its own, or the core relied on one harness's API, the two harnesses would give different refusals for the same call, the drift behind #71 and #63, now between harnesses.
- **Comply:** put the decision, the environment read or the CLI call in the core, installed on the `Host` of `core/host.ts`, and map only names and shapes in the registration. When the core needs something new from a harness, declare it on `Host` or `HookContext` and map it in every registration. A registration imports `../core` and its own modules. A hook client forwards the event to the lane host ([ADR-029](../decisions/ADR-029-claude-code-lanes-run-the-core-in-their-mcp-server.md)) and prints its answer, or the event's refusal from `claude/output.ts`.

### domain-packages
- **Scope:** code
- **Added:** #101, 2026-12-16
- **Prevents:** a factorylib module in a package the domain model does not place. Such a package would have no rank, so the import rules could not hold it to the layer order. A package facade also cannot re-export the same binding twice.
- **Incident:** before #82, `handoffs/`, `review/`, `recovery/` and `integrations/` were lifecycle stages that each imported the others. The migration dissolved them into the aggregates, `cli/` and `runtime/`; this keeps a new stage package from starting the same tangle. The RetryBudget facade also repeated four imports from its model (2026-12-24).
- **Comply:** put the module in an aggregate (`delivery/<aggregate>/`, `planning/`), in `cli/` or in `runtime/`. Import each public binding once in `__init__.py`. A genuinely new package is a design change: add it to the architecture document and to `RANKS` in `guards/rules/code/boundaries.py` first.

### pure-models
- **Scope:** code
- **Added:** #106, 2026-12-17
- **Prevents:** an aggregate's model (`model.py`, or every module of a `model/` package, #120) that reads or writes files, runs processes, asks the clock, or imports records, `runtime/` or `cli/`.
- **Incident:** before #82 the factory's decisions were interleaved with the reads and writes around them in each command, so two commands answering the same question each re-derived it from their own reads and drifted (#71, #63). A model that only takes values in and returns decisions can be called by every command and characterized in `tests/decisions/` without fixtures.
- **Comply:** read records through the aggregate's repository (`records.py`) and observations through `runtime/` in the command, then pass the values to the model. Return the decision; let the command write it.

### file-size
- **Scope:** code
- **Added:** #120, 2026-12-17
- **Prevents:** a Python, TypeScript or `src/bin` script file in `src/`, `tests/` or `guards/` over 500 lines.
- **Incident:** #119. The migration (#82) put each aggregate's decisions in one `model.py`, up to 1,991 lines and 179 functions, and some test files reached 1,871 lines with 85 tests in one class. Agents read files whole and search instead of reading; in a file that size they missed an owner and wrote a second copy, and parallel branches all conflicted on the same files. The median file is about 130 lines ([ADR-015](../decisions/ADR-015-files-own-one-concept.md)).
- **Comply:** split the file by the concepts it holds, into modules named for them; an aggregate's model becomes a `model/` package. Never split by line count (`part1.py`) or into `utils`. Strict since #126: #121–#125 split every file that was over the limit, and the baseline that held them meanwhile is gone.

### link-anchors-resolve
- **Scope:** code
- **Added:** #162, 2026-12-18
- **Prevents:** a relative Markdown link to a section (`file.md#heading`, or `#heading` within a file) whose target file has no heading with that GitHub fragment id. `relative-links-resolve` checks only that the file exists.
- **Incident:** #163 split the two installed guides into sixteen by role. About 35 links in the skills and the README named sections of `factory-records.md` that moved to other files. The file still existed, so `relative-links-resolve` passed, and an agent following one would land at the top of the wrong guide.
- **Comply:** point the link at the file that now holds the section, relative to the linking file, and use the heading's GitHub id: lowercase, punctuation other than `-` and `_` removed, spaces replaced by `-`, and `-1`, `-2` added for repeated headings.

### history-checks-share-verification
- **Scope:** code
- **Added:** #181, 2026-12-21
- **Prevents:** a function that receives `checked`, what one check of a delivery history has read and verified so far ([ADR-037](../decisions/ADR-037-one-check-of-a-delivery-history-reads-and-verifies-each-earlier-round-once.md)), calling `approval`, `check_round` or `producers`, directly or through a module, without passing it on as `checked=checked`. A call through a helper that does not receive `checked` is not seen; `tests/delivery/test_review_depth.py` measures the growth it would bring back.
- **Incident:** #180. Checking a round's producers asks whether each earlier tests review was approved, and checking each of those asked the same of the reviews before it, with nothing shared. The work doubled with every rejected review whose tests changed. At round 16 of a tests slice, `dispatch inspect` ran for over 200 s against the launcher's 60 s deadline, and neither reviewer could start.
- **Comply:** pass `checked=checked` to the nested check. A check that starts in a command, with nothing around it, passes nothing and gets its own.

### vault-labels-start-paragraphs
- **Scope:** code
- **Added:** #184, 2026-12-21
- **Prevents:** a section label in the vault Markdown installations receive (`resources/obsidian-vault/`), a line at the margin that ends in a colon, inside a list item's paragraph: right after the item or its continuation lines, before a blank line, a thematic break or a heading ends it. Markdown renders such a line inside the item, while the factory reads it as the start of a new section, so the rendered note and the factory disagree about where the section begins.
- **Incident:** #183. A project's formatter indented `Scope and ownership:` in the ticket and process-improvement templates under the `- ...` above it, showing that both templates had rendered it inside that bullet all along.
- **Comply:** put a blank line before the label. Lines in fenced code blocks are not read.

### commands-take-no-session-name
- **Scope:** code
- **Added:** #191, 2026-12-22
- **Prevents:** a `factory` command option that lets its caller name a session (`--writer`, `--orchestrator`, `--owner`), unless the command only checks the name against one the factory already gave. Those are listed, each with its check, in `ATTESTING` (`guards/rules/code/naming.py`), and an entry whose command no longer takes the option is reported as stale.
- **Incident:** two factories running side by side named the same seats differently, because the coordinator and each ticket owner chose every writer name (`dispatch prepare --writer`, `prepare-ticket --writer --orchestrator`). One owner wrote `p002s1testa`, another `proj-tests-a16`, and Herdr showed each with a hash. Since ADR-044 the Assignment's naming builds every name; this rule keeps a command from taking one back from a model.
- **Comply:** build the name in `delivery/assignment/model/naming.py` and return it from the command. A command that takes a name only to check it against the dispatch or ticket record goes in `ATTESTING`, with the check that holds it.

### documented-commands-take-real-options
- **Scope:** code
- **Added:** #191, 2026-12-22
- **Prevents:** a shipped guide (`resources/`, the handbook, the repository's skills and READMEs) showing a `factory DOMAIN ACTION` command, in a code span or block, with an option that command's parser does not define. A line ending in `\` continues the command and a quoted value is one word. Options after a pipe, redirection or command separator belong to another program, even with no space before it (`"$X"|jq`); a `|` between two unquoted words, or inside `[...]`, separates alternatives (`plan|slice-NN`), and `<PLACEHOLDER>` is a word, not a redirection. Decision records and this history are not read: they describe options as they were.
- **Incident:** ADR-044 removed `dispatch prepare --writer`, and review found two guides (`run-layout.md`, `artifact-provenance.md`) still teaching it, so a lane following them would fail at the first preparation.
- **Comply:** write the command as `factory DOMAIN ACTION --help` shows it. When a guide must name an option a command no longer takes, say so in prose outside the command.

### one-process-scope
- **Scope:** code
- **Added:** #190, 2026-12-22
- **Prevents:** code or tests reading `/proc/self/ns/pid` outside the one composer of a process's scope per language: `runtime/_herdr.py`, `processScope` in `core/continuation.ts` and `scope` in `src/verification/processes.py`. `READERS` (`guards/rules/code/identity.py`) lists them, with one fixture that reproduces what historical builds recorded.
- **Incident:** seven places built the scope by hand as boot id and PID namespace. [ADR-042](../decisions/ADR-042-each-factory-runs-in-its-own-container-and-all-share-one-langfuse.md) adds the factory and the container's start to it, and any copy left behind would hold or fail only inside a factory's container, where CI does not run.
- **Comply:** call `runtime.instance(pid)`, `processScope()` or `processes.scope()`.

### sourced-files-are-silent
- **Scope:** code
- **Added:** #190, 2026-12-22
- **Prevents:** scripts in `src/` that source a file named by a variable without hiding both of Bash's outputs.
- **Incident:** `start-software-factory` sourced `telemetry.env` in the open. With a stray parenthesis Bash printed the line with the Langfuse keys; hiding only its errors left a line cut after `export`, which prints every exported variable. Both lane launchers already hid both.
- **Comply:** `source "$file" >/dev/null 2>&1 || fail '...'`, with a message that says what to do.

### one-door-for-answers
- **Scope:** code
- **Added:** #212, 2026-12-25
- **Prevents:** a module of `src/bin/factorylib/cli/` other than `_approval.py` that names `owner_approval` or `answered_by`: a command that decides itself whether a native answer counts for the project's owner ([ADR-053](../decisions/ADR-053-the-owner-can-name-a-delegate-who-answers-for-them.md)).
- **Incident:** the design of the owner's delegate put the new check into `_approval.verify` alone. Intakes ask through `verify_asks`, so a delegate could have confirmed an intake after the owner took the delegation back. Two reviewers found it before it was built; no test of the first door would have.
- **Comply:** call `_approval.verify` for one form or `_approval.verify_asks` for pages, and give them what the request keeps for the delegate. A new way to ask gets a function there, over the same `_counted`.

## Retired

None yet.
