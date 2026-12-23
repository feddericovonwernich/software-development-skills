import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { z } from 'zod';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { context, trace } from '@opentelemetry/api';
import { InMemorySpanExporter, SimpleSpanProcessor, TracerProvider } from '@opentelemetry/sdk-trace';
import factory from '../index';
import { requireUnusedName } from './runtime';
import { acquireSchedule, allowStart, idleAgent, layoutProcess, removeScratch, setupLayout, unheldName, writeTicketDispatch } from './launch-fixture.test';
import { reviewerB, ticketOrchestrator, worker } from '../../../../resources/factory-models.json';

const saved = { ...process.env };
afterEach(() => {
  mock.restore(); context.disable(); trace.disable(); process.env = { ...saved };
  removeScratch();
});

// ADR-044: a session's Herdr name is its factory name, so a live holder refuses the launch instead of a renamed twin.
test.each(['free', 'held', 'unreachable'])('a launch asks Herdr whether its name is free: %s', async state => {
  const calls: string[][] = [];
  spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
    calls.push(args);
    if (state === 'free') return unheldName(args)!;
    if (state === 'unreachable') return { stdout: '', stderr: 'server not running', exited: Promise.resolve(1) };
    return { stdout: JSON.stringify({ result: { agent: { pane_id: 'w3:p4' } } }), stderr: '', exited: Promise.resolve(0) };
  }) as typeof Bun.spawn);
  const checked = requireUnusedName('dem-t-001-code-s01-a-1');
  if (state === 'free') await expect(checked).resolves.toBeUndefined();
  else await expect(checked).rejects.toThrow(state === 'held' ? 'already live in pane w3:p4' : 'server not running');
  expect(calls).toEqual([['herdr', 'agent', 'get', 'dem-t-001-code-s01-a-1']]);
});

test.each([
  ['herdr_ticket_spawn', false, ticketOrchestrator, undefined, undefined],
  ['herdr_ticket_spawn', true, ticketOrchestrator, undefined, undefined],
  ['herdr_spawn', false, worker, undefined, undefined],
  ['herdr_spawn', false, reviewerB, 'review', undefined],
  ['herdr_ticket_spawn', false, ticketOrchestrator, undefined, { field: 'orchestrator', value: 'other-worker' }],
  ['herdr_ticket_spawn', false, ticketOrchestrator, undefined, { field: 'assignment', value: 'a'.repeat(97) }],
  ['herdr_ticket_spawn', false, ticketOrchestrator, undefined, { field: 'run', value: 'b'.repeat(32) }],
  ['herdr_ticket_spawn', false, ticketOrchestrator, undefined, { field: 'ticket', value: 'PAY-2' }],
  ['herdr_ticket_spawn', false, ticketOrchestrator, undefined, { field: 'attempt', value: 2 }],
  ['herdr_ticket_spawn', false, ticketOrchestrator, undefined, { field: 'repository', value: 'other' }],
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
  if (isTicket) allowStart(fixture);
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
  const git = (...args: string[]) => expect(Bun.spawnSync(['git', '-C', fixture.worktree, ...args]).exitCode).toBe(0);
  if (failPrompt) { // It starts over (ADR-047): only the launch may make its branch.
    git('switch', '-q', '--detach');
    git('branch', '-qD', 'feature/pay');
  }
  const calls: string[][] = [];
  let reviewPanes = 3;
  let failReviewPrompt = false;
  spyOn(Bun, 'spawn').mockImplementation(((args: string[], options?: { env?: typeof process.env }) => {
    if (args[0] === 'python3') return layoutProcess(args, options);
    calls.push(args);
    if (unheldName(args)) return unheldName(args)!;
    const cmd = args.slice(1, 3).join(' ');
    if (cmd === 'worktree create' && failPrompt) git('switch', '-q', '-c', 'feature/pay');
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
    mismatch ? { [mismatch.field]: mismatch.field === 'repository' ? fixture.planning : mismatch.value }
      : failPrompt ? { base_revision: 'a'.repeat(40) } : {});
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
    const created = calls.find(call => call[1] === 'worktree')!;
    expect(created[created.indexOf('--base') + 1]).toBe('a'.repeat(40)); // One that starts over (ADR-047).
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
      expect(calls.find(call => call[2] === 'rename')!.slice(3)).toEqual([launch.pane, launch.name]);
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
      expect(calls[0]).toEqual(['herdr', 'agent', 'get', params.name]);
      expect(calls[1]).toEqual(['herdr', 'worktree', 'create', '--cwd', params.repository, '--branch', params.branch, '--base', params.base, '--label', params.ticket, '--no-focus']);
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
