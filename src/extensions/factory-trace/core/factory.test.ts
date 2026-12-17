// The core on a neutral host, with no harness registration: what a second registration (EP-052) can rely on.
import { afterEach, expect, test } from 'bun:test';
import { mkdtempSync, realpathSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { z } from 'zod';
import { context, trace } from '@opentelemetry/api';
import { installFactory, type HookContext, type HookEvent, type HookEvents, type Host, type ToolDefinition } from '.';
import { installWriteGuard } from './write-guard';
import { installCustomerChannel, installOwnerBinding } from './session';

const saved = { ...process.env };
afterEach(() => { context.disable(); trace.disable(); process.env = { ...saved }; });

// A host that only records: the shape an MCP server or a hook process fills in.
function neutralHost() {
  const tools = new Map<string, ToolDefinition>();
  const hooks: [HookEvent, Function][] = [];
  const host: Host = {
    zod: z,
    registerTool: tool => { tools.set(tool.name, tool); },
    on: (event, handler) => { hooks.push([event, handler]); },
    activeTools: () => [...tools.keys()],
    appendEntry: () => {},
  };
  const fire = <E extends HookEvent>(event: E, payload: Parameters<HookEvents[E]>[0], ctx: Partial<HookContext>) =>
    hooks.filter(([name]) => name === event).map(([, handler]) => handler(payload, ctx));
  return { host, tools, hooks, fire };
}

function factoryEnv(component: string) {
  for (const key of Object.keys(process.env)) {
    if (key.startsWith('SOFTWARE_FACTORY_') || key.startsWith('HERDR_')) delete process.env[key];
  }
  process.env.SOFTWARE_FACTORY_COMPONENT = component;
}

test('the factory orchestrator installs its tools and neutral hooks on any host', () => {
  factoryEnv('factory_orchestrator');
  const { host, tools, hooks } = neutralHost();
  installFactory(host);
  expect([...tools.keys()].sort()).toEqual(['factory_bind_delivery', 'factory_resume_ticket', 'factory_telemetry',
    'herdr_review_continue', 'herdr_spawn', 'herdr_ticket_spawn']);
  const neutral: HookEvent[] = ['beforeToolCall', 'afterToolResult', 'sessionStart', 'userInput', 'beforeAgentStart',
    'agentStart', 'agentEnd', 'sessionSwitch', 'sessionBranch', 'sessionTree', 'sessionClear', 'sessionShutdown'];
  expect(hooks.length).toBeGreaterThan(0);
  for (const [event] of hooks) expect(neutral).toContain(event);
  for (const tool of tools.values()) {
    expect(tool.description.length).toBeGreaterThan(0);
    expect(typeof tool.parameters.safeParse).toBe('function');
  }
});

test('a tool executes from its parameters and a neutral tool context', async () => {
  factoryEnv('factory_orchestrator');
  const { host, tools } = neutralHost();
  installFactory(host);
  const telemetry = tools.get('factory_telemetry')!;
  expect(telemetry.parameters.safeParse({ kind: 'review_pair', record: '{}' }).success).toBe(true);
  expect(telemetry.parameters.safeParse({ kind: 'invented', record: '{}' }).success).toBe(false);
  await expect(Promise.resolve().then(() => telemetry.execute({ kind: 'review_pair', record: '{}' }, { cwd: '/' })))
    .rejects.toThrow('Factory run and ticket are required');
});

test('the write guard allows or denies a neutral tool call with a reason', () => {
  const cwd = realpathSync(mkdtempSync(join(tmpdir(), 'core guard ')));
  try {
    const { host, fire } = neutralHost();
    installWriteGuard(host, 'worker');
    const ctx = { cwd };
    const [denied] = fire('beforeToolCall', { toolName: 'write', input: { path: join(cwd, '.software-factory/x') } }, ctx);
    expect(denied).toEqual({ action: 'deny', reason: expect.stringContaining('Protected factory state') });
    expect(fire('beforeToolCall', { toolName: 'write', input: { path: join(cwd, 'notes.md') } }, ctx)).toEqual([undefined]);
    expect(fire('beforeToolCall', { toolName: 'bash', input: { command: 'true' } }, ctx)).toEqual([undefined]);
  } finally {
    rmSync(cwd, { recursive: true, force: true });
  }
});

test('session hooks read only the neutral context', async () => {
  const { host, fire } = neutralHost();
  installOwnerBinding(host);
  installCustomerChannel(host, 'message');
  const session = { id: () => 'session-1', file: () => '/sessions/1.jsonl', branch: () => [] };
  fire('sessionStart', {}, { agentKind: 'main', session });
  expect(process.env.SOFTWARE_FACTORY_OWNER_SESSION_ID).toBe('session-1');
  expect(process.env.SOFTWARE_FACTORY_OWNER_SESSION).toBe('/sessions/1.jsonl');
  const [, asked] = fire('beforeToolCall', { toolName: 'ask', input: {} }, { agentKind: 'main', session, cwd: '/' });
  expect(await asked).toEqual({ action: 'deny', reason: expect.stringContaining('Message-only customer') });
  const [, read] = fire('beforeToolCall', { toolName: 'read', input: {} }, { agentKind: 'main', session, cwd: '/' });
  expect(await read).toBeUndefined();
});
