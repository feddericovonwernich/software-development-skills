# Harnesses and models

Every factory lane runs on OMP or on Claude Code, chosen per seat of the model map. The workflow, the CLI and the native tools are the same on both.

## The model map

Factory startup models are versioned in [`resources/factory-models.json`](../resources/factory-models.json) and installed at `.software-factory/bin/factory-models.json`. The map has ten entries; the file itself holds the defaults. Each review pair spans two model families, and Reviewer A is never from the authors' family. Outside the architecture gate, Reviewer B runs the workers' own model by default, in a fresh session ([why](../decisions/ADR-051-a-checker-decides-what-blocks-a-review.md#who-writes-the-fixes)):

| Entry | Runs | Default |
|---|---|---|
| `factoryOrchestrator` | The factory orchestrator | OMP `openai-codex/gpt-6.3-astra` |
| `ticketOrchestrator` | Ticket orchestrators | OMP `openai-codex/gpt-6.2-sol` |
| `architecture` | The architect, and the architect who revises after drift | OMP `openai-codex/gpt-6.2-sol` |
| `architectureReviewerA` | Contextual Reviewer A of the architecture gate, and its single reviewer on light | Claude Code `claude-opus-5-5` |
| `architectureReviewerB` | Fresh Reviewer B of the architecture gate | OMP `openai-codex/gpt-6.2-sol` |
| `worker` | Every other author, fixer and verifier (tests, code, documentation, final) | OMP `openai-codex/gpt-6.1-terra` |
| `reviewerA` | Contextual Reviewer A of every other gate, and the single reviewer on light | Claude Code `claude-sonnet-5-5` |
| `reviewerB` | Fresh Reviewer B of every other gate | OMP `openai-codex/gpt-6.1-terra` |
| `reviewChecker` | The checker that decides what blocks a test plan, tests or code round of a factory run, always a fresh session ([ADR-051](../decisions/ADR-051-a-checker-decides-what-blocks-a-review.md)) | Claude Code `claude-opus-5-6` |
| `retryUpgradeModel` | A lane relaunched after an authorized upgrade: one model per harness | OMP `openai-codex/gpt-6.2-sol`, Claude Code `claude-opus-5-6` |

A worker's seat follows its workflow gate and review mode, not the pane role ([ADR-034](../decisions/ADR-034-reviewers-have-their-own-seats-and-each-pair-spans-two-model-families.md)). A map without some seat is refused at startup (`Missing model for …`), so a customized map from before the reviewer seats or the checker's must add them. Omit `model` on first ticket launches and structured worker launches. The factory rejects conflicting selections before reservation and applies an authorized worker upgrade from the retry record automatically. Startup fails rather than accepting a different model when the requested one is unavailable.

`retryUpgradeModel` limits new worker escalations. Repairing a dependency or replacing a worker does not reset the objective’s retry budget or lower the retained model. Use [objective inspection](../resources/docs/ticket/objectives.md#execution-objectives) to distinguish unfinished work from a ticket blocker. On OMP, `/factory-continuity pause` and `/factory-continuity resume` in the coordinator TUI control automatic handoff wakes for that session; Claude Code lanes have no such command. A wake requests inspection; it does not accept work or authorize a launch.

## Choose the harness of each seat

Each seat of the model map (every entry but `retryUpgradeModel`) runs on OMP or on Claude Code, and one run may mix them. A seat is either:

- a string, an OMP `provider/model`; or
- an object `{"harness": "omp" | "claude", "model": "<id>"}`. A Claude Code model is an exact id such as `claude-opus-5-5`. Aliases such as `opus` or `haiku` are refused: Claude Code reports the resolved id to the factory, and the startup check compares it with the seat.

The installed map is a managed file. An edit is a local modification. While the installation is current, `update` and `update --check` verify the installed files and stop with "Installed asset has been modified or removed". When an update is available, `--check` only reports it, and applying it stops at the same error until the file matches the release again. The check at startup never verifies the files. So, before you customize the map:

1. Save the installed file as it is, for example `cp -p .software-factory/bin/factory-models.json ../factory-models.release.json`. Keep your own map in a second copy.
2. Before each update, put the saved release copy back (with `cp -p`): the updater checks its exact bytes and mode.
3. After the update, save the new release copy the same way, compare your map with its defaults, and apply your map again.

If the map was edited without saving the original, take the file from the release you installed. `.software-factory/.install-manifest.json` records its SHA-256, and `source_revision` names the upstream commit when the installation came from an update (`resources/factory-models.json` at that commit). An installation made from a local checkout records no revision; use that checkout's file and check its digest against the manifest.

For example, to run the workers on Claude Code and keep both orchestrators and every architecture seat on OMP, write this map to `.software-factory/bin/factory-models.json`:

```json
{
  "factoryOrchestrator": "openai-codex/gpt-6.3-astra",
  "ticketOrchestrator": "openai-codex/gpt-6.2-sol",
  "architecture": "openai-codex/gpt-6.2-sol",
  "architectureReviewerA": "openai-codex/gpt-6.2-sol",
  "architectureReviewerB": "openai-codex/gpt-6.2-sol",
  "worker": {"harness": "claude", "model": "claude-haiku-5-5"},
  "reviewerA": "openai-codex/gpt-6.1-terra",
  "reviewerB": {"harness": "claude", "model": "claude-sonnet-5-5"},
  "reviewChecker": {"harness": "claude", "model": "claude-opus-5-6"},
  "retryUpgradeModel": {"omp": "openai-codex/gpt-6.2-sol", "claude": "claude-opus-5-6"}
}
```

`retryUpgradeModel` is either one model id or `{"omp": ..., "claude": ...}`. Each entry is the upgrade target of a lane on that harness; one id is the target of the harness that runs it. Startup refuses a map that names no target for a harness some seat runs on, so every lane can be upgraded or, when it already runs its target, retained. An upgrade names the seat of the lane it is for (`retry record --seat`, from `dispatch inspect`): that seat's harness decides the target, the prior model is the one that seat's lanes run, and the model it retains reaches only that seat's lanes ([ADR-034](../decisions/ADR-034-reviewers-have-their-own-seats-and-each-pair-spans-two-model-families.md)).

`./.software-factory/bin/factory runtime harnesses` lists the harnesses the map uses and fails on an invalid seat or upgrade target. `factory runtime models` lists the exact models it names. `factory runtime lane COMPONENT [--gate G] [--review-mode contextual|fresh|independent|checker]` shows the seat, harness and model a lane would start with; give the review mode for a reviewer, whose seat depends on it. Every lane starts through `.software-factory/bin/software-factory-lane`, which asks the CLI and runs `software-factory-omp` or `software-factory-claude`. The harness is chosen per seat ([ADR-030](../decisions/ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md)). A session keeps the harness it was launched on: a live contextual Reviewer A is still prompted in its own session after its seat moves, and the move takes effect for the next session launched; relaunching or resuming a session whose seat has moved to another harness is refused.

## Claude Code lanes

Before the first run with a Claude Code seat:

1. Install Claude Code so that `claude` is on `PATH`. The factory was verified with Claude Code 2.1.352 and checks no version range. The hook, MCP and flag shapes it relies on are observed behaviour of that version; a release that changes them makes lanes refuse work rather than run unguarded.
2. Log in once with `claude` (`/login`). Lanes use that login.
3. Trust the project once: run `claude` in the project directory and accept the workspace trust dialog. An unattended lane cannot answer that dialog. Ticket worktrees are linked worktrees of the project and inherit the trust. Trust a separate implementation repository the same way. The factory never writes your `~/.claude.json`. Only [in a container](containers.md) of its own does the launcher record the trust itself, as [Claude Code documents](https://code.claude.com/docs/en/permissions), so there you skip this step.
4. [Install or update](install-and-update.md) the factory. The installer links the factory skills into the project's `.claude/skills/`; lanes in ticket worktrees load them through `--add-dir` of the project.

Nothing in your own Claude Code configuration is changed or required. A lane starts with `--setting-sources project`, only the factory's MCP server (`--strict-mcp-config`), Claude in Chrome and the built-in tool plugin off, and auto memory off, so your skills, MCP servers, connectors, plugins, memory and settings never reach it. The project's own `.claude/settings.json` does load, as `.omp/` does on OMP. Herdr's Claude Code integration is not needed: the launcher names the session. Its telemetry is described in [operations](operations.md#telemetry).

## What differs per harness

The workflow, the CLI and the native tools are the same on both harnesses. The native tools and hooks are one harness-neutral core ([ADR-028](../decisions/ADR-028-native-tools-and-hooks-are-a-harness-neutral-core.md)); on Claude Code the lane's MCP server holds it and the hooks forward to it ([ADR-029](../decisions/ADR-029-claude-code-lanes-run-the-core-in-their-mcp-server.md)).

| | OMP | Claude Code |
|---|---|---|
| Session identity | Herdr's `agent_session` (`herdr:omp`), corroborated by the `omp` process's `--session-id` | The launcher's `--session-id`, confirmed by the lane's `SessionStart` receipt and the `claude` process in the pane ([ADR-027](../decisions/ADR-027-native-sessions-run-behind-a-harness-port.md)) |
| Owner approvals | The `ask` tool with the CLI's form | `AskUserQuestion`, with the form verbatim as its one question and the form's labels as its options |
| Continuity wake | The session starts the next turn itself; terminal input cancels a pending wake, and `/factory-continuity` pauses it | Orchestrators: the factory prompts the idle Herdr pane with the same message. Workers: disarmed, and never retired automatically |
| Fresh reviewer | `read`, `todo` and the three review tools; no shell commands | `Read` and a lane host that registers only the three review tools (`TodoWrite` is allowed too, but Claude Code 2.1.352 does not offer it) |
| Isolation | Your OMP configuration plus the factory's overlays | `--setting-sources project`, `--strict-mcp-config`, `--no-chrome`, built-in tool plugin and auto memory off, tool search off |
| Permissions | Unchanged from your OMP configuration | `--permission-mode dontAsk` with an allow list of the mapped built-ins and the factory's tools; never `bypassPermissions` |
| Session switch, branch, tree, clear | Each event narrows the lane at once | Clear and resume arrive as `SessionEnd`. A `/rewind` fires no hook: the lane notices the forked transcript at its next event and treats it as tree navigation. Every handler only narrows, and the next identity check refuses a changed session |
| Resume | `--resume` through the same launcher, which adds its options on every launch | Claude Code restores no flag on `--resume`, so the launcher passes every flag again |

Limits of the Claude Code lanes, decided in [ADR-029](../decisions/ADR-029-claude-code-lanes-run-the-core-in-their-mcp-server.md#consequences) and [ADR-030](../decisions/ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md#consequences): a startup-model mismatch or a lost lane host makes the lane refuse every tool call and prompt, but the pane stays open until closed; a `claude -p` launch fails the startup check; the lane's files stay in `$XDG_RUNTIME_DIR/software-factory-lanes` after the session; a new built-in plugin that brings tools would reach lanes until it is turned off.
