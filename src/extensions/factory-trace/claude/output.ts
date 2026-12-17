// Claude Code's hook outputs (ADR-029): what a hook prints on stdout, with exit status 0. The lane host
// answers with these, and the hook client prints them, or the refusal of its event when the host is gone.
export type Output = Record<string, unknown>;

// The Claude Code events a lane subscribes to.
export const events = ['SessionStart', 'UserPromptSubmit', 'PreToolUse', 'PostToolUse', 'Stop', 'SessionEnd'] as const;
export type ClaudeEvent = typeof events[number];

export const denyTool = (reason: string): Output =>
  ({ hookSpecificOutput: { hookEventName: 'PreToolUse', permissionDecision: 'deny', permissionDecisionReason: reason } });
// Blocks a prompt (UserPromptSubmit), adds the reason to a tool result (PostToolUse) or continues the turn (Stop).
export const block = (reason: string): Output => ({ decision: 'block', reason });
export const message = (text: string): Output => ({ systemMessage: text });

const unreachable = 'The factory lane host is not answering, so this lane cannot check this action. ' +
  'Stop and ask the operator to restart the lane.';

// Fail closed: a tool call is denied and a prompt blocked. A stop is let through, because blocking it would
// only continue a turn whose every tool call is denied; a session start or end cannot be refused.
export function refusal(event: string): Output {
  if (event === 'PreToolUse') return denyTool(unreachable);
  if (event === 'UserPromptSubmit' || event === 'PostToolUse') return block(unreachable);
  return message(unreachable);
}
