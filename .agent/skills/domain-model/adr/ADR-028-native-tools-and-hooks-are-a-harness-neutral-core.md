# ADR-028: Native tools and hooks are a harness-neutral core with one registration per harness

## Status

Accepted

## Date

2026-12-17

## Context

Issue #130 lets a lane run on Claude Code as well as on OMP, chosen per lane within one run. The factory's rules stay in the CLI. What changes is the native side: `src/extensions/factory-trace/`, the OMP extension that `software-factory-omp` loads with `-e`.

Before this record the extension was written against OMP's extension API (`pi`), in 18 modules and its entry, `index.ts`:
- **Tools.** `pi.registerTool` registers the native tools: the 6 worker tools, `factory_run_check`, the 3 orchestrator tools and the 3 Herdr launch tools. Each tool built its schema from `pi.zod` and read OMP's tool context (`ctx.cwd`, `ctx.sessionManager`).
- **Hooks.** `pi.on` subscribed 12 OMP events (`tool_call`, `tool_result`, `session_start`, `input`, `before_agent_start`, `agent_start`, `agent_end`, and `session_switch`, `session_branch`, `session_tree`, `session_clear`, `session_shutdown`). The hooks are the write guard, the fresh-review access audit, the execution guard, the startup check, owner binding, the customer channel, retirement, contextual continuation, continuity and the worker trace span. They read OMP's context: `ctx.agent.kind`, `ctx.sessionManager.getBranch()`, `ctx.ui.onTerminalInput`, `ctx.hasPendingMessages()` and so on. They answered with OMP's results: `{ block, reason }` and `{ handled }`.
- **Other API.** `pi.getActiveTools`, `pi.sendMessage`, `pi.appendEntry` and `pi.registerCommand`.

EP-052 adds a Claude Code path: an MCP server for the tools, and command hooks (`PreToolUse`, `PostToolUse`, `SessionStart`, `UserPromptSubmit`, `Stop`) that read JSON on stdin. Every guarantee the hooks give on OMP has to hold there too. EP-051 prepares for that without changing behaviour on OMP.

## Options

### How the second harness gets the tools and hooks

- **A: A second full extension for Claude Code.**
  - Pros: each harness is idiomatic, and neither constrains the other.
  - Cons: every guard, check and refusal would exist twice. This is the drift that #71 and #63 came from. Two copies of the write guard or the execution fence would disagree on the first change that reaches only one of them. `thin-native-clients` and `native-vocabulary-generated` would have to cover both copies, and nothing would keep the copies equal.
- **B: The CLI only. Each hook becomes a thin shell that runs `factory hook <event>`.**
  - Pros: one place for the logic, already owned by Python.
  - Cons: `tool_call` runs on every tool call. The write guard, the access audit and the execution guard run in process today. A Python spawn per call is the cost ADR-007 refused for the same hot paths. Much of the hook logic is not workflow policy: it is per-process state, last-moment target checks and presentation, which the architecture keeps native. That state includes the execution fence, terminal-input subscriptions, abort controllers and the worker span whose OpenTelemetry context parents every tool span. Moving it to the CLI would make the CLI hold one lane's in-memory state across calls.
- **C: A harness-neutral core, plus one thin registration per harness.**
  - Pros: the logic exists once. A registration only maps names and shapes. The existing guards cover the core once, and a new guard can hold each registration to mapping.
  - Cons: the core needs its own neutral event and context types, and each registration needs an adapter. Some OMP capabilities have no Claude Code equivalent. The core has to tolerate their absence, and the gaps must be written down.

### Where the core lives

- **C1: Separate directories `src/extensions/factory-core/` and `src/extensions/factory-trace/`.** Each directory needs its own `package.json`, lockfile and `node_modules`, or a workspace. Bun resolves `@opentelemetry/*` only from the importing file's directory upward. The installer, `start-software-factory`, `live.py` and CI would each install dependencies twice. factorylib names `extensions/factory-trace/report.ts`, `project-observations.jq` and the `vocabulary.json` path, and factorylib is out of scope here.
- **C2: One package, `src/extensions/factory-trace/`, with `core/` and one directory per registration (`omp/` now; `mcp/` and the Claude Code hooks in EP-052).** It has one dependency set and one lockfile. Every path that factorylib, the installer and the wrapper use stays valid. The package's name stays historical.

### The shape of a hook

- **A static table:** one composed handler per neutral event. It reads cleanly, but OMP runs each handler in the order it was subscribed and combines their results. Composing the handlers would re-implement that combination and change the order.
- **An ordered subscription:** `host.on(event, handler)`, one call per handler, in the order the modules install. Each handler is a function of a neutral event and a neutral context, and returns a neutral result. A registration replays the subscriptions onto its harness in the same order.

## Decision

C, laid out as C2, with ordered subscriptions.

```
src/extensions/factory-trace/
  index.ts              the entry OMP loads: export { default } from './omp'
  core/                 harness-neutral; every tool and hook
    host.ts             the neutral Host, events, contexts and results
    factory.ts          installFactory(host): what index.ts composed, per component
    index.ts            the core's public surface: installFactory and the types
    cli.ts, runtime.ts  the only spawners (the CLI, Herdr)
    ...                 tools and hooks, each installed on a Host
  omp/                  the OMP registration
    index.ts            export default (pi) => installFactory(ompHost(pi))
    host.ts             ompHost(pi): OMP's pi API mapped onto the Host
  report.ts, project-observations.jq, vocabulary.json
                        stay at the package root, where factorylib names them
```

**The Host** (`core/host.ts`) is everything the core needs from a harness:
- `registerTool(tool)`: name, label, description, a zod schema and `execute(params, ctx)`. The result is `{ content: [{ type: 'text', text }] }`, which is also MCP's `CallToolResult`. `zod` comes from the host, so OMP keeps its own instance.
- `on(event, handler)` for the 12 neutral events below. Handlers of one event run in the order they were installed.
- `activeTools()`, `appendEntry(type, data)`, and two optional capabilities: `wake(type, content)` shows a message and starts a turn, and `registerCommand(name, command)` adds a slash command. When a harness cannot do these, they are absent, and the core already checks for them.

**The neutral event shape:**
- **before tool call** `{ toolName, input }`. The result is `{ action: 'deny', reason }`; returning nothing allows the call.
- **after tool result** `{ toolName, content, details, isError }`. There is no result.
- **user input** `{ text, source, images }`. The result `{ action: 'handled' }` consumes the input; returning nothing passes it to the agent.
- **before agent start** `{ reason, prompt, images }`.
- **agent end** `{ messages, willContinue, awaitingAsyncWork }`.
- **session start**, **agent start**, and **session switch, branch, tree, clear and shutdown**: the core reads no payload.
- **Built-in tool vocabulary.** Tool names and inputs use the core's own vocabulary: `read`, `write`, `edit`, `apply_patch`, `ast_edit`, `ask`, `todo`, with `path`, `files` or `input`/`patch`. A registration maps its harness's tool names onto these. A read result's `details` carries `resolvedPath`, `isDirectory`, `raw` and `displayContent.text`.

**The hook context** is read when the core uses it, never earlier:
- `cwd`, `model`;
- `agentKind` (`main` or another kind);
- `interactive`, `mode`;
- `session`: `id()`, `file()`, `branch()` and an optional `entries()`;
- `ui`: `notify`, an optional `onTerminalInput`, and `editorText()`;
- `idle()`, `pendingMessages()`, `shutdown()`.

The tool context is `cwd`, `signal` and an optional `session`.

**The OMP registration** (`omp/host.ts`) only maps:
- the neutral event names onto OMP's;
- `toolName`/`input` and the tool-result fields as they are;
- each context member onto the OMP call it stands for, forwarded at the moment the core reads it;
- `execute(id, params, signal, update, ctx)` onto `execute(params, { cwd, signal, session })`;
- `deny` onto `{ block: true, reason }` and `handled` onto `{ handled: true }`. A synchronous result stays synchronous.

`wake` maps onto `sendMessage({ customType, display: true, content }, { triggerTurn: true })`. The existing tests pass through this registration with unchanged assertions.

### Mapping table

| OMP event | Core event | Claude Code hook (EP-052) | Gap and what the core does |
|---|---|---|---|
| `tool_call` | `beforeToolCall` | `PreToolUse`; deny maps to `permissionDecision: "deny"` with the reason | Claude Code's built-in names map onto the core's: `Read`→`read`, `Write`→`write`, `Edit`/`MultiEdit`→`edit`, `AskUserQuestion`→`ask`, `TodoWrite`→`todo`, and `file_path`→`path`. MCP tools arrive as `mcp__<server>__<name>` and are mapped to `<name>`. `NotebookEdit` and any tool the core does not know have no destinations, so the write guard does not check them, as on OMP. |
| `tool_result` | `afterToolResult` | `PostToolUse` | The `Read` response has to be mapped onto `details` (`resolvedPath`, `displayContent.text`). If it is not, the audit records `unknown`, never `delivered`. |
| `session_start` | `sessionStart` | `SessionStart` (`source: startup` or `resume`) | EP-052 must confirm that the hook input names the model. The startup check refuses when the model does not match, so without it the registration must take the model from the pinned `--model` of the launch. |
| `input` | `userInput` | `UserPromptSubmit`; handled maps to `decision: "block"` | A turn that `wake` started is not user input, as on OMP. |
| `before_agent_start` | `beforeAgentStart` | `UserPromptSubmit`, after `userInput` in the same hook | `images` are not in the hook input. The core refuses a prompt with images, so it sees none. |
| `agent_start` | `agentStart` | `UserPromptSubmit`, after `beforeAgentStart` | Claude Code has no separate event. EP-052 fires it last in the same hook. Continuity needs it after a wake: a continued worker that is never seen resuming is not stopped or settled again (fail closed). |
| `agent_end` | `agentEnd` | `Stop` (main agent), `SubagentStop` (`agentKind` other than `main`) | `willContinue` and `awaitingAsyncWork` have no direct equivalent; `stop_hook_active` marks only a stop that a `Stop` hook already continued. `messages` come from the transcript. `pendingMessages()`, `idle()` and `editorText()` have no hook equivalent. |
| `session_switch` | `sessionSwitch` | none; the nearest is `SessionEnd` followed by `SessionStart(source: resume)` | **Gap** |
| `session_branch` | `sessionBranch` | none (rewind and forks have no hook) | **Gap** |
| `session_tree` | `sessionTree` | none | **Gap** |
| `session_clear` | `sessionClear` | none for the same session. `/clear` ends it (`SessionEnd`, `reason: clear`) and starts a new one (`SessionStart`, `source: clear`) | **Gap**: maps at best onto `SessionEnd`, which EP-052's hook list does not include yet. |
| `session_shutdown` | `sessionShutdown` | `SessionEnd` | Not in EP-052's hook list yet. Without it, the core never ends the worker trace span itself. |

Host capabilities on Claude Code:
- `activeTools()` has to be derived from the lane's `--allowedTools` and the MCP server's tools.
- `wake` maps only onto a `Stop` hook's `decision: "block"` with the reason as the next instruction, which is synchronous. Continuity wakes after an asynchronous observation, so without a live process it is absent and continuity only notifies.
- `appendEntry` and `registerCommand` have no equivalent. Without them, `/factory-continuity` is not installed, and a pause cannot be recorded.
- `ui.onTerminalInput` has no equivalent. Without it, the worker wake is not armed, because `wakeable` requires it; retirement requires an interactive session, so on Claude Code it disables itself and the worker is never retired automatically.
- `shutdown()` has no equivalent.

**When an event never fires.** Every handler on switch, branch, tree, clear and shutdown only narrows what the lane may still do:
- the execution guard holds, and then denies every tool call;
- retirement disables itself;
- contextual continuation invalidates its host;
- continuity cancels and resets;
- the trace span ends.

None of these handlers grants, advances or publishes. When such an event never fires, the core does not narrow at that moment, and the next identity check refuses instead. Before they act, retirement, continuity and continuation compare `session.id()` and `session.file()` with the identity they bound. The execution guard binds the launch host's id or path. A different or reset session therefore fails the comparison: no retirement, no wake, no settlement, and a contextual prompt is not accepted.

The remaining gap is state. On OMP one process serves a lane, and the core keeps its fences in memory. A Claude Code command hook is a new process per event. EP-052 must run the core in one long-lived process per lane and have the hooks forward to it, or persist each fence. Re-installing the core in every hook process would forget the execution fence and the retirement state, and would weaken them.

**Guards:**
- `thin-native-clients` covers every directory of the package: the core, each registration and the report. Only `core/cli.ts` and `core/runtime.ts` may spawn, and a registration may not, even in a file named `cli.ts`.
- `native-vocabulary-generated` also refuses a second `vocabulary.json` in the package, and any module other than `core/vocabulary.ts` that reads it.
- The new `thin-registrations` holds every registration (the package's `index.ts` and every directory except `core/`) to mapping. A registration does not read the environment, exit, spawn or call the CLI. It imports the core only through `core/index.ts` and imports no other registration. In the other direction, the core names no harness API (`@oh-my-pi/`, `ExtensionAPI`, `ExtensionContext`, Claude Code's or MCP's SDK) and imports no registration.

## Consequences

- Positive: EP-052 adds `mcp/` and the Claude Code hooks as new registrations beside `omp/`. The tools and hooks exist once, and the guards cover every registration by construction.
- Positive: no path changes. `software-factory-omp` still loads `extensions/factory-trace/index.ts`, the installer still ships `extensions/`, and factorylib's report and vocabulary paths still resolve.
- Positive: `core/factory.test.ts` runs the core on a recording host with no harness, and `omp/host.test.ts` shows each OMP event, context member, tool call and result mapped onto the core's, in order.
- Negative: OMP-specific details remain in the core's neutral vocabulary: the built-in tool names, the read result's `details` fields, and the wording of a few messages, such as "OMP selected" and "new, empty OMP session". They are the core's names now, and other registrations map onto them. Renaming them would change OMP behaviour, which this change does not do.
- Negative: the context forwards every read to the harness when it happens, so a registration cannot snapshot it. A harness without live state, such as Claude Code command hooks, has to supply it from the hook input and the transcript, or from a long-lived process.
- Limit: the gaps above are decided here only as far as what the core does without the event. Closing them, with `SessionEnd`, a lane process and a synchronous wake, is EP-052's.
