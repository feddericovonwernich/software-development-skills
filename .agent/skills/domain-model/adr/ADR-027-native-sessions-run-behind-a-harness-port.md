# ADR-027: Native sessions run behind a harness port

## Status

Accepted

## Date

2026-12-17

## Context

Issue #130 lets a lane run on Claude Code as well as OMP, mixed within one run (one reviewer on each harness, for example). EP-050 is its first step: the Python CLI must identify, locate and read native sessions of either harness, with no behaviour change on OMP.

Before this change the runtime adapters knew only OMP:
- `runtime/_omp.py` read OMP transcript headers and entries;
- `runtime/_herdr.py` accepted only a Herdr `agent_session` with `source == 'herdr:omp'` and `agent == 'omp'`, matched the foreground process `omp`, and parsed OMP's pending-transcript names;
- `delivery/ticket/model/transfer.py` (`owner_approval`) parsed OMP's `ask` tool call and `toolResult` directly, so the model knew a harness's transcript format;
- the upgrade rule asked for "a matching OMP transcript".

What Claude Code and Herdr do, observed on this machine (Claude Code 2.1.352):
- Herdr reports `"agent": "claude"` for a Claude Code pane, but no `agent_session`: the Herdr Claude integration is not installed, and the factory must not require it.
- `herdr pane process-info` lists Claude Code **and its MCP servers** (`uv`, `python3`) as foreground processes. Claude Code is the group leader (`pid == foreground_process_group_id`) with `name == 'claude'`.
- A transcript lives at `~/.claude/projects/<slug>/<session-id>.jsonl` (`$CLAUDE_CONFIG_DIR/projects` when set). The slug replaces every character but ASCII letters and digits with `-`, not only `/` and `.`: a session started in `…/slug.test_dir+x` was written to `-…-slug-test-dir-x`. The slug is of the launch directory; entries later carry other `cwd`s after a `cd`.
- `claude --session-id <uuid>` names the session, and the transcript's entries all carry that `sessionId`. The file has no header line: it starts with bookkeeping entries (`session-owner`, `mode`, `file-history-snapshot`, the last without a `sessionId`), then conversational entries with `cwd`, `uuid`, `timestamp` and `message: {role, content}`.
- Claude Code's native ask is the `AskUserQuestion` tool: an assistant `tool_use` with `input.questions`, answered by a user entry holding a `tool_result` and a structured `toolUseResult: {questions, answers: {question: label}}`.

## Options

### Where the harness lives
- **A: A harness port in the runtime layer.** One adapter per harness behind the runtime API (`runtime/__init__.py`) answers the harness's questions: the session header and identity, transcript entries as the approval decision reads them, the Herdr reference it accepts, and the foreground process that corroborates it. `_herdr.py` asks the adapter of the references' harness.
  - Pros: the model and the commands stay harness-neutral; adapters observe and decide nothing, as the architecture requires; OMP's code moves into its adapter unchanged.
  - Cons: Herdr location now dispatches on the harness, and the Claude adapter reads the process table where OMP reads a Herdr reference.
- **B: Harness branches where each question is asked** (`_herdr.py`, `_approval.py`, the model).
  - Pros: fewer modules.
  - Cons: the transcript format would stay in the model, and every later harness question (resume, launch arguments) would add a branch in another place.

### The session reference in records
- **A: Every record stores `{harness, kind, value}` per reference, and new OMP records too.**
  - Pros: one shape.
  - Cons: records name a session by its id **and** its path at once (`<dispatch>.launch.host.json`, upgrade reservations and receipts, the contextual host), and digests bind their bytes (`host_sha256`, the upgrade chain, `hostDigest`). New OMP records would differ from what the same release would otherwise write, and every reader would still need the legacy shape.
- **B: Records keep naming a session by its references, `{id?, path?}`, plus `harness` when it is not OMP.** A mapping without `harness` is an OMP session, as every record before the port is. In memory, a single reference is `Reference(harness, kind, value)`.
  - Pros: OMP records stay byte-identical, so history replays unchanged and new OMP records are what the previous release wrote (ADR-006); a Claude record is unambiguous.
  - Cons: the harness is implicit for OMP; a reader must use `runtime.harness(refs)`, never `refs['harness']`.

### The identity of a Claude Code session
- **A: Require Herdr's Claude integration.**
  - Cons: the factory must not require users to install it, and it is not installed here.
- **B: The launch names the session, and the foreground process corroborates it.** The launcher (EP-053) runs `claude --session-id <uuid>`; the lane's `SessionStart` hook (EP-052) confirms it with a factory receipt. A Herdr `agent_session` from `herdr:claude` with agent `claude` corroborates it when one is present.
  - Pros: works with any Herdr; the identity is assigned before the session starts.
  - Cons: locating a Claude session reads each Claude pane's process information.

### What counts as the owner's approval on Claude Code
- **A: A typed user message** (`type: 'user'`, `message.role == 'user'`, not meta, not sidechain).
  - Cons: the OMP path trusts only the native ask call and its matching result. A chat message is exactly what it refuses: anyone or anything that can type into the pane, or a pasted response, would pass.
- **B: The native ask and its answer: `AskUserQuestion` with the form as its one question, and the `tool_result` whose `toolUseResult.answers` maps that question to the approving label.** Meta entries and sidechains (subagents) are ignored; typed messages carry nothing.
  - Pros: mirrors OMP, where the decision is a native tool call and its result written by the harness.
  - Cons: the form, HTML today, is the question text verbatim.

## Decision

The harness port (A), records naming references with `harness` only when it is not OMP (B), Claude identity from the launch (B), and the native ask as the approval (B).

- **Runtime.** `runtime/_harness.py` holds the port: `Reference`, `HARNESSES` (`omp`, `claude`), `harness(refs)` (absent → `omp`, unknown → None, which every caller treats as unknown or refused), `reference(agent)`, `session_matches`, `session_header`, `transcript`, `transcript_harness`, `approval_entries` and `launched(environ)`. `runtime/_omp.py` and `runtime/_claude.py` are the adapters; each answers `session_header`, `identified(row, ref)`, `corroborate(pane, row, ref, refs, process_info)`, `transcript(ref, cwd)` and `approval_entry(entry)`. `_herdr.locate` asks the adapter of the references' harness. A locate without references (a pane-only owner) counts only an OMP session, as before.
- **OMP.** Its adapter is the previous code: the header after an optional title line, `herdr:omp`, the pending transcript `…_<id>.jsonl` corroborated by exactly one foreground `omp` with `--session-id=<id>`.
- **Claude Code.** The header is `{type: 'session', id: sessionId, cwd}` from the first entry with a `cwd`; entries before it must name no other session. A pane is the session when Herdr detects `agent: claude` and the foreground group leader is `claude`, in the pane's cwd, launched with exactly one `--session-id <id>` or `--resume <id>` naming it and no `--fork-session`. A leader with another name is uncertain (`unknown`). The transcript of an id is derived from the launch directory; a slug over 200 characters, which Claude Code shortens with a hash, is not derived, and the session's transcript is then missing (a safe stop).
- **Approvals.** The adapter normalizes entries to what the model reads: `None` for a line that is not an entry, otherwise `{asks: [(call, form)], results: [{call, ok, answers: [(question, label)], confirmed: {question}}]}`. `owner_approval` is harness-neutral and keeps its rules and refusal codes: one ask of this exact form, one result for its call, one answer to the form's question (named by the form's field on OMP, by the form itself on Claude Code), with the approving label, confirmed. OMP confirms with its `User answers: {"<field>": "approve"}` text, Claude Code with its structured `toolUseResult`.
- **Records and commands.**
  - The scheduling owner pin gains `harness` when the launcher sets `SOFTWARE_FACTORY_HARNESS` to another harness than OMP; an OMP owner's pin is unchanged. `cli/_approval.session` finds a Claude owner's transcript from its pinned session id and the planning root.
  - A launch host (`<dispatch>.launch.host.json`) and a contextual host (`<series>.host.json`) are read with their `harness` when present; a contextual route whose launch names another harness than its host is refused.
  - Upgrade reservations and receipts carry the session mapping they always did, so a Claude session's `harness` travels with it. `factory upgrade attach` and `factory runtime locate` take `--harness`; attaching a session on another harness than the reserved one is refused.
  - Approval requests (`retry-requests`, `review-decisions`, `execution-requests`) keep their shape; the transcript path they bind lies in its harness's own store, which tells its adapter (`transcript_harness`).
- **Wording.** The upgrade rule asks for "the original session's transcript on its harness" ("Missing or conflicting original session transcript on its harness"); the owner session refusal says "native session". Refusal codes are unchanged.
- **Noise.** `_progress.py` treats `.claude` as factory noise, like `.omp`, for the lane skill install EP-053 adds.

## Consequences

- Positive: OMP behaviour is unchanged for every record and transcript OMP writes. The unchanged suites that cover it: `tests/cli/test_runtime.py` (locate, pending transcripts, dual references, VF-061 to VF-080), `tests/delivery/test_reset.py`, `test_legacy.py` and `test_review_approval.py` (owner approvals end to end), `test_continuity.py`, `test_schedule.py`, `tests/verify/test_*_fixture.py` (upgrades and contextual review recovery over historical records). Only the model's own approval test changed, to feed normalized entries; `tests/runtime/test_omp_sessions.py` reads the OMP shapes through the adapter.
- Positive: a Claude Code session is located, its transcript read and its owner's approval verified with no Herdr integration (`tests/runtime/test_claude_sessions.py`).
- Negative: an OMP transcript malformed in ways OMP never writes (a non-list `answers`, non-text content) is now refused where it used to raise.
- Negative: a worker's changes under a checkout's own `.claude/` no longer count as product progress, on either harness.
- Limit: the CLI's approval form is HTML, and on Claude Code it must be asked verbatim as the one `AskUserQuestion` question. EP-052/EP-053 decide how the coordinator presents it; another presentation needs the CLI to return the question it will match.
- Limit: Claude Code's slug and transcript layout are observed behaviour, not a published contract; a change there makes a Claude session's transcript missing, a safe stop.
- Follow-up: the launcher sets `SOFTWARE_FACTORY_HARNESS` and `--session-id`, and the native tools write `harness` into launch and contextual host records for Claude lanes (EP-052, EP-053). `recovery.SECRET_NAMES` still lists `.omp` but not `.claude`; whether preservation copies a lane's `.claude/` is EP-053's decision.
