// Claude Code's tools onto the core's vocabulary (ADR-028, ADR-029): names, inputs and the read result the
// access audit counts. A tool with no core name stays unmapped, and the core's write guard refuses it.
import type { ToolCallEvent, ToolResultEvent } from '../core';

type Input = Record<string, any>;

const same = (input: Input) => input;
// Claude Code names a file `file_path` (`notebook_path` for notebooks); the core names it `path`.
const renamed = (key: string) => (input: Input) => {
  const { [key]: value, ...rest } = input;
  return value === undefined ? rest : { ...rest, path: value };
};
// A native ask of one question carries the factory's form as that question, verbatim (ADR-027).
const ask = (input: Input) => {
  const questions = input.questions;
  return Array.isArray(questions) && questions.length === 1 && typeof questions[0]?.question === 'string'
    ? { ...input, html: questions[0].question } : input;
};

// Each Claude Code built-in a lane may use: its core name and its input.
export const builtins: Record<string, [string, (input: Input) => Input]> = {
  Read: ['read', renamed('file_path')],
  Write: ['write', renamed('file_path')],
  Edit: ['edit', renamed('file_path')],
  MultiEdit: ['edit', renamed('file_path')],
  NotebookEdit: ['edit', renamed('notebook_path')],
  Bash: ['bash', same],
  Glob: ['glob', same],
  Grep: ['grep', same],
  AskUserQuestion: ['ask', ask],
  TodoWrite: ['todo', same],
  Agent: ['task', same],
  Task: ['task', same],
  WebSearch: ['web_search', same],
  WebFetch: ['fetch', same],
  ToolSearch: ['tool_search', same],
  Skill: ['skill', same],
};

// A Claude Code tool call as the core's. The lane's own MCP tools arrive as `mcp__<server>__<name>`.
export function toolCall(name: string, input: Input | undefined, server: string): ToolCallEvent {
  const prefix = `mcp__${server}__`;
  const given = input && typeof input === 'object' ? input : {};
  if (name.startsWith(prefix)) return { toolName: name.slice(prefix.length), input: given };
  const builtin = Object.hasOwn(builtins, name) ? builtins[name] : undefined;
  return builtin ? { toolName: builtin[0], input: builtin[1](given) } : { toolName: name, input: given, unmapped: true };
}

// A Claude Code tool response as the core's tool result. Only a read's file is detailed: its path and the
// text Claude Code returned, which the access audit counts as delivered.
export function toolResult(name: string, input: Input | undefined, response: unknown, server: string): ToolResultEvent {
  const { toolName } = toolCall(name, input, server);
  if (toolName === 'read' && Object.hasOwn(builtins, name)) {
    const file = (response as { file?: { filePath?: unknown; content?: unknown } } | undefined)?.file;
    const text = typeof file?.content === 'string' ? file.content : undefined;
    return {
      toolName, isError: false,
      content: text === undefined ? [] : [{ type: 'text', text }],
      details: { resolvedPath: typeof file?.filePath === 'string' ? file.filePath : undefined,
        ...(text === undefined ? {} : { displayContent: { text } }) },
    };
  }
  return { toolName, isError: false, content: typeof response === 'string' ? [{ type: 'text', text: response }] : [] };
}
