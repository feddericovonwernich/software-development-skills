---
name: sdlc-herdr-orchestrator
description: Use when delivering confirmed requirements tickets with agents managed through Herdr.
version: 1.0.0
license: MIT
---

# SDLC Herdr Orchestrator

Load and follow the complete [shared SDLC workflow](../sdlc-orchestrator/workflow.md), including its light and full paths, review gates, file handoffs, evidence, retries, status transitions and closure. Resolve its template and reference links relative to the shared workflow. Herdr is the worker transport, not an alternative workflow; never use the runtime's task/subagent tool to dispatch these workers.

When dispatched by `software-factory-orchestrator`, follow the assigned factory dispatch and its absolute handoff paths in addition to this workflow. The factory orchestrator is the only user-facing agent: write each question or blocker to the assigned question file and yield; after the factory prompts you with the matching answer file, read it and resume the same ticket. Write the assigned outcome file when complete or blocked. Never substitute chat for these files or ask the user directly.

## Herdr prerequisites

Before changing a ticket or controlling Herdr, verify `HERDR_ENV=1` and that `herdr` is available on PATH. If either is missing, report the missing prerequisite and stop without changing ticket state. Never control a session from outside its managed pane.

Load the installed `herdr` skill. If it is not installed or available to this agent, install it in the current project with `npx skills add herdrdev/herdr --skill herdr`, then locate and load the installed `herdr/SKILL.md` through the agent's skill mechanism or project skill directory. If installation or loading fails, report the error and stop; do not invent or substitute its instructions. Installing the skill does not install or start Herdr. The binary's `herdr --skill` prints the release-matched instructions; use it to check the installed skill against the running release and follow the binary's current help for command syntax. If the instructions are incompatible or required capabilities are missing, stop before ticket changes, or use the shared Blocked Gate if the capability is lost after start.

## Dispatch through Herdr

Pass the assignment fields and emit workflow records as specified by the [factory telemetry v1 contract](../sdlc-orchestrator/references/telemetry.md).

1. Run the shared intake, risk and capability preflight, including agent kinds, independent reviewers, fresh context, access, attributable writes and Git authorization. Use `herdr --help` and the relevant command group help as directed by the Herdr skill. Record the selected agent kinds and the run's pane/agent identities in the run brief. OMP must have the necessary capabilities; if the user requires another kind or OMP lacks them, stop rather than bypass telemetry. Do not assume Herdr enforces filesystem permissions or reviewer isolation.
2. For each assignment, create the shared workflow's dispatch file with its unique key, named assignee, exact inputs, write scope, checks and outcome path. Require `SOFTWARE_FACTORY_RUN_ID` and record it in the run brief. Choose a unique, meaningful lowercase agent name of at most 32 letters, digits, hyphens or underscores, starting with a letter. Dispatch each seat with `herdr_spawn`, passing its name, absolute dispatch path and role: `planning` for architects, `implementation` for test/code/doc authors and fixers, `review` for reviewers. The tool starts a fresh traced OMP process in a role tab in the ticket workspace, with up to four worker panes per tab and numbered overflow tabs. Record the returned pane and name. Do not replace this with `herdr agent start` or raw `pane run`: those paths bypass trace propagation.
3. Use OMP for all seats, including reviewers. Never reuse an agent with prior review history for fresh Reviewer B. If the tool cannot establish telemetry, worker readiness or prompt submission, keep the gate open and follow the shared preflight or Blocked Gate. On ambiguous submission inspect the returned pane before retrying; do not launch a duplicate.
4. For further turns, use `herdr agent prompt` on the same named worker. The dispatch and original outcome remain the only inter-agent handoff; the worker writes the specified outcome and replies only with its path and status. Launch independent seats with distinct names and non-overlapping writable paths; never send one reviewer's verdict to the other.
5. Wait using Herdr's agent lifecycle commands; read agent state and output when needed. A settled `idle` or `done` state is not proof of completion or approval. Inspect the actual assigned outcome, writer, scoped changes, bindings and evidence under the shared contract before advancing. A blocked dialog requires inspection and user input where required. On timeout, stalled submission, startup failure or unknown state, inspect the agent and pane before deciding whether recovery or a new dispatch is safe: a timeout does not prove a prompt was not delivered. Never blindly resubmit. Apply the shared retry and Blocked Gate rules.
6. Track which panes and agents this run created. Never close, interrupt or modify unrelated panes, agents, tabs, workspaces or sessions. Preserve user focus. Follow Herdr's safety rules and the shared workflow's authorization and ownership boundaries throughout.

## Worker retirement

- At gate transitions and closure, retire settled one-off or superseded workers as soon as no further instruction is expected. First validate their handoff, or record why it was not accepted, and preserve the original outcomes, evidence, and feedback. Keep workers whose context is likely to be reused for an active gate or follow-up, without reusing context where the workflow requires a fresh reviewer.
- Before sending `/exit`, verify the named worker is in the pane recorded for this run, is settled, and is not under interactive control. Leave working, blocked, user-controlled, or ambiguously owned panes alone. Confirm exit through Herdr and record retirement in the run brief. Preserve the workspace, worktree, and retained artifacts.
- Use normal `/exit`, not a forced pane close, so worker lifetime spans can end and be exported. Do not claim telemetry was exported without checking the backend.
