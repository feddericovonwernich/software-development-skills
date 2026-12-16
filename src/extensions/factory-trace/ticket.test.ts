import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { createHash, randomUUID } from 'node:crypto';
import { z } from 'zod';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readlinkSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { context, trace } from '@opentelemetry/api';
import { InMemorySpanExporter, SimpleSpanProcessor, TracerProvider } from '@opentelemetry/sdk-trace';
import factory from './index';
import { agentName } from './records';

test('concurrent projects can use the same writer without sharing a live Herdr name', () => {
  const writer = 'a'.repeat(32);
  expect(agentName(writer, 'wY:p3')).toMatch(/^[a-z][a-z0-9_-]{0,31}$/);
  expect(agentName(writer, 'wY:p3')).not.toBe(agentName(writer, 'wy:p3'));
});

const saved = { ...process.env };
const scratch: string[] = [];
afterEach(() => {
  mock.restore(); context.disable(); trace.disable(); process.env = { ...saved };
  for (const path of scratch.splice(0)) rmSync(path, { recursive: true, force: true });
});

test('message-only customer sessions reject arbitrary forms without blocking normal tools', async () => {
  process.env.SOFTWARE_FACTORY_COMPONENT = 'factory_orchestrator';
  delete process.env.SOFTWARE_FACTORY_TRACEPARENT;
  for (const channel of ['message', 'message-reset', 'interactive']) {
    process.env.SOFTWARE_FACTORY_CUSTOMER_CHANNEL = channel;
    const hooks: ((event: { toolName: string; input: object }) => { block: boolean } | undefined)[] = [];
    factory({ on: (name: string, fn: typeof hooks[number]) => { if (name === 'tool_call') hooks.push(fn); },
      registerTool: () => {}, zod: z } as unknown as Parameters<typeof factory>[0]);
    const blocked = async (toolName: string) => {
      for (const hook of hooks) {
        if ((await hook({ toolName, input: { html: '<form>Approve?</form>' } }))?.block) return true;
      }
      return false;
    };
    expect(await blocked('ask')).toBe(channel !== 'interactive');
    expect(await blocked('read')).toBe(false);
  }
});

function acquireSchedule(planning: string) {
  Object.assign(process.env, { HERDR_WORKSPACE_ID: 'w7', HERDR_PANE_ID: 'w7:p1',
    SOFTWARE_FACTORY_COMPONENT: 'factory_orchestrator', SOFTWARE_FACTORY_TICKET_ID: '', SOFTWARE_FACTORY_WORKER_NAME: '' });
  const result = Bun.spawnSync(['python3', fileURLToPath(new URL('../../bin/factory', import.meta.url)),
    '--root', planning, 'schedule', 'acquire'], { env: process.env });
  if (!result.success) throw new Error(result.stdout.toString() + result.stderr.toString());
}

function setupLayout(attempt = 1) {
  const directory = mkdtempSync(join(tmpdir(), 'factory-launch-'));
  scratch.push(directory);
  const planning = join(directory, 'planning checkout');
  const worktree = join(directory, 'delivery checkout');
  const repository = join(directory, 'service');
  for (const path of [planning, repository]) {
    mkdirSync(path);
    const git = Bun.spawnSync(['git', 'init', '-q', path]);
    if (!git.success) throw new Error(git.stderr.toString());
    writeFileSync(join(path, '.gitignore'), '/.sdlc/orchestrations/\n');
  }
  for (const args of [['add', '.gitignore'], ['-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
    'commit', '--no-gpg-sign', '-qm', 'fixture'], ['worktree', 'add', '-qb', 'feature/pay', worktree]]) {
    const git = Bun.spawnSync(['git', '-C', repository, ...args]);
    if (!git.success) throw new Error(git.stderr.toString());
  }
  const run = process.env.SOFTWARE_FACTORY_RUN_ID!;
  const factoryDir = join(planning, '.sdlc/orchestrations', run, 'factory');
  const ticket = 'PAY-1';
  const ticketDir = join(factoryDir, ticket);
  mkdirSync(ticketDir, { recursive: true });
  const factory_run = join(factoryDir, 'factory-run.md');
  const dispatch = join(ticketDir, attempt === 1 ? 'ticket-dispatch.md' : `ticket-dispatch-0${attempt}.md`);
  writeFileSync(factory_run, 'round-first-v1');
  if (attempt === 1) writeFileSync(dispatch, 'ticket instructions');
  const record = join(ticketDir, 'delivery.json');
  if (attempt > 1) {
    const pin = Bun.spawnSync(['python3', fileURLToPath(new URL('../../bin/factory-run-layout', import.meta.url)),
      'pin', run, ticket, worktree, '--factory-run', factory_run]);
    if (!pin.success) throw new Error(pin.stderr.toString());
  }
  return { planning, repository, worktree, ticket, factory_run, dispatch, record, root: join(worktree, '.sdlc/orchestrations', run) };
}

type TicketFixture = { ticket: string; factory_run: string; record: string; dispatch: string; repository: string };

function writeTicketDispatch(fixture: TicketFixture, name: string, overrides: Record<string, string | number> = {}) {
  const metadata: Record<string, string | number> = {
    run: process.env.SOFTWARE_FACTORY_RUN_ID!,
    ticket: fixture.ticket,
    assignment: 'ticket-1',
    attempt: 1,
    orchestrator: name,
    writer: 'factory',
    factory_run: fixture.factory_run,
    record: fixture.record,
    outcome: join(dirname(fixture.record), 'outcome-01.md'),
    question: join(dirname(fixture.record), 'question-01.md'),
    answer: join(dirname(fixture.record), 'answer-01.md'),
    repository: fixture.repository,
    branch: 'feature/pay',
    base: 'main',
    ...overrides,
  };
  writeFileSync(fixture.dispatch, ['---', ...Object.entries(metadata)
    .map(([key, value]) => `${key}: ${typeof value === 'number' ? value : JSON.stringify(value)}`),
  '---', 'Implement the assigned ticket.', ''].join('\n'));
}

function idleAgent(calls: string[][], pane: string) {
  const command = calls.findLast(call => call[2] === 'run' && call[3] === pane)![4];
  const value = /--session-id=([a-f0-9-]+)/.exec(command)![1];
  return { agent: { agent_status: 'idle', pane_id: pane, workspace_id: 'w7',
    agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'id', value } } };
}

function layoutProcess(args: string[], options?: { env?: typeof process.env }) {
  if (args[4] === 'runtime') {
    const pane = args[6];
    const agent = { cwd: args[3], pane_id: pane, workspace_id: 'w7', agent_status: 'idle',
      agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'id', value: args[8] } };
    return { stdout: JSON.stringify({ ok: true, data: { status: 'idle', pane, agent } }), stderr: '', exited: Promise.resolve(0) };
  }
  const child = Bun.spawnSync(args, { env: options?.env });
  return { stdout: child.stdout, stderr: child.stderr, exited: Promise.resolve(child.exitCode) };
}

test.each([
  ['herdr_ticket_spawn', false, 'openai-codex/gpt-6.1-terra', undefined, undefined],
  ['herdr_ticket_spawn', true, 'openai-codex/gpt-6.1-terra', undefined, undefined],
  ['herdr_spawn', false, 'openai-codex/gpt-6-luna', undefined, undefined],
  ['herdr_spawn', false, 'openai-codex/gpt-6-luna', 'review', undefined],
  ['herdr_ticket_spawn', false, 'openai-codex/gpt-6.1-terra', undefined, { field: 'orchestrator', value: 'other-worker' }],
  ['herdr_ticket_spawn', false, 'openai-codex/gpt-6.1-terra', undefined, { field: 'assignment', value: 'a'.repeat(97) }],
  ['herdr_ticket_spawn', false, 'openai-codex/gpt-6.1-terra', undefined, { field: 'run', value: 'b'.repeat(32) }],
  ['herdr_ticket_spawn', false, 'openai-codex/gpt-6.1-terra', undefined, { field: 'ticket', value: 'PAY-2' }],
  ['herdr_ticket_spawn', false, 'openai-codex/gpt-6.1-terra', undefined, { field: 'attempt', value: 2 }],
  ['herdr_ticket_spawn', false, 'openai-codex/gpt-6.1-terra', undefined, { field: 'repository', value: 'other' }],
] as const)('%s launch (prompt failure: %s, dispatch mismatch: %s)', async (name, failPrompt, model, role, mismatch) => {
  process.env.HERDR_ENV = '1';
  process.env.SOFTWARE_FACTORY_RUN_ID = 'a'.repeat(32);
  process.env.SOFTWARE_FACTORY_BUILD = `sha256:${'b'.repeat(64)}`;
  process.env.SOFTWARE_FACTORY_SOURCE_REVISION = 'c'.repeat(40);
  delete process.env.SOFTWARE_FACTORY_TRACEPARENT;
  delete process.env.SOFTWARE_FACTORY_WORKER_NAME;
  process.env.XDG_STATE_HOME = "/state with 'quote";
  process.env.HERDR_WORKSPACE_ID = 'w7';
  const isTicket = name === 'herdr_ticket_spawn';
  const fixture = setupLayout(isTicket ? 1 : 2);
  const nativeOwner = isTicket && !mismatch && !failPrompt;
  if (nativeOwner) {
    Object.assign(process.env, { SOFTWARE_FACTORY_COMPONENT: 'factory_orchestrator',
      SOFTWARE_FACTORY_STARTUP_MODEL: model, SOFTWARE_FACTORY_EXECUTION_PROTOCOL: '1', SOFTWARE_FACTORY_OWNER_SESSION: '/stale' });
    writeFileSync(join(fixture.planning, 'herdr'), '#!/bin/sh\nexit 1\n', { mode: 0o700 });
    process.env.PATH = `${fixture.planning}:${saved.PATH}`;
  } else if (isTicket) acquireSchedule(fixture.planning);
  if (!isTicket) {
    process.env.SOFTWARE_FACTORY_DELIVERY_RECORD = fixture.record;
    process.env.SOFTWARE_FACTORY_TICKET_ID = fixture.ticket;
  }
  const calls: string[][] = [];
  let reviewPanes = 3;
  let failReviewPrompt = false;
  spyOn(Bun, 'spawn').mockImplementation(((args: string[], options?: { env?: typeof process.env }) => {
    if (args[0] === 'python3') return layoutProcess(args, options);
    calls.push(args);
    const cmd = args.slice(1, 3).join(' ');
    const result = cmd === 'worktree create' ? { workspace: { workspace_id: 'w7' }, root_pane: { pane_id: 'w7:p1' }, worktree: { path: fixture.worktree } }
      : cmd === 'tab list' ? { tabs: role ? [{ label: 'Review', tab_id: 'w7:t1', pane_count: reviewPanes, workspace_id: 'w7' }] : [] }
      : cmd === 'tab create' ? { root_pane: { pane_id: 'w7:p2' } }
      : cmd === 'pane list' ? { panes: [{ tab_id: 'w7:t1', pane_id: 'w7:p10' }] }
      : cmd === 'pane layout' ? { layout: { panes: [
        { pane_id: 'w7:p10', rect: { x: 0, y: 0 } },
        { pane_id: 'w7:p11', rect: { x: 50, y: 0 } },
        { pane_id: 'w7:p12', rect: { x: 0, y: 30 } },
      ] } }
      : cmd === 'pane split' ? { pane: { pane_id: `w7:p${10 + reviewPanes++}` } }
      : cmd === 'agent get' ? idleAgent(calls, args[3]) : {};
    if (isTicket && cmd === 'agent prompt') {
      expect(JSON.parse(readFileSync(fixture.record, 'utf8')).delivery_root).toBe(fixture.root);
      expect(existsSync(`${fixture.dispatch}.execution.active.json`)).toBe(true);
    }
    const failed = (failPrompt || failReviewPrompt) && cmd === 'agent prompt';
    return { stdout: JSON.stringify({ result }), stderr: failed ? 'timeout' : '', exited: Promise.resolve(failed ? 1 : 0) };
  }) as typeof Bun.spawn);
  type Tool = { name: string; execute: (id: string, params: Record<string, string>, signal: undefined, update: undefined, ctx: { cwd: string }) => Promise<{ content: { text: string }[] }> };
  const tools = new Map<string, Tool>();
  const hooks = new Map<string, Function[]>();
  const host = { on(name: string, hook: Function) { hooks.set(name, [...(hooks.get(name) ?? []), hook]); },
    getActiveTools: () => [...tools.keys()], registerTool: (tool: Tool) => tools.set(tool.name, tool),
    zod: z };
  factory(host as unknown as Parameters<typeof factory>[0]);
  if (nativeOwner) {
    let transcript: string | undefined;
    const [provider, id] = model.split('/');
    const ctx = { model: { provider, id }, agent: { kind: 'main' },
      sessionManager: { getSessionId: () => 'coordinator-1', getSessionFile: () => transcript } };
    for (const hook of hooks.get('session_start')!) await hook({}, ctx);
    expect(process.env.SOFTWARE_FACTORY_OWNER_SESSION).toBeUndefined();
    acquireSchedule(fixture.planning);
    const owner = join(dirname(fixture.factory_run), 'owner.lock/owner.json');
    expect(JSON.parse(readFileSync(owner, 'utf8')).session_id).toBe('coordinator-1');
    transcript = join(fixture.planning, 'session.jsonl');
    writeFileSync(transcript, '{"type":"session","id":"coordinator-1"}\n');
    for (const hook of hooks.get('tool_call')!) await hook({ toolName: name, input: {} }, ctx);
    expect(process.env.SOFTWARE_FACTORY_OWNER_SESSION).toBe(transcript);
  }
  const exporter = new InMemorySpanExporter();
  const provider = new TracerProvider({ spanProcessors: [new SimpleSpanProcessor({ exporter })] });
  trace.setGlobalTracerProvider(provider);
  const span = provider.getTracer('test').startSpan('factory');
  const params = { name: 'ticket_a', ticket: fixture.ticket, repository: fixture.repository, branch: 'feature/pay', base: 'main', model,
    factory_run: fixture.factory_run, attempt: isTicket ? '1' : '2', workflow_version: 'sdlc-v1' };
  if (isTicket) writeTicketDispatch(fixture, params.name,
    mismatch ? { [mismatch.field]: mismatch.field === 'repository' ? fixture.planning : mismatch.value } : {});
  const run = (workerName = params.name) => {
    if (isTicket) return tools.get(name)!.execute('call', mismatch || failPrompt ? { ...params, dispatch: fixture.dispatch }
      : { factory_run: fixture.factory_run, ticket: fixture.ticket, model }, undefined, undefined, { cwd: fixture.planning });
    const round = workerName === params.name ? '1' : '2';
    const directory = join(fixture.root, `code/round-0${round}`);
    const attempt = join(directory, role ? 'review/fresh-b' : 'author', 'attempt-02');
    mkdirSync(attempt, { recursive: true });
    const dispatch = join(attempt, 'dispatch.md');
    writeFileSync(dispatch, 'worker assignment');
    writeFileSync(join(directory, 'round.md'), 'recorded attempt');
    const assignment = { name: workerName, gate: 'code', round, assignment_id: `code-1-review-${workerName}`,
      ...(role ? { role, review_mode: 'fresh', assignment_role: 'reviewer' } : { assignment_role: 'author' }) };
    return tools.get(name)!.execute('call', { ...params, ...assignment, dispatch }, undefined, undefined, { cwd: fixture.worktree });
  };
  // Supply the active factory span to the tool.
  context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable());
  if (mismatch) {
    await expect(context.with(trace.setSpan(context.active(), span), () => run())).rejects.toThrow();
    expect(calls).toEqual([]);
    expect(existsSync(fixture.record)).toBe(false);
    expect(existsSync(`${fixture.dispatch}.launch.json`)).toBe(false);
    span.end();
    await provider.shutdown();
    return;
  }
  if (isTicket) {
    await expect(context.with(trace.setSpan(context.active(), span), () =>
      tools.get(name)!.execute('call', { ...params, model: 'local/unreserved' }, undefined, undefined, { cwd: fixture.planning }))).rejects.toThrow('factory routing');
    expect(calls).toEqual([]);
    expect(existsSync(`${fixture.dispatch}.launch.json`)).toBe(false);
  }
  if (failPrompt) {
    await expect(context.with(trace.setSpan(context.active(), span), () => run())).rejects.toThrow('inspect before retrying');
    expect(calls.some(call => call[1] === 'workspace' && call[2] === 'close')).toBe(false);
    expect(existsSync(fixture.record)).toBe(true);
    expect(existsSync(`${fixture.dispatch}.launch.json`)).toBe(true);
    await expect(context.with(trace.setSpan(context.active(), span), () => run())).rejects.toThrow('already assigned');
    expect(calls.filter(call => call[2] === 'prompt')).toHaveLength(1);
  } else {
    const [response, overflow] = await context.with(trace.setSpan(context.active(), span), () => Promise.all(role ? [run(), run('ticket_b')] : [run()]));
    const command = calls.find(call => call[1] === 'pane' && call[2] === 'run')![4];
    expect(command).toContain(`'--model=${model}'`);
    if (name === 'herdr_ticket_spawn') {
      const launch = JSON.parse(response.content[0].text);
      expect(calls.find(call => call[2] === 'rename')!.slice(3)).toEqual([launch.pane, agentName(launch.name, launch.pane)]);
      expect(calls.find(call => call[2] === 'prompt')![3]).toBe(launch.pane);
      expect(launch).toMatchObject({ name: 'ticket_a', ticket: params.ticket, workspace: 'w7',
        pane: 'w7:p1', worktree: fixture!.worktree, delivery: { record: fixture!.record, delivery_root: fixture!.root,
          ticket_run: join(fixture!.root, 'ticket-run.md'), verification: join(fixture!.root, 'final-verification-report.md') } });
      expect(launch.delivery).not.toHaveProperty('ledger');
      expect(launch.delivery.access).toMatchObject({
        planning: { root: fixture.planning, writes: { outcome: join(dirname(fixture.record), 'outcome-01.md') } },
        delivery: { root: fixture.worktree }, dispatch: fixture.dispatch,
      });
      expect(command).toContain(JSON.stringify(launch.delivery.access));
      expect(command).toContain('Never initialize or bind standalone');
      expect(calls[0]).toEqual(['herdr', 'worktree', 'create', '--cwd', params.repository, '--branch', params.branch, '--base', params.base, '--label', params.name, '--no-focus']);
      expect(command).toContain("/state with '\\''quote");
      expect(command).toContain(`SOFTWARE_FACTORY_DELIVERY_RECORD=${fixture!.record}`);
      const claim = JSON.parse(readFileSync(`${fixture.dispatch}.launch.json`, 'utf8'));
      expect(command).toContain(`SOFTWARE_FACTORY_EXECUTION_DISPATCH=${fixture.dispatch}`);
      expect(command).toContain(`SOFTWARE_FACTORY_EXECUTION_ID=${claim.execution_id}`);
      expect(command).toContain('SOFTWARE_FACTORY_EXECUTION_GENERATION=1');
      expect(command).toContain(`SOFTWARE_FACTORY_PARENT_BUILD=${process.env.SOFTWARE_FACTORY_BUILD}`);
      expect(command).toContain(`SOFTWARE_FACTORY_PARENT_SOURCE_REVISION=${process.env.SOFTWARE_FACTORY_SOURCE_REVISION}`);
      expect(JSON.parse(readFileSync(fixture.record, 'utf8'))).toMatchObject({
        factory_build: process.env.SOFTWARE_FACTORY_BUILD,
        factory_source_revision: process.env.SOFTWARE_FACTORY_SOURCE_REVISION,
      });
      expect(command).toContain('sdlc-herdr-orchestrator/SKILL.md');
      const pinned = fixture;
      process.env.SOFTWARE_FACTORY_DELIVERY_RECORD = pinned.record;
      process.env.SOFTWARE_FACTORY_TICKET_ID = pinned.ticket;
      const round = join(pinned.root, 'tests/slice-02/round-03');
      const attempt = join(round, 'review/fresh-b/attempt-01');
      mkdirSync(attempt, { recursive: true });
      const dispatch = join(attempt, 'dispatch.md');
      const submit = (path: string) => context.with(trace.setSpan(context.active(), span), () => tools.get('herdr_spawn')!.execute('call',
        { name: 'reviewer_b', dispatch: path, role: 'review', assignment_role: 'reviewer', review_mode: 'fresh',
          assignment_id: 'test-review-b', gate: 'tests', round: '3', round_scope: 'slice-02', attempt: '1' },
        undefined, undefined, { cwd: pinned.worktree }));
      await expect(submit(pinned.dispatch)).rejects.toThrow('Structured dispatch requires round_record');
      writeFileSync(dispatch, 'review assignment');
      await expect(submit(dispatch)).rejects.toThrow('Write the round record');
      writeFileSync(join(round, 'round.md'), 'recorded attempt');
      failReviewPrompt = true;
      await expect(submit(dispatch)).rejects.toThrow('inspect before retrying');
      failReviewPrompt = false;
      await expect(submit(dispatch)).rejects.toThrow('already reserved');
      writeFileSync(join(attempt, 'verdict.md'), 'original verdict written before indexing');
      await expect(submit(dispatch)).rejects.toThrow('An original outcome already exists');
      expect(calls.filter(call => call[2] === 'prompt')).toHaveLength(2);
    } else if (role) {
      expect(JSON.parse(response.content[0].text)).toEqual({ name: 'ticket_a', pane: 'w7:p13' });
      expect(JSON.parse(overflow!.content[0].text)).toEqual({ name: 'ticket_b', pane: 'w7:p2' });
      const split = calls.filter(call => call[1] === 'pane' && call[2] === 'split');
      expect(split).toHaveLength(1);
      expect(split[0].slice(3, 6)).toEqual(['w7:p11', '--direction', 'down']);
      expect(split[0]).toContain('SOFTWARE_FACTORY_ASSIGNMENT_ID=code-1-review-ticket_a');
      expect(calls.find(call => call[1] === 'tab' && call[2] === 'create')).toContain('SOFTWARE_FACTORY_ASSIGNMENT_ID=code-1-review-ticket_b');
      expect(calls.find(call => call[1] === 'tab' && call[2] === 'create')).toContain('Review 2');
      const workerSessions = calls.filter(call => call[1] === 'pane' && call[2] === 'run')
        .map(call => /--session-id=([a-f0-9-]{36})/.exec(call[4])?.[1]);
      expect(workerSessions.every(Boolean)).toBe(true);
      expect(new Set(workerSessions).size).toBe(2);
    } else {
      expect(JSON.parse(response.content[0].text)).toEqual({ name: 'ticket_a', pane: 'w7:p2' });
      const create = calls.find(call => call[1] === 'tab' && call[2] === 'create');
      expect(create).toContain('Implementation');
      expect(create).toContain('--no-focus');
      expect(create).toContain('SOFTWARE_FACTORY_ASSIGNMENT_ID=code-1-review-ticket_a');
    }
    expect(command).not.toContain('OTEL_EXPORTER_OTLP_TRACES_HEADERS');
    const routes = calls.filter(call => call[2] === 'rename').flatMap(call => call.slice(3));
    for (const call of calls.filter(call => call[2] === 'prompt')) expect(routes).toContain(call[3]);
    expect(calls.find(call => call[1] === 'agent' && call[2] === 'prompt')![4]).toContain(isTicket ? fixture.dispatch : '/code/round-01/');
  }
  span.end();
  const launch = exporter.getFinishedSpans().find(item => item.name === 'factory.launch');
  expect(launch?.attributes['software_factory.execution_status']).toBe(failPrompt ? 'unknown' : 'submitted');
  expect(launch?.attributes['software_factory.attempt']).toBe(Number(params.attempt));
  await provider.shutdown();
});

test.each(['partial', 'wrong-workspace', 'wrong-worktree', 'wrong-repository', 'wrong-branch', 'split-failure', 'branch-drift', 'handover-drift', 'valid'])('retry verifies its existing workspace: %s', async (scenario) => {
  process.env.HERDR_ENV = '1';
  process.env.SOFTWARE_FACTORY_RUN_ID = 'a'.repeat(32);
  delete process.env.SOFTWARE_FACTORY_TRACEPARENT;
  delete process.env.SOFTWARE_FACTORY_WORKER_NAME;
  const fixture = setupLayout(2);
  acquireSchedule(fixture.planning);
  const calls: string[][] = [];
  let drift = scenario === 'handover-drift';
  spyOn(Bun, 'spawn').mockImplementation(((args: string[], options?: { env?: typeof process.env }) => {
    if (drift && args.includes('handover')) {
      drift = false;
      Bun.spawnSync(['git', '-C', fixture.worktree, 'branch', '-m', 'unexpected']);
    }
    if (args[0] === 'python3') return layoutProcess(args, options);
    calls.push(args);
    const cmd = args.slice(1, 3).join(' ');
    if (cmd === 'pane split' && calls.filter(call => call[2] === 'split').length === 1) {
      if (scenario === 'split-failure') return { stdout: '', stderr: 'split failed', exited: Promise.resolve(1) };
      if (scenario === 'branch-drift') Bun.spawnSync(['git', '-C', fixture.worktree, 'branch', '-m', 'unexpected']);
    }
    const result = cmd === 'workspace get' ? { workspace: { workspace_id: 'w7', worktree: { checkout_path: scenario === 'wrong-worktree' ? '/other' : fixture.worktree, is_linked_worktree: true } } }
      : cmd === 'pane get' ? { pane: { pane_id: 'w7:p1', workspace_id: scenario === 'wrong-workspace' ? 'w8' : 'w7' } }
      : cmd === 'pane split' ? { pane: { pane_id: 'w7:p2', workspace_id: 'w7' } }
      : cmd === 'agent get' ? idleAgent(calls, args[3]) : {};
    return { stdout: JSON.stringify({ result }), stderr: '', exited: Promise.resolve(0) };
  }) as typeof Bun.spawn);
  type Tool = { name: string; execute: (id: string, params: Record<string, string>) => Promise<{ content: { text: string }[] }> };
  const tools = new Map<string, Tool>();
  const host = { on: () => {}, registerTool: (tool: Tool) => tools.set(tool.name, tool), zod: z };
  factory(host as unknown as Parameters<typeof factory>[0]);
  const provider = new TracerProvider();
  trace.setGlobalTracerProvider(provider);
  context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable());
  const span = provider.getTracer('test').startSpan('factory');
  const params: Record<string, string> = { name: 'ticket_b', ticket: fixture.ticket, repository: fixture.repository, branch: 'feature/pay',
    base: 'main', dispatch: fixture.dispatch, factory_run: fixture.factory_run, attempt: '2', workspace: 'w7', pane: 'w7:p1' };
  if (scenario !== 'partial') params.worktree = fixture.worktree;
  writeTicketDispatch({ ...fixture, dispatch: join(dirname(fixture.record), 'ticket-dispatch.md') }, 'ticket_a');
  const cli = (action: string, ...args: string[]) => {
    const proc = Bun.spawnSync(['python3', fileURLToPath(new URL('../../bin/factory', import.meta.url)),
      '--root', fixture.worktree, 'run', action, ...args]);
    if (!proc.success) throw new Error(proc.stdout.toString() + proc.stderr.toString());
    return JSON.parse(proc.stdout.toString()).data;
  };
  cli('init', process.env.SOFTWARE_FACTORY_RUN_ID!, fixture.ticket, '--record', fixture.record, '--owner', 'ticket_a');
  if (scenario === 'wrong-repository') params.repository = fixture.planning;
  if (scenario === 'wrong-branch') Bun.spawnSync(['git', '-C', fixture.worktree, 'branch', '-m', 'unexpected']);
  writeTicketDispatch(fixture, 'ticket_b', { attempt: 2, outcome: join(dirname(fixture.record), 'outcome-02.md'),
    repository: params.repository });
  const run = () => tools.get('herdr_ticket_spawn')!.execute('call', params, undefined, undefined, { cwd: fixture.planning });
  if (scenario === 'split-failure' || scenario === 'branch-drift' || scenario === 'handover-drift') {
    await expect(context.with(trace.setSpan(context.active(), span), run)).rejects.toThrow('prepare replacement');
    expect(existsSync(`${fixture.dispatch}.launch.json`)).toBe(false);
    expect(calls.some(call => call[2] === 'run' || call[2] === 'prompt')).toBe(false);
    if (scenario !== 'split-failure') Bun.spawnSync(['git', '-C', fixture.worktree, 'branch', '-m', 'feature/pay']);
    expect(cli('resume-check', fixture.record).owner).toBe('ticket_a');
    await context.with(trace.setSpan(context.active(), span), run);
    expect(cli('resume-check', fixture.record).owner).toBe('ticket_b');
    expect(calls.filter(call => call[2] === 'prompt')).toHaveLength(1);
  } else if (scenario !== 'valid') {
    await expect(context.with(trace.setSpan(context.active(), span), run)).rejects.toThrow();
    expect(calls.some(call => call[1] === 'pane' && (call[2] === 'split' || call[2] === 'run'))).toBe(false);
  } else {
    const results = await context.with(trace.setSpan(context.active(), span), () => Promise.allSettled([run(), run()]));
    const success = results.find(result => result.status === 'fulfilled');
    const failure = results.find(result => result.status === 'rejected');
    expect(failure?.reason.message).toContain('already reserved');
    expect(cli('resume-check', fixture.record).owner).toBe('ticket_b');
    const response = success!.value;
    expect(calls.filter(call => call[2] === 'split')).toHaveLength(1);
    expect(calls.filter(call => call[2] === 'prompt')).toHaveLength(1);
    expect(JSON.parse(response.content[0].text)).toMatchObject({ name: 'ticket_b', ticket: 'PAY-1', workspace: 'w7',
      pane: 'w7:p2', worktree: fixture.worktree, delivery: { record: fixture.record,
        access: { dispatch: fixture.dispatch, planning: { writes: { outcome: join(dirname(fixture.record), 'outcome-02.md') } } } } });
    const split = calls.find(call => call[1] === 'pane' && call[2] === 'split')!;
    expect(split).toContain('w7:p1');
    expect(split).toContain(fixture.worktree);
    expect(split).toContain('SOFTWARE_FACTORY_TICKET_ID=PAY-1');
    expect(calls.find(call => call[1] === 'pane' && call[2] === 'run')![3]).toBe('w7:p2');
    expect(calls.find(call => call[1] === 'pane' && call[2] === 'run')![4]).toContain('SOFTWARE_FACTORY_ASSIGNMENT_ID=ticket-1');
    const claim = JSON.parse(readFileSync(`${fixture.dispatch}.launch.json`, 'utf8'));
    const replacement = calls.find(call => call[2] === 'run')![4];
    expect(replacement).toContain(`SOFTWARE_FACTORY_EXECUTION_ID=${claim.execution_id}`);
    expect(replacement).toContain('SOFTWARE_FACTORY_EXECUTION_GENERATION=2');
    expect(replacement).toContain(`SOFTWARE_FACTORY_EXECUTION_DISPATCH=${fixture.dispatch}`);
    expect(existsSync(`${fixture.dispatch}.execution.active.json`)).toBe(true);
    expect(calls.find(call => call[1] === 'pane' && call[2] === 'run')![4]).toContain(`SOFTWARE_FACTORY_FEEDBACK_ROOT=${dirname(dirname(fixture.factory_run))}/feedback`);
    expect(calls.find(call => call[1] === 'pane' && call[2] === 'run')![4]).not.toContain('--model=');
    expect(calls.some(call => call[1] === 'worktree' && call[2] === 'create')).toBe(false);
  }
  span.end();
  await provider.shutdown();
});

test('dispatched ticket sessions cannot bind standalone, even if the locator is missing', () => {
  process.env.SOFTWARE_FACTORY_COMPONENT = 'ticket_orchestrator';
  delete process.env.SOFTWARE_FACTORY_DELIVERY_RECORD;
  delete process.env.SOFTWARE_FACTORY_TRACEPARENT;
  const names = new Set<string>();
  factory({ on: () => {}, registerTool: ({ name }: { name: string }) => names.add(name),
    zod: z } as unknown as Parameters<typeof factory>[0]);
  expect(names.has('factory_telemetry')).toBe(true);
  expect(names.has('factory_bind_delivery')).toBe(false);
});

test.each(['missing', 'mismatched', 'matched', 'ambiguous-create'])('standalone contextual dispatch handles %s startup', async acknowledgment => {
  const run = 'a'.repeat(32);
  Object.assign(process.env, { HERDR_ENV: '1', HERDR_WORKSPACE_ID: 'w7', SOFTWARE_FACTORY_RUN_ID: run });
  for (const key of ['TRACEPARENT', 'WORKER_NAME', 'TICKET_ID', 'DELIVERY_RECORD']) delete process.env[`SOFTWARE_FACTORY_${key}`];
  const fixture = setupLayout();
  const standalone = Bun.spawnSync(['python3', fileURLToPath(new URL('../../bin/factory-run-layout', import.meta.url)),
    'pin', run, fixture.ticket, fixture.worktree]);
  if (!standalone.success) throw new Error(standalone.stderr.toString());
  const { record } = JSON.parse(standalone.stdout.toString());
  const calls: string[][] = [];
  let start = '';
  let session = '';
  let failTabLookup = acknowledgment === 'matched';
  const digest = (path: string) => createHash('sha256').update(readFileSync(path)).digest('hex');
  let decision: Record<string, unknown> = { action: 'start', token: 'a'.repeat(64), name: 'reviewer_a' };
  let inspected: Record<string, string>;
  let refusePrompt = false;
  spyOn(Bun, 'spawn').mockImplementation(((args: string[], options?: { env?: typeof process.env }) => {
    const ok = (data: object) => ({ stdout: JSON.stringify({ ok: true, data }), stderr: '', exited: Promise.resolve(0) });
    if (args[4] === 'dispatch' && args[5] === 'inspect') return ok({ ...inspected, sha256: digest(args[6]!) });
    if (args[4] === 'review' && args[5] === 'resolve') return ok(decision);
    if (args[4] === 'dispatch' && args[5] === 'reserve') {
      const { dispatch, verdict, name, assignment_id } = inspected;
      expect(args.slice(6)).toEqual([dispatch, '--digest', digest(dispatch), '--review-token', decision.token]);
      writeFileSync(`${dispatch}.launch.json`, JSON.stringify({ dispatch, outcome: verdict, name, assignment: assignment_id,
        execution_id: randomUUID(), generation: 1 }), { flag: 'wx' });
      return ok({ ...inspected, review_decision: decision });
    }
    if (args[4] === 'execution' && args[5] === 'activate') return ok({});
    if (args[0] === 'python3') return layoutProcess(args, options);
    calls.push(args);
    const cmd = args.slice(1, 3).join(' ');
    if (cmd === 'tab list' && failTabLookup) {
      failTabLookup = false;
      return { stdout: '', stderr: 'inventory unavailable', exited: Promise.resolve(1) };
    }
    if (cmd === 'tab create') {
      start = args.find(arg => arg.startsWith('SOFTWARE_FACTORY_REVIEW_START='))?.split('=')[1] ?? '';
      session = args.find(arg => arg.startsWith('SOFTWARE_FACTORY_REVIEW_SESSION='))?.split('=')[1] ?? '';
      if (acknowledgment === 'ambiguous-create') {
        return { stdout: '', stderr: 'pane creation timed out', exited: Promise.resolve(1) };
      }
    }
    if (cmd === 'agent prompt' && refusePrompt) return { stdout: '', stderr: 'submission timed out', exited: Promise.resolve(1) };
    if (cmd === 'pane run' && start && acknowledgment !== 'missing') {
      const stat = readFileSync(`/proc/${process.pid}/stat`, 'utf8');
      writeFileSync(`${start}.host.json`, JSON.stringify({
        pane: 'w7:p2', name: inspected.name, workspace: 'w7', session: acknowledgment === 'matched' ? session : 'other-session',
        reservationDigest: digest(start), instance: { pid: process.pid, start: stat.slice(stat.lastIndexOf(') ') + 2).split(' ')[19],
          scope: `${readFileSync('/proc/sys/kernel/random/boot_id', 'utf8').trim()}/${readlinkSync('/proc/self/ns/pid')}` },
      }));
    }
    const result = cmd === 'tab list' ? { tabs: [] } : cmd === 'tab create' ? { root_pane: { pane_id: 'w7:p2' } }
      : cmd === 'agent get' ? { agent: { name: agentName('reviewer_a', 'w7:p2'), agent_status: 'idle', pane_id: 'w7:p2', workspace_id: 'w7',
        agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'id', value: session } } } : {};
    return { stdout: JSON.stringify({ result }), stderr: '', exited: Promise.resolve(0) };
  }) as typeof Bun.spawn);
  type Tool = { name: string; execute: (id: string, params: Record<string, string>, signal: undefined,
    update: undefined, ctx: { cwd: string }) => Promise<{ content: { text: string }[] }> };
  const tools = new Map<string, Tool>();
  factory({ on: () => {}, registerTool: (tool: Tool) => tools.set(tool.name, tool),
    zod: z } as unknown as Parameters<typeof factory>[0]);
  const exporter = new InMemorySpanExporter();
  const provider = new TracerProvider({ spanProcessors: [new SimpleSpanProcessor({ exporter })] });
  trace.setGlobalTracerProvider(provider);
  context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable());
  const span = provider.getTracer('test').startSpan('factory');
  const execute = (name: string, params: Record<string, string>, cwd = fixture.worktree) => context.with(
    trace.setSpan(context.active(), span), () => tools.get(name)!.execute('call', params, undefined, undefined, { cwd }));
  await expect(execute('herdr_spawn', { name: 'unbound', dispatch: fixture.dispatch })).rejects.toThrow('verified delivery pin');
  await expect(execute('herdr_review_continue', { name: 'unbound', dispatch: fixture.dispatch })).rejects.toThrow('verified delivery pin');
  expect(calls).toHaveLength(0);
  await expect(execute('factory_bind_delivery', { record }, fixture.planning)).rejects.toThrow('does not match');
  const bound = await execute('factory_bind_delivery', { record });
  expect(JSON.parse(bound.content[0].text)).toMatchObject({ ticket: fixture.ticket, delivery_root: fixture.root });
  const review_binding_id = 'b'.repeat(64);
  const pair = await execute('factory_telemetry', { kind: 'review_pair', record: JSON.stringify({
    gate: 'code', round: '1', review_binding_id, expected_modes: 'contextual,fresh', review_policy_version: 'sdlc-v1',
  }) });
  const pairSpan = exporter.getFinishedSpans().find(item => item.name === 'factory.review_pair');
  expect(pairSpan?.attributes['software_factory.ticket.id']).toBe(fixture.ticket);
  const round = join(fixture.root, 'code/round-01');
  const attempt = join(round, 'review/contextual-a/attempt-01');
  mkdirSync(attempt, { recursive: true });
  const dispatch = join(attempt, 'dispatch.md');
  const verdict = join(attempt, 'verdict.md');
  writeFileSync(join(round, 'round.md'), 'recorded attempt');
  writeFileSync(dispatch, 'review assignment');
  const unmanaged = { name: 'reviewer_a', role: 'review', assignment_role: 'reviewer', review_mode: 'contextual',
    assignment_id: 'code-a', gate: 'code', round: '1', attempt: '1', dispatch };
  const params = { ...unmanaged, review_scope: 'ticket', review_binding_id, review_pair_id: pair.content[0].text, verdict };
  inspected = { ...params, round_record: join(round, 'round.md'), record, run, ticket: fixture.ticket, workflow_mode: 'full' };
  const resolve = () => execute('herdr_review_continue', { dispatch: inspected.dispatch });
  await expect(execute('herdr_spawn', unmanaged)).rejects.toThrow('herdr_review_continue');
  process.env.SOFTWARE_FACTORY_TICKET_ID = 'WRONG-1';
  await expect(execute('herdr_spawn', params)).rejects.toThrow('does not match the active run and ticket');
  process.env.SOFTWARE_FACTORY_TICKET_ID = fixture.ticket;
  await expect(execute('herdr_spawn', { ...params, verdict: join(attempt, 'wrong.md') })).rejects.toThrow('does not match the pinned attempt');
  await expect(execute('herdr_spawn', params)).rejects.toThrow('requires a structured dispatch');
  expect(calls).toHaveLength(0);
  if (acknowledgment === 'matched') {
    const initial = decision;
    decision = { action: 'hold', reason: 'ambiguous predecessor' };
    await expect(resolve()).rejects.toThrow('ambiguous predecessor');
    expect(calls).toHaveLength(0);
    decision = initial;
    await expect(resolve()).rejects.toThrow('inventory unavailable');
    expect(calls.map(call => call.slice(1, 3))).toEqual([['tab', 'list']]);
    expect(existsSync(`${dispatch}.launch.json`)).toBe(false);
    // The exact assignment can start once inventory becomes available.
  }
  const launch = resolve();
  if (acknowledgment === 'ambiguous-create') {
    await expect(launch).rejects.toThrow('pane creation timed out');
    expect(existsSync(`${dispatch}.launch.json`)).toBe(true);
    expect(existsSync(`${start}.not-submitted.json`)).toBe(false);
    await expect(resolve()).rejects.toThrow('reservation already exists');
    expect(calls.map(call => call.slice(1, 3))).toEqual([['tab', 'list'], ['tab', 'create'], ['tab', 'list']]);
    span.end();
    await provider.shutdown();
    return;
  }
  if (acknowledgment === 'matched') {
    const worker = await launch;
    expect(JSON.parse(worker.content[0].text).review_reservation).toBe(start);
    expect(calls.filter(call => call[2] === 'prompt')).toHaveLength(1);
    const contextualSession = session;
    const contextualStart = start;
    const freshAttempt = join(round, 'review/fresh-b/attempt-01');
    mkdirSync(freshAttempt, { recursive: true });
    const freshDispatch = join(freshAttempt, 'dispatch.md');
    writeFileSync(freshDispatch, 'Current bound inputs only.');
    const fresh = { ...unmanaged, name: 'reviewer_b', assignment_id: 'code-b', review_mode: 'fresh', dispatch: freshDispatch };
    const before = calls.length;
    await execute('herdr_spawn', fresh);
    const freshCalls = calls.slice(before);
    expect(freshCalls.flat().some(arg => arg.includes('SOFTWARE_FACTORY_REVIEW_START=') || arg.includes('SOFTWARE_FACTORY_REVIEW_SESSION='))).toBe(false);
    const command = freshCalls.find(call => call[2] === 'run')![4];
    expect(command).toContain('--session-id=');
    expect(command).not.toContain(contextualSession);
    expect(freshCalls.find(call => call[2] === 'prompt')?.[4]).toBe(`Read and follow the dispatch file ${freshDispatch}. Reply only with its assigned outcome path and status.`);
    start = contextualStart;
    const advance = (n: number, replace: boolean) => {
      const prior = inspected;
      const control = dirname(start);
      const receipt = join(control, `${prior.assignment_id}.1.settled.json`);
      writeFileSync(prior.verdict, `original-${n}`);
      writeFileSync(receipt, JSON.stringify({ reservationDigest: digest(start), verdictDigest: digest(prior.verdict) }));
      const next = join(fixture.root, `code/round-0${n}`);
      const attempt = join(next, 'review/contextual-a/attempt-01');
      mkdirSync(attempt, { recursive: true });
      inspected = { ...prior, name: replace ? 'new_reviewer' : prior.name, round: String(n), assignment_id: `next-${n}`,
        dispatch: join(attempt, 'dispatch.md'), verdict: join(attempt, 'verdict.md'), round_record: join(next, 'round.md') };
      writeFileSync(inspected.dispatch, `review ${n}`);
      writeFileSync(inspected.round_record, `record ${n}`);
      decision = { action: replace ? 'replace' : 'continue', token: digest(inspected.dispatch), name: inspected.name,
        session: contextualSession, pane: 'w7:p3', host_start: contextualStart, host_digest: digest(`${contextualStart}.host.json`),
        restart_from: start, preceding_reservation_digest: digest(start), preceding_verdict_digest: digest(prior.verdict),
        settlement_digest: digest(receipt), ...(replace ? { restart_reason: 'pane_lost' } : {}) };
      return join(control, `${prior.assignment_id}.1.next.json`);
    };
    const continued = advance(2, false);
    const retained = JSON.parse((await resolve()).content[0]!.text);
    expect(retained).toMatchObject({ pane: 'w7:p3', host_session_id: contextualSession, review_reservation: continued });
    expect(calls.at(-1)?.slice(0, 4)).toEqual(['herdr', 'agent', 'prompt', 'w7:p3']);
    expect(JSON.parse(readFileSync(`${inspected.dispatch}.launch.host.json`, 'utf8'))).toMatchObject({
      pane: 'w7:p3', id: contextualSession });
    start = continued;
    const replaced = advance(3, true);
    const priorPrompts = calls.filter(call => call[2] === 'prompt').length;
    refusePrompt = true;
    const results = await Promise.allSettled([resolve(), resolve()]);
    expect(results.every(result => result.status === 'rejected')).toBe(true);
    expect(results.some(result => result.status === 'rejected' && result.reason.message.includes('submission timed out'))).toBe(true);
    expect(calls.filter(call => call[2] === 'prompt')).toHaveLength(priorPrompts + 1);
    expect(JSON.parse(readFileSync(replaced, 'utf8'))).toMatchObject({ name: 'new_reviewer', restart_from: continued,
      restart_reason: 'pane_lost', host_start: replaced, preceding_assignment_id: 'next-2' });
    expect(session).not.toBe(contextualSession);
    expect(existsSync(`${replaced}.not-submitted.json`)).toBe(false);
    await expect(resolve()).rejects.toThrow('reservation already exists');
    expect(calls.filter(call => call[2] === 'prompt')).toHaveLength(priorPrompts + 1);
    start = contextualStart;
  } else {
    await expect(launch).rejects.toThrow('guard did not acknowledge');
    expect(calls.some(call => call[2] === 'prompt')).toBe(false);
    expect(existsSync(`${start}.not-submitted.json`)).toBe(true);
    expect(existsSync(`${dispatch}.launch.json`)).toBe(true);
  }
  expect(JSON.parse(readFileSync(start, 'utf8'))).toMatchObject({ ticket: fixture.ticket, dispatch, verdict });
  expect(calls.find(call => call[2] === 'create')).toContain('SOFTWARE_FACTORY_TICKET_ID=PAY-1');
  span.end();
  await provider.shutdown();
});
