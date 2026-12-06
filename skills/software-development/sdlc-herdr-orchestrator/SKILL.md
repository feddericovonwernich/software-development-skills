---
name: sdlc-herdr-orchestrator
description: Use when delivering confirmed requirements tickets with agents managed through Herdr.
version: 1.0.0
license: MIT
---

# SDLC Herdr Orchestrator

Load and follow the complete [shared SDLC workflow](../sdlc-orchestrator/workflow.md), including its light and full paths, review gates, file handoffs, evidence, retries, status transitions and closure. Resolve its template and reference links relative to the shared workflow. Herdr is the worker transport, not an alternative workflow; never use the runtime's task/subagent tool to dispatch these workers.

## Herdr prerequisites

Before changing a ticket or controlling Herdr, verify `HERDR_ENV=1` and that `herdr` is available on PATH. If either is missing, report the missing prerequisite and stop without changing ticket state. Never control a session from outside its managed pane.

Load the installed `herdr` skill. If it is not installed or available to this agent, install it in the current project with `npx skills add herdrdev/herdr --skill herdr`, then locate and load the installed `herdr/SKILL.md` through the agent's skill mechanism or project skill directory. If installation or loading fails, report the error and stop; do not invent or substitute its instructions. Installing the skill does not install or start Herdr. The binary's `herdr --skill` prints the release-matched instructions; use it to check the installed skill against the running release and follow the binary's current help for command syntax. If the instructions are incompatible or required capabilities are missing, stop before ticket changes, or use the shared Blocked Gate if the capability is lost after start.

## Dispatch through Herdr

1. Run the shared intake, risk and capability preflight, including agent kinds, independent reviewers, fresh context, access, attributable writes and Git authorization. Use `herdr --help` and the relevant command group help as directed by the Herdr skill. Record the selected agent kinds and the run's pane/agent identities in the run brief. Choose a supported kind with the necessary capabilities; honor any user-specified kind. Do not assume Herdr enforces filesystem permissions or reviewer isolation.
2. For each assignment, create the shared workflow's dispatch file with a unique key, named assignee, exact input versions, allowed writes, checks and outcome path. Start a named agent in an available sibling pane in the current tab and working directory, using Herdr's pane split and agent start commands. Parse the returned pane ID; preserve focus with `--no-focus`. Do not create a separate workspace, tab, worktree or working directory unless the user requests it. Do not reuse an agent with prior review history for fresh Reviewer B; start a fresh agent context for every B review round.
3. Prompt the named agent through `herdr agent prompt` to read its dispatch file and follow it. The dispatch and original outcome are the inter-agent handoff; request that the worker write the specified outcome and reply only with its path and status. Launch independent seats separately with distinct names and non-overlapping writable paths. Never send one reviewer's verdict to the other.
4. Wait using Herdr's agent lifecycle commands; read agent state and output when needed. A settled `idle` or `done` state is not proof of completion or approval. Inspect the actual assigned outcome, writer, scoped changes, bindings and evidence under the shared contract before advancing. A blocked dialog requires inspection and user input where required. On timeout, stalled submission, startup failure or unknown state, inspect the agent and pane before deciding whether recovery or a new dispatch is safe: a timeout does not prove a prompt was not delivered. Never blindly resubmit. Apply the shared retry and Blocked Gate rules.
5. Track which panes and agents this run created. Never close, interrupt or modify unrelated panes, agents, tabs, workspaces or sessions. Preserve user focus. Follow Herdr's safety rules and the shared workflow's authorization and ownership boundaries throughout.
