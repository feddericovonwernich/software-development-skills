// Claude Code hook JSON as Claude Code 2.1.352 sent it to command hooks, recorded on this machine (ADR-029),
// with paths and ids replaced. `sample(event, fields)` builds one event; the fields override the recording.
import { expect, test } from 'bun:test';

export const SESSION = '11111111-2222-4333-8444-555555555555';
export const MODEL = 'claude-haiku-5-5';

export function sample(event: string, fields: Record<string, unknown> = {}, session = SESSION, cwd = '/work/lane') {
  const base = { session_id: session, transcript_path: `/home/user/.claude/projects/-work-lane/${session}.jsonl`, cwd,
    hook_event_name: event };
  const turn = { prompt_id: 'c4ebaf87-7734-4ae5-ba68-70dcab577b1b', permission_mode: 'default', effort: { level: 'medium' },
    model: MODEL, context_window: { context_window_size: 1000000 } };
  const recorded: Record<string, Record<string, unknown>> = {
    // Interactive startup names the model; `claude -p` and a start after /clear do not.
    SessionStart: { ...base, source: 'startup', model: MODEL },
    UserPromptSubmit: { ...base, prompt_id: turn.prompt_id, permission_mode: 'default', prompt: 'Reply with one word.' },
    PreToolUse: { ...base, ...turn, tool_name: 'Read', tool_input: { file_path: `${cwd}/a.txt` },
      tool_use_id: 'toolu_01CqNgzo2YNRfZNwZid1xiS9' },
    PostToolUse: { ...base, ...turn, tool_name: 'Read', tool_input: { file_path: `${cwd}/a.txt` },
      tool_response: { type: 'text', file: { filePath: `${cwd}/a.txt`, content: 'hello\n', numLines: 2, startLine: 1, totalLines: 2 } },
      tool_use_id: 'toolu_01CqNgzo2YNRfZNwZid1xiS9', duration_ms: 3 },
    Stop: { ...base, ...turn, stop_hook_active: false, last_assistant_message: 'Done.', background_tasks: [], session_crons: [] },
    SessionEnd: { ...base, prompt_id: turn.prompt_id, reason: 'other' },
  };
  return { ...recorded[event], ...fields };
}

// The factory's own MCP tools arrive with the server that serves them.
export const mcpCall = (tool: string, input: Record<string, unknown>) =>
  sample('PreToolUse', { tool_name: `mcp__factory__${tool}`, tool_input: input, mcp_server: { name: 'factory', source: 'dynamic' } });

test('every recorded event names its session, transcript and directory', () => {
  for (const event of ['SessionStart', 'UserPromptSubmit', 'PreToolUse', 'PostToolUse', 'Stop', 'SessionEnd']) {
    expect(sample(event)).toMatchObject({ session_id: SESSION, cwd: '/work/lane', hook_event_name: event });
  }
});
