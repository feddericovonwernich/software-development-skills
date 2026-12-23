# ADR-029: A Claude Code lane runs the native core in its MCP server, and its hooks are clients of it

## Status

Accepted

## Date

2026-12-17

## Context

Issue #130 runs a lane on Claude Code as well as on OMP. [ADR-027](ADR-027-native-sessions-run-behind-a-harness-port.md) put native sessions behind a harness port in the CLI. [ADR-028](ADR-028-native-tools-and-hooks-are-a-harness-neutral-core.md) split the native tools and hooks into a harness-neutral core (`src/extensions/factory-trace/core/`) and an OMP registration (`omp/`). EP-052 adds the Claude Code registration: the 12 native tools (13 with `factory_run_check`) as MCP tools, the session hooks as Claude Code hooks, and the generator of a lane's Claude Code settings and MCP configuration. The launcher that uses them is EP-053.

The core keeps per-lane state in memory: the execution fence, the write guard's component, continuity, retirement, contextual continuation, owner binding and the worker trace span. On OMP one process serves the lane, so that state lives as long as the session. Claude Code runs a command hook as a new process for each event, but it starts each stdio MCP server once and keeps it for the whole session, across `/clear` too.

What Claude Code 2.1.352 does, observed on this machine with `claude -p --model haiku` and an interactive session driven through tmux, with recording hooks and a recording MCP server:
- **Start order.** The `SessionStart` hook starts first. The MCP server starts about half a second later, while the hook is still running, and Claude Code waits for the hook before the first prompt.
- **The model.** An interactive `SessionStart` names it (`model: "claude-haiku-5-5"` for `--model haiku`). In `-p`, and in the `SessionStart` that follows `/clear`, it is absent. `PreToolUse`, `PostToolUse` and `Stop` name it every time.
- **`/clear`.** It sends `SessionEnd` with `reason: clear`, then `SessionStart` with `source: clear` and a new `session_id`. The MCP server keeps running.
- **Environment.** The MCP server inherits Claude Code's environment, plus the configuration's `env`, and runs in the launch directory.
- **Tool names.** MCP tools reach hooks as `mcp__<server>__<tool>`, with `mcp_server: {name, source}`. They may be deferred behind `ToolSearch`, which also fires hooks.
- **Read results.** `PostToolUse` for `Read` carries `tool_response: {type: 'text', file: {filePath, content, numLines, startLine, totalLines}}`.
- **Stop.** The `Stop` input carries `stop_hook_active`, `last_assistant_message` and `background_tasks`.
- **Native ask.** `AskUserQuestion` shows a CLI approval form, HTML of about 700 characters, verbatim as its one question. It accepts the 9-word approving label `Approve one round with the same scope and gates` as an option. The transcript records the question unchanged and `toolUseResult.answers` maps it to that label, which is what `runtime/_claude.py` reads. The tool is not offered in `-p`.

## Options

### Where the lane's core lives

- **A: The stdio MCP server is the lane host.** It installs the core once, registers the tools as MCP tools, and serves the hooks on a lane-private Unix socket. Each hook is a small client that forwards Claude Code's hook JSON to it and prints the answer.
  - Pros: the core's in-memory state lives exactly as long as the Claude Code process, as on OMP. Every fence keeps its meaning, and tools and hooks share one state: the guard that a tool call passed and the tool that runs are in the same process.
  - Cons: a hook depends on another process being up. The first `SessionStart` races the server's start, and a crashed host loses its state.
- **B: Persist the core's state to files, and run the core in every hook process.**
  - Pros: no long-lived process for the hooks, and no socket.
  - Cons: the core's state is closures, abort controllers, subscriptions and an OpenTelemetry span. None of it serialises, and ADR-028 rejected re-installing the core per hook because it forgets the fences. Persisting would mean rewriting every stateful module around a store, with a load and a save on every tool call, and locking against Claude Code's parallel tool calls. MCP tool calls run in the MCP server anyway, so the tools would still need a host, and two processes would then share state through files. Rejected.

### How a hook that cannot reach the host answers

- **PreToolUse and UserPromptSubmit** fail closed: the tool call is denied, the prompt blocked.
- **PostToolUse** blocks, which tells the agent the result was not checked. The tool has already run.
- **SessionStart** cannot be refused; it shows the failure. Every later tool call and prompt is refused, because the host never saw the session start (below).
- **SessionEnd** cannot block. Its 1.5-second budget is reserved for narrowing, which a lost host no longer needs.
- **Stop:**
  - *Block*, which continues the turn. Every tool call of that turn is denied, so the agent can do nothing, and it burns up to 8 forced continuations.
  - *Let it stop.* The agent goes idle, and nothing it could do next passes the other hooks.

  Chosen: **let it stop**, with the failure shown. Stopping only narrows. A block would ask for more work that the lane would refuse.

A hook client that does not answer in time is no better: Claude Code treats a timed-out hook as a non-blocking error, which would allow the tool. So each client has a deadline below Claude Code's timeout for its event, and answers with the refusal when the deadline passes.

### Who writes the lane's files

- **A TypeScript module** in the extension.
- **The CLI (`factorylib`).**

Chosen: **the CLI**. The settings name record paths, socket paths and deadlines. Those are decisions, and decisions belong to the CLI. A registration may not read the environment (`thin-registrations`), so everything the lane host needs comes from its command line, which the CLI writes.

### What counts as the owner's approval

ADR-027 asked whether `AskUserQuestion` can carry the CLI's HTML form verbatim. It can (see Context), so **no CLI change is needed**. The smaller alternative was to have the CLI return the exact question text it will match. That stays the fix if Claude Code ever limits a question's length or format.

## Decision

**The lane host.** `claude/mcp.ts` is the stdio MCP server Claude Code starts once per session. Run as `bun claude/mcp.ts --socket <path> --receipt <path> --server <name> --stop-blocks <n>`, it:
- installs the core on the Claude Code host (`claude/lane.ts`);
- serves the core's tools over MCP JSON-RPC (`claude/server.ts`: `initialize`, `ping`, `tools/list` with each schema as JSON Schema, `tools/call` and cancellation; no MCP SDK);
- serves the hooks on the lane's socket (`claude/socket.ts`: one JSON line in, `{event, input}`, and one line out, the hook output).

The socket is created with mode 0600. A stale socket left by an ended host is replaced; a live one is never taken over. When Claude Code closes stdin, the host stops serving.

**The hook client.** `claude/hook.ts` runs as `bun claude/hook.ts <event> <socket> <deadline ms>`. It reads the hook JSON from stdin, forwards it, and prints the answer with exit status 0. Only a `SessionStart` waits for the host to come up, retrying until its deadline. Otherwise the client prints the event's refusal from `claude/output.ts`. `thin-registrations` holds the client to node's built-ins and its registration's own modules, transitively: it never loads the core.

**Event mapping** (`claude/lane.ts`). The lane's session is whatever the current hook input names: `session_id`, `transcript_path` and `cwd`.

| Claude Code hook | Core events | Output |
|---|---|---|
| `SessionStart` (`startup`, `resume`, `clear`) | writes the receipt, then `sessionStart` | notifications as `systemMessage` |
| `SessionStart` (`compact`) | writes the receipt only; the session continues | none |
| `UserPromptSubmit` | `userInput` (`source: interactive`, no images), then `beforeAgentStart` (`reason: prompt`), then `agentStart` | `handled` becomes `decision: block`, with the notifications as its reason |
| `PreToolUse` | `beforeToolCall` | the first denial becomes `permissionDecision: deny` with `permissionDecisionReason`; a handler that throws denies, as OMP does |
| `PostToolUse` | `afterToolResult`; a `Read` maps to `details.resolvedPath` and `displayContent.text` | notifications |
| `Stop` | `agentEnd`, with the turn's last message: an assistant `stop` without tool calls, which is what a Claude Code stop means. `awaitingAsyncWork` is true while `background_tasks` is non-empty. | a wake becomes `decision: block` with the wake as its reason |
| `SessionEnd` | `sessionClear` (`reason: clear`), `sessionSwitch` (`resume`), otherwise `sessionShutdown` | none: it cannot block |

- **A switch without an end.** A hook that names another session than the current one, with no `SessionEnd` in between, first fires `sessionSwitch`.
- **A host that missed the start.** Until the host has seen a `SessionStart`, it denies tool calls, blocks prompts and post-tool results, and lets a stop through. A restarted host has lost its fences, so it refuses rather than starting from nothing.

**Tools.** Claude Code's tool names are mapped onto the core's (`claude/tools.ts`):

| Claude Code | Core |
|---|---|
| `Read`, `Write` | `read`, `write`, with `file_path` as `path` |
| `Edit`, `MultiEdit` | `edit`, with `file_path` as `path` |
| `NotebookEdit` | `edit`, with `notebook_path` as `path` |
| `Bash`, `Glob`, `Grep` | `bash`, `glob`, `grep` |
| `AskUserQuestion` | `ask`; a single question is also the input's `html`, which the customer channel compares with the CLI's form |
| `TodoWrite` | `todo` |
| `Agent` and `Task` | `task` |
| `WebSearch`, `WebFetch` | `web_search`, `fetch` |
| `ToolSearch`, `Skill` | `tool_search`, `skill` |
| `mcp__<server>__<name>`, for the lane's own server | `<name>` |

Any other tool, including another MCP server's, arrives **unmapped** (`ToolCallEvent.unmapped`). The core's write guard denies it with `reason_code: unmapped_tool`, because it cannot tell what the tool changes. On OMP every tool already carries a core name, so nothing changes there.

**Context and host** (Claude Code has no live session object; each member maps a hook fact):
- `model` is `{provider: 'anthropic', id}`: the model the current hook names, or else the last one any hook named. EP-053 therefore pins `SOFTWARE_FACTORY_STARTUP_MODEL=anthropic/<id>`, with the id as Claude Code reports it. A launch whose start does not name the model (`-p`) fails the startup check when one is pinned.
- `agentKind` is `main`, or the hook input's `agent_type` for a subagent.
- `interactive` is `false`, and `mode` is undefined: a hook cannot tell whether a human watches.
- `session.branch()` is the transcript's active `parentUuid` chain. Sidechain and meta entries are left out. A tool call's parts become `toolCall`, and a user entry of tool results gets the role `toolResult`. `session.entries` is absent.
- `idle()` is true from a `Stop` until the next prompt. `pendingMessages()` is false. `editorText()` is empty. `ui.onTerminalInput` is absent.
- `ui.notify` is shown as the hook's `systemMessage`.
- `shutdown()` and `appendEntry` throw. `registerCommand` is absent.
- `wake` exists only while the host answers a `Stop`, and only below the cap of consecutive blocks (`--stop-blocks`, Claude Code's 8). Its content becomes the block's reason.
- A tool's context is the session the hooks last named, and its `cwd`.

**The session receipt.** On every `SessionStart` the host writes `<lane directory>/<launch session id>.session.json`, mode 0600, by an atomic replace:

```json
{"harness": "claude", "source": "startup", "session_id": "<id>", "transcript_path": "<path>", "cwd": "<cwd>"}
```

It names the session Claude Code runs now, as Claude Code reports it. After `/clear` it names the new session, so it no longer matches the id the launch named. That is ADR-027's identity: the launcher names the session, and this receipt confirms it.

**The lane's files.** `factory runtime claude-lane DIRECTORY --session-id ID [--bun PATH]` creates the lane directory with mode 0700, refusing an existing one that is not private, and writes two files, mode 0600:
- `<ID>.settings.json`, for `--settings`. It holds only `hooks`: one command per event, `bun <factory-trace>/claude/hook.ts <event> <socket> <deadline>`.

  | Event | Client deadline | Claude Code timeout |
  |---|---|---|
  | `SessionStart` | 50 s | 60 s |
  | `UserPromptSubmit` | 50 s | 60 s |
  | `PreToolUse` | 90 s | 100 s |
  | `PostToolUse` | 20 s | 30 s |
  | `Stop` | 90 s | 100 s |
  | `SessionEnd` | 1 s | 2 s |

  The tool events use the matcher `*`.
- `<ID>.mcp.json`, for `--mcp-config` with `--strict-mcp-config`. It holds the one server `factory`: `bun <factory-trace>/claude/mcp.ts --socket <ID>.sock --receipt <ID>.session.json --server factory --stop-blocks 8`, with an empty `env`.

The command returns the four paths. The socket path must fit a Unix socket (103 bytes), or the command refuses. The output depends only on its arguments. `runtime/_claude.py` (`lane`) builds it, and `cli/runtime.py` writes it.

**Approvals.** On Claude Code, the coordinator presents the CLI's form as the one question of `AskUserQuestion`, verbatim, with the form's choices as options labelled exactly as the form labels them. `runtime/_claude.py` counts only the approving label as the answer to that question.

## Consequences

- Positive: every native tool behaves the same through MCP as through OMP. It makes the same CLI and Herdr calls, with the same environment, and gets the same answers and refusals, in each component (`claude/parity.test.ts`).
- Positive: each Claude Code event reaches the core events ADR-028 maps it to, in order (`claude/lane.test.ts`). The write guard's denial arrives as the `PreToolUse` deny (`claude/factory.test.ts`). Every event round-trips through real hook-client and lane-host processes, and the client fails closed without a host (`claude/socket.test.ts`).
- Positive: `/clear`, and any hook of another session, makes a bound lane refuse its next tool call (`claude/factory.test.ts`).
- Negative: continuity's wake stays disarmed on Claude Code. Continuity wakes only when it can watch the human's terminal input (`ui.onTerminalInput`), and a hook cannot. Its asynchronous observation also finishes after the `Stop` hook has answered. Retirement disables itself for the same reason, so a Claude Code worker is never retired automatically. `/factory-continuity` is not installed.
- Negative: a pinned startup model fails a `claude -p` launch, whose start names no model. The lane host then exits, and every later hook is refused.
- Negative: the core's OMP wording remains in two messages a Claude Code lane can show: "software-factory-omp: required model …" and "new, empty OMP session".
- Limit: `activeTools()` is the tools the host registered. If the launch removes one with `--disallowedTools`, the startup check does not see it. EP-053 must not disallow a factory tool.
- Limit: Claude Code may defer MCP tools behind `ToolSearch`, which a fresh reviewer's access audit denies like any other tool. EP-053 must expose the factory tools directly, or allow `ToolSearch` for that lane.
- Limit: the hook and MCP shapes are observed behaviour of Claude Code 2.1.352, not a published contract. A change that drops a field is caught as a refusal: an unmapped tool, a missing session, or an unanswered hook.
- Follow-up (EP-053): `software-factory-claude` runs `factory runtime claude-lane` and starts `claude --session-id <id> --settings <settings> --mcp-config <mcp> --strict-mcp-config` with the lane's environment. It also restricts `--tools` to tools the registration maps, and pins the startup model as above.

## Amendment: the lane's working directory

Claude Code reports the shell's current directory with every hook, and that directory follows a `cd` in the Bash tool. The core reads `ctx.cwd` as the session's checkout: the execution guard runs `factory --root <cwd> execution guard`. Taking each hook's directory let a ticket lane that changed into the installed skill folder fail its guard as `execution_stale` and then refuse every call, including the `cd` back (found live in #130's verification). The lane's working directory is therefore the directory its first session started in, held for the life of the lane, which is what OMP's session cwd is. Hooks still pass their own directory to Claude Code; only the core's context is pinned.

## Amendment: a prompt arrives while the lane is idle

On OMP, an input reaches the core's `userInput` while the agent is still idle, and the contextual-review guard accepts a continuation prompt only then. The lane host had marked the lane busy at `UserPromptSubmit` before running `userInput`, so every contextual reviewer prompt on Claude Code was refused as "not ready" (found live in #130's verification). The lane now becomes busy only after the core accepts the input.

## Amendment: a rewind is session tree navigation

Probed live for #130 (Claude Code 2.1.352). `/rewind` fires no hook. It keeps the `session_id` and the transcript path, and writes nothing until the next message, which it appends with the parent of the message rewound past. The transcript therefore forks, and the active branch (newest entry back to the root) no longer holds the messages after the restore point. The narrowing ADR-028 relies on ("a changed session fails the next identity check") never sees a changed session.

The lane host therefore remembers the message ids on the branch at each hook. When a later hook finds one of them gone, it raises the core's `sessionTree` once, as OMP raises `session_tree` for tree navigation. The execution guard then holds, a contextual reviewer is invalidated, retirement is disabled and continuity resets, as on OMP. A compaction restarts the chain at its boundary; its `SessionStart` (`source: compact`) takes a new baseline and is not a rewind. The rewind is seen at the first hook after the next message is written, which is before that turn's first tool call.

## Amendment: only a lost prompt is a rewind

Found live in the pilot of ADR-042 (Claude Code 2.1.354). When one reply calls several tools at once, each result names its own call as its parent, not the entry before it. The newest entry's chain then leaves out the other calls or their results, although nobody rewound. The lane host took that for a rewind, invalidated a contextual reviewer in the middle of its review and denied its tools. It depends on whether a hook runs between two results, so it happened only sometimes.

The lane host now remembers only the prompts on the branch. A rewind always goes back past one, so it still loses one, and parallel calls never do.
