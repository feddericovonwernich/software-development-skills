import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { z } from 'zod';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { context, trace } from '@opentelemetry/api';
import { TracerProvider } from '@opentelemetry/sdk-trace';
import factory from '../index';
import { acquireSchedule, idleAgent, layoutProcess, removeScratch, setupLayout, unheldName, writeTicketDispatch } from './launch-fixture.test';

const saved = { ...process.env };
afterEach(() => {
  mock.restore(); context.disable(); trace.disable(); process.env = { ...saved };
  removeScratch();
});

test.each(['partial', 'wrong-workspace', 'wrong-worktree', 'wrong-repository', 'wrong-branch', 'split-failure', 'branch-drift', 'handover-drift', 'wrong-model', 'valid'])('retry verifies its existing workspace: %s', async (scenario) => {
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
    if (unheldName(args)) return unheldName(args)!;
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
  const intake = { id: 'PAY-R-001' };  // This checkout has no planning notes: the delivery waits for its intake (ADR-046).
  writeTicketDispatch({ ...fixture, dispatch: join(dirname(fixture.record), 'ticket-dispatch.md') }, 'ticket_a', { intake });
  const cli = (action: string, ...args: string[]) => {
    const proc = Bun.spawnSync(['python3', fileURLToPath(new URL('../../../bin/factory', import.meta.url)),
      '--root', fixture.worktree, 'run', action, ...args]);
    if (!proc.success) throw new Error(proc.stdout.toString() + proc.stderr.toString());
    return JSON.parse(proc.stdout.toString()).data;
  };
  cli('init', process.env.SOFTWARE_FACTORY_RUN_ID!, fixture.ticket, '--record', fixture.record, '--owner', 'ticket_a');
  if (scenario === 'wrong-repository') params.repository = fixture.planning;
  // A model the ticket seat's harness does not run: refused before the replacement claims or takes the ticket.
  if (scenario === 'wrong-model') params.model = 'claude-opus-5-5';
  if (scenario === 'wrong-branch') Bun.spawnSync(['git', '-C', fixture.worktree, 'branch', '-m', 'unexpected']);
  writeTicketDispatch(fixture, 'ticket_b', { attempt: 2, outcome: join(dirname(fixture.record), 'outcome-02.md'),
    repository: params.repository, intake });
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
  } else if (scenario === 'wrong-model') {
    await expect(context.with(trace.setSpan(context.active(), span), run)).rejects.toThrow('factory routing');
    expect(existsSync(`${fixture.dispatch}.launch.json`)).toBe(false);
    expect(cli('resume-check', fixture.record).owner).toBe('ticket_a');
    expect(calls).toHaveLength(0);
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
