// OMP onto the core's host (ADR-028): event names, event and context shapes, tool signatures and hook
// results, mapped one to one. Nothing here decides; every read is forwarded when the core makes it.
import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import type { HookContext, HookEvent, HookEvents, Host, Session, ToolContext, ToolDefinition } from '../core';

type Native = any;

// Each core event and the OMP event it is installed on.
export const ompEvents = {
  beforeToolCall: 'tool_call',
  afterToolResult: 'tool_result',
  sessionStart: 'session_start',
  userInput: 'input',
  beforeAgentStart: 'before_agent_start',
  agentStart: 'agent_start',
  agentEnd: 'agent_end',
  sessionSwitch: 'session_switch',
  sessionBranch: 'session_branch',
  sessionTree: 'session_tree',
  sessionClear: 'session_clear',
  sessionShutdown: 'session_shutdown',
} as const satisfies Record<HookEvent, string>;

// OMP's event object as the core's event. OMP's input, agent and session events already have the core's shape.
const events: { [E in HookEvent]?: (event: Native) => Parameters<HookEvents[E]>[0] } = {
  beforeToolCall: event => event && { toolName: event.toolName, input: event.input },
  afterToolResult: event => event && { toolName: event.toolName, content: event.content, details: event.details, isError: event.isError },
};

// The core's hook result as OMP's.
const results: { [E in HookEvent]?: (result: Native) => unknown } = {
  beforeToolCall: result => result && { block: true, reason: result.reason },
  userInput: result => result && { handled: true },
};

// The session manager OMP passes, as it is when the core reads ctx.session.
function session(manager: Native): Session {
  return {
    id: () => manager.getSessionId(),
    file: () => manager.getSessionFile(),
    branch: () => manager.getBranch(),
    get entries() { return manager.getEntries ? () => manager.getEntries() : undefined; },
  };
}

export function hookContext(ctx: Native): HookContext {
  return {
    get cwd() { return ctx.cwd; },
    get model() { return ctx.model; },
    get agentKind() { return ctx.agent.kind; },
    get interactive() { return ctx.hasUI; },
    get mode() { return ctx.mode; },
    get session() { return session(ctx.sessionManager); },
    get ui() {
      const ui = ctx.ui;
      return {
        notify: (message, level) => ui.notify(message, level),
        get onTerminalInput() { return ui.onTerminalInput ? (listener: () => undefined) => ui.onTerminalInput(listener) : undefined; },
        editorText: () => ui.getEditorText(),
      };
    },
    idle: () => ctx.isIdle(),
    pendingMessages: () => ctx.hasPendingMessages(),
    shutdown: () => ctx.shutdown(),
  };
}

function toolContext(ctx: Native, signal: AbortSignal | undefined): ToolContext {
  return {
    get cwd() { return ctx.cwd; },
    signal,
    get session() { const manager = ctx.sessionManager; return manager && session(manager); },
  };
}

// A result as OMP's, keeping a synchronous result synchronous.
function mapped(result: unknown, map: ((result: Native) => unknown) | undefined) {
  if (!map) return result;
  return result instanceof Promise ? result.then(map) : map(result);
}

export function ompHost(pi: ExtensionAPI): Host {
  const api = pi as Native;
  return {
    get zod() { return api.zod; },
    registerTool<Params>(tool: ToolDefinition<Params>) {
      api.registerTool({
        name: tool.name, label: tool.label, description: tool.description, parameters: tool.parameters,
        execute: (_toolCallId: string, params: Params, signal: AbortSignal | undefined, _update: unknown, ctx: Native) =>
          tool.execute(params, toolContext(ctx, signal)),
      });
    },
    on<E extends HookEvent>(event: E, handler: HookEvents[E]) {
      const toEvent = events[event] as ((event: Native) => unknown) | undefined;
      const hook = handler as (event: unknown, ctx: HookContext) => unknown;
      api.on(ompEvents[event], (native: Native, ctx: Native) =>
        mapped(hook(toEvent ? toEvent(native) : native, hookContext(ctx)), results[event]));
    },
    activeTools: () => api.getActiveTools(),
    appendEntry: (type, data) => api.appendEntry(type, data),
    get wake() {
      return typeof api.sendMessage === 'function'
        ? (type: string, content: string) => api.sendMessage({ customType: type, display: true, content }, { triggerTurn: true })
        : undefined;
    },
    get registerCommand() {
      return api.registerCommand
        ? (name: string, command: { description: string; handler(args: string, ctx: HookContext): unknown }) =>
          api.registerCommand(name, { description: command.description,
            handler: (args: string, ctx: Native) => command.handler(args, hookContext(ctx)) })
        : undefined;
    },
  };
}
