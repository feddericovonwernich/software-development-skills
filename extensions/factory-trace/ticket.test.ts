import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { context, trace } from '@opentelemetry/api';
import { TracerProvider } from '@opentelemetry/sdk-trace';
import factory from './index';

const saved = { ...process.env };
afterEach(() => { mock.restore(); context.disable(); trace.disable(); process.env = { ...saved }; });

test.each([
  ['herdr_ticket_spawn', false, 'openai-codex/gpt-6.1-terra'],
  ['herdr_ticket_spawn', true, 'openai-codex/gpt-6.1-terra'],
  ['herdr_spawn', false, 'openai-codex/gpt-6-luna'],
] as const)('%s launches the selected model (prompt failure: %s)', async (name, failPrompt, model) => {
  process.env.HERDR_ENV = '1';
  process.env.SOFTWARE_FACTORY_RUN_ID = 'a'.repeat(32);
  delete process.env.SOFTWARE_FACTORY_TRACEPARENT;
  delete process.env.SOFTWARE_FACTORY_WORKER_NAME;
  process.env.XDG_STATE_HOME = "/state with 'quote";
  const calls: string[][] = [];
  spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
    calls.push(args);
    const cmd = args.slice(1, 3).join(' ');
    const result = cmd === 'worktree create' ? { workspace: { workspace_id: 'w7' }, root_pane: { pane_id: 'w7:p1' }, worktree: { path: '/tree' } }
      : cmd === 'pane split' ? { pane: { pane_id: 'w7:p2' } }
      : cmd === 'agent get' ? { agent: { agent_status: 'idle' } } : {};
    const failed = failPrompt && cmd === 'agent prompt';
    return { stdout: JSON.stringify({ result }), stderr: failed ? 'timeout' : '', exited: Promise.resolve(failed ? 1 : 0) };
  }) as typeof Bun.spawn);
  type Tool = { name: string; execute: (id: string, params: Record<string, string>, signal: undefined, update: undefined, ctx: { cwd: string }) => Promise<{ content: { text: string }[] }> };
  const tools = new Map<string, Tool>();
  const stringSchema = { regex: () => stringSchema, min: () => stringSchema, optional: () => stringSchema };
  // The test host supplies only the methods this extension uses.
  const host = { on: () => {}, registerTool: (tool: Tool) => tools.set(tool.name, tool), zod: { object: () => ({}), string: () => stringSchema } };
  factory(host as unknown as Parameters<typeof factory>[0]);
  const provider = new TracerProvider();
  trace.setGlobalTracerProvider(provider);
  const span = provider.getTracer('test').startSpan('factory');
  const params = { name: 'ticket_a', ticket: "PAY-1'quoted", repository: '/repo with spaces', branch: 'feature/pay', base: 'main', dispatch: '/dispatch file', model };
  const run = () => tools.get(name)!.execute('call', params, undefined, undefined, { cwd: '/other' });
  // Supply the active factory span to the tool.
  context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable());
  if (failPrompt) {
    await expect(context.with(trace.setSpan(context.active(), span), run)).rejects.toThrow('inspect before retrying');
    expect(calls.some(call => call[1] === 'workspace' && call[2] === 'close')).toBe(false);
  } else {
    const response = await context.with(trace.setSpan(context.active(), span), run);
    const command = calls.find(call => call[1] === 'pane' && call[2] === 'run')![4];
    expect(command).toContain(`'--model=${model}'`);
    if (name === 'herdr_ticket_spawn') {
      expect(JSON.parse(response.content[0].text)).toEqual({ name: 'ticket_a', ticket: params.ticket, workspace: 'w7', pane: 'w7:p1', worktree: '/tree' });
      expect(calls[0]).toEqual(['herdr', 'worktree', 'create', '--cwd', params.repository, '--branch', params.branch, '--base', params.base, '--label', params.name, '--no-focus']);
      expect(command).toContain("PAY-1'\\''quoted");
      expect(command).toContain('sdlc-herdr-orchestrator/SKILL.md');
    } else {
      expect(JSON.parse(response.content[0].text)).toEqual({ name: 'ticket_a', pane: 'w7:p2' });
    }
    expect(command).not.toContain('OTEL_EXPORTER_OTLP_TRACES_HEADERS');
    expect(calls.find(call => call[1] === 'agent' && call[2] === 'prompt')![4]).toContain(params.dispatch);
  }
  span.end();
  await provider.shutdown();
});

test.each(['partial', 'wrong-workspace', 'wrong-worktree', 'valid'])('retry verifies its existing workspace: %s', async (scenario) => {
  process.env.HERDR_ENV = '1';
  process.env.SOFTWARE_FACTORY_RUN_ID = 'a'.repeat(32);
  delete process.env.SOFTWARE_FACTORY_TRACEPARENT;
  delete process.env.SOFTWARE_FACTORY_WORKER_NAME;
  const calls: string[][] = [];
  spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
    calls.push(args);
    const cmd = args.slice(1, 3).join(' ');
    const result = cmd === 'workspace get' ? { workspace: { workspace_id: 'w7', worktree: { checkout_path: scenario === 'wrong-worktree' ? '/other' : '/tree', is_linked_worktree: true } } }
      : cmd === 'pane get' ? { pane: { pane_id: 'w7:p1', workspace_id: scenario === 'wrong-workspace' ? 'w8' : 'w7' } }
      : cmd === 'pane split' ? { pane: { pane_id: 'w7:p2', workspace_id: 'w7' } }
      : cmd === 'agent get' ? { agent: { agent_status: 'idle' } } : {};
    return { stdout: JSON.stringify({ result }), stderr: '', exited: Promise.resolve(0) };
  }) as typeof Bun.spawn);
  type Tool = { name: string; execute: (id: string, params: Record<string, string>) => Promise<{ content: { text: string }[] }> };
  const tools = new Map<string, Tool>();
  const stringSchema = { regex: () => stringSchema, min: () => stringSchema, optional: () => stringSchema };
  const host = { on: () => {}, registerTool: (tool: Tool) => tools.set(tool.name, tool), zod: { object: () => ({}), string: () => stringSchema } };
  factory(host as unknown as Parameters<typeof factory>[0]);
  const provider = new TracerProvider();
  trace.setGlobalTracerProvider(provider);
  context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable());
  const span = provider.getTracer('test').startSpan('factory');
  const params: Record<string, string> = { name: 'ticket_b', ticket: 'PAY-1', repository: '/repo', branch: 'feature/pay', base: 'main', dispatch: '/dispatch', workspace: 'w7', pane: 'w7:p1' };
  if (scenario !== 'partial') params.worktree = '/tree';
  const run = () => tools.get('herdr_ticket_spawn')!.execute('call', params);
  if (scenario !== 'valid') {
    await expect(context.with(trace.setSpan(context.active(), span), run)).rejects.toThrow();
    expect(calls.some(call => call[1] === 'pane' && (call[2] === 'split' || call[2] === 'run'))).toBe(false);
  } else {
    const response = await context.with(trace.setSpan(context.active(), span), run);
    expect(JSON.parse(response.content[0].text)).toEqual({ name: 'ticket_b', ticket: 'PAY-1', workspace: 'w7', pane: 'w7:p2', worktree: '/tree' });
    const split = calls.find(call => call[1] === 'pane' && call[2] === 'split')!;
    expect(split).toContain('w7:p1');
    expect(split).toContain('/tree');
    expect(split).toContain('SOFTWARE_FACTORY_TICKET_ID=PAY-1');
    expect(calls.find(call => call[1] === 'pane' && call[2] === 'run')![3]).toBe('w7:p2');
    expect(calls.find(call => call[1] === 'pane' && call[2] === 'run')![4]).not.toContain('--model=');
    expect(calls.some(call => call[1] === 'worktree' && call[2] === 'create')).toBe(false);
  }
  span.end();
  await provider.shutdown();
});
