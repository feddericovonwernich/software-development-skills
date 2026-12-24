import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { appendFileSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { context, trace } from '@opentelemetry/api';
import { TracerProvider } from '@opentelemetry/sdk-trace';
import factory from '../index';
import { installExecutionGuard } from './execution';
import { unheldName } from './launch-fixture.test';
import { architectureReviewerA, architectureReviewerB, retryUpgradeModel as upgrades } from '../../../../resources/factory-models.json';

// The upgrade target of an OMP lane: the shipped map names one per harness (ADR-034).
const retryUpgradeModel = upgrades.omp;
import { z } from 'zod';
import { ompHost } from '../omp/host';

const saved = { ...process.env };
const bin = fileURLToPath(new URL('../../../bin/', import.meta.url));
const cli = join(bin, 'factory');
const layout = join(bin, 'factory-run-layout');
const cwd = mkdtempSync(join(tmpdir(), 'factory dispatch '));

afterEach(() => {
  mock.restore();
  context.disable();
  process.env = { ...saved };
  rmSync(cwd, { recursive: true, force: true });
});

function command(...args: string[]) {
  const child = Bun.spawnSync(args, { cwd });
  if (!child.success) throw new Error(child.stdout.toString() + child.stderr.toString());
  return child.stdout.toString();
}

// Runs the real factory CLI for every case: about 6s on a workstation, and past 10s on CI runners.
test('herdr_spawn checks structured identity and round before reserving a worker', async () => {
  const run = 'run-1';
  const ticket = 'DEM-T-001';
  const record = join(cwd, '.sdlc/orchestrations', run, 'layout.json');
  const instructions = join(cwd, 'instructions.md');
  command('git', 'init', '-q');
  writeFileSync(join(cwd, '.gitignore'), '.sdlc/orchestrations/\n');
  writeFileSync(instructions, 'Implement AC1.\n');
  const data = (...args: string[]) => JSON.parse(command(cli, '--root', cwd, ...args)).data;
  data('run', 'init', run, ticket);
  const production = ['--mode', 'full', '--decision', 'Does the change satisfy AC1?', '--binding', 'a'.repeat(64)];
  const round_record = data('round', 'create', record, 'architecture', '1', ...production).round;
  const { dispatch, outcome, writer } = data('dispatch', 'prepare', round_record, 'author', '--assignment', 'code-author',
    '--attempt', '1', '--body', instructions, '--prerequisite', 'compile');
  expect(writer).toBe('dem-t-001-arch-author-1');

  Object.assign(process.env, { HERDR_ENV: '1', HERDR_WORKSPACE_ID: 'w7', SOFTWARE_FACTORY_RUN_ID: run,
    SOFTWARE_FACTORY_TICKET_ID: ticket, SOFTWARE_FACTORY_DELIVERY_RECORD: record });
  delete process.env.SOFTWARE_FACTORY_TRACEPARENT;
  type Tool = { name: string; parameters: z.ZodType<Record<string, string>>; execute: (id: string, params: Record<string, string>, signal: undefined,
    update: undefined, ctx: { cwd: string }) => Promise<unknown> };
  const tools = new Map<string, Tool>();
  const host = { on: () => {}, registerTool: (tool: Tool) => tools.set(tool.name, tool), zod: z };
  factory(host as unknown as Parameters<typeof factory>[0]);
  context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable());
  const span = new TracerProvider().getTracer('test').startSpan('factory');
  const tool = tools.get('herdr_spawn')!;
  const execute = async (params: Record<string, string>) => context.with(trace.setSpan(context.active(), span), () =>
    tool.execute('call', tool.parameters.parse({ dispatch, workflow_version: 'sdlc-v1', workflow_mode: 'full', ...params }),
      undefined, undefined, { cwd }));

  const stale = data('dispatch', 'prepare', round_record, 'fixer', '--assignment', 'obsolete',
    '--attempt', '1', '--body', instructions, '--prerequisite', 'repair');
  const held = data('dispatch', 'prepare', round_record, 'verifier', '--assignment', 'r2',
    '--attempt', '2', '--body', instructions, '--prerequisite', 'check');
  data('retry', 'record', record, 'check', '--assignment', 'r2', '--attempt', '2', '--disposition', 'unknown');
  const external: string[][] = [];
  const asked: string[] = [];
  let session = '';
  const spawn = Bun.spawn;
  spyOn(Bun, 'spawn').mockImplementation(((args: string[], options: Bun.SpawnOptions) => {
    if (args[4] === 'runtime') {
      const pane = args[6];
      // Herdr names an OMP session; a Claude Code lane (every Reviewer A in the shipped map) shows only its agent.
      const claude = args[args.indexOf('--harness') + 1] === 'claude' && args.includes('--harness');
      const agent = { cwd, pane_id: pane, workspace_id: 'w7', agent_status: 'idle',
        ...(claude ? { agent: 'claude' } : { agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'id', value: session } }) };
      return { stdout: JSON.stringify({ ok: true, data: { pane, status: 'idle', agent } }), stderr: '', exited: Promise.resolve(0) };
    }
    if (args[0] === cli || (args[0] === 'python3' && [cli, layout].includes(args[1]))) return spawn(args, options);
    const free = unheldName(args);
    if (free) {
      asked.push(args[3]!);
      return free;
    }
    external.push(args);
    if (args[0] !== 'herdr') throw new Error('Unexpected external operation');
    const cmd = args.slice(1, 3).join(' ');
    if (cmd === 'pane run') session = /--session-id=([a-f0-9-]+)/.exec(args[4])![1]!;
    if (cmd === 'agent prompt') {
      const path = external.findLast(call => call[2] === 'create')!.find(value => value.startsWith('SOFTWARE_FACTORY_DISPATCH='))!.split('=')[1];
      expect(existsSync(`${path}.execution.active.json`)).toBe(true);
    }
    const result = cmd === 'tab list' ? { tabs: [] } : cmd === 'tab create' ? { root_pane: { pane_id: 'w7:p2' } } : {};
    return { stdout: JSON.stringify({ result }), stderr: '', exited: Promise.resolve(0) };
  }) as typeof Bun.spawn);
  const identity = { name: writer, assignment_id: 'code-author', gate: 'architecture', round: '1',
    attempt: '1', assignment_role: 'planner' };
  await expect(execute({ name: held.writer, dispatch: held.dispatch, round_record })).rejects.toThrow('retry_held');
  expect(existsSync(`${held.dispatch}.launch.json`)).toBe(false);
  await expect(execute({ ...identity, round_record, assignment_id: 'another-author' })).rejects.toThrow();
  await expect(execute({ ...identity, round_record: record })).rejects.toThrow();
  expect(external).toEqual([]);
  await expect(execute({ ...identity, round_record, workflow_version: 'round-first-v1' })).rejects.toThrow('workflow_version');
  await expect(execute({ ...identity, round_record, model: 'openai-codex/gpt-5.6-terra' })).rejects.toThrow('factory routing');
  expect(existsSync(`${dispatch}.launch.json`)).toBe(false);
  expect(external).toEqual([]);
  await execute({ ...identity, round_record, role: 'planning' });
  expect(asked.at(-1)).toBe(writer);
  const launched = external.length;
  const claim = JSON.parse(readFileSync(`${dispatch}.launch.json`, 'utf8'));
  const execution = { SOFTWARE_FACTORY_EXECUTION_ID: claim.execution_id, SOFTWARE_FACTORY_EXECUTION_GENERATION: '1',
    SOFTWARE_FACTORY_EXECUTION_DISPATCH: dispatch };
  const creation = external.find(args => args[2] === 'create')!;
  for (const [key, value] of Object.entries(execution)) expect(creation).toContain(`${key}=${value}`);
  const otherRound = data('round', 'create', record, 'architecture', '2', ...production).round;
  const competing = data('dispatch', 'prepare', otherRound, 'author', '--assignment', 'duplicate',
    '--attempt', '1', '--body', instructions, '--prerequisite', 'compile');
  await expect(execute({ name: stale.writer, dispatch: stale.dispatch, round_record })).rejects.toThrow('dispatch_stale');
  expect(existsSync(`${stale.dispatch}.launch.json`)).toBe(false);
  await expect(execute({ name: competing.writer, dispatch: competing.dispatch, round_record: otherRound })).rejects.toThrow('execution_held');
  expect(external.length).toBe(launched);
  expect(existsSync(`${competing.dispatch}.launch.json`)).toBe(false);
  for (const attempt of [stale, competing, held]) {
    data('dispatch', 'settle', attempt.dispatch, '--authorized', '--never-launched', '--reason', 'Not submitted');
  }
  const capture = (name: string, text: string) => {
    const file = join(cwd, name);
    writeFileSync(file, text);
    const { path, sha256 } = data('evidence', 'capture', record, file, `architecture/round-01/evidence/${name}`);
    return { path, sha256 };
  };
  const requirement = capture('requirement.md', 'AC1: show empty counts.');
  const content = 'Render zero when the run list is empty.\nUnicode: 東京';
  let design: { path: string; sha256: string };
  const path = relative(dirname(record), outcome);
  const parent = { ...process.env };
  try {
    Object.assign(process.env, { ...execution, SOFTWARE_FACTORY_COMPONENT: 'worker', SOFTWARE_FACTORY_DISPATCH: dispatch,
      SOFTWARE_FACTORY_WORKER_NAME: writer, SOFTWARE_FACTORY_ASSIGNMENT_ID: 'code-author',
      SOFTWARE_FACTORY_ASSIGNMENT_ROLE: 'planner', SOFTWARE_FACTORY_ATTEMPT: '1',
      SOFTWARE_FACTORY_TRACEPARENT: '00-1234567890abcdef1234567890abcdef-1234567890abcdef-01' });
    const assigned = new Map<string, Tool>();
    const hooks = new Map<string, Function[]>();
    const worker = { ...host, on(name: string, fn: Function) { hooks.set(name, [...(hooks.get(name) ?? []), fn]); },
      registerTool: (tool: Tool) => assigned.set(tool.name, tool) } as unknown as Parameters<typeof factory>[0];
    factory(worker);
    let pending = false;
    const ctx = { cwd, agent: { kind: 'main' }, hasPendingMessages: () => pending,
      sessionManager: { getSessionId: () => session }, ui: { notify: (error: string) => { throw new Error(error); } } };
    const fire = async (name: string, event: object) => {
      for (const hook of hooks.get(name)!) {
        const result = await hook(event, ctx);
        if (result?.block) return result;
      }
    };
    await fire('before_agent_start', { reason: 'prompt', prompt: external.at(-1)![4] });
    const shell = { toolName: 'bash', input: { command: 'pwd' } };
    expect(await fire('tool_call', shell)).toBeUndefined();
    const retain = assigned.get('factory_capture_evidence')!;
    const captured = await retain.execute('capture', retain.parameters.parse({ content }), undefined, undefined, { cwd }) as { content: { text: string }[] };
    design = JSON.parse(captured.content[0].text).data;
    expect(await Bun.file(join(dirname(record), design.path)).text()).toBe(content);
    const submit = assigned.get('factory_submit_outcome')!;
    await submit.execute('submit', submit.parameters.parse({ body: 'Design ready.', evidence_content: content }), undefined, undefined, { cwd });
    const stop = { messages: [{ role: 'assistant', stopReason: 'stop', content: [] }] };
    await fire('agent_end', { ...stop, willContinue: true });
    await fire('agent_end', { ...stop, awaitingAsyncWork: true });
    await fire('agent_end', { ...stop, messages: [{ role: 'assistant', stopReason: 'aborted' }] });
    pending = true;
    await fire('agent_end', stop);
    pending = false;
    expect(existsSync(`${dispatch}.execution.released.json`)).toBe(false);
    expect(await fire('tool_call', shell)).toBeUndefined();
    await fire('agent_end', stop);
    expect(data('execution', 'inspect', dispatch)).toMatchObject({ state: 'released', execution_id: claim.execution_id });
    expect(await fire('tool_call', shell)).toMatchObject({ block: true });
    // A fresh extension instance must consult the ledger, not just its local end-of-turn flag.
    hooks.clear();
    installExecutionGuard(ompHost(worker), cli, 'worker', () => dispatch);
    await fire('before_agent_start', {});
    expect(await fire('tool_call', shell)).toMatchObject({ block: true });
  } finally {
    process.env = parent;
  }
  const { sha256, outcome: validated } = data('handoff', 'validate', round_record, 'code-author', '1');
  expect(validated.evidence).toEqual([design]);
  data('handoff', 'accept', round_record, 'code-author', '1', '--writer', writer, '--digest', sha256);
  const manifest = join(dirname(record), 'design.json');
  writeFileSync(manifest, JSON.stringify({ requirements: [requirement], artifact: [design], technical_artifact: design.path,
    evidence: [], producers: [{ path, sha256 }] }));
  const { binding } = data('binding', 'inspect', record, manifest);
  const reviewArgs = ['round', 'create', record, 'architecture', '3', '--decision', 'Approve design?',
    '--binding', binding, '--manifest', manifest];
  expect(() => data(...reviewArgs)).toThrow('invalid_gate');
  data('retry', 'record', record, 'check', '--assignment', 'r2', '--attempt', '2', '--disposition', 'resolved');
  const review = data(...reviewArgs);
  for (const n of ['1', '2']) {
    data('retry', 'record', record, 'review', '--assignment', `prior-${n}`, '--attempt', n, '--disposition', 'stalled');
  }
  // Architecture Reviewer B already runs its harness's upgrade target, so it retains it (ADR-034).
  data('retry', 'record', record, 'review', '--assignment', 'code-b', '--attempt', '1', '--disposition', 'retained',
    '--model', retryUpgradeModel, '--prior-model', architectureReviewerB, '--seat', 'architectureReviewerB', '--authorizer',
    'owner', '--policy', 'approved', '--reason', 'Two inconclusive reviews', '--expected', 'Identify the missing criterion');
  const reviewer = data('dispatch', 'prepare', review.round, 'fresh-b', '--assignment', 'code-b',
    '--attempt', '1', '--body', instructions, '--prerequisite', 'review');
  expect(reviewer.writer).toBe('dem-t-001-arch-b-1');
  // The factory named the session when it prepared the dispatch: the launch takes that name, and refuses another.
  const seat = { round_record: review.round, dispatch: reviewer.dispatch };
  await expect(execute({ ...seat, name: 'chosen' })).rejects.toThrow('conflicts with name');
  await expect(execute({ ...seat, review_pair_id: 'b'.repeat(64) })).rejects.toThrow('generated review pair');
  expect(existsSync(`${reviewer.dispatch}.launch.json`)).toBe(false);
  const packet = data('dispatch', 'inspect', reviewer.dispatch);
  await execute(seat);
  expect(asked.at(-1)).toBe(reviewer.writer);
  const environment = external.flat();
  expect(environment).toContain(`SOFTWARE_FACTORY_WORKER_NAME=${reviewer.writer}`);
  expect(environment).toContain(`SOFTWARE_FACTORY_AUDIT_MANIFEST=${packet.audit_manifest}`);
  expect(environment).toContain(`SOFTWARE_FACTORY_AUDIT_SHA256=${packet.audit_sha256}`);
  const commands = external.filter(args => args[2] === 'run');
  expect(commands[0]![4]).not.toContain('--model=');
  expect(commands[1]![4]).toContain(`--model=${retryUpgradeModel}`);
  const messages = external.filter(args => args[2] === 'prompt').map(args => args[4]);
  expect(messages[0]).toContain(`factory_assignment_context for ${dispatch}. It returns your task: carry it out`);
  expect(messages[1]).toContain(`factory_assignment_context for ${reviewer.dispatch}. Review only`);
  expect(messages[1]).toContain('factory_submit_verdict');
  expect(existsSync(`${reviewer.dispatch}.launch.json`)).toBe(true);

  // Architecture Reviewer A already runs its harness's upgrade target, on Claude Code: it retains it (ADR-034).
  for (const n of ['1', '2']) {
    data('retry', 'record', record, 'review-a', '--assignment', `prior-a-${n}`, '--attempt', n, '--disposition', 'stalled');
  }
  data('retry', 'record', record, 'review-a', '--assignment', 'code-a', '--attempt', '1', '--disposition', 'retained',
    '--model', upgrades.claude, '--prior-model', architectureReviewerA.model, '--seat', 'architectureReviewerA',
    '--authorizer', 'owner', '--policy', 'approved', '--reason', 'Two inconclusive reviews', '--expected', 'Name the gap');
  const contextual = data('dispatch', 'prepare', review.round, 'contextual-a', '--assignment', 'code-a',
    '--attempt', '1', '--body', instructions, '--prerequisite', 'review-a');
  expect(contextual.writer).toBe('dem-t-001-arch-a-1');
  const resume = tools.get('herdr_review_continue')!;
  const intent = { dispatch: contextual.dispatch };
  await expect(execute({ ...intent, round_record: review.round, name: contextual.writer })).rejects.toThrow('herdr_review_continue');
  expect(existsSync(`${contextual.dispatch}.launch.json`)).toBe(false);
  for (const key of ['restart_from', 'restart_approval', 'preceding_verdict_digest']) {
    expect(() => resume.parameters.parse({ ...intent, [key]: 'forged' })).toThrow();
    expect(() => tool.parameters.parse({ ...intent, name: contextual.writer, [key]: 'forged' })).toThrow();
  }
  expect(data('dispatch', 'inspect', contextual.dispatch)).toMatchObject({ harness: 'claude', model: upgrades.claude });
  const launch = context.with(trace.setSpan(context.active(), span), () =>
    resume.execute('call', resume.parameters.parse(intent), undefined, undefined, { cwd }));
  await expect(launch).rejects.toThrow('guard did not acknowledge');
  // The reserved Claude Code model launches on its harness, with no model from the caller.
  expect(external.filter(args => args[2] === 'run').at(-1)![4]).toContain(`--model=${upgrades.claude}`);
  const start = external.flat().find(arg => arg.startsWith('SOFTWARE_FACTORY_REVIEW_START='))!.split('=')[1];
  expect(external.at(-1)).toEqual(['herdr', 'pane', 'close', 'w7:p2']);
  expect(existsSync(`${start}.not-submitted.json`)).toBe(true);
  expect(data('execution', 'inspect', contextual.dispatch).state).toBe('reserved');
  expect(external.filter(call => call[2] === 'prompt')).toHaveLength(2);
  external.length = 0;
  appendFileSync(dispatch, 'Changed instructions.\n');
  await expect(execute({ ...identity, round_record })).rejects.toThrow();
  await expect(execute(identity)).rejects.toThrow();
  expect(external).toEqual([]);
  expect(existsSync(`${dispatch}.launch.json`)).toBe(true);
  span.end();
}, 30_000);
