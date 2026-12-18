# ADR-030: Each seat names its harness, and every lane starts through one entry point

## Status

Accepted

Amended by ADR-034 (reviewers have their own seats, and `retryUpgradeModel` may name one model per harness)

## Date

2026-12-17

## Context

Issue #130 runs factory lanes on Claude Code as well as on OMP. [ADR-027](ADR-027-native-sessions-run-behind-a-harness-port.md) put native sessions behind a harness port in the CLI. [ADR-028](ADR-028-native-tools-and-hooks-are-a-harness-neutral-core.md) made the native tools and hooks a harness-neutral core. [ADR-029](ADR-029-claude-code-lanes-run-the-core-in-their-mcp-server.md) made a Claude Code lane run that core in its MCP server, and the CLI write the lane's settings and MCP configuration. EP-053 adds the launcher, chooses the harness per lane, makes the factory skills discoverable on Claude Code, and closes the gaps ADR-029 left open: continuity's wake, deferred MCP tools, the fresh reviewer's tools, the startup model and the OMP-only wording.

What Claude Code 2.1.352 does, observed on this machine with `claude -p --model haiku` and interactive sessions driven through tmux and Herdr, in scratch directories, with a recording MCP server and hook:
- **Setting sources.** By default a session loads the user's skills, the user's MCP servers, claude.ai connectors and plugins. `--setting-sources ""` drops them, keeps the login, and still runs the `--settings` hooks, but loads no project skills either. `--setting-sources local` loads no project skills. `--setting-sources project` loads the project's `.claude/skills`, those of an `--add-dir` directory, and those of a parent project from a subdirectory; nothing of the user's loads.
- **Other isolations.** `--bare` and a per-lane `CLAUDE_CONFIG_DIR` both start "Not logged in". `CLAUDE_CONFIG_DIR` would also move the transcripts away from `~/.claude/projects`, where the CLI finds them. `--safe-mode` drops the lane's MCP server and hooks.
- **Built-in plugins.** They load under every setting source, `project` included. Interactively, Claude in Chrome (`mcp__claude-in-chrome__*`, 17 tools) and the `cc-plugin-easel@builtin` plugin (`mcp__easel__chart`) add tools even with `--strict-mcp-config` and `--tools`. `--no-chrome` and `enabledPlugins: {"cc-plugin-easel@builtin": false}` in the lane's settings remove them.
- **Tool search.** By default the session runs `ToolSearch` in "optimistic" mode: MCP tools may be deferred behind it. `ENABLE_TOOL_SEARCH=false` removes `ToolSearch` and loads every MCP tool directly ("mode=standard").
- **Tool restriction.** `--tools Read,TodoWrite` leaves the model `Read` and the MCP tools. `TodoWrite` is not offered in this build, interactive or `-p`, even when named.
- **Permissions.** For this user the default permission mode is "auto". With `--permission-mode dontAsk`, a tool its `--allowedTools` does not name (`Write`, an MCP tool) is denied without a prompt. Named, it runs without a prompt.
- **Variadic flags.** `--mcp-config`, `--tools`, `--allowedTools` and `--add-dir` take several values, so a following positional argument is swallowed. Each is passed as `--flag=value`.
- **Auto memory.** `--settings '{"autoMemoryEnabled": false}'` turns it off for the session.
- **Workspace trust.** An interactive session in a directory never trusted shows a trust dialog first, which an unattended lane cannot answer. A directory below a trusted one, or a linked worktree of a trusted repository, shows none. Trust is recorded per user in `~/.claude.json`. `--add-dir` of an untrusted directory asks again.
- **The startup model.** An interactive `SessionStart` names the model by its full id (`claude-haiku-5-5` for `--model claude-haiku-5-5`), so `SOFTWARE_FACTORY_STARTUP_MODEL=anthropic/claude-haiku-5-5` passes the startup check. In `-p` it names none.
- **External prompts.** `herdr agent prompt <pane> <text>` submits a prompt to an idle Claude Code pane; the turn runs as if typed. Herdr lists a Claude Code pane with `agent: "claude"` and no `agent_session`.

## Options and decisions

### 1. Which harness a lane runs on

- **A: A global switch** (one harness for the whole factory). Simple, but it cannot run a cheap reviewer on one harness and the authors on another, which is the point of #130.
- **B: Per component**, in a separate file. A second map that must agree with the model map.
- **C: Per seat, in the model map.** A seat is either a string, an OMP `provider/model` as before, or an object `{"harness": "omp" | "claude", "model": "<id>"}`.

Chosen: **C**. Existing maps stay valid and mean OMP; the defaults stay OMP. Each seat is validated for its harness:
- OMP: `provider/model`.
- Claude Code: an exact model id `claude-…`. Aliases (`haiku`, `opus`) are **refused**: Claude Code reports the resolved id to its hooks, so the startup pin needs the id, and an alias would move with Claude Code's releases. The launcher's pattern (`claude-` plus segments) refuses aliases but not every non-id such as `claude-opus`; such a value fails the startup pin, because Claude Code reports a different id, and the lane refuses from then on.

Every launcher asks the CLI: `factory runtime lane COMPONENT [--gate G] [--harness H] [--model M]` returns `{seat, harness, model}` (`cli/_lanes.py`). `factory runtime harnesses` returns the harnesses some seat uses; an invalid seat anywhere fails it. Nothing reads the map itself.

**A recorded harness wins.** A launch records its harness (ADR-027: only when it is not OMP), and a launcher pins it in `SOFTWARE_FACTORY_HARNESS`. A resumed session, a contextual continuation or an upgrade resume passes it as `--harness`. If the seat has since moved to another harness, the CLI refuses with `runtime_identity` ("… a session recorded on claude resumes only while its seat runs there"). The session is never resumed on a harness that cannot read its transcript.

**A reserved upgrade** (`retryUpgradeModel`) stays one model id. It runs on the worker's harness, and an id that harness cannot run (an OMP model for a Claude Code worker) is refused at launch: a safe stop.

**Extension point, not built:** a per-review-seat override (for example, a fresh reviewer on another harness than its author). It would be one more seat name in the map, resolved by the same `runtime lane` call; the spawn tools already pass the resolved harness to every Herdr call.

### 2. One entry point

- **A: Each spawn tool picks the launcher.** Native code would read the map and know every harness.
- **B: A neutral `src/bin/software-factory-lane`** that asks the CLI and execs `software-factory-omp` or `software-factory-claude` with the same environment and arguments.

Chosen: **B**. The spawn tools, the ticket spawn, the upgrade resume and `start-software-factory` all start `software-factory-lane`. `software-factory-omp` still runs alone, but refuses a seat that runs on another harness. The native code learns the harness from the CLI (`dispatch`, `runtime lane`, the continuation decision) and passes it to Herdr location, prompting and launch recording; nothing native reads the map.

### 3. The Claude Code launcher

`src/bin/software-factory-claude` mirrors `software-factory-omp`:
- **The same pins.** The resource attributes, the run, component, assignment, attempt, workflow and ticket checks, and the refusal of a changed factory build or source revision.
- **Telemetry off.** Inherited OTLP exporters are unset, the OpenTelemetry SDK and Claude Code's own telemetry are off, until EP-054 maps Claude Code's spans. [ADR-031](ADR-031-claude-code-lanes-trace-through-claude-code-s-spans-and-their-lane-host.md) turns them on.
- **Identity.** `SOFTWARE_FACTORY_HARNESS=claude`, `SOFTWARE_FACTORY_STARTUP_MODEL=anthropic/<id>`. A fresh launch gets `--session-id <uuid>`, its own or a fresh one; `--resume` takes the id or its transcript path. A factory orchestrator also gets `SOFTWARE_FACTORY_OWNER_SESSION_ID=<id>`, because a hook cannot set the environment Claude Code's shell commands see, and on Claude Code the launch names the session (ADR-027).
- **The lane's files.** The CLI writes them (`factory runtime claude-lane`, ADR-029) in `$XDG_RUNTIME_DIR/software-factory-lanes`, or the state directory, so the socket path fits.
- **Every flag, every time.** Claude Code restores none of them on `--resume`:

```text
claude --model <id> --settings <settings> --mcp-config=<mcp> --strict-mcp-config --setting-sources project
  --no-chrome --tools=<built-ins> --allowedTools=<built-ins>,mcp__factory --permission-mode dontAsk
  (--session-id | --resume) <id> [--add-dir=<project>] [--append-system-prompt=<text>] <other arguments>
```

**Isolation**, from the observations above:

| Option | Login | Project skills | User configuration | Lane hooks and MCP |
|---|---|---|---|---|
| default | yes | yes | **loaded** | yes |
| `--setting-sources ""` | yes | **no** | excluded | yes |
| `--setting-sources local` | yes | **no** | excluded | yes |
| `--setting-sources project` | yes | yes | excluded | yes |
| `--bare` | **no** | n/a | n/a | n/a |
| per-lane `CLAUDE_CONFIG_DIR` | **no** | n/a | n/a | moves transcripts |
| `--safe-mode` | yes | n/a | n/a | **dropped** |

Chosen: **`--setting-sources project`**, with `--strict-mcp-config` (only the lane's server), `--no-chrome` and the tool-bearing built-in plugin turned off, and auto memory off. The user's skills, MCP servers, connectors, plugins, memory and settings never reach a lane, and nothing of theirs is changed. The project's own `.claude/settings.json` does load. That is the product's configuration, as `.omp` is on OMP.

**Permissions.** `dontAsk` with an allow list: the lane's built-ins and `mcp__factory`. A lane never prompts; anything else is refused, and the factory's `PreToolUse` guard still denies within the list. `bypassPermissions` is never used: the guard is a hook a crashed host cannot answer, and the hook then fails closed. A bypass would remove the second fence.

**Built-ins.** Workers and orchestrators get the tools the registration maps (`Read`, `Write`, `Edit`, `MultiEdit`, `NotebookEdit`, `Bash`, `Glob`, `Grep`, `AskUserQuestion`, `TodoWrite`, `Agent`, `Task`, `WebSearch`, `WebFetch`, `Skill`). `ToolSearch` is left out, and `ENABLE_TOOL_SEARCH=false` makes the factory tools load directly, so neither the startup check nor a fresh reviewer's access audit meets a deferred tool.

**A fresh reviewer is restricted by exposure.** Its built-ins are `Read` and `TodoWrite`. Its lane host is started with `--tools factory_assignment_context,factory_review_source,factory_submit_verdict` and registers only those, so the startup check sees exactly what the lane can call. `--disallowedTools` is not used, because the startup check cannot see what it removes (ADR-029).

### 4. Skills

The installer links every factory skill into `.claude/skills/` as well as `.omp/skills/`, and its manifest owns both sets of links. A ticket worktree under `~/.herdr/worktrees` has no `.claude/skills` of its own, so an installed launcher adds the project with `--add-dir=<project>`. Claude Code loads an added directory's `.claude/skills`.

`recovery.SECRET_NAMES` covers `.claude`, as it covers `.omp`. A preserved candidate never copies a lane's skill links or a `settings.local.json` (`tests/delivery/test_preserve.py`). The factory's own verification projects ignore `/.claude/`.

### 5. Startup

`start-software-factory` requires each harness's command and launcher only when some seat uses that harness (`factory runtime harnesses`). The orchestrator starts through `software-factory-lane`.

### 6. Waking an idle Claude Code orchestrator

ADR-029 left continuity's wake disarmed on Claude Code: a hook cannot watch terminal input, and the observation finishes after the `Stop` hook answered.

- **A: Block the `Stop`** until the observation completes. It holds the session for the whole observation, and the block budget is shared with retirement.
- **B: Wake from outside.** When the observation finds the orchestrator idle with a ready handoff, prompt its Herdr pane with the factory's fixed continuation message, as a human would type it.

Chosen: **B**, for orchestrators. The decision stays in the core and CLI: the same observation, the same claim of the wake before it is sent, the same "only when idle" check of the located pane, which must show this session and `agent: claude`. Only the delivery differs: OMP keeps `host.wake`; a Claude Code host is prompted with `herdr agent prompt`. Every Claude lane is launched with `--wake pane` (`host.paneWake`); the core arms it only for orchestrators (`paneWake = host.paneWake && !initial` in `core/continuity.ts`), so workers stay disarmed: their retirement still needs the OMP host.

## Consequences

- Positive: a seat moves to Claude Code by one edit of `bin/factory-models.json`; maps without objects behave as before, and the OMP launcher's tests and argv are unchanged.
- Positive: a lane's harness is decided once, by the CLI, and recorded; resumes and continuations cannot cross harnesses.
- Positive: a Claude Code lane sees only its built-ins and the factory's tools, never prompts, and loads the factory skills from the project.
- Positive: the core's harness wording names the lane's harness ("software-factory-claude: required model …, Claude Code selected …", "a new, empty Claude Code session"); OMP's text is unchanged.
- Negative: a project directory must be trusted in Claude Code once, by the user, before its first unattended lane. Herdr's ticket worktrees are linked worktrees of the project and inherit that trust. The factory never writes `~/.claude.json`.
- Negative: a startup-model mismatch exits the lane host, not Claude Code. The lane then refuses every tool call and prompt (ADR-029), but the pane stays open until it is closed.
- Negative: the lane's files stay in the runtime directory after the session ends; the launcher execs Claude Code and cannot remove them. They are per session, mode 0600, and the runtime directory is cleared at logout.
- Limit: environment changes the native tools make in their own process do not reach Claude Code's `Bash`. The launcher exports what shell commands need (the owner session id).
- Limit: `TodoWrite` is named but not offered by this Claude Code build.
- Limit: the plugin and flag names are observed behaviour of Claude Code 2.1.352. A new built-in plugin that brings tools would reach lanes until it is turned off here.
- Follow-up (EP-054): Claude Code's own spans, and trace export for its lanes: [ADR-031](ADR-031-claude-code-lanes-trace-through-claude-code-s-spans-and-their-lane-host.md).
