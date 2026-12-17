import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { setImmediate } from 'node:timers/promises';
import { createHash, randomUUID } from 'node:crypto';
import { mkdtempSync, realpathSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { installRetirement, workerPrompt } from './retirement';
import { agentName } from './records';
import { ompHost } from '../omp/host';

const env = { ...process.env }, argv = process.argv;
let dir: string;
afterEach(() => {
  mock.restore();
  process.argv = argv;
  for (const key of Object.keys(process.env)) if (!(key in env)) delete process.env[key];
  Object.assign(process.env, env);
  rmSync(dir, { recursive: true, force: true });
});

function worker(options: { mode?: string; component?: string; resumed?: boolean; wrongPrompt?: boolean; existing?: boolean } = {}) {
  dir = realpathSync(mkdtempSync(join(tmpdir(), 'retirement-')));
  const dispatch = join(dir, 'dispatch.md'), outcome = join(dir, options.mode ? 'verdict.md' : 'outcome.md');
  const receipt = `${outcome}.receipt.json`, session = randomUUID(), file = join(dir, 'unrelated-name.jsonl');
  const name = 'worker-1', assignment = 'assignment-1', pane = 'w1:p2';
  process.argv = ['omp', `--session-id=${session}`];
  Object.assign(process.env, { HERDR_ENV: '1', HERDR_WORKSPACE_ID: 'w1', HERDR_PANE_ID: pane,
    SOFTWARE_FACTORY_COMPONENT: options.component ?? 'worker', SOFTWARE_FACTORY_WORKER_NAME: name,
    SOFTWARE_FACTORY_ASSIGNMENT_ID: assignment, SOFTWARE_FACTORY_DISPATCH: dispatch,
    SOFTWARE_FACTORY_ASSIGNMENT_ROLE: options.mode ? 'reviewer' : 'author', SOFTWARE_FACTORY_REVIEW_MODE: options.mode ?? '' });
  delete process.env.SOFTWARE_FACTORY_REVIEW_START;
  writeFileSync(dispatch, 'assigned');
  writeFileSync(`${dispatch}.launch.json`, JSON.stringify({ dispatch, outcome, name, assignment }));
  const digest = createHash('sha256').update('published').digest('hex');
  const record = { identity: { assignment, writer: name, role: options.mode === 'fresh' ? 'fresh-b' : options.mode || 'author', outcome },
    operation: options.mode ? 'verdict' : 'outcome', dispatch_sha256: createHash('sha256').update('assigned').digest('hex'), outcome_sha256: digest };
  function publish() {
    writeFileSync(receipt, JSON.stringify(record));
    writeFileSync(outcome, 'published');
  }
  if (options.existing) publish();
  const agent = { cwd: dir, name: agentName(name, pane), pane_id: pane, workspace_id: 'w1', focused: false, agent_status: 'done',
    agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'path', value: file } };
  const state = { session: String(session), file, pending: false, idle: true, draft: '', exits: 0, code: 0, key: () => {} };
  const ctx = { cwd: dir, agent: { kind: 'main' }, hasUI: true, isIdle: () => state.idle, hasPendingMessages: () => state.pending,
    sessionManager: { getSessionId: () => state.session, getSessionFile: () => state.file,
      getBranch: () => options.resumed ? [{ type: 'message' }] : [] },
    ui: { getEditorText: () => state.draft, onTerminalInput: (fn: () => void) => { state.key = fn; } },
    shutdown: () => state.exits++ };
  const hooks: Record<string, Function> = {};
  const calls: string[][] = [];
  const pi = { on: (name: string, handler: Function) => { hooks[name] = handler; } } as unknown as ExtensionAPI;
  spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
    calls.push(args);
    return { exited: Promise.resolve(state.code), stderr: '', stdout: JSON.stringify({ ok: true,
      data: { pane: agent.pane_id, status: agent.agent_status, agent } }) };
  }) as typeof Bun.spawn);
  const submitted = installRetirement(ompHost(pi), dispatch);
  hooks.session_start({}, ctx);
  hooks.before_agent_start({ reason: 'prompt', prompt: options.wrongPrompt ? 'other work' :
    workerPrompt(dispatch, !!options.mode) }, ctx);
  publish();
  const end = async (flags = {}, stopReason = 'stop') => {
    hooks.agent_end({ messages: [{ role: 'assistant', stopReason, content: [] }], ...flags }, ctx);
    await setImmediate();
    return state.exits;
  };
  return { state, agent, hooks, record, publish, dispatch, outcome, receipt, calls, end,
    submit: (path = outcome, hash = digest) => submitted(path, hash) };
}

test.each(['', 'fresh', 'independent'])('retires only once after terminal settlement: %s', async mode => {
  const w = worker({ mode });
  if (mode) Object.assign(w.agent.agent_session, { kind: 'id', value: w.state.session });
  w.submit();
  expect(await w.end({ willContinue: true })).toBe(0);
  expect(await w.end({ awaitingAsyncWork: true })).toBe(0);
  expect(w.calls).toEqual([]);
  expect(await w.end()).toBe(1);
  expect(await w.end()).toBe(1);
  expect(w.calls[0]).toEqual(['herdr', 'agent', 'wait', 'w1:p2', '--timeout', '3000']);
  expect(w.calls[1].slice(4)).toEqual(['runtime', 'locate', 'w1:p2', '--id', w.state.session, '--path', w.state.file]);
});

test.each([{ mode: 'contextual' }, { component: 'ticket_orchestrator' }, { component: 'factory_orchestrator' },
  { resumed: true }, { wrongPrompt: true }, { existing: true }])('rejects unowned startup %j', async options => {
  const w = worker(options);
  w.submit();
  expect(await w.end()).toBe(0);
  expect(w.calls).toEqual([]);
});

test.each(['manual', 'wrong path', 'wrong digest', 'wrong assignment', 'missing receipt', 'wrong dispatch'])('rejects submission: %s', async reason => {
  const w = worker();
  if (reason === 'wrong assignment') { w.record.identity.assignment = 'other'; w.publish(); }
  if (reason === 'wrong dispatch') { w.record.dispatch_sha256 = 'other'; w.publish(); }
  if (reason === 'missing receipt') rmSync(w.receipt);
  if (reason !== 'manual') w.submit(reason === 'wrong path' ? w.dispatch : undefined, reason === 'wrong digest' ? 'wrong' : undefined);
  expect(await w.end()).toBe(0);
});

test('an unfocused verified moved worker can retire without its original display name', async () => {
  const w = worker();
  Object.assign(w.agent, { name: '', pane_id: 'w5:p9', workspace_id: 'w5' });
  w.submit();
  expect(await w.end()).toBe(1);
});

test.each(['focus', 'unknownFocus', 'working', 'unavailable', 'checkout', 'host', 'session', 'file', 'switch',
  'input', 'key', 'draft', 'pending', 'busy', 'restart', 'claim', 'settlement', 'dispatch', 'outcome', 'receipt', 'symlink'] as const
)('holds on change during settlement: %s', async key => {
  const w = worker();
  w.submit();
  const ending = w.end();
  const changes = {
    focus: () => { w.agent.focused = true; }, unknownFocus: () => Reflect.deleteProperty(w.agent, 'focused'),
    working: () => { w.agent.agent_status = 'working'; }, unavailable: () => { w.state.code = 1; },
    checkout: () => { w.agent.cwd = '/different'; },
    host: () => { w.agent.agent_session.value = 'other'; }, session: () => { w.state.session = 'other'; },
    file: () => { w.state.file = 'other'; }, switch: () => w.hooks.session_switch(), input: () => w.hooks.input(),
    key: () => w.state.key(), draft: () => { w.state.draft = ' '; }, pending: () => { w.state.pending = true; },
    busy: () => { w.state.idle = false; }, restart: () => w.hooks.agent_start(),
    claim: () => rmSync(`${w.dispatch}.launch.json`), settlement: () => writeFileSync(`${w.dispatch}.settled.md`, 'rejected'),
    dispatch: () => writeFileSync(w.dispatch, 'other'), outcome: () => writeFileSync(w.outcome, 'other'),
    receipt: () => writeFileSync(w.receipt, JSON.stringify(w.record) + '\n'),
    symlink: () => { rmSync(w.outcome); writeFileSync(join(dir, 'copy'), 'published'); symlinkSync(join(dir, 'copy'), w.outcome); },
  };
  changes[key]();
  expect(await ending).toBe(0);
});

test.each(['error', 'aborted', 'length', 'toolUse'])('holds on non-clean stop: %s', async reason => {
  const w = worker();
  w.submit();
  expect(await w.end({}, reason)).toBe(0);
});
