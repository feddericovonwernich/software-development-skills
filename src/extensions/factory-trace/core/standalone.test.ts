import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { createHash, randomUUID } from 'node:crypto';
import { z } from 'zod';
import { existsSync, mkdirSync, readFileSync, readlinkSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { context, trace } from '@opentelemetry/api';
import { InMemorySpanExporter, SimpleSpanProcessor, TracerProvider } from '@opentelemetry/sdk-trace';
import factory from '../index';
import { layoutProcess, removeScratch, setupLayout, unheldName } from './launch-fixture.test';

const saved = { ...process.env };
afterEach(() => {
  mock.restore(); context.disable(); trace.disable(); process.env = { ...saved };
  removeScratch();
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
  const standalone = Bun.spawnSync(['python3', fileURLToPath(new URL('../../../bin/factory-run-layout', import.meta.url)),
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
    if (unheldName(args)) return unheldName(args)!;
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
      : cmd === 'agent get' ? { agent: { name: 'reviewer_a', agent_status: 'idle', pane_id: 'w7:p2', workspace_id: 'w7',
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
    expect(calls.map(call => call.slice(1, 3))).toEqual([['agent', 'get'], ['tab', 'list']]);
    expect(existsSync(`${dispatch}.launch.json`)).toBe(false);
    // The exact assignment can start once inventory becomes available.
  }
  const launch = resolve();
  if (acknowledgment === 'ambiguous-create') {
    await expect(launch).rejects.toThrow('pane creation timed out');
    expect(existsSync(`${dispatch}.launch.json`)).toBe(true);
    expect(existsSync(`${start}.not-submitted.json`)).toBe(false);
    await expect(resolve()).rejects.toThrow('reservation already exists');
    expect(calls.map(call => call.slice(1, 3))).toEqual([['agent', 'get'], ['tab', 'list'], ['tab', 'create'],
      ['agent', 'get'], ['tab', 'list']]);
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
    // An unstructured attempt has no reservation: another harness's model, or another model of its own harness, is
    // refused before anything is claimed or launched, so the same attempt then launches (ADR-034).
    for (const model of ['claude-opus-5-5', 'openai-codex/gpt-6.2-sol']) {
      const prior = calls.length;
      await expect(execute('herdr_spawn', { ...fresh, model })).rejects.toThrow('factory routing');
      expect(calls.slice(prior).some(call => call[1] === 'pane' || call[1] === 'agent')).toBe(false);
    }
    // Only a reviewer names a review mode, which picks a reviewer's seat and harness: an author naming one is
    // refused with or without a model, before anything is claimed.
    for (const model of [undefined, 'claude-sonnet-5-5']) {
      const prior = calls.length;
      await expect(execute('herdr_spawn', { ...fresh, assignment_role: 'author', role: 'implementation',
        review_mode: 'independent', ...(model ? { model } : {}) })).rejects.toThrow('Only a reviewer');
      expect(calls.slice(prior).some(call => call[1] === 'pane' || call[1] === 'agent')).toBe(false);
    }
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
