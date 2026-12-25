import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { context } from '@opentelemetry/api';
import { createHash, randomUUID } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { z } from 'zod';
import factory from '../index';
import { FACTORY } from './cli';
import { installStartupCheck } from './session';
import { installWorkerTools } from './worker-tools';
import { prepareReview, reviewPrompt, type Reservation } from './continuation';
import { ompHost } from '../omp/host';

const saved = { ...process.env };
const cwd = process.cwd();
const pin = join(cwd, 'my dispatch.md');
const body = '## Findings\n\nUse `python3 wordcount.py`, not `sys.executable`.\n$HOME; not a command';
afterEach(() => {
  mock.restore();
  context.disable();
  process.env = { ...saved };
});

function worker(role: string, dispatch = pin, worktree = cwd, sources?: { kind: string; path: string; purpose?: string }[],
  context?: Record<string, unknown>) {
  Object.assign(process.env, { SOFTWARE_FACTORY_COMPONENT: 'worker', SOFTWARE_FACTORY_WORKER_NAME: 'worker',
    SOFTWARE_FACTORY_TRACEPARENT: '00-1234567890abcdef1234567890abcdef-1234567890abcdef-01',
    SOFTWARE_FACTORY_ASSIGNMENT_ROLE: role, SOFTWARE_FACTORY_DISPATCH: dispatch });
  type Tool = { name: string; parameters: z.ZodType; execute: (...args: unknown[]) => Promise<{ content: { text: string }[] }> };
  const tools = new Map<string, Tool>();
  const hooks = new Map<string, (event: unknown, ctx: unknown) => unknown>();
  factory({ zod: z, on: (name: string, handler: (event: unknown, ctx: unknown) => unknown) => {
    const prior = hooks.get(name);
    hooks.set(name, (event, ctx) => {
      prior?.(event, ctx);
      return handler(event, ctx);
    });
  },
    registerTool: (tool: Tool) => tools.set(tool.name, tool) } as unknown as Parameters<typeof factory>[0]);
  let temporary: string | undefined;
  const spawn = Bun.spawn;
  spyOn(Bun, 'spawn').mockImplementation(((argv: string[], options: Bun.SpawnOptions) => {
    if (process.env.SOFTWARE_FACTORY_REVIEW_START) {
      const claim = JSON.parse(readFileSync(`${argv[6]}.launch.json`, 'utf8'));
      expect(options.env).toMatchObject({ SOFTWARE_FACTORY_EXECUTION_DISPATCH: argv[6],
        SOFTWARE_FACTORY_EXECUTION_ID: claim.execution_id, SOFTWARE_FACTORY_EXECUTION_GENERATION: String(claim.generation) });
      return spawn(['python3', '-c', `import os, json, sys
assert os.environ['SOFTWARE_FACTORY_DISPATCH'] == sys.argv[3]
if '--body' in sys.argv:
    with open(sys.argv[-1]) as f:
        sys.argv[-1] = f.read()
print(json.dumps(dict(ok=True, data=sys.argv[1:], assignment=os.environ['SOFTWARE_FACTORY_ASSIGNMENT_ID'])))`, ...argv.slice(4)], options);
    }
    expect(argv.slice(0, 4)).toEqual(['python3', join(import.meta.dir, '../../../bin/factory'), '--root', worktree]);
    expect(argv[6]).toBe(process.env.SOFTWARE_FACTORY_DISPATCH);
    if (argv.includes('--body')) {
      temporary = argv[argv.indexOf('--body') + 1];
      expect(readFileSync(temporary!, 'utf8')).toBe(body);
    }
    if (sources && argv[5] === 'context') {
      return { stdout: JSON.stringify({ ok: true, data: { delivery_root: worktree, review_sources: sources } }),
        stderr: '', exited: Promise.resolve(0) };
    }
    if (context && argv[5] === 'context') {
      return { stdout: JSON.stringify({ ok: true, violations: [], judgment_required: [], data: context }),
        stderr: '', exited: Promise.resolve(0) };
    }
    const failed = argv.includes('missing');
    return { stdout: JSON.stringify({ ok: !failed, data: argv.slice(4).filter(arg => arg !== temporary && arg !== '--body') }),
      stderr: failed ? 'missing evidence' : '', exited: Promise.resolve(failed ? 1 : 0) };
  }) as typeof Bun.spawn);
  async function text(name: string, input = {}) {
    const tool = tools.get(`factory_${name}`)!;
    const result = await tool.execute('id', tool.parameters.parse(input), undefined, undefined, { cwd: worktree });
    return result.content[0]!.text;
  }
  async function call(name: string, input = {}) {
    const raw = await text(name, input);
    if (name === 'review_source') return raw;
    const value = JSON.parse(raw);
    if (process.env.SOFTWARE_FACTORY_REVIEW_START) expect(value.assignment).toBe(process.env.SOFTWARE_FACTORY_ASSIGNMENT_ID);
    return value.data;
  }
  return { names: [...tools.keys()].sort(), hooks, call, text, cleaned: () => temporary && !existsSync(temporary) };
}

test('ticket startup checks its own active tools, not worker publication tools', () => {
  Object.assign(process.env, { SOFTWARE_FACTORY_STARTUP_MODEL: 'local/model', SOFTWARE_FACTORY_COMPONENT: 'ticket_orchestrator' });
  const active = ['herdr_spawn', 'herdr_review_continue', 'factory_telemetry'];
  const start: Function[] = [];
  factory({ zod: z, getActiveTools: () => active, registerTool() {},
    on: (name: string, fn: Function) => { if (name === 'session_start') start.push(fn); }
  } as unknown as Parameters<typeof factory>[0]);
  const launch = () => start.forEach(fn => fn({}, { agent: { kind: 'main' }, model: { provider: 'local', id: 'model' } }));
  spyOn(process, 'exit').mockImplementation(() => { throw new Error('refused startup'); });
  const errors = spyOn(process.stderr, 'write').mockReturnValue(true);
  launch();
  active.splice(0, 1, 'factory_submit_outcome');
  expect(launch).toThrow('refused startup');
  expect(errors).toHaveBeenCalledWith(expect.stringContaining('herdr_spawn'));
});

test('a reviewer or checker starts only with the tool its lane publishes with', () => {
  spyOn(process, 'exit').mockImplementation(() => { throw new Error('refused startup'); });
  spyOn(process.stderr, 'write').mockReturnValue(true);
  for (const [mode, own, other] of [['checker', 'ruling', 'verdict'], ['fresh', 'verdict', 'ruling']]) {
    for (const [name, starts] of [[own, true], [other, false]] as const) {
      const start: Function[] = [];
      Object.assign(process.env, { SOFTWARE_FACTORY_STARTUP_MODEL: 'local/model', SOFTWARE_FACTORY_REVIEW_MODE: mode });
      const active = ['factory_assignment_context', 'factory_review_source', `factory_submit_${name}`];
      installStartupCheck({ on: (event: string, fn: Function) => { if (event === 'sessionStart') start.push(fn); },
        activeTools: () => active } as never, 'local/model', 'worker', pin, { assignment_role: 'reviewer', review_mode: mode! });
      const launch = () => start.forEach(fn => fn({}, { agentKind: 'main', model: { provider: 'local', id: 'model' } }));
      if (starts) launch();
      else expect(launch).toThrow('refused startup');
    }
  }
});

test('all producer roles get only assignment tools, scoped to the active dispatch', async () => {
  const operations = ['factory_assignment_context', 'factory_capture_evidence', 'factory_report_blocker', 'factory_run_check',
    'factory_submit_outcome'];
  for (const role of ['fixer', 'planner', 'verifier']) expect(worker(role).names).toEqual(operations);
  const { names, call, cleaned } = worker('author');
  expect(names).toEqual(operations);
  await expect(call('assignment_context', { dispatch: '/other' })).rejects.toThrow();
  expect(await call('assignment_context')).toEqual(['assignment', 'context', pin]);
  expect(await call('capture_evidence', { evidence: 'test log' })).toEqual(['assignment', 'capture', pin, '--evidence', 'test log']);
  await expect(call('capture_evidence', { content: '   ' })).rejects.toThrow();
  await expect(call('capture_evidence', { evidence: 'file', content: body })).rejects.toThrow();
  expect(await call('submit_outcome', { body, evidence_files: ['a', 'b'] })).toEqual(['assignment', 'complete', pin, '--evidence', 'a', '--evidence', 'b']);
  expect(cleaned()).toBe(true);
  expect(await call('report_blocker', { body })).toEqual(['assignment', 'block', pin]);
  expect(await call('report_blocker', { body, evidence_refs: ['logs/a', 'logs/b'] })).toEqual(['assignment', 'block', pin, '--evidence-ref', 'logs/a', '--evidence-ref', 'logs/b']);
  await expect(call('submit_outcome', { body })).rejects.toThrow('requires evidence');
  await expect(call('submit_outcome', { body, evidence_files: ['missing'] })).rejects.toThrow('missing evidence');
  expect(cleaned()).toBe(true);
  process.env.SOFTWARE_FACTORY_DISPATCH = '/other';
  await expect(call('assignment_context')).rejects.toThrow('No active');
});

test('a writer sees its scratch and evidence paths within the width OMP shows', async () => {
  // VF-001 (WC-T-001, slice-fixer-03): one compact line put scratch_dir past OMP's 768-byte clip, behind the
  // dispatch fields and approved inputs; the fixer guessed an attempt-local scratch and the guard refused it.
  const root = `/home/user/.herdr/worktrees/${'wordcount-'.repeat(8)}/delivery/.sdlc/orchestrations/${'b'.repeat(32)}`;
  const round = `${root}/tests/slice-01/round-05`;
  const context = { record: `/tmp/planning/.sdlc/orchestrations/${'b'.repeat(32)}/factory/WC-T-001/delivery.json`,
    run: 'b'.repeat(32), assignment: 'slice-fixer-03', attempt: 3, outcome: `${round}/fixer/attempt-03/outcome.md`,
    approved_inputs: { [`${root}/architecture/round-02/round.md`]: { binding: 'c'.repeat(64), verdicts: ['d'.repeat(64)] } },
    body: `Copy to your assigned scratch. ${'Context. '.repeat(80)}`, delivery_root: root, round_file: `${round}/round.md`,
    scratch_dir: `${root}/scratch/slice-fixer-03`, evidence_dir: `${round}/evidence` };
  const { text } = worker('fixer', pin, cwd, undefined, context);
  const raw = await text('assignment_context');
  const visible = raw.split('\n').map(line => line.slice(0, 768)).join('\n');
  const lead = visible.slice(0, visible.indexOf('"record"'));
  expect(lead).toContain(`"scratch_dir": "${context.scratch_dir}"`);
  expect(lead).toContain(`"evidence_dir": "${context.evidence_dir}"`);
  expect(lead).toContain(`"outcome": "${context.outcome}"`);
  expect(JSON.parse(raw).data).toEqual(context);
});

test('a writer reads its task sheet as plain text, without the record it came from', async () => {
  const sheet = '# Assignment `count-1`\n\nCount the runs.\n';
  expect(await worker('author', pin, cwd, undefined, { sheet, binding: 'c'.repeat(64) }).text('assignment_context')).toBe(sheet);
});

test('the bound check runs through the CLI with no input and no default call timeout', async () => {
  const timeout = spyOn(AbortSignal, 'timeout');
  const { call } = worker('author');
  expect(await call('run_check')).toEqual(['assignment', 'run-check', pin]);
  expect(timeout).not.toHaveBeenCalled();
  const signal = (Bun.spawn as unknown as { mock: { calls: [string[], Bun.SpawnOptions][] } }).mock.calls.at(-1)![1].signal;
  expect(signal?.aborted).toBe(false);
  await expect(call('run_check', { command: 'pytest' })).rejects.toThrow();
  process.env.SOFTWARE_FACTORY_DISPATCH = '/other';
  await expect(call('run_check')).rejects.toThrow('No active');
});

test('reviewers cannot run a check', () => {
  expect(worker('reviewer').names).not.toContain('factory_run_check');
});

test('a contextual reviewer is told where its problems go, with a checker and without', () => {
  process.env.SOFTWARE_FACTORY_REVIEW_MODE = 'contextual';
  const tools = new Map<string, { name: string; description: string }>();
  installWorkerTools(ompHost({ zod: z, registerTool: (tool: { name: string; description: string }) => tools.set(tool.name, tool) } as never),
    FACTORY, 'reviewer', () => pin);
  const { description } = tools.get('factory_submit_verdict')!;
  expect(description).toContain('Put new findings in body, unless your assignment asks for findings');
  expect(description).toContain('only the coverage list and what you checked in body');
});

// VF-124 (#71): tests/delivery/test_retained_submission.py runs this against a reserved verification it prepared
// through the CLI, so the native tools reach the real CLI. Without that dispatch there is nothing to run.
const vf124 = process.env.FACTORY_VF124_DISPATCH;
test.skipIf(!vf124)('vf124 the native tools run the bound check and submit through the CLI', async () => {
  process.env.SOFTWARE_FACTORY_DISPATCH = vf124;
  type Tool = { name: string; parameters: z.ZodType; execute: (...args: unknown[]) => Promise<{ content: { text: string }[] }> };
  const tools = new Map<string, Tool>();
  installWorkerTools(ompHost({ zod: z, registerTool: (tool: Tool) => tools.set(tool.name, tool) } as never), FACTORY, 'author', () => vf124);
  async function call(name: string, input = {}) {
    const tool = tools.get(`factory_${name}`)!;
    const result = await tool.execute('id', tool.parameters.parse(input), undefined, undefined,
      { cwd: process.env.FACTORY_VF124_ROOT });
    return JSON.parse(result.content[0]!.text).data;
  }
  const run = await call('run_check');
  expect(run.passed).toBe(true);
  const submitted = await call('submit_outcome', { body: 'The approved test passes on the retained candidate.',
    evidence_files: [process.env.FACTORY_VF124_EVIDENCE!] });
  writeFileSync(process.env.FACTORY_VF124_RESULT!, JSON.stringify({ run, submitted }));
}, 300_000);

test('authored text is not passed as an execution file on capture or submission', async () => {
  const { call } = worker('author');
  const text = 'I believe the integration passed.';
  expect(await call('capture_evidence', { content: text }))
    .toEqual(['assignment', 'capture', pin, '--authored-evidence', expect.any(String)]);
  expect(await call('submit_outcome', { body, evidence_content: text }))
    .toEqual(['assignment', 'complete', pin, '--authored-evidence', expect.any(String)]);
});

test('unfinished work and structured safety stops use the blocked transport', async () => {
  const { call } = worker('author');
  const prefix = ['assignment', 'block', pin];
  for (const disposition of ['PARTIAL', 'NO_PROGRESS']) {
    expect(await call('submit_outcome', { body, disposition })).toEqual([...prefix, '--disposition', disposition]);
  }
  const handoff = { category: 'dependency_repair', reason: 'Storage rejects iterator input' };
  const partial = { body, disposition: 'PARTIAL', handoff, evidence_files: ['scratch/failure.log'] };
  expect(await call('submit_outcome', partial)).toEqual([...prefix, '--disposition', 'PARTIAL',
    '--handoff', JSON.stringify(handoff), '--evidence', 'scratch/failure.log']);
  await expect(call('submit_outcome', { ...partial, disposition: 'COMPLETE' })).rejects.toThrow();
  await expect(call('submit_outcome', { ...partial, handoff: { ...handoff, category: 'voluntary' } })).rejects.toThrow();
  await expect(call('submit_outcome', { ...partial, handoff: { ...handoff, reason: ' ' } })).rejects.toThrow();
  const impediment = { category: 'authorization', operation: 'Publish a release', observation: 'No owner approval',
    impact: 'Release cannot proceed', resolution: 'Ask the release owner' };
  expect(await call('report_blocker', { body, impediment, evidence_refs: ['logs/approval'] }))
    .toEqual([...prefix, '--impediment', JSON.stringify(impediment), '--evidence-ref', 'logs/approval']);
  await expect(call('report_blocker', { body, impediment: { ...impediment, resolution: ' ' } })).rejects.toThrow();
});

test('reviewers publish only verdicts; evidence sources are exclusive', async () => {
  const { names, call } = worker('reviewer');
  expect(names).toEqual(['factory_assignment_context', 'factory_capture_evidence', 'factory_submit_verdict']);
  const submit = (params: object) => call('submit_verdict', { body, verdict: 'REQUEST_CHANGES', ...params });
  const prefix = ['artifact', 'verdict', pin, '--verdict', 'REQUEST_CHANGES'];
  expect(await submit({ evidence_files: ['a', 'b'] })).toEqual([...prefix, '--evidence-file', 'a', '--evidence-file', 'b']);
  expect(await submit({ evidence_content: body })).toEqual([...prefix, '--authored-evidence', expect.any(String)]);
  expect(await submit({ evidence_refs: ['a', 'b'] })).toEqual([...prefix, '--evidence-ref', 'a', '--evidence-ref', 'b']);
  expect(await submit({ evidence_not_applicable: 'text only' })).toEqual([...prefix, '--evidence-not-applicable', 'text only']);
  await expect(submit({ evidence_files: ['a'], evidence_refs: ['b'] })).rejects.toThrow('only one');
  await expect(submit({ evidence_content: body, evidence_not_applicable: 'none' })).rejects.toThrow('only one');
  await expect(submit({ evidence_refs: ['../other'] })).rejects.toThrow();
});

const problem = { id: 'F1', mark: 'now', title: 'Empty list', why: 'It counts one.', places: 'a.py:1', data_risk: false };

test('a verdict carries its findings as entries, and none when the reviewer lists none', async () => {
  for (const mode of ['contextual', 'fresh']) {
    process.env.SOFTWARE_FACTORY_REVIEW_MODE = mode;
    const { call } = worker('reviewer');
    const verdict = { body, verdict: 'REQUEST_CHANGES', evidence_refs: ['a'], ...(mode === 'fresh' ? { evidence_not_applicable: '' } : {}) };
    const bare = ['artifact', 'verdict', pin, '--verdict', 'REQUEST_CHANGES', '--evidence-ref', 'a'];
    expect(await call('submit_verdict', verdict)).toEqual(bare);
    expect(await call('submit_verdict', { ...verdict, findings: [problem] })).toEqual([...bare, '--findings', expect.any(String)]);
    await expect(call('submit_verdict', { ...verdict, findings: [{ ...problem, mark: 'soon' }] })).rejects.toThrow();
    await expect(call('submit_verdict', { ...verdict, findings: [{ ...problem, severity: 'high' }] })).rejects.toThrow();
  }
});

test('a checker has only its context, its sources and its ruling', async () => {
  process.env.SOFTWARE_FACTORY_REVIEW_MODE = 'checker';
  const { names, call } = worker('reviewer');
  expect(names).toEqual(['factory_assignment_context', 'factory_review_source', 'factory_submit_ruling']);
  const { mark, ...claim } = problem;
  const item = { ...claim, id: 'T1', state: 'BLOCK', fix: 'Count zero.', from: ['abc:F1'], untestable: false };
  expect(await call('submit_ruling', { body, items: [item] })).toEqual(['artifact', 'ruling', pin, '--items', expect.any(String)]);
  expect(await call('submit_ruling', { body, items: [] })).toEqual(['artifact', 'ruling', pin, '--items', expect.any(String)]);
  // A last look also writes the issues of what stays (ADR-052).
  const issue = { title: 'Count is wrong', items: ['T1'], what: 'It counts one.', impact: 'Every reader.', done_when: 'It counts zero.' };
  expect(await call('submit_ruling', { body, items: [{ ...item, state: 'LATER', serious: true }], issues: [issue] })).toEqual(
    ['artifact', 'ruling', pin, '--items', expect.any(String), '--issues', expect.any(String)]);
  // It says nothing about whether a test could show a gap, and need not.
  const { untestable, ...looked } = item;
  await call('submit_ruling', { body, items: [{ ...looked, state: 'UNPROVEN', serious: false }], issues: [issue] });
  await expect(call('submit_ruling', { body, items: [item], issues: [{ ...issue, items: [] }] })).rejects.toThrow();
  await expect(call('submit_ruling', { body, items: [item], issues: [{ ...issue, labels: ['bug'] }] })).rejects.toThrow();
  await expect(call('submit_ruling', { body, items: [{ ...item, state: 'APPROVED' }] })).rejects.toThrow();
  await expect(call('submit_ruling', { body })).rejects.toThrow();
});

test('a fixer gives the reason of each gap it leaves, only with a completed assignment', async () => {
  const { call } = worker('fixer');
  const done = { body, evidence_files: ['a'], gap_reasons: { T1: 'The product cannot return less than zero.' } };
  expect(await call('submit_outcome', done)).toEqual(['assignment', 'complete', pin, '--gap-reasons',
    JSON.stringify(done.gap_reasons), '--evidence', 'a']);
  await expect(call('submit_outcome', { ...done, gap_reasons: { T1: ' ' } })).rejects.toThrow();
});

test('packet IDs read hashed paths and cite only evidence for the active dispatch', async () => {
  const tmp = mkdtempSync(join(tmpdir(), 'packet-'));
  try {
    const root = join(tmp, 'long-directory/'.repeat(55));
    const name = `evidence/${'a'.repeat(64)}/test_wordcount.py`;
    const path = join(root, name);
    mkdirSync(join(root, 'evidence', 'a'.repeat(64)), { recursive: true });
    writeFileSync(path, body);
    const policy = join(root, 'audit.json');
    const sha = (s: string) => createHash('sha256').update(s).digest('hex');
    const manifest = JSON.stringify({ version: 'sdlc-v1', sources: [
      { allowed: true, source_kind: 'current_evidence', source_ref: sha(body), path_ref: sha(path) },
    ] });
    writeFileSync(policy, manifest);
    Object.assign(process.env, { SOFTWARE_FACTORY_REVIEW_MODE: 'fresh', SOFTWARE_FACTORY_AUDIT_MANIFEST: policy,
      SOFTWARE_FACTORY_AUDIT_SHA256: sha(manifest) });
    const { call, hooks, text } = worker('reviewer', pin, root, [
      { kind: 'requirements', path: join(root, 'requirement') },
      { kind: 'current_evidence', path, purpose: 'Predecessor abc (red): baseline' },
    ]);
    hooks.get('before_agent_start')!({}, {});
    const read = () => call('review_source', { source: 'S2' });
    await expect(read()).rejects.toThrow('context');
    const raw = await text('assignment_context');
    const visible = raw.split('\n').map(line => line.slice(0, 768)).join('\n');
    const listing = visible.slice(0, visible.indexOf('"delivery_root"'));
    expect(listing).toContain('"S1"');
    expect(listing).toContain('"S2"');
    expect(listing).toContain('"current_evidence"');
    expect(listing).toContain('Predecessor abc (red): baseline');
    const context = JSON.parse(raw).data;
    expect(context.delivery_root).toBe(root);
    expect(context.review_sources[1]).toMatchObject({ id: 'S2', path });
    expect(await read()).toBe(`[S2 | Predecessor abc (red): baseline]\n${body}`);
    await expect(call('review_source', { source: 'S1' })).rejects.toThrow('Not a current');
    const cite = (id: string) => call('submit_verdict', { body, verdict: 'APPROVED', evidence_refs: [id], evidence_not_applicable: '' });
    await expect(cite('S1')).rejects.toThrow('current_evidence');
    expect(await cite('S2')).toContain(name);
    process.env.SOFTWARE_FACTORY_DISPATCH = '/next';
    await expect(read()).rejects.toThrow('context');
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});

test('fresh verdicts expose no file capture parameters or tools', async () => {
  process.env.SOFTWARE_FACTORY_REVIEW_MODE = 'fresh';
  const { names, call } = worker('reviewer');
  expect(names).not.toContain('factory_capture_evidence');
  const decision = { body, verdict: 'APPROVED', evidence_refs: ['evidence/setup.log'], evidence_not_applicable: '' };
  expect(await call('submit_verdict', { ...decision, evidence_refs: [], evidence_not_applicable: 'Design only' }))
    .toContain('--evidence-not-applicable');
  await expect(call('submit_verdict', { ...decision, evidence_not_applicable: 'Design only' })).rejects.toThrow('only one');
  expect(await call('submit_verdict', decision)).toContain('evidence/setup.log');
  await expect(call('submit_verdict', { ...decision, evidence_files: ['other'] })).rejects.toThrow();
});

test('unbound workers cannot submit or launch other assignments', () => {
  expect(worker('author', '').names).toEqual([]);
});

test('managed reviewer follows the verified reservation only during its active turn', async () => {
  const worktree = mkdtempSync(join(tmpdir(), 'worker-review-'));
  try {
    const run = 'run-1', session = 'session-1', pane = 'w1:p1', name = 'worker';
    const root = join(worktree, '.sdlc/orchestrations', run);
    mkdirSync(root, { recursive: true });
    Object.assign(process.env, { SOFTWARE_FACTORY_RUN_ID: run, SOFTWARE_FACTORY_TICKET_ID: 'TASK-1', HERDR_WORKSPACE_ID: 'w1',
      HERDR_PANE_ID: pane, SOFTWARE_FACTORY_REVIEW_SESSION: session, SOFTWARE_FACTORY_REVIEW_MODE: 'contextual' });
    const make = (round: string) => {
      const dispatch = join(root, `dispatch-${round}`), verdict = join(root, `verdict-${round}`);
      writeFileSync(dispatch, `---\nround: ${round}\n---\n`);
      const execution_id = randomUUID();
      writeFileSync(`${dispatch}.launch.json`, JSON.stringify({ dispatch, outcome: verdict, execution_id, generation: 1 }));
      writeFileSync(`${dispatch}.launch.host.json`, JSON.stringify({ id: session }));
      if (round === '1') Object.assign(process.env, { SOFTWARE_FACTORY_EXECUTION_ID: execution_id,
        SOFTWARE_FACTORY_EXECUTION_DISPATCH: dispatch, SOFTWARE_FACTORY_EXECUTION_GENERATION: '1' });
      return { name, assignment_id: `review-${round}`, attempt: '1', gate: 'code', round, review_scope: 'ticket',
        review_pair_id: 'a'.repeat(64), review_binding_id: 'b'.repeat(64), dispatch, verdict };
    };
    const digest = (path: string) => createHash('sha256').update(readFileSync(path)).digest('hex');
    const first = await prepareReview(worktree, make('1'), { action: 'start', token: 'a'.repeat(64), name }, async () => {});
    process.env.SOFTWARE_FACTORY_REVIEW_START = first.path;
    const { hooks, call } = worker('reviewer', first.assignment.dispatch, worktree);
    const journal: unknown[] = [];
    const fire = (key: string, event = {}) => hooks.get(key)!(event, { cwd: worktree, isIdle: () => true,
      agent: { kind: 'main' }, hasPendingMessages: () => false,
      sessionManager: { getSessionId: () => session, getSessionFile: () => first.path + '.session', getBranch: () => journal } });
    fire('session_start');
    const turn = async (a: Reservation['assignment']) => {
      await expect(call('assignment_context')).rejects.toThrow('No active');
      const prompt = reviewPrompt(a);
      fire('input', { text: prompt, source: 'interactive' });
      fire('before_agent_start', { reason: 'prompt', prompt });
      journal.push({ type: 'message', id: a.assignment_id, message: { role: 'user', content: prompt } });
      expect(process.env.SOFTWARE_FACTORY_ASSIGNMENT_ID).toBe(a.assignment_id);
      expect(await fire('tool_call', { toolName: 'factory_assignment_context', input: {} })).toBeUndefined();
      expect(await call('assignment_context')).toEqual(['assignment', 'context', a.dispatch]);
      expect(await call('submit_verdict', { body, verdict: 'REQUEST_CHANGES' }))
        .toEqual(['artifact', 'verdict', a.dispatch, '--verdict', 'REQUEST_CHANGES', '--body', body]);
      writeFileSync(a.verdict, 'findings');
      await fire('agent_end', { messages: [{ role: 'assistant', stopReason: 'stop', content: [] }] });
      expect(await fire('tool_call', { toolName: 'factory_assignment_context', input: {} })).toMatchObject({ block: true });
    };
    await turn(first.assignment);
    const next = await prepareReview(worktree, make('2'), { action: 'continue', token: 'b'.repeat(64), name, pane, session,
      restart_from: first.path, host_start: first.path, preceding_reservation_digest: first.digest,
      preceding_verdict_digest: digest(first.assignment.verdict), host_digest: digest(`${first.path}.host.json`),
      settlement_digest: digest(join(root, 'review-control', first.assignment.series, 'review-1.1.settled.json')) }, async () => {});
    await turn(next.assignment);
    await expect(call('assignment_context')).rejects.toThrow('No active');
  } finally {
    rmSync(worktree, { recursive: true, force: true });
  }
});
