# factory-trace map

Where things are in `src/extensions/factory-trace/`, the native tools and session hooks (Herdr spawns, guards and OpenTelemetry context propagation), installed as `.software-factory/extensions/factory-trace/`.

- `core/` holds them harness-neutral ([ADR-028](../../../../decisions/ADR-028-native-tools-and-hooks-are-a-harness-neutral-core.md)). A decision, environment read or CLI call belongs here, behind the `Host` of `core/host.ts`.
- `core/write-guard.ts` refuses file tools on managed records and on the owner's permission record; `core/publication-guard.ts` refuses shell commands that merge, rewrite a pushed branch or change its protection, and those that publish a dispatched ticket past `factory publish` ([ADR-045](../../../../decisions/ADR-045-the-owner-s-standing-permissions-are-a-project-record-the-factory-asks.md)). They read no permission.
- `core/worker-tools.ts` gives each lane the tool it publishes with: `submissionTool(mode)` in `core/vocabulary.ts` says which one, `factory_submit_ruling` for the checker of a review ([ADR-051](../../../../decisions/ADR-051-a-checker-decides-what-blocks-a-review.md)) and `factory_submit_verdict` for every other reviewer.
- `omp/` registers the core on OMP; `index.ts` is the entry OMP loads.
- `claude/` registers it on Claude Code: `mcp.ts` is the lane host, the MCP server that holds the core for the session, and `hook.ts` the hook client that forwards each hook event to it. `factory runtime claude-lane` writes a lane's settings and MCP configuration, and the host writes the lane's session receipt ([ADR-029](../../../../decisions/ADR-029-claude-code-lanes-run-the-core-in-their-mcp-server.md)).
- Claude Code exports its own GenAI spans; the lane host exports the factory's (`core/export.ts`), and the telemetry readers count both ([ADR-031](../../../../decisions/ADR-031-claude-code-lanes-trace-through-claude-code-s-spans-and-their-lane-host.md)).
- `report.ts` is the review report behind `factory telemetry reviews`.

Tests live beside the module they test (`core/`, `omp/`, `claude/`); `report.test.ts` stays at the root. Run them with `bun test` here, after `bun install --frozen-lockfile --ignore-scripts` if needed.
