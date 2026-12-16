import { afterEach, expect, test } from 'bun:test';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { context, trace } from '@opentelemetry/api';
import { InMemorySpanExporter, SimpleSpanProcessor, TracerProvider } from '@opentelemetry/sdk-trace';
import { continueReview, prepareReview, recordReviewNotSubmitted, reviewPrompt } from './continuation';
import type { Reservation, ReviewParams } from './continuation';
import factory from './index';
import { agentName } from './records';

const saved = { ...process.env };
let cwd: string;
afterEach(() => {
  context.disable(); trace.disable(); process.env = { ...saved };
  rmSync(cwd, { recursive: true, force: true });
});

const sha = (text: string) => createHash('sha256').update(text).digest('hex');
const run = 'a'.repeat(32);
const ticket = 'TASK-1';
const session = '01910000-0000-7000-8000-000000000000';
const traceparent = '00-1234567890abcdef1234567890abcdef-1234567890abcdef-01';

function fixture() {
  cwd = mkdtempSync(join(tmpdir(), 'factory-continuation-'));
  const root = join(cwd, '.sdlc/orchestrations', run);
  mkdirSync(root, { recursive: true });
  Object.assign(process.env, { SOFTWARE_FACTORY_RUN_ID: run, SOFTWARE_FACTORY_TICKET_ID: ticket, HERDR_WORKSPACE_ID: 'w1',
    SOFTWARE_FACTORY_TRACEPARENT: traceparent, SOFTWARE_FACTORY_REVIEW_MODE: 'contextual', SOFTWARE_FACTORY_COMPONENT: 'worker' });
  return root;
}

function worker() {
  const exporter = new InMemorySpanExporter();
  trace.setGlobalTracerProvider(new TracerProvider({ spanProcessors: [new SimpleSpanProcessor({ exporter })] }));
  context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable());
  type Handler = (data: unknown, ctx: unknown) => unknown;
  const handlers = new Map<string, Handler[]>();
  const reminders: unknown[] = [];
  const schema = { regex: () => schema, min: () => schema, optional: () => schema };
  factory({
    on(event: string, cb: Handler) { handlers.set(event, [...(handlers.get(event) ?? []), cb]); },
    sendMessage(message: unknown, options: unknown) { reminders.push({ message, options }); },
    registerTool() {}, zod: { object: () => ({}), string: () => schema },
  } as unknown as Parameters<typeof factory>[0]);
  const journal: { id: string; type: string; message: { role: string; content: string } }[] = [];
  const ctx = { cwd, isIdle: () => true, hasPendingMessages: () => false, ui: { notify() {} }, sessionManager: { getSessionId: () => process.env.SOFTWARE_FACTORY_REVIEW_SESSION,
    getSessionFile: () => join(cwd, 'host-transcript'), getBranch: () => journal, getLeafId: () => journal.at(-1)?.id ?? null } };
  return { exporter, journal, reminders, fire: (event: string, data: unknown) => handlers.get(event)?.map(cb => cb(data, ctx)) };
}

test('two corrections retain one verified session and isolate execution, audit, and transcript turns', async () => {
  const root = fixture();
  const name = 'reviewer_a';
  const pane = 'w1:p1';
  Object.assign(process.env, { SOFTWARE_FACTORY_WORKER_NAME: name, HERDR_PANE_ID: pane });
  const input = join(root, 'review-input');
  const make = (n: number) => {
    const dispatch = join(root, `dispatch-${n}.md`);
    const verdict = join(root, `verdict-${n}.md`);
    const audit_manifest = join(root, `audit-${n}.json`);
    writeFileSync(dispatch, `Review binding ${n}`);
    writeFileSync(audit_manifest, JSON.stringify({ version: 'sdlc-v1', sources: [
      { path_ref: sha(input), source_kind: 'current_evidence', source_ref: sha(`source-${n}`), allowed: n !== 2 },
    ] }));
    return { name, assignment_id: `review-${n}`, attempt: '1', gate: 'code', round: String(n), review_scope: 'slice-01',
      review_pair_id: sha(`pair-${n}`), review_binding_id: sha(`binding-${n}`), dispatch, verdict, audit_manifest };
  };
  const rounds = [1, 2, 3, 4].map(make);
  const first = await prepareReview(cwd, rounds[0]!);
  process.env.SOFTWARE_FACTORY_REVIEW_START = first.path;
  process.env.SOFTWARE_FACTORY_REVIEW_SESSION = session;
  writeFileSync(input, 'evidence');
  const { exporter, journal, reminders, fire } = worker();
  fire('session_start', {});
  let submitted = 0;
  const submit = async (assignment: typeof first.assignment) => {
    submitted++;
    const prompt = reviewPrompt(assignment);
    expect(fire('input', { source: 'interactive', text: prompt })).toEqual([undefined]);
    fire('before_agent_start', { reason: 'prompt', prompt });
    journal.push({ id: `turn-${submitted}`, type: 'message', message: { role: 'user', content: prompt } });
    fire('tool_result', { toolName: 'read', details: { resolvedPath: input, displayContent: { text: 'evidence' } } });
    trace.getTracer('fixture').startSpan(`native-turn-${submitted}`).end();
    if (submitted === 1) {
      fire('agent_end', { messages: [{ role: 'assistant', stopReason: 'stop', content: [{ type: 'text', text: 'APPROVED' }] }] });
      expect(reminders).toEqual([{ message: expect.objectContaining({ content: expect.stringContaining('factory_submit_verdict') }),
        options: { triggerTurn: true } }]);
      expect(existsSync(join(dirname(first.path), 'review-1.1.settled.json'))).toBe(false);
    }
    writeFileSync(assignment.verdict, `original-${submitted}`);
    fire('agent_end', { willContinue: true });
    fire('agent_end', { awaitingAsyncWork: true });
    expect(exporter.getFinishedSpans().filter(span => span.name === 'factory.assignment')).toHaveLength(submitted - 1);
    fire('agent_end', {});
  };
  await submit(first.assignment);
  const live = async () => ({ cwd, name: agentName(name, pane), pane_id: pane, workspace_id: 'w1', agent_status: 'idle',
    agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'id', value: session } });
  const params = (n: number) => ({ ...rounds[n - 1]!, name, pane, host_session_id: session,
    preceding_attempt: '1', preceding_assignment_id: `review-${n - 1}`, preceding_verdict_digest: sha(`original-${n - 1}`) });
  // The original exists, but loss of the live host or a stale predecessor digest never submits work.
  await expect(continueReview(cwd, { ...params(2), preceding_verdict_digest: sha('stale') }, live, submit)).rejects.toThrow('did not verify');
  await expect(continueReview(cwd, params(2), async () => ({ ...await live(), agent_session: undefined }), submit)).rejects.toThrow('not the recorded settled');
  await expect(continueReview(cwd, params(2), async () => ({ ...await live(), cwd: '/other' }), submit))
    .rejects.toThrow('not the recorded settled');
  const retained = `${first.assignment.verdict}.retained`;
  renameSync(first.assignment.verdict, retained);
  symlinkSync(retained, first.assignment.verdict);
  await expect(continueReview(cwd, params(2), live, submit)).rejects.toThrow('canonical');
  rmSync(first.assignment.verdict);
  renameSync(retained, first.assignment.verdict);
  await expect(continueReview(cwd, params(2), live, submit, async () => { throw new Error('reserve timeout'); }))
    .rejects.toThrow('reserve timeout');
  expect(submitted).toBe(1);
  expect((await continueReview(cwd, params(2), live, submit)).review_pair_id).toBe(params(2).review_pair_id);
  const next = { ...rounds[2]!, name };
  const previous = rounds[1]!.verdict;
  writeFileSync(previous, 'changed after settlement');
  await expect(continueReview(cwd, next, live, submit)).rejects.toThrow('verdict did not verify');
  writeFileSync(previous, 'original-2');
  const moved = await continueReview(cwd, next, async (target, expected) => {
    expect(target).toBe(pane);
    expect(expected).toBe(session);
    return { ...await live(), name: undefined, pane_id: 'w3:p4', workspace_id: 'w3' };
  }, async (assignment, target) => {
    expect(target).toBe('w3:p4');
    expect(assignment.preceding_verdict_digest).toBe(sha('original-2'));
    await submit(assignment);
  });
  expect(moved.pane).toBe('w3:p4');
  // No ledger/index is involved: a written original and a durable reservation prevent duplicate dispatch.
  await expect(continueReview(cwd, params(3), live, submit)).rejects.toThrow('already has an original');
  let ambiguous = 0;
  await expect(continueReview(cwd, params(4), live, async () => { ambiguous++; throw new Error('ambiguous Herdr response'); })).rejects.toThrow('ambiguous');
  await expect(continueReview(cwd, params(4), live, submit)).rejects.toThrow('Latest contextual predecessor did not verify');
  expect([submitted, ambiguous]).toEqual([3, 1]);
  const spans = exporter.getFinishedSpans();
  const executions = spans.filter(span => span.name === 'factory.assignment');
  expect(executions.map(span => [span.attributes['software_factory.host_session_id'], span.attributes['software_factory.session_start_mode'],
    span.attributes['software_factory.dispatch_turn_id'], span.attributes['software_factory.preceding_assignment_id']])).toEqual([
    [session, 'new', 'turn-1', undefined], [session, 'resumed', 'turn-2', 'review-1'], [session, 'resumed', 'turn-3', 'review-2'],
  ]);
  expect(spans.filter(span => span.name.startsWith('native-turn-')).map(span => span.parentSpanContext?.spanId))
    .toEqual(executions.map(span => span.spanContext().spanId));
  expect(spans.filter(span => span.name === 'factory.context_access').map(span => [span.attributes['software_factory.assignment_id'],
    span.attributes['software_factory.source_ref'], span.attributes['software_factory.policy_decision']])).toEqual(
    [1, 2, 3].map(n => [`review-${n}`, sha(`source-${n}`), n === 2 ? 'deny' : 'allow']));

  expect(executions.map(span => span.attributes['software_factory.assignment_settled'])).toEqual([true, true, true]);
});

function assignment(root: string, n: number, name: string) {
  const dispatch = join(root, `dispatch-${n}.md`);
  writeFileSync(dispatch, `Bound artifact and evidence ${n}`);
  return { name, assignment_id: `review-${n}`, attempt: '1', gate: 'code', round: String(n), review_scope: 'ticket',
    review_pair_id: sha(`pair-${n}`), review_binding_id: sha(`binding-${n}`), dispatch, verdict: join(root, `verdict-${n}.md`) };
}

test('failed claim leaves no hostless reservation blocking an unsubmitted review', async () => {
  const params = assignment(fixture(), 1, 'reviewer_a');
  await expect(prepareReview(cwd, params, undefined, async () => { throw new Error('reserve timeout'); }))
    .rejects.toThrow('reserve timeout');
  const first = await prepareReview(cwd, params);
  expect(JSON.parse(readFileSync(first.path, 'utf8')).assignment_id).toBe(params.assignment_id);
});

function approvalFor(first: Reservation, replacement: ReviewParams) {
  return { decision: 'approve_contextual_restart', run, ticket, series: first.assignment.series,
    preceding_assignment_id: first.assignment.assignment_id, preceding_attempt: first.assignment.attempt, preceding_reservation_digest: first.digest,
    assignment_id: replacement.assignment_id, attempt: replacement.attempt, round: replacement.round, name: replacement.name,
    review_binding_id: replacement.review_binding_id, dispatch_digest: sha(readFileSync(replacement.dispatch, 'utf8')) };
}

test.each([true, false])('recovery preserves originals and permits pane-loss replacement only with settlement (settled: %s)', async settled => {
  const root = fixture();
  const first = await prepareReview(cwd, assignment(root, 1, 'reviewer_a'));
  const pane = 'w1:p1';
  const child = Bun.spawn([process.execPath, '-e', `
    import { installReviewWorker, reviewPrompt } from ${JSON.stringify(import.meta.resolve('./continuation'))};
    import { readFileSync, writeFileSync } from 'node:fs';
    const path = ${JSON.stringify(first.path)};
    const assignment = JSON.parse(readFileSync(path, 'utf8'));
    const journal = [];
    const ctx = { cwd: process.cwd(), isIdle: () => true, sessionManager: {
      getSessionId: () => process.env.SOFTWARE_FACTORY_REVIEW_SESSION, getSessionFile: () => path + '.transcript', getBranch: () => journal,
    } };
    const hooks = new Map();
    const fire = (name, event) => hooks.get(name)(event, ctx);
    installReviewWorker({ on: (name, cb) => hooks.set(name, cb) }, path, () => () => {});
    fire('session_start', {});
    const prompt = reviewPrompt(assignment);
    fire('input', { source: 'interactive', text: prompt });
    fire('before_agent_start', { reason: 'prompt', prompt });
    journal.push({ type: 'message', id: 'original-turn', message: { role: 'user', content: prompt } });
    writeFileSync(assignment.verdict, 'original verdict and findings');
    if (${settled}) fire('agent_end', {});
    console.log('ready');
    await new Response(Bun.stdin.stream()).text();
  `], { cwd, env: { ...process.env, HERDR_PANE_ID: pane, SOFTWARE_FACTORY_WORKER_NAME: first.assignment.name,
    SOFTWARE_FACTORY_REVIEW_SESSION: session }, stdin: 'pipe', stdout: 'pipe', stderr: 'inherit' });
  try {
    const output = child.stdout.getReader();
    expect(new TextDecoder().decode((await output.read()).value)).toBe('ready\n');
    output.releaseLock();
    const receipt = join(dirname(first.path), 'review-1.1.settled.json');
    const originals = [first.path, first.assignment.dispatch, first.assignment.verdict, ...(settled ? [receipt] : [])];
    const original = originals.map(path => readFileSync(path, 'utf8'));
    const params = { ...assignment(root, 2, 'reviewer_a_replacement'), restart_from: first.path,
      preceding_verdict_digest: sha(original[2]!) };
    const lost = async (oldPane: string, workspace: string) => oldPane === pane && workspace === 'w1';
    await expect(prepareReview(cwd, params, lost)).rejects.toThrow('still live');
    child.kill();
    await child.exited;
    process.env.HERDR_WORKSPACE_ID = 'w2';
    if (!settled) {
      await expect(prepareReview(cwd, params, lost)).rejects.toThrow('verdict did not verify');
      const restart_approval = join(root, 'owner-answer.json');
      writeFileSync(restart_approval, JSON.stringify(approvalFor(first, params)));
      await expect(prepareReview(cwd, { ...params, restart_approval, preceding_verdict_digest: sha('wrong original') })).rejects.toThrow('verdict did not verify');
      const replacement = await prepareReview(cwd, { ...params, restart_approval });
      expect(replacement.assignment).toMatchObject({ restart_reason: 'owner_approved', preceding_verdict_digest: sha(original[2]!) });
      expect(originals.map(path => readFileSync(path, 'utf8'))).toEqual(original);
      expect(existsSync(params.verdict)).toBe(false);
      return;
    }
    await expect(prepareReview(cwd, params, async () => false)).rejects.toThrow('verified pane loss');
    await expect(prepareReview(cwd, params, async () => { throw new Error('inventory unavailable'); })).rejects.toThrow('inventory unavailable');
    await expect(prepareReview(cwd, { ...params, restart_from: `${first.path}.copy` }, lost)).rejects.toThrow('latest reservation');
    await expect(prepareReview(cwd, { ...params, preceding_verdict_digest: sha('wrong original') }, lost)).rejects.toThrow('verdict did not verify');
    const sameRound = { ...params, round: '1', attempt: '2' };
    await expect(prepareReview(cwd, { ...sameRound, review_pair_id: first.assignment.review_pair_id }, lost)).rejects.toThrow('new round');
    await expect(prepareReview(cwd, { ...sameRound, review_binding_id: first.assignment.review_binding_id }, lost)).rejects.toThrow('new round');
    expect(existsSync(join(dirname(first.path), 'review-1.1.next.json'))).toBe(false);
    const replacement = await prepareReview(cwd, params, lost);
    expect(replacement.assignment).toMatchObject({ preceding_assignment_id: 'review-1', preceding_attempt: '1',
      preceding_reservation_digest: sha(original[0]!), preceding_verdict_digest: sha(original[2]!), restart_reason: 'pane_lost' });
    expect(existsSync(params.verdict)).toBe(false);
    await expect(prepareReview(cwd, params, lost)).rejects.toThrow('latest reservation');
    const newSession = '01910000-0000-7000-8000-000000000001';
    Object.assign(process.env, { SOFTWARE_FACTORY_REVIEW_START: replacement.path, SOFTWARE_FACTORY_REVIEW_SESSION: newSession,
      SOFTWARE_FACTORY_WORKER_NAME: params.name, HERDR_PANE_ID: 'w2:p1' });
    const { exporter, journal, fire } = worker();
    const prompt = reviewPrompt(replacement.assignment);
    expect(fire('input', { source: 'interactive', text: prompt })).toEqual([{ handled: true }]);
    journal.push({ type: 'message', id: 'original-turn', message: { role: 'user', content: 'prior transcript' } });
    expect(() => fire('session_start', {})).toThrow('empty OMP session');
    journal.length = 0;
    fire('session_start', {});
    expect(fire('input', { source: 'interactive', text: prompt })).toEqual([undefined]);
    fire('before_agent_start', { reason: 'prompt', prompt });
    journal.push({ type: 'message', id: 'replacement-turn', message: { role: 'user', content: prompt } });
    writeFileSync(params.verdict, 'new attributed verdict on the new binding');
    fire('agent_end', {});
    expect(originals.map(path => readFileSync(path, 'utf8'))).toEqual(original);
    expect(exporter.getFinishedSpans().find(span => span.name === 'factory.assignment')?.attributes).toMatchObject({
      'software_factory.worker.name': params.name, 'software_factory.host_session_id': newSession, 'software_factory.session_start_mode': 'restarted',
      'software_factory.review_binding_id': params.review_binding_id, 'software_factory.restart_reason': 'pane_lost',
      'software_factory.dispatch_turn_id': 'replacement-turn', 'software_factory.assignment_settled': true,
    });
  } finally {
    if (child.exitCode === null) child.kill();
    await child.exited;
  }
});

test('other restart paths require a bound owner decision and positive pre-prompt closure evidence', async () => {
  const root = fixture();
  const first = await prepareReview(cwd, assignment(root, 1, 'reviewer_a'));
  const replacement = { ...assignment(root, 2, 'reviewer_a_replacement'), restart_from: first.path,
    round: '1', attempt: '2', review_pair_id: first.assignment.review_pair_id, review_binding_id: first.assignment.review_binding_id,
    restart_approval: join(root, 'owner-answer.json') };
  const approval = approvalFor(first, replacement);
  writeFileSync(replacement.restart_approval, JSON.stringify(approval));
  await expect(prepareReview(cwd, replacement)).rejects.toThrow('writer state is ambiguous');
  recordReviewNotSubmitted(first, { pane: 'w1:p1', name: first.assignment.name, workspace: 'w1', session });
  writeFileSync(replacement.restart_approval, JSON.stringify({ ...approval, attempt: '3' }));
  await expect(prepareReview(cwd, replacement)).rejects.toThrow('not bound');
  writeFileSync(replacement.restart_approval, JSON.stringify(approval));
  const restarted = await prepareReview(cwd, replacement);
  expect(restarted.assignment).toMatchObject({ round: '1', attempt: '2', review_binding_id: first.assignment.review_binding_id,
    restart_reason: 'owner_approved', restart_approval_digest: sha(JSON.stringify(approval)) });
});

test.each([false, true])('fresh review telemetry marks only terminal settlement, not shutdown (settled: %s)', settled => {
  fixture();
  delete process.env.SOFTWARE_FACTORY_REVIEW_START;
  Object.assign(process.env, { SOFTWARE_FACTORY_WORKER_NAME: 'reviewer_b', SOFTWARE_FACTORY_REVIEW_MODE: 'fresh',
    SOFTWARE_FACTORY_ASSIGNMENT_ROLE: 'reviewer', SOFTWARE_FACTORY_ASSIGNMENT_ID: 'fresh-review' });
  const { exporter, fire } = worker();
  fire('before_agent_start', {});
  fire('agent_end', { willContinue: true });
  fire('agent_end', { awaitingAsyncWork: true });
  const spans = () => exporter.getFinishedSpans().filter(span => span.name === 'factory.assignment');
  expect(spans()).toHaveLength(0);
  if (settled) {
    fire('agent_end', {});
    expect(spans()).toHaveLength(1);
  }
  fire('session_shutdown', {});
  expect(spans()).toHaveLength(1);
  const attributes = spans()[0]!.attributes;
  expect(attributes['software_factory.assignment_settled']).toBe(settled ? true : undefined);
  expect(attributes['software_factory.preceding_assignment_id']).toBeUndefined();
});
