# ADR-031: Claude Code lanes trace through Claude Code's own spans and their lane host

## Status

Accepted

## Date

2026-12-17

## Context

Issue #130 runs factory lanes on Claude Code as well as on OMP. [ADR-030](ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md) left trace export off on Claude Code lanes until their spans were mapped. EP-054 maps them.

On OMP, `software-factory-omp` loads the validated `telemetry.env` and OMP's own OpenTelemetry SDK exports to the local Langfuse: OMP's GenAI spans (an `AGENT` per agent run, a `GENERATION` per model call, a `TOOL` per tool call) and the extension's factory spans (`factory.assignment`, `factory.ticket`, the `factory_telemetry` records), all with the lane's resource attributes. The factory reads them back in two places:
- `factory telemetry summary` (`cli/telemetry.py`): every `GENERATION` of the run, by `resourceAttributes.langfuse.trace.metadata.factory_run_id`, for usage (`usageDetails.total`) and priced cost (`costDetails`, `totalCost`), and the `factory.assignment` spans for retries.
- `factory telemetry reviews` (`report.ts`): per review seat, the `GENERATION`s below its `factory.assignment` span. For a managed continuation, they must sit below the one `AGENT` of the seat's `host_session_id`. It reports tokens, priced cost and the estimated cost (`omp.gen_ai.cost.estimated_usd`).

Both go through `project-observations.jq`, which keeps only allowed fields. The verifier's `report.py` reads usage from retained OMP session snapshots, not from Langfuse, and only for the coordinator, which `factory-verify` launches with `software-factory-omp`.

### The experiment

Claude Code 2.1.352, `claude-haiku-5-5`, one-word prompts, exporting to the local Langfuse with the `telemetry.env` endpoint, headers and protocol, `CLAUDE_CODE_ENABLE_TELEMETRY=1`, `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1`, `OTEL_TRACES_EXPORTER=otlp` and the factory's resource attributes. Two bare `claude -p` runs, then a worker lane started through `software-factory-claude` in tmux (`Hi`, then `/exit`). Read back through `/api/public/v2/observations`. The recorded lane is `src/extensions/factory-trace/claude/observations.json`, with its identities and account fields replaced.

What arrived:
- **Types and names.** `claude_code.interaction` is an `AGENT`, one per prompt (`/exit` included, with no model call). `claude_code.llm_request` is a `GENERATION`, one per API call, a child of its interaction. Tool calls are `TOOL`s: `claude_code.tool` (named after the tool, such as `Bash`), `claude_code.tool.execution` and `claude_code.tool.blocked_on_user`. The scope is `com.anthropic.claude_code.tracing` and the service `claude-code`.
- **Model.** `gen_ai.request.model` and `gen_ai.response.model` are the exact id (`claude-haiku-5-5`). Langfuse matches no model and has no price for it, exactly as for OMP's `gpt-6.2-sol`.
- **Usage.** `gen_ai.usage.input_tokens` is 4034. That is input (2) plus cache write (3383) plus cache read (649), as the transcript's `message.usage` shows. Output is 71. Langfuse stores `input` 3385 (4034 less the cache reads), `input_cached_tokens` 649, `cache_write.input_tokens` 3383, `output` 71 and **`total` 7488**. The call used 4105 tokens: Langfuse counts the cache writes twice. On the lane: 34727 stored, 23470 used. OMP's spans name cache writes `gen_ai.usage.cache_creation.input_tokens`, which Langfuse subtracts; their totals are right.
- **Cost.** `costDetails` is empty and `totalCost` 0, as on OMP. Claude Code's own estimate is `cost_usd` (0.00071879 for the first call), as OMP's is `omp.gen_ai.cost.estimated_usd`.
- **Resource attributes.** All of them arrive, as `resourceAttributes.*` (and copied onto each span as `attributes.*`): run id, component, assignment, attempt, workflow mode and version, ticket, build and revision. Every span correlates by run, ticket, assignment and attempt.
- **Content.** Prompts are `<REDACTED>` by default. With `OTEL_LOG_USER_PROMPTS=1` the prompt arrives. Every span also carries `user.email`, `user.account_uuid`, `user.id` and `organization.id`. `OTEL_METRICS_INCLUDE_ACCOUNT_UUID=false` did not remove them.
- **Trace context.** `TRACEPARENT` parents a `-p` session's interactions (`parent.source: env`), but an interactive session ignores it (`parent.source: none`). A lane's interactions are roots of traces of their own.
- **The transcript.** One API message is written as one entry per content block, each repeating the same `message.usage`: summing entries counts a call twice, unless deduplicated by message id. It carries no cost.

What the lane host did (the factory's spans):
- **Nothing arrived.** The lane host (the MCP server, ADR-029) had no tracer provider: the factory's spans were no-ops. A Claude Code orchestrator's spawn would fail, because `parentTrace()` finds no active span.
- **No OTEL_* variable reaches it.** Claude Code removes every `OTEL_*` variable from its MCP server's environment; `SOFTWARE_FACTORY_*` and `CLAUDE_CODE_*` pass.
- **It is stopped before its session ends.** On exit Claude Code sends the server `SIGINT`, then `SIGTERM`, before the `SessionEnd` hook could reach it: a span the core ends at session shutdown was never sent.

## Options

### Where model usage comes from

- **A: Claude Code's own spans** (the beta enhanced telemetry), read by harness-aware readers.
  - Pros: one `GENERATION` per API call, typed and named by GenAI conventions, with the exact model, every token class and Claude Code's cost estimate. They carry the factory's resource attributes. Nothing for the factory to emit or keep in step with Claude Code's internals.
  - Cons: a beta. Langfuse double-counts their cache writes. They are not children of the factory's spans.
- **B: The lane host emits the generations**, from the transcript's `message.usage` and `message.model` at `Stop` (or `PostToolUse`), with the attributes OMP's spans have.
  - Pros: the factory controls the shape, and the spans can be children of `factory.assignment`.
  - Cons: the transcript format is internal and undocumented. Usage repeats per content block and must be deduplicated by message id. There is no cost, so the factory would price Anthropic's models itself. Subagents' calls live in other files. The spans would end at `Stop`, not at the call.

Both sources are unstable. The difference is what the factory must rebuild: B reimplements per-call accounting and pricing from a format no one documents for that use, while A needs one arithmetic correction and one attribute name, both visible in the recorded sample and tested.

**Chosen: A.** B stays the fallback if a Claude Code release drops or reshapes these spans. The recorded sample and its tests will show it.

### How a Claude Code seat's calls are found

On OMP, a seat's model calls are the descendants of its `factory.assignment` span. A Claude Code lane's calls are traces of their own, and the experiment shows `TRACEPARENT` cannot join them interactively.

- **Unmanaged seats** (a launch serves one attempt): the Claude Code `GENERATION`s whose resource attributes name the seat's run, ticket, assignment and attempt. The launcher pins exactly those for the process.
- **Managed continuations** (one session serves several assignments, so the launcher leaves the assignment and attempt out): the Claude Code interactions of the seat's `host_session_id` that overlap its `factory.assignment` span, and their descendant `GENERATION`s. The interaction starts a few milliseconds before the span (the prompt hook opens the span), so the window is an overlap, not containment. As on OMP, exactly one such interaction must match, or the seat's usage is unknown.

### How the lane host exports

- The lane host installs its own tracer provider with a small OTLP/HTTP **JSON** exporter (`core/export.ts`). Langfuse accepts JSON on the same endpoint; no protobuf encoder or exporter package is added. `@opentelemetry/sdk-trace` moves from a development dependency to a dependency.
- **The CLI delivers the export.** `factory runtime claude-lane --trace-resource <attributes>` reads the endpoint and headers from the telemetry configuration (`runtime.trace_export`, the same reader as `observation_pages`). It writes them, with the attributes, into the lane host's own environment in its MCP configuration: `SOFTWARE_FACTORY_TRACE_ENDPOINT`, `_HEADERS` and `_RESOURCE`. Native code reads no configuration file. The credentials are in a 0600 file the CLI writes, and no agent shell command inherits them: Claude Code's commands see no `OTEL_*`, and they never see the MCP server's environment.
- **Each MCP tool call runs in a span** (`execute_tool <tool>`, `gen_ai.operation.name=execute_tool`), as OMP runs each tool inside its tool span. That span is the active span a spawn hands to the lane it launches, and the parent of the `factory_telemetry` records.
- **Stopping.** On `SIGINT`, `SIGTERM` or the end of its input, the host first ends the session it saw start and not end, as `SessionEnd` would (`lane.close()`). It then waits for the spans being sent, and exits. A `SessionEnd` hook that still arrives finds the session ended and does nothing.

## Decision

- **The launcher** (`software-factory-claude`) loads and validates `telemetry.env` exactly as `software-factory-omp` does, and fails closed the same way. It sets `OTEL_SDK_DISABLED=false`, `OTEL_TRACES_EXPORTER=otlp`, `OTEL_TRACES_SAMPLER=always_on`, `CLAUDE_CODE_ENABLE_TELEMETRY=1` and `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1`. Logs and metrics stay `none`. It sets `OTEL_LOG_USER_PROMPTS=1` and `OTEL_LOG_TOOL_DETAILS=1`, because the configuration asks for full content (`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=full`) as it does of OMP lanes. Inherited generic OTLP variables and `TRACEPARENT`/`TRACESTATE` are unset. It passes `--trace-resource "$OTEL_RESOURCE_ATTRIBUTES"` to `factory runtime claude-lane`. The resource attributes are OMP's.
- **The projection** (`project-observations.jq`) recognises Claude Code's spans by their scope. On them it subtracts `cache_write.input_tokens` from Langfuse's `total`, and adds `harness: "claude"` and `estimatedCostUsd` (from `cost_usd`). OMP rows project exactly as before.
- **The review report** (`report.ts`) adds a Claude Code seat's calls as above. Its estimated cost reads `omp.gen_ai.cost.estimated_usd`, else `estimatedCostUsd`. `factory telemetry summary` needs no change: it already sums every `GENERATION` of the run, and the projection corrects the Claude Code totals.
- **The verifier's `report.py` is unchanged.** It reads only the coordinator's retained OMP snapshot, and `factory-verify` launches the coordinator on OMP. A Claude Code worker of the same run does not reach those metrics.

## Consequences

- Positive: one run with an OMP lane and a Claude Code lane sums each model call once, by run, ticket, assignment and attempt. A review seat on either harness reports its tokens and estimated cost (`tests/cli/test_projection.py`, `report.test.ts`).
- Positive: a Claude Code lane's factory spans reach Langfuse in the launching trace, as on OMP: `factory.assignment` under the coordinator's launch span, records and spawns under the tool call's span.
- Negative: Claude Code's traces are a beta. A release that renames the scope, the span types or the usage attributes silently drops Claude Code calls from the totals (unknown, not wrong). The recorded sample pins the shape the tests rely on.
- Negative: Claude Code exports the user's e-mail, account and organization ids on every span to the local Langfuse, and no documented setting turned them off. The projection never carries them into reports. The local Langfuse is already sensitive (it holds full prompts).
- Negative: a Claude Code lane's model calls are not children of its `factory.assignment` span in Langfuse's tree. They are separate traces, joined by run and assignment metadata, and by session for continuations.
- Limit: the priced cost (`costDetails`) stays unknown on both harnesses until Langfuse has prices for these models; the estimates are the harnesses' own.
- Limit: a managed Claude Code continuation whose assignment window overlaps two interactions (a wake that starts a new one, or `/exit` before settlement) reports unknown usage rather than guess.
- Limit: the verifier's coordinator metrics read OMP snapshots only. A Claude Code coordinator under `factory-verify` would need a Claude transcript reader there.
