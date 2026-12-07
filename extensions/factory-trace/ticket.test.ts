import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { context, trace } from '@opentelemetry/api';
import { InMemorySpanExporter, SimpleSpanProcessor, TracerProvider } from '@opentelemetry/sdk-trace';
import factory from './index';

const saved = { ...process.env };
afterEach(() => { mock.restore(); context.disable(); trace.disable(); process.env = { ...saved }; });

test.each([
  ['herdr_ticket_spawn', false, 'openai-codex/gpt-6.1-terra', undefined],
  ['herdr_ticket_spawn', true, 'openai-codex/gpt-6.1-terra', undefined],
  ['herdr_spawn', false, 'openai-codex/gpt-6-luna', undefined],
  ['herdr_spawn', false, 'openai-codex/gpt-6-luna', 'review'],
] as const)('%s launches the selected model (prompt failure: %s)', async (name, failPrompt, model, role) => {
  process.env.HERDR_ENV = '1';
  process.env.SOFTWARE_FACTORY_RUN_ID = 'a'.repeat(32);
  delete process.env.SOFTWARE_FACTORY_TRACEPARENT;
  delete process.env.SOFTWARE_FACTORY_WORKER_NAME;
  process.env.XDG_STATE_HOME = "/state with 'quote";
  process.env.HERDR_WORKSPACE_ID = 'w7';
  const calls: string[][] = [];
  let reviewPanes = 3;
  spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
    calls.push(args);
    const cmd = args.slice(1, 3).join(' ');
    const result = cmd === 'worktree create' ? { workspace: { workspace_id: 'w7' }, root_pane: { pane_id: 'w7:p1' }, worktree: { path: '/tree' } }
      : cmd === 'tab list' ? { tabs: role ? [{ label: 'Review', tab_id: 'w7:t1', pane_count: reviewPanes, workspace_id: 'w7' }] : [] }
      : cmd === 'tab create' ? { root_pane: { pane_id: 'w7:p2' } }
      : cmd === 'pane list' ? { panes: [{ tab_id: 'w7:t1', pane_id: 'w7:p10' }] }
      : cmd === 'pane layout' ? { layout: { panes: [
        { pane_id: 'w7:p10', rect: { x: 0, y: 0 } },
        { pane_id: 'w7:p11', rect: { x: 50, y: 0 } },
        { pane_id: 'w7:p12', rect: { x: 0, y: 30 } },
      ] } }
      : cmd === 'pane split' ? { pane: { pane_id: `w7:p${10 + reviewPanes++}` } }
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
  const exporter = new InMemorySpanExporter();
  const provider = new TracerProvider({ spanProcessors: [new SimpleSpanProcessor({ exporter })] });
  trace.setGlobalTracerProvider(provider);
  const span = provider.getTracer('test').startSpan('factory');
  const params = { name: 'ticket_a', ticket: "PAY-1'quoted", repository: '/repo with spaces', branch: 'feature/pay', base: 'main', dispatch: '/dispatch file', model, ...(role ? { role } : {}), gate: 'code', round: '1', assignment_role: 'reviewer', attempt: '2', workflow_version: 'sdlc-v1', review_mode: 'fresh' };
  const run = (workerName = params.name) => tools.get(name)!.execute('call', { ...params, name: workerName, assignment_id: `code-1-review-${workerName}` }, undefined, undefined, { cwd: '/other' });
  // Supply the active factory span to the tool.
  context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable());
  if (failPrompt) {
    await expect(context.with(trace.setSpan(context.active(), span), () => run())).rejects.toThrow('inspect before retrying');
    expect(calls.some(call => call[1] === 'workspace' && call[2] === 'close')).toBe(false);
  } else {
    const [response, overflow] = await context.with(trace.setSpan(context.active(), span), () => Promise.all(role ? [run(), run('ticket_b')] : [run()]));
    const command = calls.find(call => call[1] === 'pane' && call[2] === 'run')![4];
    expect(command).toContain(`'--model=${model}'`);
    if (name === 'herdr_ticket_spawn') {
      expect(JSON.parse(response.content[0].text)).toEqual({ name: 'ticket_a', ticket: params.ticket, workspace: 'w7', pane: 'w7:p1', worktree: '/tree' });
      expect(calls[0]).toEqual(['herdr', 'worktree', 'create', '--cwd', params.repository, '--branch', params.branch, '--base', params.base, '--label', params.name, '--no-focus']);
      expect(command).toContain("PAY-1'\\''quoted");
      expect(command).toContain('sdlc-herdr-orchestrator/SKILL.md');
    } else if (role) {
      expect(JSON.parse(response.content[0].text)).toEqual({ name: 'ticket_a', pane: 'w7:p13' });
      expect(JSON.parse(overflow!.content[0].text)).toEqual({ name: 'ticket_b', pane: 'w7:p2' });
      const split = calls.filter(call => call[1] === 'pane' && call[2] === 'split');
      expect(split).toHaveLength(1);
      expect(split[0].slice(3, 6)).toEqual(['w7:p11', '--direction', 'down']);
      expect(split[0]).toContain('SOFTWARE_FACTORY_ASSIGNMENT_ID=code-1-review-ticket_a');
      expect(calls.find(call => call[1] === 'tab' && call[2] === 'create')).toContain('SOFTWARE_FACTORY_ASSIGNMENT_ID=code-1-review-ticket_b');
      expect(calls.find(call => call[1] === 'tab' && call[2] === 'create')).toContain('Review 2');
    } else {
      expect(JSON.parse(response.content[0].text)).toEqual({ name: 'ticket_a', pane: 'w7:p2' });
      const create = calls.find(call => call[1] === 'tab' && call[2] === 'create');
      expect(create).toContain('Implementation');
      expect(create).toContain('--no-focus');
      expect(create).toContain('SOFTWARE_FACTORY_ASSIGNMENT_ID=code-1-review-ticket_a');
    }
    expect(command).not.toContain('OTEL_EXPORTER_OTLP_TRACES_HEADERS');
    expect(calls.find(call => call[1] === 'agent' && call[2] === 'prompt')![4]).toContain(params.dispatch);
  }
  span.end();
  const launch = exporter.getFinishedSpans().find(item => item.name === 'factory.launch');
  expect(launch?.attributes['software_factory.execution_status']).toBe(failPrompt ? 'unknown' : 'submitted');
  expect(launch?.attributes['software_factory.attempt']).toBe(2);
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
