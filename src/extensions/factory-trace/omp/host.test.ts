// The OMP registration maps each OMP event, context, tool call and result onto the core's, and back.
import { expect, test } from 'bun:test';
import { z } from 'zod';
import type { HookEvent, ToolContext } from '../core';
import { ompEvents, ompHost } from './host';

function fakeOmp() {
  const handlers: [string, Function][] = [];
  const tools: Record<string, { execute: Function } & Record<string, unknown>> = {};
  const sent: unknown[][] = [];
  const entries: unknown[][] = [];
  const commands: Record<string, { description: string; handler: Function }> = {};
  const pi = {
    zod: z,
    on: (name: string, handler: Function) => { handlers.push([name, handler]); },
    registerTool: (tool: { name: string; execute: Function }) => { tools[tool.name] = tool; },
    getActiveTools: () => ['read', 'factory_telemetry'],
    appendEntry: (...args: unknown[]) => { entries.push(args); },
    sendMessage: (...args: unknown[]) => { sent.push(args); },
    registerCommand: (name: string, command: { description: string; handler: Function }) => { commands[name] = command; },
  };
  return { pi, handlers, tools, sent, entries, commands, host: ompHost(pi as never) };
}

const manager = {
  getSessionId: () => 'session-1', getSessionFile: () => '/s.jsonl',
  getBranch: () => [{ type: 'message', id: 'u1', message: { role: 'user', content: 'hi' } }],
  getEntries: () => [{ type: 'custom', customType: 'pause', data: true }],
};
const ompContext = {
  cwd: '/work', model: { provider: 'p', id: 'm' }, agent: { kind: 'main' }, hasUI: true, mode: 'tui',
  sessionManager: manager, isIdle: () => true, hasPendingMessages: () => false, shutdown: () => 'shut',
  ui: { notify: (message: string, level: string) => `${level}:${message}`, getEditorText: () => 'draft',
    onTerminalInput: (listener: () => undefined) => listener },
};

test('each core event is installed on its OMP event, in order, and handed the core shapes', async () => {
  const { host, handlers } = fakeOmp();
  const seen: [HookEvent, unknown, Record<string, unknown>][] = [];
  const events = Object.keys(ompEvents) as HookEvent[];
  for (const event of events) {
    host.on(event, ((payload: unknown, ctx: any) => {
      seen.push([event, payload, { cwd: ctx.cwd, model: ctx.model, agentKind: ctx.agentKind, interactive: ctx.interactive,
        mode: ctx.mode, id: ctx.session.id(), file: ctx.session.file(), branch: ctx.session.branch(),
        entries: ctx.session.entries?.(), idle: ctx.idle(), pending: ctx.pendingMessages(), shutdown: ctx.shutdown(),
        notify: ctx.ui.notify('n', 'info'), editor: ctx.ui.editorText(), input: ctx.ui.onTerminalInput?.(() => undefined)?.() }]);
    }) as never);
  }
  expect(handlers.map(([name]) => name)).toEqual(['tool_call', 'tool_result', 'session_start', 'input', 'before_agent_start',
    'agent_start', 'agent_end', 'session_switch', 'session_branch', 'session_tree', 'session_clear', 'session_shutdown']);
  const native: Record<string, unknown> = {
    tool_call: { type: 'tool_call', toolCallId: 't1', toolName: 'write', input: { path: '/x' } },
    tool_result: { type: 'tool_result', toolCallId: 't1', toolName: 'read', input: {}, content: [], details: { raw: true }, isError: false },
    input: { text: 'hello', source: 'interactive' },
    before_agent_start: { reason: 'prompt', prompt: 'p' },
    agent_end: { messages: [], willContinue: false },
  };
  for (const [name, handler] of handlers) handler(native[name] ?? {}, ompContext);
  const context = { cwd: '/work', model: { provider: 'p', id: 'm' }, agentKind: 'main', interactive: true, mode: 'tui',
    id: 'session-1', file: '/s.jsonl', branch: manager.getBranch(), entries: manager.getEntries(), idle: true, pending: false,
    shutdown: 'shut', notify: 'info:n', editor: 'draft', input: undefined };
  expect(seen.map(([event]) => event)).toEqual(events);
  for (const [, , ctx] of seen) expect(ctx).toEqual(context);
  expect(seen[0]![1]).toEqual({ toolName: 'write', input: { path: '/x' } });
  expect(seen[1]![1]).toEqual({ toolName: 'read', content: [], details: { raw: true }, isError: false });
  expect(seen[3]![1]).toEqual(native.input);
  expect(seen[4]![1]).toEqual(native.before_agent_start);
  expect(seen[6]![1]).toEqual(native.agent_end);
});

test('core decisions return as OMP results, synchronous or not', async () => {
  const { host, handlers } = fakeOmp();
  host.on('beforeToolCall', () => ({ action: 'deny', reason: 'no' }));
  host.on('beforeToolCall', async () => ({ action: 'deny', reason: 'later' }));
  host.on('beforeToolCall', () => undefined);
  host.on('userInput', () => ({ action: 'handled' }));
  host.on('userInput', () => undefined);
  const call = handlers.filter(([name]) => name === 'tool_call').map(([, handler]) => handler({ toolName: 'x', input: {} }, {}));
  expect(call[0]).toEqual({ block: true, reason: 'no' });
  expect(call[1]).toBeInstanceOf(Promise);
  expect(await call[1]).toEqual({ block: true, reason: 'later' });
  expect(call[2]).toBeUndefined();
  const input = handlers.filter(([name]) => name === 'input').map(([, handler]) => handler({ text: '' }, {}));
  expect(input).toEqual([{ handled: true }, undefined]);
});

test('tools, messages, entries and commands map onto the pi API', async () => {
  const { host, tools, sent, entries, commands } = fakeOmp();
  let received: [unknown, ToolContext] | undefined;
  const parameters = z.object({ value: z.string() });
  host.registerTool({ name: 'factory_example', label: 'Example', description: 'Describe', parameters,
    execute: (params, ctx) => { received = [params, ctx]; return { content: [{ type: 'text', text: ctx.cwd }] }; } });
  const tool = tools.factory_example!;
  expect(Object.keys(tool)).toEqual(['name', 'label', 'description', 'parameters', 'execute']);
  expect(tool.parameters).toBe(parameters);
  const signal = new AbortController().signal;
  expect(await tool.execute('call-1', { value: 'v' }, signal, undefined, ompContext)).toEqual({ content: [{ type: 'text', text: '/work' }] });
  expect(received![0]).toEqual({ value: 'v' });
  expect(received![1].signal).toBe(signal);
  expect(received![1].session!.id()).toBe('session-1');
  tool.execute('call-2', { value: 'v' }, undefined, undefined, { cwd: '/elsewhere' });
  expect(received![1].session).toBeUndefined();

  expect(host.activeTools()).toEqual(['read', 'factory_telemetry']);
  host.appendEntry('pause', true);
  expect(entries).toEqual([['pause', true]]);
  host.wake!('wake', 'continue');
  expect(sent).toEqual([[{ customType: 'wake', display: true, content: 'continue' }, { triggerTurn: true }]]);
  let notified: unknown;
  host.registerCommand!('factory-example', { description: 'd', handler: (args, ctx) => { notified = [args, ctx.ui.editorText()]; } });
  expect(commands['factory-example']!.description).toBe('d');
  commands['factory-example']!.handler('pause', ompContext);
  expect(notified).toEqual(['pause', 'draft']);
  expect(host.zod).toBe(z);
});

test('optional OMP capabilities stay absent when OMP lacks them', () => {
  const handlers: Function[] = [];
  const host = ompHost({ on: (_: string, handler: Function) => handlers.push(handler) } as never);
  expect(host.wake).toBeUndefined();
  expect(host.registerCommand).toBeUndefined();
  let ctx: any;
  host.on('sessionStart', (_event, context) => { ctx = context; });
  handlers[0]!({}, { ...ompContext, ui: { notify: () => {}, getEditorText: () => '' },
    sessionManager: { ...manager, getEntries: undefined } });
  expect(ctx.ui.onTerminalInput).toBeUndefined();
  expect(ctx.session.entries).toBeUndefined();
});
