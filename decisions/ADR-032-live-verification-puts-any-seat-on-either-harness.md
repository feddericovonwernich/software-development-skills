# ADR-032: Live verification puts any seat on either harness

## Status

Accepted. It lifts the verifier limit ADR-031 recorded (a coordinator only on OMP) and narrows ADR-030's workspace-trust observation to a directory within the trusted Git root.

Amended by ADR-034 (scenarios that install a historical build accept `--models` for the candidate's map)

## Date

2026-12-17

## Context

Issue #130's live verification runs VF-001 with Claude Code lanes and again on OMP. Before this change the external verifier (`src/bin/factory-verify`, `src/verification/`) knew only OMP:
- `create` pinned the candidate's own model map, and the launch preflight checked every model against `omp models ls`;
- `live.launch` started `software-factory-omp` with an OMP session directory, and `live_agent`, `verified_agent`, `matches_session` and `recorded_launch` accepted only a Herdr `agent_session` from `herdr:omp`;
- the restart fault stopped the foreground process whose argv held `--session-id=<id>`, OMP's form;
- `report._coordinator_metrics` read the coordinator's OMP session file;
- `incremental.messages`, which checks that the coordinator received only recorded customer input, read the OMP transcript.

[ADR-027](ADR-027-native-sessions-run-behind-a-harness-port.md) to [ADR-031](ADR-031-claude-code-lanes-trace-through-claude-code-s-spans-and-their-lane-host.md) give a Claude Code lane its identity (the launch names the session, the lane host's receipt confirms it), its launcher behind `software-factory-lane`, and its telemetry.

Observed on this machine (Claude Code 2.1.352, Herdr), while building this change:
- **Workspace trust is per Git root.** A plain directory below a trusted one starts without the trust dialog, as ADR-030 says. A directory below a trusted one that is a Git repository of its own shows the dialog; one with project skills adds "This folder adds skills or plugins". Every exercise project is a fresh repository, so none is ever trusted by a parent. Herdr reports the dialog as `agent_status: blocked`, and nothing of the lane host starts before it is answered: no `SessionStart`, no receipt.
- **Before trust**, `factory runtime locate <pane> --id <id> --harness claude` already finds the pane by Claude Code's `--session-id <id>` argument; only the receipt is missing.
- **Langfuse** pages the whole observation store when asked for "the run's observations": over three minutes here. The v2 observations API accepts `fromStartTime`.

## Options

### Which model map a run uses
- **A: Edit the candidate's `resources/factory-models.json` and commit a candidate per map.** Pollutes the candidate with run choices.
- **B: `create --models FILE`.** The file replaces the candidate's map for this run only.

Chosen: **B**. The map is validated at `create` (every seat, by ADR-030's rules, and exactly the candidate's seat names), pinned in the manifest as `models_override: {text, sha256}`, and written into the extracted source before `install`, so the installation manifest and build identity cover it. `install` refuses when the installed map's digest differs. Without `--models` the manifest is byte-for-byte what it was. Scenarios that install their own historical build (`upgrade*`, `review-boot`, `review-upgrade`, `review-dispute`, `retained*`) refuse `--models`.

### How a seat's model is checked before spending
- OMP seats: `omp models ls`, as before, now only over the OMP seats; an all-OMP map makes the same call with the same set.
- Claude Code seats: the `claude` program, its `--version`, and the id pattern ADR-030 accepts (`harness.CLAUDE_MODEL`, tested equal to `runtime/_claude.MODEL`). **Claude Code has no offline model catalog**, so a well-formed but wrong id (`claude-opus`) passes here and fails the lane's startup pin: Claude Code reports another model, and the lane refuses from then on.
- `retryUpgradeModel` is one id that runs on the worker seat's harness, and is checked against that harness.

### How the coordinator starts
- **A: Always through `software-factory-lane`** (the brief's choice).
- **B: Through `software-factory-lane` for a Claude Code coordinator; OMP keeps `software-factory-omp`.**

Chosen: **B**. On OMP the lane would only exec `software-factory-omp` with the same arguments, but the goal is that OMP runs stay byte-for-byte what they were, and the existing launch test pins the OMP command. Candidates older than ADR-030 have no lane launcher at all. A Claude Code coordinator gets `SOFTWARE_FACTORY_HARNESS=claude` (the recorded harness wins, ADR-030), the verifier's `XDG_RUNTIME_DIR` so the launcher writes the lane's files where the verifier reads them, and no `--session-dir`: Claude Code keeps its transcripts in its own store.

### How the verifier knows it drives the launched Claude Code session
- **A: Herdr's `agent_session`.** Herdr reports `agent: claude` and no session without its Claude integration, which the factory does not require (ADR-027).
- **B: A second copy of the adapter's rules in the verifier.**
- **C: The candidate's runtime port, through `factory runtime locate <pane> --id <session> --harness claude`, plus the lane host's receipt.**

Chosen: **C**. The launch pin records `harness: claude`, the session id, the derived transcript path and the receipt path (`<lanes>/<id>.session.json`). A pane is the coordinator when the Herdr row says `agent: claude` at the pinned workspace, pane, terminal and cwd; any Herdr reference names this session (`herdr:claude`, its id or transcript); the installed CLI locates the session in that pane; and the receipt names the same session, project and transcript. After `/clear` the receipt names a new session and identity fails, as ADR-029 intends. An OMP pin keeps exactly its old checks and never calls the CLI. `matches_session` is harness-aware; relocation finds the moved coordinator by `locate` instead of scanning Herdr references; `recorded_launch` refuses a change of harness between the launch and a relocation or restart.

### Stopping a Claude Code coordinator (restart) or worker (interrupt-worker)
Claude Code's MCP servers share its foreground process group, and `software-factory-claude` passes `--session-id <id>` as two arguments. `harness.names_session` reads each launcher's form; on Claude Code the one process launched with exactly that session (and not `--fork-session`) is stopped. A worker's harness comes from its launch host record, and `runtime locate` gets `--harness` for it. A restarted coordinator is a fresh session with every flag, from the launcher, as on OMP; the verifier never resumes one.

### Answering and observing
`answer`, `start` and `observe` use Herdr's `agent prompt`, `agent get` and `agent wait`, which are harness-neutral (ADR-030 observed `agent prompt` on Claude Code). The OMP-specific workaround of dismissing a popup with Esc does not apply, and the verifier still never types raw keys. A Claude Code dialog (workspace trust, a permission prompt) shows as `blocked`: it is a blocker to report, never answered by the verifier.

### Workspace trust
- **A: Answer the dialog in the pane.** It writes the user's `~/.claude.json`, which the factory never does (ADR-030), and it is raw pane input.
- **B: Create projects below a trusted directory.** Does not work: the project is its own Git root (Context).
- **C: Require the user to trust the exercise project once, after `create` and before `launch`; refuse to launch otherwise.**

Chosen: **C**. `launch` reads `~/.claude.json` (or `$CLAUDE_CONFIG_DIR/.claude.json`) without writing it, and refuses unless the project's own entry has `hasTrustDialogAccepted`. Starting `claude` in the project and accepting the dialog, then exiting without a prompt, creates no transcript.

### The coordinator's metrics
Claude Code writes one transcript entry per content block, each repeating its call's usage, and no cost (ADR-031). The Claude path reads the run's Langfuse observations through the factory's projection (`project-observations.jq`) and the development checkout's telemetry adapter, from the manifest's creation time (`observation_pages(since=...)`, Langfuse's `fromStartTime`). The coordinator's rows are Claude Code's (`harness: claude`) with its session id, the run id and `component=factory_orchestrator`:
- turns: `GENERATION`s, one per model call, as an OMP turn is one assistant message;
- tool calls: Claude Code's `TOOL` spans with `gen_ai.operation.name=execute_tool`, not their execution or permission children, and not the lane host's own spans;
- input: Langfuse's `input` less its cache writes, the uncached input as on OMP; cache reads; output;
- cost: Claude Code's `cost_usd` estimate, as OMP's is its own estimate;
- `coordinator_tokens`, a Claude-only key: the corrected total.

A missing value, or Langfuse being unreachable, leaves the metric unknown. The OMP path is unchanged.

### Scenarios
A scenario runs on either harness unless it reads OMP artefacts directly. The coordinator transcript check (`incremental.messages`) gained a Claude Code reader: a main-chain user entry is customer input unless Claude Code wrote it itself (a tool result, meta context, a compaction summary or a background-task notification), and every entry must name the pinned session. With it, VF-001–004, VF-021, VF-031, VF-040, VF-058 and VF-081–084 run on either harness. `create` refuses these with any non-OMP seat, naming the reason (`harness.OMP_ONLY`):
- `interruption` (VF-005): reads the reviewer's `herdr:omp` session and its `--session-id=` argument;
- `rejection` (VF-006): binds each reviewer to its OMP transcript header or pending OMP transcript name;
- `reset` (VF-059), `upgrade` and `upgrade-complex` (VF-085/086): read the owner's native decision from OMP `ask` calls and results; the upgrades replay OMP history;
- `review-loss`, `review-boot`, `review-upgrade` (VF-107–109), `review-dispute` (VF-118), `retained`, `retained-broken`, `retained-upgrade` (VF-126/127): replay or interrupt OMP sessions, and check OMP `ask` calls.

No fixture was rewritten.

## Decision

As chosen above. The verifier's harness knowledge lives in `src/verification/harness.py`: seat parsing and checks, the OMP-only list, Claude Code's version and trust, the transcript and lane paths, the launch argument, the receipt and the coordinator transcript reader. Identity decisions are the candidate's (`runtime locate`). `factory-verify controlled` is unchanged.

## Consequences

- Positive: one map file moves any seat to Claude Code for one run, pinned and digested like the rest; OMP runs and their records are unchanged.
- Positive: a Claude Code coordinator is identified as strictly as an OMP one: by its launch, its located process and its receipt.
- Negative: every Claude Code coordinator exercise needs the user to trust its fresh project once. ADR-030's "a directory below a trusted one shows none" holds only within the same Git root.
- Negative: the verifier reads `~/.claude.json` (only the project's trust flag) and Claude Code's transcript and slug layout, all observed behaviour; a change there refuses the launch or fails the transcript check, a safe stop.
- Negative: a Claude Code coordinator's transcript stays in `~/.claude/projects` after `cleanup`, which removes only the project; an OMP coordinator's session directory lived inside the project. Worker transcripts stay on both harnesses.
- Limit: the Claude transcript reader's exclusions (meta, compaction, task notifications) are observed entry kinds; an unknown harness-written kind counts as unrecorded input and fails qualification, never passes it.
- Limit: the coordinator's Claude metrics depend on Claude Code's beta spans (ADR-031) and are unknown without them.
- Follow-up: the live VF-001 on Claude Code, a contextual continuation and an interruption are still to run (#130's live verification); the OMP-only scenarios need Claude readers for native asks (`AskUserQuestion`) and reviewer sessions before they can.
