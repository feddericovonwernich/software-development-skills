// Claude Code onto the core's host (ADR-029). One lane host per Claude Code session holds the core in memory;
// each hook event arrives here as Claude Code's hook JSON and leaves as Claude Code's hook output. Nothing
// here decides: events, contexts and results are mapped, and the lane's session is what the last hook named.
import { renameSync, writeFileSync } from 'node:fs';
import { z } from 'zod';
import type { HookContext, HookEvent, HookEvents, Host, Level, Session, ToolContext, ToolDefinition } from '../core';
import { block, denyTool, message, type Output } from './output';
import { toolCall, toolResult } from './tools';
import { branch } from './transcript';

export type HookInput = Record<string, any>;
export type LaneOptions = {
  // The lane's MCP server name, as its MCP configuration registers it.
  server: string;
  // Where the lane's session receipt is written at each session start.
  receipt: string;
  // Consecutive Stop blocks Claude Code honours before it lets the agent stop.
  stopBlocks: number;
  // The only core tools this lane exposes, when it is restricted (a fresh reviewer); otherwise every tool.
  tools?: string[];
  // How a wake reaches the lane after its Stop hook has answered: through its idle Herdr pane (ADR-030).
  wake?: 'pane';
};

type Handler = (event: unknown, ctx: HookContext) => unknown;
// SessionEnd reasons onto the core's events: /clear and /resume leave the lane process running on another session.
const endings: Record<string, HookEvent> = { clear: 'sessionClear', resume: 'sessionSwitch' };

export function claudeLane(options: LaneOptions) {
  const tools = new Map<string, ToolDefinition>();
  const handlers: [HookEvent, Handler][] = [];
  let current: { id: string; file?: string } | undefined;
  // The lane's working directory is where its first session started, for the life of the lane, as OMP's session
  // cwd is. A hook's cwd follows the shell's `cd`, so it never moves the factory root (ADR-029).
  let home: string | undefined;
  const cwd = () => home ?? process.cwd();
  let model: string | undefined;
  let started = false, ended = false, idle = true, blocks = 0;
  let stop: string[] | undefined;

  const session = (): Session | undefined => current && {
    id: () => current!.id,
    file: () => current!.file,
    branch: () => branch(current!.file),
  };

  function observe(input: HookInput) {
    if (typeof input.session_id === 'string' && input.session_id) {
      current = { id: input.session_id, file: typeof input.transcript_path === 'string' ? input.transcript_path : undefined };
      if (home === undefined && typeof input.cwd === 'string' && input.cwd) home = input.cwd;
    }
    if (typeof input.model === 'string' && input.model) model = input.model;
  }

  // The context of one hook: what it notifies is shown with that hook's output.
  function hookContext(input: HookInput, notes: string[]): HookContext {
    return {
      get cwd() { return cwd(); },
      get model() { return model ? { provider: 'anthropic', id: model } : undefined; },
      get agentKind() { return typeof input.agent_id === 'string' ? String(input.agent_type ?? 'subagent') : 'main'; },
      interactive: false,
      mode: undefined,
      get session() { return session() ?? { id: () => '', file: () => undefined, branch: () => [] }; },
      ui: {
        notify: (text: string, level: Level) => { notes.push(level === 'info' ? text : `${level}: ${text}`); },
        editorText: () => '',
      },
      idle: () => idle,
      pendingMessages: () => false,
      shutdown: () => { throw new Error('A Claude Code lane cannot be shut down by its host'); },
    };
  }

  // Run one core event's handlers in order. A tool call stops at the first denial, and a failing handler
  // denies it; an input stops when handled; elsewhere a failure is shown and the next handler runs.
  async function run<E extends HookEvent>(event: E, payload: Parameters<HookEvents[E]>[0], ctx: HookContext, notes: string[]) {
    for (const [name, handler] of handlers) {
      if (name !== event) continue;
      let result: any;
      try { result = await handler(payload, ctx); }
      catch (error) {
        const text = error instanceof Error ? error.message : String(error);
        if (event === 'beforeToolCall') return { action: 'deny', reason: `Factory hook failed: ${text}` };
        notes.push(`Factory hook failed: ${text}`);
        continue;
      }
      if (result && (event === 'beforeToolCall' || event === 'userInput')) return result;
    }
    return undefined;
  }

  function receipt(input: HookInput) {
    const record = { harness: 'claude', source: input.source, session_id: input.session_id,
      transcript_path: input.transcript_path, cwd: input.cwd };
    const partial = `${options.receipt}.${process.pid}.tmp`;
    writeFileSync(partial, `${JSON.stringify(record)}\n`, { mode: 0o600 });
    renameSync(partial, options.receipt);
  }

  // Claude Code has no hook for /rewind: it keeps the session and transcript and forks the conversation, which the
  // transcript shows once the next message is written. A prompt the lane saw on the branch that is no longer on it is
  // a rewind, which the core sees as OMP's session tree navigation (ADR-029). Only prompts count: a rewind always goes
  // back past one, while parallel tool calls and their results hang from different calls of one reply, so each may leave
  // the branch as the next is written. Compaction restarts the chain and is no rewind: its session start takes a new
  // baseline.
  let tip: Set<string> | undefined;
  function forked(): boolean {
    const ids = new Set(branch(current?.file).filter(entry => entry.message?.role === 'user').map(entry => entry.id)
      .filter((id): id is string => !!id));
    const lost = !!tip && [...tip].some(id => !ids.has(id));
    tip = ids;
    return lost;
  }

  const shown = (notes: string[], output: Output = {}) => notes.length ? { ...output, ...message(notes.join('\n')) } : output;

  // One Claude Code hook event, answered with Claude Code's hook output.
  async function handle(event: string, input: HookInput): Promise<Output> {
    // A hook of another session than the one this lane started, with no end in between, is a switch.
    const switched = started && !ended && !!current && typeof input.session_id === 'string' && input.session_id !== current.id;
    observe(input);
    const notes: string[] = [];
    const ctx = hookContext(input, notes);
    if (switched) { tip = undefined; await run('sessionSwitch', {}, ctx, notes); }
    if (event === 'SessionStart') { tip = undefined; forked(); }
    else if (started && !ended && event !== 'SessionEnd' && forked()) await run('sessionTree', {}, ctx, notes);
    switch (event) {
      case 'SessionStart': {
        receipt(input);
        // Compaction keeps the session; the core sees no new start.
        if (input.source === 'compact') return {};
        started = true;
        ended = false;
        idle = true;
        await run('sessionStart', {}, ctx, notes);
        return shown(notes);
      }
      case 'PreToolUse': {
        if (!started) return denyTool('The factory lane did not see this session start. Restart the lane.');
        const decision = await run('beforeToolCall', toolCall(String(input.tool_name), input.tool_input, options.server), ctx, notes);
        return decision ? shown(notes, denyTool(decision.reason)) : shown(notes);
      }
      case 'PostToolUse': {
        if (!started) return block('The factory lane did not see this session start. Restart the lane.');
        await run('afterToolResult', toolResult(String(input.tool_name), input.tool_input, input.tool_response, options.server), ctx, notes);
        return shown(notes);
      }
      case 'UserPromptSubmit': {
        if (!started) return block('The factory lane did not see this session start. Restart the lane.');
        const prompt = typeof input.prompt === 'string' ? input.prompt : '';
        // As on OMP, the input arrives while the lane is still idle: a contextual reviewer accepts only a prompt
        // that reaches it settled. The turn starts once the input is accepted.
        if (await run('userInput', { text: prompt, source: 'interactive', images: [] }, ctx, notes)) {
          return block(notes.join('\n') || 'The factory did not accept this prompt.');
        }
        idle = false;
        await run('beforeAgentStart', { reason: 'prompt', prompt, images: [] }, ctx, notes);
        await run('agentStart', {}, ctx, notes);
        return shown(notes);
      }
      case 'Stop': {
        if (!started) return {};
        idle = true;
        if (input.stop_hook_active !== true) blocks = 0;
        // Claude Code stops only after a reply without tool calls; that is the turn's last message.
        const last = { role: 'assistant', stopReason: 'stop', content: [{ type: 'text' }] };
        const background = Array.isArray(input.background_tasks) && input.background_tasks.length > 0;
        const wakes: string[] = [];
        stop = blocks < options.stopBlocks ? wakes : undefined;
        try { await run('agentEnd', { messages: [last], willContinue: false, awaitingAsyncWork: background }, ctx, notes); }
        finally { stop = undefined; }
        if (!wakes.length) return shown(notes);
        blocks += 1;
        idle = false;
        return shown(notes, block(wakes.join('\n\n')));
      }
      case 'SessionEnd': {
        // A session the host already ended (see close) ends once.
        if (ended) return {};
        idle = true;
        ended = true;
        await run(endings[String(input.reason)] ?? 'sessionShutdown', {}, ctx, notes);
        return shown(notes);
      }
      default:
        return {};
    }
  }

  // What a tool call through the MCP server observes: the lane's session as its hooks last named it.
  const toolContext = (signal?: AbortSignal): ToolContext => ({
    get cwd() { return cwd(); },
    signal,
    get session() { return session(); },
  });

  const host: Host = {
    zod: z,
    // A restricted lane registers only its exposed tools, so activeTools() and tools/list show exactly those.
    registerTool: tool => { if (!options.tools || options.tools.includes(tool.name)) tools.set(tool.name, tool as ToolDefinition); },
    on: (event, handler) => { handlers.push([event, handler as Handler]); },
    activeTools: () => [...tools.keys()],
    appendEntry: () => { throw new Error('A Claude Code transcript takes no custom entries'); },
    paneWake: options.wake === 'pane',
    // A wake continues the turn a Stop hook is answering; there is none to continue at any other time.
    get wake() {
      const open = stop;
      return open ? (_type: string, content: string) => { open.push(content); } : undefined;
    },
  };

  // The host is going away: Claude Code closed its input or is ending its process, and may do so before the
  // session's SessionEnd hook reaches it. A session it saw start and not end is ended as SessionEnd would, so the
  // core closes what it holds open, its spans among them, while the host still runs.
  async function close() {
    if (started && !ended && current) {
      await handle('SessionEnd', { session_id: current.id, transcript_path: current.file, cwd: cwd(), reason: 'other' });
    }
  }

  return { host, tools, handle, toolContext, close };
}
