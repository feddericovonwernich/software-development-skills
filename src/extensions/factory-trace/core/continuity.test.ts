import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { context, trace } from '@opentelemetry/api';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setImmediate } from 'node:timers/promises';
import { installContinuity, recordLaunchHost } from './continuity';
import { reviewPrompt } from './continuation';
import { workerPrompt } from './retirement';
import extension from '../index';
import { ompHost } from '../omp/host';
import { unheldName } from './launch-fixture.test';

const env = { ...process.env };
afterEach(() => {
  mock.restore();
  context.disable();
  process.env = { ...env };
});

function located(agent: { pane_id: string; agent_status: string }, exited = Promise.resolve(0)) {
  return { exited, stderr: '', stdout: JSON.stringify({ ok: true, data: { pane: agent.pane_id,
    status: agent.agent_status, agent: { cwd: '/planning', ...agent } } }) };
}

function coordinator(component = 'factory_orchestrator') {
  Object.assign(process.env, { SOFTWARE_FACTORY_RUN_ID: 'run-1', HERDR_ENV: '1', HERDR_PANE_ID: 'w1:p1' });
  delete process.env.SOFTWARE_FACTORY_DELIVERY_RECORD;
  const hooks: Record<string, Function> = {};
  const notices: string[] = [];
  const messages: unknown[] = [];
  const entries: unknown[] = [];
  let terminal: (() => void) | undefined;
  const commands: Record<string, Function> = {};
  const state = { pending: false, idle: true, draft: '', session: 'factory-1' };
  const ctx = { cwd: '/planning', hasUI: true, mode: 'tui', agent: { kind: 'main' },
    sessionManager: { getSessionId: () => state.session, getSessionFile: () => '/session.jsonl', getEntries: () => entries },
    isIdle: () => state.idle, hasPendingMessages: () => state.pending,
    ui: { getEditorText: () => state.draft, notify: (text: string) => notices.push(text),
      onTerminalInput: (fn: () => void) => { terminal = fn; return () => { if (terminal === fn) terminal = undefined; }; } } };
  const pi = { on: (name: string, fn: Function) => { hooks[name] = fn; },
    registerCommand: (name: string, command: { handler: Function }) => { commands[name] = command.handler; },
    appendEntry: (customType: string, data: unknown) => entries.push({ type: 'custom', customType, data }),
    sendMessage: (message: unknown, options: unknown) => messages.push([message, options]) } as unknown as ExtensionAPI;
  return { hooks, notices, messages, entries, commands, state, ctx, pi, component, key: () => terminal?.(),
    end: (flags = {}) => hooks.agent_end({ messages: [{ role: 'assistant', stopReason: 'stop', content: [] }], ...flags }, ctx) };
}

test('settled coordinator waits on structured child state and then only notifies', async () => {
  const w = coordinator();
  const settled = Promise.withResolvers<number>();
  const calls: string[][] = [];
  const signals: AbortSignal[] = [];
  let reads = 0;
  spyOn(Bun, 'spawn').mockImplementation(((args: string[], options: { signal: AbortSignal }) => {
    calls.push(args);
    signals.push(options.signal);
    if (args[0] === 'herdr') return { exited: args[3] === 'w1:p1' ? Promise.resolve(0) : settled.promise };
    const data = { coordinator: 'idle', coordinator_pane: 'w1:p1', tickets: [reads++ === 0
      ? { ticket: 'demo', attempt: 1, state: 'working', coordinator: 'working', coordinator_pane: 'w2:p1' }
      : { ticket: 'demo', attempt: 1, state: 'handoff_ready', action: 'inspect_ticket_handoff' }] };
    return { exited: Promise.resolve(0), stdout: JSON.stringify({ ok: true, data }) };
  }) as typeof Bun.spawn);
  installContinuity(ompHost(w.pi), '/factory', w.component);
  w.end({ willContinue: true });
  w.end({ awaitingAsyncWork: true });
  expect(calls).toEqual([]);
  w.end();
  await setImmediate();
  expect(calls).toEqual([
    ['herdr', 'agent', 'wait', 'w1:p1', '--timeout', '3000'],
    ['python3', '/factory', '--root', '/planning', 'continuity', 'factory', 'run-1'],
    ['herdr', 'agent', 'wait', 'w2:p1', '--timeout', '20000'],
  ]);
  expect(w.notices).toEqual([]);
  w.end();
  settled.resolve(0);
  await setImmediate();
  expect(calls).toHaveLength(4);
  expect(signals[2].aborted).toBe(true);
  expect(w.notices[0]).toContain('demo/1: inspect_ticket_handoff');
  w.end();
  await setImmediate();
  expect(w.notices).toHaveLength(1);
});

test('stale ticket session, pending user input and uncertain states never wake the coordinator', async () => {
  const w = coordinator('ticket_orchestrator');
  Object.assign(process.env, { SOFTWARE_FACTORY_DELIVERY_RECORD: '/pin', SOFTWARE_FACTORY_ATTEMPT: '2' });
  const data = { coordinator: 'done', coordinator_pane: 'w1:p1', coordinator_session: { id: 'factory-1' },
    ticket_attempt: 2, state: 'attention',
    workers: [{ assignment: 'author-1', attempt: 1, state: 'interrupted', action: 'reconcile_publication' }] };
  let pending = Promise.withResolvers<typeof data>();
  let signal: AbortSignal | undefined;
  installContinuity(ompHost(w.pi), '/factory', w.component, async (_factory, _cwd, args, _pane, abort) => {
    expect(args).toEqual(['delivery', '/pin']);
    signal = abort;
    return pending.promise;
  });
  for (const invalidate of [() => w.hooks.input(), () => w.hooks.session_switch(), () => w.hooks.session_shutdown(),
    () => { w.state.draft = 'incomplete message'; }, () => { w.state.session = 'different'; }]) {
    w.state.draft = '';
    pending = Promise.withResolvers<typeof data>();
    w.end();
    invalidate();
    pending.resolve(data);
    await setImmediate();
    expect(w.notices).toEqual([]);
  }
  w.state.session = 'factory-1';
  for (const override of [{ ticket_attempt: 1 }, { coordinator: 'unknown' }, { state: 'blocked' }, {}]) {
    pending = Promise.withResolvers<typeof data>();
    w.end();
    pending.resolve({ ...data, ...override });
    await setImmediate();
    if (Object.keys(override).length) expect(w.notices).toEqual([]);
  }
  expect(signal?.aborted).toBe(false);
  expect(w.notices).toHaveLength(1);
  expect(w.notices[0]).toContain('author-1/1: reconcile_publication');
});

test('an immutable ready receipt triggers one same-session turn, even across restart', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'factory-wake-'));
  try {
    const outcome = join(dir, 'outcome.md'), receipt = join(dir, 'receipt.json'), dispatch = join(dir, 'dispatch.md');
    const marker = `${dispatch}.continuity.wake.json`;
    writeFileSync(outcome, 'outcome');
    writeFileSync(receipt, 'receipt');
    const sha = (s: string) => new Bun.CryptoHasher('sha256').update(s).digest('hex');
    const wake = { outcome, receipt, dispatch, outcome_sha256: sha('outcome'), receipt_sha256: sha('receipt') };
    const live = { pane_id: 'w8:p6', workspace_id: 'w8', agent_status: 'idle',
      agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'id', value: 'factory-1' } };
    let validation = Promise.resolve(0);
    spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
      expect(args.slice(4, 7)).toEqual(['runtime', 'locate', 'w8:p6']);
      return located(live, validation);
    }) as typeof Bun.spawn);
    const report = async () => ({ coordinator: 'idle', coordinator_pane: 'w8:p6',
      tickets: [{ ticket: 'DEMO-1', attempt: 1, action: 'inspect_ticket_handoff', state: 'handoff_ready', wake }] });
    const w = coordinator();
    installContinuity(ompHost(w.pi), '/factory', w.component, report);

    live.agent_session.value = 'replacement';
    w.end();
    await setImmediate();
    expect(w.messages).toEqual([]);
    live.agent_session.value = w.state.session;
    live.agent_status = 'blocked';
    w.end();
    await setImmediate();
    live.agent_status = 'idle';
    expect(w.messages).toEqual([]);

    await w.commands['factory-continuity']('pause', w.ctx);
    const resumed = coordinator();
    resumed.entries.push(...w.entries);
    installContinuity(ompHost(resumed.pi), '/factory', resumed.component, report);
    resumed.end();
    await setImmediate();
    expect(resumed.messages).toEqual([]);
    await resumed.commands['factory-continuity']('resume', resumed.ctx);
    resumed.end({ messages: [{ role: 'assistant', stopReason: 'aborted', content: [] }] });
    await setImmediate();
    expect(resumed.messages).toEqual([]);

    const checked = Promise.withResolvers<number>();
    validation = checked.promise;
    resumed.end();
    await setImmediate();
    resumed.key();
    checked.resolve(0);
    await setImmediate();
    expect(resumed.messages).toEqual([]);

    writeFileSync(receipt, 'changed');
    resumed.end();
    await setImmediate();
    expect(resumed.messages).toEqual([]);
    writeFileSync(receipt, 'receipt');
    resumed.end();
    resumed.end();
    await setImmediate();
    expect(resumed.messages).toEqual([[expect.objectContaining({ customType: 'software-factory.continuity',
      content: expect.stringContaining('not user authorization') }), { triggerTurn: true }]]);
    expect(JSON.parse(readFileSync(marker, 'utf8'))).toMatchObject({ ...wake, session: 'factory-1' });

    const restarted = coordinator();
    restarted.state.session = live.agent_session.value = 'factory-restarted';
    installContinuity(ompHost(restarted.pi), '/factory', restarted.component, report);
    restarted.end();
    await setImmediate();
    expect(restarted.messages).toEqual([]);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('only the launched ticket pane and session can claim a ready worker on the same pin', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'ticket-wake-'));
  try {
    const dispatch = join(dir, 'dispatch'), outcome = join(dir, 'outcome'), receipt = join(dir, 'receipt');
    writeFileSync(outcome, 'original');
    writeFileSync(receipt, 'receipt');
    const sha = (path: string) => new Bun.CryptoHasher('sha256').update(readFileSync(path)).digest('hex');
    const wake = { dispatch, outcome, receipt, outcome_sha256: sha(outcome), receipt_sha256: sha(receipt) };
    const report = async () => ({ coordinator: 'idle', coordinator_pane: 'w1:p1', ticket_attempt: 1,
      coordinator_session: { id: 'owner', path: '/session.jsonl' }, state: 'attention',
      workers: [{ assignment: 'author', attempt: 1, state: 'settled', action: 'validate_handoff', wake }] });
    for (const [pane, session, file, expected] of [
      ['w1:p2', 'other', '/other.jsonl', 0], ['w1:p2', 'owner', '/session.jsonl', 0],
      ['w1:p1', 'other', '/session.jsonl', 0], ['w1:p1', 'owner', '/other.jsonl', 0],
      ['w1:p1', 'owner', '/session.jsonl', 1],
    ] as const) {
      const w = coordinator('ticket_orchestrator');
      Object.assign(process.env, { HERDR_PANE_ID: pane, SOFTWARE_FACTORY_DELIVERY_RECORD: '/pin', SOFTWARE_FACTORY_ATTEMPT: '1' });
      w.state.session = session;
      w.ctx.sessionManager.getSessionFile = () => file;
      const agent = { pane_id: pane, workspace_id: 'w1', agent_status: 'idle',
        agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'id', value: session } };
      spyOn(Bun, 'spawn').mockImplementation((() => located(agent)) as typeof Bun.spawn);
      installContinuity(ompHost(w.pi), '/factory', w.component, report);
      w.end();
      await setImmediate();
      expect(w.messages).toHaveLength(expected);
    }
    expect(JSON.parse(readFileSync(`${dispatch}.continuity.wake.json`, 'utf8')).session).toBe('owner');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test.each(['implementation', 'contextual', 'fresh', 'independent'])(
  'only a clean stop of the exact %s session continues once and records a repeated exit', async mode => {
  const dir = mkdtempSync(join(tmpdir(), 'worker-wake-'));
  try {
    const reviewer = mode !== 'implementation';
    const dispatch = join(dir, 'dispatch.md'), outcome = join(dir, reviewer ? 'verdict.md' : 'outcome.md');
    const claim = `${dispatch}.launch.json`, host = `${dispatch}.launch.host.json`;
    writeFileSync(dispatch, 'dispatch');
    writeFileSync(claim, 'claim');
    writeFileSync(host, 'host');
    const hash = (file: string) => new Bun.CryptoHasher('sha256').update(readFileSync(file)).digest('hex');
    const continuation = { dispatch, outcome, dispatch_sha256: hash(dispatch), claim_sha256: hash(claim), host_sha256: hash(host) };
    const first = `${dispatch}.continuity.continue.json`, second = `${dispatch}.continuity.exit.json`;
    const requests: string[][] = [];
    const report = { state: 'interrupted', action: 'continue_current_assignment', pane: 'w4:p9',
      session: { id: 'factory-1', path: '/session.jsonl' }, continuation };
    const agent = { pane_id: 'w4:p9', workspace_id: 'w4', agent_status: 'done',
      agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'id', value: 'factory-1' } };
    spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
      expect(args.slice(4, 7)).toEqual(['runtime', 'locate', 'w4:p9']);
      return located(agent);
    }) as typeof Bun.spawn);
    const launch = () => {
      const w = coordinator('worker');
      Object.assign(process.env, { SOFTWARE_FACTORY_DISPATCH: dispatch, SOFTWARE_FACTORY_GATE: 'code',
        SOFTWARE_FACTORY_ASSIGNMENT_ROLE: reviewer ? 'reviewer' : 'author', SOFTWARE_FACTORY_TICKET_ID: 'test',
        SOFTWARE_FACTORY_WORKER_NAME: mode, SOFTWARE_FACTORY_ASSIGNMENT_ID: 'count', SOFTWARE_FACTORY_ATTEMPT: '1' });
      if (mode === 'contextual') {
        process.env.SOFTWARE_FACTORY_REVIEW_START = join(dir, 'start.json');
        process.env.SOFTWARE_FACTORY_DISPATCH = join(dir, 'prior.md');
      }
      const defer = installContinuity(ompHost(w.pi), '/factory', w.component, async (_factory, _cwd, args) => {
        requests.push(args);
        return { ...report, stop_sha256: report.action === 'reconcile_continuation' ? undefined : hash(first) };
      });
      const prompt = mode === 'contextual' ? reviewPrompt({ dispatch, assignment_id: 'count', attempt: '1' }) :
        workerPrompt(dispatch, reviewer);
      w.hooks.before_agent_start({ reason: 'prompt', prompt }, w.ctx);
      process.env.SOFTWARE_FACTORY_DISPATCH = dispatch;
      const settle = mock(() => {});
      return { ...w, settle, defer: () => { if (reviewer) defer(dispatch, settle); } };
    };
    for (const stop of ['input', 'session_switch', 'ask', 'factory_report_blocker']) {
      const w = launch();
      if (w.hooks[stop]) w.hooks[stop]();
      else w.hooks.tool_call({ toolName: stop });
      w.end();
      await setImmediate();
      expect(w.messages).toEqual([]);
    }
    const w = launch();
    w.end({ messages: [{ role: 'assistant', stopReason: 'aborted', content: [] }] });
    await setImmediate();
    expect(requests).toEqual([]);
    writeFileSync(first, JSON.stringify(continuation));
    report.session.id = 'wrong';
    w.end();
    await setImmediate();
    report.session.id = 'factory-1';
    agent.agent_status = 'working';
    w.end();
    await setImmediate();
    agent.agent_status = 'idle';
    writeFileSync(`${outcome}.receipt.json`, 'partial');
    w.end();
    await setImmediate();
    rmSync(`${outcome}.receipt.json`);
    expect(w.messages).toEqual([]);
    w.end();
    w.defer();
    await setImmediate();
    const args = ['worker', dispatch, '--stop', 'factory-1', '/session.jsonl'];
    expect(requests.at(-1)).toEqual(args);
    expect(w.messages).toEqual([[expect.objectContaining({
      content: expect.stringContaining(reviewer ? 'factory_submit_verdict' : 'NO_PROGRESS'),
    }), { triggerTurn: true }]]);
    expect(w.settle).not.toHaveBeenCalled();
    report.action = 'reconcile_continuation';
    const restarted = launch();
    restarted.end();
    restarted.defer();
    await setImmediate();
    expect(restarted.messages).toEqual([]);
    expect(restarted.settle).toHaveBeenCalledTimes(reviewer ? 1 : 0);
    w.end();
    await setImmediate();
    expect(() => readFileSync(second)).toThrow();
    w.hooks.agent_start();
    report.action = 'reconcile_retirement';
    writeFileSync(second, JSON.stringify(continuation));
    w.end();
    w.defer();
    await setImmediate();
    expect(requests.at(-1)).toEqual([...args, '--resumed', hash(first)]);
    expect(w.settle).toHaveBeenCalledTimes(reviewer ? 1 : 0);
    expect(w.hooks.tool_call({ toolName: 'bash' })).toMatchObject({ block: true });
    expect(launch().hooks.tool_call({ toolName: 'write' })).toMatchObject({ block: true });
    expect(w.notices.at(-1)).toContain('reconcile retirement');
    expect(w.messages).toHaveLength(1);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('an idle owner observes the second worker exit after first seeing an interrupted claim', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'owner-wait-'));
  try {
    const dispatch = join(dir, 'dispatch.md'), outcome = join(dir, 'outcome.md');
    const claim = `${dispatch}.launch.json`, host = `${dispatch}.launch.host.json`;
    writeFileSync(dispatch, 'dispatch');
    writeFileSync(claim, 'claim');
    writeFileSync(host, 'host');
    const hash = (file: string) => new Bun.CryptoHasher('sha256').update(readFileSync(file)).digest('hex');
    const wake = { dispatch, outcome, dispatch_sha256: hash(dispatch), claim_sha256: hash(claim), host_sha256: hash(host) };
    const owner = coordinator('ticket_orchestrator');
    Object.assign(process.env, { SOFTWARE_FACTORY_DELIVERY_RECORD: '/pin', SOFTWARE_FACTORY_ATTEMPT: '1' });
    const agent = { pane_id: 'w1:p1', workspace_id: 'w1', agent_status: 'idle',
      agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'id', value: owner.state.session } };
    const firstStop = Promise.withResolvers<void>(), retirement = Promise.withResolvers<void>();
    let reads = 0;
    spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
      if (args[0] === 'herdr') return { exited: Promise.resolve(0) };
      if (args[4] === 'runtime') return located(agent);
      reads++;
      if (reads === 2) firstStop.resolve();
      if (reads === 3) retirement.resolve();
      const data = { ticket_attempt: 1, state: reads === 1 ? 'waiting' : 'attention',
        coordinator: 'idle', coordinator_pane: 'w1:p1', coordinator_session: { id: owner.state.session },
        workers: [{ assignment: 'count', attempt: 1, dispatch, outcome, pane: 'w1:p2', publication: 'missing',
          ...[{}, { state: 'working', runtime: 'working' }, { state: 'interrupted', action: 'reconcile_publication' },
            { state: 'interrupted', action: 'reconcile_retirement', wake }][Math.min(3, reads)] }] };
      return { exited: Promise.resolve(0), stdout: JSON.stringify({ ok: true, data }) };
    }) as typeof Bun.spawn);
    installContinuity(ompHost(owner.pi), '/factory', owner.component);
    owner.end();
    await firstStop.promise;
    await setImmediate();
    writeFileSync(`${dispatch}.continuity.continue.json`, JSON.stringify(wake));
    await setImmediate();
    expect(owner.messages).toEqual([]);
    writeFileSync(`${dispatch}.continuity.exit.json`, JSON.stringify(wake));
    await retirement.promise;
    await setImmediate();
    owner.end();
    await setImmediate();
    expect(owner.messages).toEqual([[expect.objectContaining({ content: expect.stringContaining('retirement authority') }),
      { triggerTurn: true }]]);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test.each(['ticket', 'worker'])('a late %s release refreshes continuity before notifying its owner', async child => {
  const dir = mkdtempSync(join(tmpdir(), 'await-release-'));
  const dispatch = join(dir, 'dispatch.md');
  try {
    const ticket = child === 'ticket';
    const w = coordinator(ticket ? 'factory_orchestrator' : 'ticket_orchestrator');
    if (!ticket) Object.assign(process.env, { SOFTWARE_FACTORY_DELIVERY_RECORD: '/pin', SOFTWARE_FACTORY_ATTEMPT: '1' });
    const inspected = Promise.withResolvers<void>();
    const refreshed = Promise.withResolvers<void>();
    let reads = 0;
    spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
      if (args[0] === 'herdr') return { exited: Promise.resolve(0) };
      const action = ++reads === 1 ? 'await_release' : 'inspect_handoff';
      const entry = { dispatch, ticket: 'DEMO', assignment: 'one', attempt: 1, action };
      const data = { coordinator: 'idle', coordinator_pane: 'w1:p1', state: 'attention',
        ...(ticket ? { tickets: [entry] } : { workers: [entry], ticket_attempt: 1, coordinator_session: { id: w.state.session } }) };
      (reads === 1 ? inspected : refreshed).resolve();
      return { exited: Promise.resolve(0), stdout: JSON.stringify({ ok: true, data }) };
    }) as typeof Bun.spawn);
    installContinuity(ompHost(w.pi), '/factory', w.component);
    w.end();
    await inspected.promise;
    await setImmediate();
    expect(w.notices).toEqual([]);
    writeFileSync(`${dispatch}.execution.released.json`, '{}');
    await refreshed.promise;
    await setImmediate();
    expect(w.notices[0]).toContain('inspect_handoff');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('launch host binds claim and exact OMP reference without replacing a prior observation', () => {
  const dir = mkdtempSync(join(tmpdir(), 'factory-continuity-'));
  try {
    const dispatch = join(dir, 'dispatch.md'), claim = `${dispatch}.launch.json`, host = `${dispatch}.launch.host.json`;
    writeFileSync(dispatch, 'dispatch');
    writeFileSync(claim, 'claim');
    const info = { pane_id: 'w1:p2', workspace_id: 'w1', agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'id', value: 'wrong' } };
    expect(() => recordLaunchHost(dispatch, 'w1:p2', 'w1', {}, 'right')).toThrow('No verified OMP host session');
    expect(() => recordLaunchHost(dispatch, 'w1:p2', 'w1', info, 'right')).toThrow('Unexpected OMP host session');
    info.agent_session.kind = 'path';
    info.agent_session.value = join(dir, 'actual.jsonl');
    recordLaunchHost(dispatch, 'w1:p2', 'w1', info, 'right');
    const original = readFileSync(host, 'utf8');
    expect(JSON.parse(original)).toMatchObject({ pane: 'w1:p2', workspace: 'w1', id: 'right', path: info.agent_session.value,
      dispatch_sha256: new Bun.CryptoHasher('sha256').update('dispatch').digest('hex'),
      claim_sha256: new Bun.CryptoHasher('sha256').update('claim').digest('hex') });
    expect(() => recordLaunchHost(dispatch, 'w1:p2', 'w1', info, 'different')).toThrow();
    expect(readFileSync(host, 'utf8')).toBe(original);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test.each(['inspect-ticket', 'reserve-ticket'])('ticket %s gets 60 seconds and never replays after timeout', async operation => {
  Object.assign(process.env, { HERDR_ENV: '1', SOFTWARE_FACTORY_COMPONENT: 'factory_orchestrator', SOFTWARE_FACTORY_RUN_ID: 'run-1' });
  delete process.env.SOFTWARE_FACTORY_TRACEPARENT;
  const durations: number[] = [];
  const calls: string[] = [];
  spyOn(AbortSignal, 'timeout').mockImplementation(duration => {
    durations.push(duration);
    return calls.length === (operation === 'inspect-ticket' ? 0 : 1) ? AbortSignal.abort() : new AbortController().signal;
  });
  spyOn(Bun, 'spawn').mockImplementation(((args: string[], options: { signal: AbortSignal }) => {
    if (unheldName(args)) return unheldName(args)!;
    expect(args.slice(0, 1)).toEqual(['python3']);
    calls.push(args[5]);
    const data = { orchestrator: 'ticket_a', repository: '/repo', branch: 'branch', base: 'base', sha256: 'sha',
      assignment: 'a', dispatch: '/nonexistent/dispatch', record: '/nonexistent/pin', outcome: '/nonexistent/outcome', feedback: '/feedback' };
    return { exited: Promise.resolve(options.signal.aborted ? 1 : 0), stderr: '', stdout: JSON.stringify({ ok: true, data }) };
  }) as typeof Bun.spawn);
  const tools = new Map<string, Function>();
  const schema = { regex: () => schema, min: () => schema, optional: () => schema };
  extension({ on: () => {}, zod: { object: () => ({ strict: () => ({}) }), string: () => schema },
    registerTool: (tool: { name: string; execute: Function }) => tools.set(tool.name, tool.execute) } as unknown as ExtensionAPI);
  context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable());
  const span = trace.wrapSpanContext({ traceId: '1'.repeat(32), spanId: '1'.repeat(16), traceFlags: 1 });
  await expect(context.with(trace.setSpan(context.active(), span), () => tools.get('herdr_ticket_spawn')!('call',
    { ticket: 'test', factory_run: '/index' }, undefined, undefined, { cwd: '/planning' }))).rejects.toThrow(
      operation === 'inspect-ticket' ? 'did not reserve or transfer' : 'ownership transfer uncertain');
  expect(calls).toEqual(operation === 'inspect-ticket' ? ['inspect-ticket'] : ['inspect-ticket', 'reserve-ticket']);
  // Between inspection and reservation the launch asks Herdr, for 30 seconds, whether the owner's name is free (ADR-044).
  expect(durations).toEqual(operation === 'inspect-ticket' ? [60_000] : [60_000, 30_000, 60_000]);
});
