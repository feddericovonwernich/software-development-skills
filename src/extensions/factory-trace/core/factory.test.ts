// The core on a neutral host, with no harness registration: what a second registration (EP-052) can rely on.
import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { mkdtempSync, realpathSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { z } from 'zod';
import { context, trace } from '@opentelemetry/api';
import { installFactory, type HookContext, type HookEvent, type HookEvents, type Host, type ToolDefinition } from '.';
import { installWriteGuard } from './write-guard';
import { installCustomerChannel, installOwnerBinding, installStartupCheck } from './session';

const saved = { ...process.env };
afterEach(() => { mock.restore(); context.disable(); trace.disable(); process.env = { ...saved }; });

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
  const { host, tools, hooks, fire } = neutralHost();
  installFactory(host);
  expect([...tools.keys()].sort()).toEqual(['factory_bind_delivery', 'factory_resume_ticket', 'factory_telemetry',
    'herdr_review_continue', 'herdr_spawn', 'herdr_ticket_spawn']);
  const neutral: HookEvent[] = ['beforeToolCall', 'afterToolResult', 'sessionStart', 'userInput', 'beforeAgentStart',
    'agentStart', 'agentEnd', 'sessionSwitch', 'sessionBranch', 'sessionTree', 'sessionClear', 'sessionShutdown'];
  const check = (toolName: string, input: object) => fire('beforeToolCall', { toolName, input }, { cwd: process.cwd() });
  for (const results of [check('write', { path: '.software-factory/settings' }), check('bash', { command: 'git push -f' })]) {
    expect(results).toContainEqual(expect.objectContaining({ action: 'deny' }));
  }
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

test('main sessions require their own seat tools and the selected model', () => {
  factoryEnv('worker');
  const exit = spyOn(process, 'exit').mockImplementation(() => { throw new Error('startup refused'); });
  const errors = spyOn(process.stderr, 'write').mockReturnValue(true);
  const model = { provider: 'local', id: 'selected' };
  for (const [component, role, required] of [
    ['factory_orchestrator', '', ['herdr_ticket_spawn', 'factory_telemetry']],
    ['worker', 'reviewer', ['factory_assignment_context', 'factory_review_source', 'factory_submit_verdict']],
    ['worker', 'author', ['factory_assignment_context', 'factory_capture_evidence', 'factory_submit_outcome', 'factory_report_blocker']],
    ['worker', '', []],
  ] as const) {
    const { host, fire } = neutralHost();
    const active = [...required];
    installStartupCheck({ ...host, activeTools: () => active }, 'local/selected', component, role ? '/dispatch' : undefined,
      { assignment_role: role });
    const start = () => fire('sessionStart', {}, { agentKind: 'main', model });
    start();
    if (required.length) {
      const missing = active.pop();
      expect(start).toThrow('startup refused');
      expect(errors).toHaveBeenLastCalledWith(expect.stringContaining(missing!));
      fire('sessionStart', {}, { agentKind: 'subagent', model });
    }
    expect(() => fire('sessionStart', {}, { agentKind: 'main', model: { ...model, id: 'other' } })).toThrow('startup refused');
    expect(errors).toHaveBeenLastCalledWith(expect.stringContaining('software-factory-omp: required model local/selected'));
    expect(exit).toHaveBeenLastCalledWith(1);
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
  const replacement = { ...session, id: () => 'session-2', file: () => undefined };
  fire('beforeAgentStart', {}, { agentKind: 'main', session: replacement });
  expect(process.env.SOFTWARE_FACTORY_OWNER_SESSION_ID).toBe('session-2');
  expect(process.env.SOFTWARE_FACTORY_OWNER_SESSION).toBeUndefined();
  fire('sessionStart', {}, { agentKind: 'subagent', session });
  expect(process.env.SOFTWARE_FACTORY_OWNER_SESSION_ID).toBe('session-2');
  const [, asked] = fire('beforeToolCall', { toolName: 'ask', input: {} }, { agentKind: 'main', session, cwd: '/' });
  expect(await asked).toEqual({ action: 'deny', reason: expect.stringContaining('Message-only customer') });
  expect(process.env.SOFTWARE_FACTORY_OWNER_SESSION).toBe('/sessions/1.jsonl');
  const [, read] = fire('beforeToolCall', { toolName: 'read', input: {} }, { agentKind: 'main', session, cwd: '/' });
  expect(await read).toBeUndefined();
});

test('message channels admit only exact returned forms, with reset and legacy decisions restricted to reset runs', async () => {
  const digest = 'b'.repeat(64);
  let form = '';
  const calls: string[][] = [];
  spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
    calls.push(args.slice(4));
    return { stdout: JSON.stringify({ ok: true, data: { form } }), stderr: '', exited: Promise.resolve(0) };
  }) as typeof Bun.spawn);
  for (const channel of ['message', 'message-reset']) {
    const { host, fire } = neutralHost();
    installCustomerChannel(host, channel);
    const ask = (html: string) => fire('beforeToolCall', { toolName: 'ask', input: { html } }, { cwd: '/' })[0];
    for (const [kind, domain, action] of [['Permission', 'permission', 'form'], ['Delegate', 'delegate', 'form'], ['Retry', 'retry', 'reset-form'],
      ['Legacy', 'execution', 'legacy-form']] as const) {
      form = `<form><p>${kind} request ${digest}</p><p>demo / T-1</p></form>`;
      calls.length = 0;
      if (channel === 'message' && !['Permission', 'Delegate'].includes(kind)) {
        expect(await ask(form)).toMatchObject({ action: 'deny' });
        expect(calls).toEqual([]);
      } else {
        expect(await ask(form)).toBeUndefined();
        expect(calls).toEqual([[domain, action, 'demo', '--request', digest]]);
        expect(await ask(form.replace('T-1', 'T-2'))).toMatchObject({ action: 'deny' });
      }
    }
  }
});

const confirmation = `
import json, sys
sys.path.insert(0, sys.argv[1])
from factorylib.planning import confirmation_asks
text = 'DEM-R-001: Summary\\n\\n' + '- Scope included: a <local> summary\\n' * 80
print(json.dumps([confirmation_asks(text, 'demo', 'a' * 64, plain=plain, limit=limit,
                                    changes={'DEM-R-001': [('+', 'System Understanding', '- Scope included: a <local> summary')]}) for plain, limit in ((False, 16000), (True, 1900))]))
`;

test('a message-only customer still sees the factory\'s own confirmation of an intake, on either harness', async () => {
  const made = Bun.spawnSync(['python3', '-c', confirmation, fileURLToPath(new URL('../../../bin', import.meta.url))]);
  if (!made.success) throw new Error(made.stderr.toString());
  const [forms, questions] = JSON.parse(made.stdout.toString());
  expect(questions.length).toBeGreaterThan(1);
  const calls: string[][] = [];
  let asks: object[] = [];
  spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
    calls.push(args);
    return { stdout: JSON.stringify({ ok: true, data: { asks } }), stderr: '', exited: Promise.resolve(0) };
  }) as typeof Bun.spawn);
  const { host, fire } = neutralHost();
  installCustomerChannel(host, 'message');
  const denied = async (html: string) => (await fire('beforeToolCall', { toolName: 'ask', input: { html } }, { cwd: '/' })[0] as any)?.action === 'deny';
  for (const [shown, own] of [[forms.map((ask: any) => ask.html), forms], [questions.map((ask: any) => ask.questions[0].question), questions]]) {
    asks = own;
    for (const page of shown) expect(await denied(page)).toBe(false);
    expect(await denied(shown[0].replace('local', 'remote'))).toBe(true);
    asks = [];
    expect(await denied(shown[0])).toBe(true);
  }
  expect(calls[0]!.join(' ')).toContain(`intake confirm-form demo --request ${'a'.repeat(64)}`);
  const answer = `<form><p>Review request ${'b'.repeat(64)}</p><p>DEM-T-001 / tests/ticket, run local</p></form>`;
  expect(await denied(answer)).toBe(true);
  spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
    calls.push(args);
    return { stdout: JSON.stringify({ ok: true, data: { form: answer } }), stderr: '', exited: Promise.resolve(0) };
  }) as typeof Bun.spawn);
  expect(await denied(answer)).toBe(false);
  expect(calls.at(-1)!.join(' ')).toContain(`review answer-form DEM-T-001 --request ${'b'.repeat(64)}`);
  calls.length = 0;
  expect(await denied('Do you confirm this intake?')).toBe(true);
  expect(calls).toEqual([]);
});
