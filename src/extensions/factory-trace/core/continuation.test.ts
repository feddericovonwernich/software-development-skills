import { afterEach, expect, test } from 'bun:test';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { context, trace } from '@opentelemetry/api';
import { InMemorySpanExporter, SimpleSpanProcessor, TracerProvider } from '@opentelemetry/sdk-trace';
import { installReviewWorker, prepareReview, processScope, reviewDecision, reviewPrompt, verifyReviewHost } from './continuation';
import type { Reservation, ReviewDecision, ReviewParams } from './continuation';
import factory from '../index';
import { ompHost } from '../omp/host';

const saved = { ...process.env };
let cwd: string;
afterEach(() => {
  context.disable(); trace.disable(); process.env = { ...saved };
  if (cwd) rmSync(cwd, { recursive: true, force: true });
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
  const schema = { regex: () => schema, min: () => schema, optional: () => schema };
  factory({
    on(event: string, cb: Handler) { handlers.set(event, [...(handlers.get(event) ?? []), cb]); },
    registerTool() {}, zod: { object: () => ({}), string: () => schema },
  } as unknown as Parameters<typeof factory>[0]);
  const journal: { id: string; type: string; message: { role: string; content: string } }[] = [];
  const ctx = { cwd, isIdle: () => true, hasPendingMessages: () => false, ui: { notify() {} }, sessionManager: { getSessionId: () => process.env.SOFTWARE_FACTORY_REVIEW_SESSION,
    getSessionFile: () => join(cwd, 'host-transcript'), getBranch: () => journal, getLeafId: () => journal.at(-1)?.id ?? null } };
  return { exporter, journal, fire: (event: string, data: unknown) => handlers.get(event)?.map(cb => cb(data, ctx)) };
}

function start(params: ReviewParams) {
  return prepareReview(cwd, params, { action: 'start', name: params.name, token: sha(params.dispatch) }, async () => {});
}

function successor(previous: Reservation, next: ReviewParams): ReviewDecision {
  const p = previous.assignment;
  const receipt = join(dirname(previous.path), `${p.assignment_id}.${p.attempt}.settled.json`);
  return reviewDecision({ name: next.name, token: sha(next.dispatch), session, host_start: p.host_start,
    restart_from: previous.path, preceding_reservation_digest: previous.digest,
    host_digest: sha(readFileSync(`${p.host_start}.host.json`, 'utf8')), settlement_digest: sha(readFileSync(receipt, 'utf8')),
    preceding_verdict_digest: sha(readFileSync(p.verdict, 'utf8')),
    ...(p.name === next.name ? { action: 'continue', pane: 'w1:p1' } : { action: 'replace', restart_reason: 'pane_lost' }) }, next.name);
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
  const first = await start(rounds[0]!);
  process.env.SOFTWARE_FACTORY_REVIEW_START = first.path;
  process.env.SOFTWARE_FACTORY_REVIEW_SESSION = session;
  writeFileSync(input, 'evidence');
  const { exporter, journal, fire } = worker();
  fire('session_start', {});
  const target = { session, pane, name, workspace: 'w1' };
  const acknowledgment = verifyReviewHost(first, target);
  expect(acknowledgment).toMatchObject({ ...target, reservationDigest: first.digest, instance: { pid: process.pid } });
  const hostPath = `${first.path}.host.json`;
  const originalHost = readFileSync(hostPath);
  for (const change of [{ reservationDigest: sha('another') }, { session: 'bad id' }, { pane: '' }, { name: 'other' }, { workspace: '' }]) {
    writeFileSync(hostPath, JSON.stringify({ ...acknowledgment, ...change }));
    expect(() => verifyReviewHost(first, target)).toThrow('acknowledgment');
  }
  writeFileSync(hostPath, originalHost);
  for (const change of [{ session: 'other' }, { pane: 'w1:p2' }, { name: 'other' }, { workspace: 'w2' }]) {
    expect(() => verifyReviewHost(first, { ...target, ...change })).toThrow('expected reservation');
  }
  const prompt = reviewPrompt(first.assignment);
  const receiptPath = join(dirname(first.path), 'review-1.1.settled.json');
  for (const path of [first.path, first.assignment.dispatch, receiptPath]) {
    const bytes = existsSync(path) ? readFileSync(path, 'utf8') : undefined;
    writeFileSync(path, `${bytes ?? ''} `);
    expect(fire('input', { source: 'interactive', text: prompt })).toEqual([{ handled: true }]);
    if (bytes === undefined) rmSync(path); else writeFileSync(path, bytes);
  }
  for (const change of [{ source: 'extension' }, { images: [{}] }, { text: `${prompt} extra` }]) {
    expect(fire('input', { source: 'interactive', text: prompt, ...change })).toEqual([{ handled: true }]);
  }
  let submitted = 0;
  const submit = async (assignment: typeof first.assignment) => {
    submitted++;
    const prompt = reviewPrompt(assignment);
    expect(fire('input', { source: 'interactive', text: prompt })).toEqual([undefined]);
    fire('before_agent_start', { reason: 'prompt', prompt });
    journal.push({ id: `turn-${submitted}`, type: 'message', message: { role: 'user', content: prompt } });
    fire('tool_result', { toolName: 'read', details: { resolvedPath: input, displayContent: { text: 'evidence' } } });
    trace.getTracer('fixture').startSpan(`native-turn-${submitted}`).end();
    writeFileSync(assignment.verdict, `original-${submitted}`);
    fire('agent_end', { willContinue: true });
    fire('agent_end', { awaitingAsyncWork: true });
    expect(exporter.getFinishedSpans().filter(span => span.name === 'factory.assignment')).toHaveLength(submitted - 1);
    fire('agent_end', {});
  };
  await submit(first.assignment);
  const second = rounds[1]!;
  const decision = successor(first, second);
  const claim = async () => {};
  for (const change of [{ preceding_reservation_digest: sha('stale') }, { host_start: '/other' }]) {
    await expect(prepareReview(cwd, second, { ...decision, ...change }, async () => { throw new Error('unexpected claim'); }))
      .rejects.toThrow('predecessor changed');
  }
  const retained = `${first.assignment.verdict}.retained`;
  renameSync(first.assignment.verdict, retained);
  symlinkSync(retained, first.assignment.verdict);
  await expect(prepareReview(cwd, second, decision, claim)).rejects.toThrow('canonical');
  rmSync(first.assignment.verdict);
  renameSync(retained, first.assignment.verdict);
  await expect(prepareReview(cwd, second, decision, async () => { throw new Error('reserve timeout'); }))
    .rejects.toThrow('reserve timeout');
  expect(submitted).toBe(1);
  for (const path of [first.assignment.dispatch, second.audit_manifest, first.path]) {
    const bytes = readFileSync(path);
    await expect(prepareReview(cwd, second, decision, async () => writeFileSync(path, `${bytes} `)))
      .rejects.toThrow(/differs from the reservation|predecessor reservation changed/);
    writeFileSync(path, bytes);
  }
  const invalidated = `${first.path}.invalidated`;
  writeFileSync(invalidated, '');
  expect(() => verifyReviewHost(first, target)).toThrow('expected reservation');
  await expect(prepareReview(cwd, second, decision, claim)).rejects.toThrow('session changed');
  rmSync(invalidated);
  const continued = await prepareReview(cwd, second, decision, claim);
  expect(continued.assignment.host_start).toBe(first.path);
  expect(continued.assignment.review_pair_id).toBe(second.review_pair_id);
  journal.push({ id: 'interloper', type: 'message', message: { role: 'user', content: 'unrelated turn' } });
  expect(fire('input', { source: 'interactive', text: reviewPrompt(continued.assignment) })).toEqual([{ handled: true }]);
  journal.pop();
  await submit(continued.assignment);
  const next = rounds[2]!;
  const resolved = successor(continued, next);
  await expect(prepareReview(cwd, next, resolved, async () => {
    writeFileSync(second.verdict, 'changed during reservation');
  })).rejects.toThrow('predecessor verdict changed');
  writeFileSync(second.verdict, 'original-2');
  const prepared = await prepareReview(cwd, next, resolved, claim);
  expect(prepared.assignment.preceding_verdict_digest).toBe(sha('original-2'));
  const receipt = join(dirname(first.path), 'review-2.1.settled.json');
  const original = readFileSync(receipt);
  writeFileSync(receipt, '{}');
  expect(fire('input', { source: 'interactive', text: reviewPrompt(prepared.assignment) })).toEqual([{ handled: true }]);
  writeFileSync(receipt, original);
  await submit(prepared.assignment);
  await expect(prepareReview(cwd, next, resolved, claim)).rejects.toThrow('already has an original');
  const final = rounds[3]!;
  const competing = await Promise.allSettled([1, 2].map(() => prepareReview(cwd, final, successor(prepared, final), claim)));
  expect(competing.filter(result => result.status === 'fulfilled')).toHaveLength(1);
  expect(competing.filter(result => result.status === 'rejected')).toHaveLength(1);
  expect(submitted).toBe(3);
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

test('only complete, consistent CLI decisions may select a continuing or replacement reviewer', () => {
  const name = 'reviewer_a', token = sha('token');
  expect(reviewDecision({ action: 'start', name, token }, name).action).toBe('start');
  const next = { action: 'continue', name, token, session, pane: 'w1:p1', host_start: '/start', restart_from: '/previous',
    preceding_reservation_digest: sha('previous'), preceding_verdict_digest: sha('verdict'), host_digest: sha('host'),
    settlement_digest: sha('settled'), session_file: '/session', harness: 'claude' };
  expect(reviewDecision(next, name)).toMatchObject({ session_file: '/session', harness: 'claude' });
  for (const change of [{ token: [token] }, { token: 'short' }, { host_start: undefined }, { restart_from: undefined },
    { preceding_reservation_digest: 'short' }, { preceding_verdict_digest: 'short' }, { host_digest: 'short' },
    { session: 123 }, { session: 'bad id' }, { unstarted: false }, { pane: 1 }, { pane: '' }, { harness: 1 },
    { session_file: 'relative' }, { session_file: null }, { action: 'replace', restart_reason: 'other', restart_approval_digest: token },
    { action: 'replace', restart_reason: 'owner_approved' }]) {
    expect(() => reviewDecision({ ...next, ...change }, name)).toThrow('Incomplete');
  }
});

test('an invalid assignment never consumes a claim, and an original appearing during the claim wins', async () => {
  const root = fixture(), params = assignment(root, 1, 'reviewer_a');
  const decision = { action: 'start', name: params.name, token: sha(params.dispatch) } as const;
  let claims = 0;
  const claim = async () => { claims++; };
  const outside = join(cwd, 'outside');
  writeFileSync(outside, 'unrelated');
  for (const change of [{ name: 'Bad' }, { assignment_id: 'bad id' }, { attempt: '0' }, { round: '0' },
    { review_pair_id: 'short' }, { review_binding_id: 'short' }, { dispatch: outside }, { verdict: outside }]) {
    await expect(prepareReview(cwd, { ...params, ...change }, decision, claim)).rejects.toThrow(/canonical|Incomplete/);
  }
  expect(claims).toBe(0);
  await expect(prepareReview(cwd, params, decision, async () => writeFileSync(params.verdict, 'original')))
    .rejects.toThrow('already has an original');
  await expect(prepareReview(cwd, params, decision, claim)).rejects.toThrow('already has an original');
  expect(claims).toBe(0);
  expect(readFileSync(params.verdict, 'utf8')).toBe('original');
});

test('failed claim leaves no hostless reservation blocking an unsubmitted review', async () => {
  const params = assignment(fixture(), 1, 'reviewer_a');
  await expect(prepareReview(cwd, params, { action: 'start', name: params.name, token: sha(params.dispatch) },
    async () => { throw new Error('reserve timeout'); })).rejects.toThrow('reserve timeout');
  const first = await start(params);
  expect(JSON.parse(readFileSync(first.path, 'utf8')).assignment_id).toBe(params.assignment_id);
});

test.each(['pane_lost', 'owner_approved'])('CLI replacement preserves originals and a clean new session across boots: %s', async reason => {
  const root = fixture();
  const first = await start(assignment(root, 1, 'reviewer_a'));
  const host = `${first.path}.host.json`;
  const receipt = join(dirname(first.path), 'review-1.1.settled.json');
  writeFileSync(host, JSON.stringify({ session, pane: 'w1:p1', workspace: 'w1', name: first.assignment.name,
    instance: { pid: 42, start: '100', scope: 'previous-boot/pid:[42]' }, reservationDigest: first.digest }));
  writeFileSync(first.assignment.verdict, 'original verdict and findings');
  writeFileSync(receipt, JSON.stringify({ reservationDigest: first.digest, turn: 'original', assignment: first.assignment,
    hostDigest: sha(readFileSync(host, 'utf8')), verdictDigest: sha(readFileSync(first.assignment.verdict, 'utf8')) }));
  const originals = [first.path, first.assignment.dispatch, first.assignment.verdict, host, receipt];
  const original = originals.map(path => readFileSync(path, 'utf8'));
  const params = assignment(root, 2, 'reviewer_a_replacement');
  const approval = reason === 'owner_approved' ? sha('verified inactivity approval') : undefined;
  const decision = reviewDecision({ ...successor(first, params), restart_reason: reason, restart_approval_digest: approval }, params.name);
  expect(() => reviewDecision({ action: 'request_decision', reason: 'inactivity approval required' }, params.name))
    .toThrow('inactivity approval required');
  expect(() => reviewDecision({ ...decision, token: undefined }, params.name)).toThrow('Incomplete');
  expect(() => reviewDecision(decision, 'incorrect_writer')).toThrow('Incomplete');
  const replacement = await prepareReview(cwd, params, decision, async () => {});
  expect(replacement.assignment).toMatchObject({ preceding_assignment_id: 'review-1', preceding_attempt: '1',
    preceding_reservation_digest: sha(original[0]!), preceding_verdict_digest: sha(original[2]!), restart_reason: reason });
  expect(JSON.parse(readFileSync(replacement.path, 'utf8')).restart_approval_digest).toBe(approval);
  expect(existsSync(params.verdict)).toBe(false);
  const newSession = '01910000-0000-7000-8000-000000000001';
  Object.assign(process.env, { SOFTWARE_FACTORY_REVIEW_START: replacement.path, SOFTWARE_FACTORY_REVIEW_SESSION: newSession,
    SOFTWARE_FACTORY_WORKER_NAME: params.name, HERDR_WORKSPACE_ID: 'w2', HERDR_PANE_ID: 'w2:p1' });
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
    'software_factory.review_binding_id': params.review_binding_id, 'software_factory.restart_reason': reason,
    'software_factory.dispatch_turn_id': 'replacement-turn', 'software_factory.assignment_settled': true,
  });
});

test('a retired unstarted reservation consumes its slot and rejects late host evidence', async () => {
  const root = fixture();
  const first = await start(assignment(root, 1, 'reviewer_a'));
  const next = assignment(root, 2, 'replacement');
  const { dispatch } = first.assignment;
  writeFileSync(`${dispatch}.settled.md`, 'verified retirement');
  const resolved = { action: 'replace', name: next.name, token: sha(next.dispatch), unstarted: true,
    restart_from: first.path, host_start: first.path, preceding_reservation_digest: first.digest,
    restart_reason: 'retired', retirement_digest: sha('verified retirement') };
  for (const conflict of [{ unstarted: undefined }, { session }, { settlement_digest: sha('turn') }, { action: 'continue' },
    { host_start: 'another' }, { host_digest: sha('host') }, { retirement_digest: 'short' }, { restart_approval_digest: sha('approval') },
    { retirement_digest: undefined, preceding_verdict_digest: sha('invented'), restart_reason: 'pane_lost' }]) {
    expect(() => reviewDecision({ ...resolved, ...conflict }, next.name)).toThrow('Incomplete');
  }
  const decision = reviewDecision(resolved, next.name);
  const path = join(dirname(first.path), 'review-1.1.next.json');
  for (const conflict of [`${first.path}.host.json`, `${dispatch}.launch.host.json`, `${dispatch}.execution.active.json`,
                          `${first.path}.not-submitted.json`, `${first.path}.invalidated`, `${path}.host.json`,
                          `${path}.not-submitted.json`, `${path}.invalidated`]) {
    await expect(prepareReview(cwd, next, decision, async () => writeFileSync(conflict, '{}'))).rejects.toThrow('host');
    expect(existsSync(path)).toBe(false);
    rmSync(conflict);
  }
  const replacement = await prepareReview(cwd, next, decision, async () => {});
  expect(replacement.path).toBe(path);
  expect(JSON.parse(readFileSync(path, 'utf8'))).toMatchObject({ restart_from: first.path, host_start: path,
    preceding_reservation_digest: first.digest, preceding_retirement_digest: resolved.retirement_digest });
  await expect(prepareReview(cwd, next, decision, async () => {})).rejects.toThrow('already exists');
  expect(sha(readFileSync(first.path, 'utf8'))).toBe(first.digest);
  Object.assign(process.env, { SOFTWARE_FACTORY_REVIEW_START: path, SOFTWARE_FACTORY_REVIEW_SESSION: session,
    SOFTWARE_FACTORY_WORKER_NAME: next.name, HERDR_PANE_ID: 'w1:p2' });
  const { fire } = worker();
  fire('session_start', {});
  const input = { source: 'interactive', text: reviewPrompt(replacement.assignment) };
  writeFileSync(`${first.path}.host.json`, '{}');
  expect(fire('input', input)).toEqual([{ handled: true }]);
  rmSync(`${first.path}.host.json`);
  expect(fire('input', input)).toEqual([undefined]);
});

test.each([true, false])('unpublished retirement permits only a new host, native settlement present: %s', async settled => {
  const root = fixture();
  const first = await start(assignment(root, 1, 'reviewer_a'));
  const { dispatch, verdict, name } = first.assignment;
  const host = JSON.stringify({ session, pane: 'w1:p1', workspace: 'w1', name, reservationDigest: first.digest });
  writeFileSync(`${first.path}.host.json`, host);
  const receipt = join(dirname(first.path), 'review-1.1.settled.json');
  const settlement = JSON.stringify({ ...JSON.parse(host), hostDigest: sha(host), assignment: first.assignment, turn: 'unpublished' });
  if (settled) writeFileSync(receipt, settlement);
  const retirement = `${dispatch}.settled.md`;
  writeFileSync(retirement, 'verified retirement');
  const next = assignment(root, 2, 'replacement');
  const resolved = { action: 'replace', name: next.name, token: sha(next.dispatch), session, host_start: first.path,
    restart_from: first.path, preceding_reservation_digest: first.digest, host_digest: sha(host), restart_reason: 'retired',
    retirement_digest: sha('verified retirement'), ...(settled ? { settlement_digest: sha(settlement) } : {}) };
  expect(() => reviewDecision({ ...resolved, action: 'continue', pane: 'w1:p1' }, next.name)).toThrow('Incomplete');
  expect(() => reviewDecision({ ...resolved, restart_reason: 'pane_lost' }, next.name)).toThrow('Incomplete');
  expect(() => reviewDecision({ ...resolved, preceding_verdict_digest: sha('invented') }, next.name)).toThrow('Incomplete');
  expect(() => reviewDecision({ ...resolved, settlement_digest: 'short' }, next.name)).toThrow('Incomplete');
  const decision = reviewDecision(resolved, next.name);
  const reserve = () => prepareReview(cwd, next, decision, async () => {});
  writeFileSync(retirement, 'changed');
  await expect(reserve()).rejects.toThrow('retirement or publication changed');
  writeFileSync(retirement, 'verified retirement');
  writeFileSync(verdict, 'late');
  await expect(reserve()).rejects.toThrow('retirement or publication changed');
  rmSync(verdict);
  writeFileSync(receipt, 'unexpected');
  await expect(reserve()).rejects.toThrow('host or settlement changed');
  if (settled) writeFileSync(receipt, settlement);
  else rmSync(receipt);
  const replacement = await reserve();
  const record = JSON.parse(readFileSync(replacement.path, 'utf8'));
  expect(record).toMatchObject({ name: 'replacement', restart_from: first.path, host_start: replacement.path,
    preceding_retirement_digest: resolved.retirement_digest });
  expect(record).not.toHaveProperty('preceding_verdict_digest');
  expect(record.preceding_settlement_digest).toBe(settled ? sha(settlement) : undefined);
  Object.assign(process.env, { SOFTWARE_FACTORY_REVIEW_START: replacement.path, SOFTWARE_FACTORY_REVIEW_SESSION: 'new-session',
    SOFTWARE_FACTORY_WORKER_NAME: next.name, HERDR_PANE_ID: 'w1:p2' });
  const { fire } = worker();
  fire('session_start', {});
  const input = { source: 'interactive', text: reviewPrompt(replacement.assignment) };
  writeFileSync(`${verdict}.receipt.json`, 'late receipt');
  expect(fire('input', input)).toEqual([{ handled: true }]);
  rmSync(`${verdict}.receipt.json`);
  expect(fire('input', input)).toEqual([undefined]);
});

test('a verdict without its settlement permits only a new host, and a late settlement is refused', async () => {
  const root = fixture();
  const first = await start(assignment(root, 1, 'reviewer_a'));
  const { verdict, name } = first.assignment;
  const host = JSON.stringify({ session, pane: 'w1:p1', workspace: 'w1', name, reservationDigest: first.digest });
  writeFileSync(`${first.path}.host.json`, host);
  writeFileSync(verdict, 'accepted verdict');
  const next = assignment(root, 2, 'replacement');
  const resolved = { action: 'replace', name: next.name, token: sha(next.dispatch), session, host_start: first.path,
    restart_from: first.path, preceding_reservation_digest: first.digest, host_digest: sha(host), restart_reason: 'pane_lost',
    preceding_verdict_digest: sha('accepted verdict') };
  expect(() => reviewDecision({ ...resolved, action: 'continue', pane: 'w1:p1' }, next.name)).toThrow('Incomplete');
  expect(() => reviewDecision({ ...resolved, settlement_digest: 'invalid' }, next.name)).toThrow('Incomplete');
  const reserve = () => prepareReview(cwd, next, reviewDecision(resolved, next.name), async () => {});
  const receipt = join(dirname(first.path), 'review-1.1.settled.json');
  writeFileSync(receipt, 'late');
  await expect(reserve()).rejects.toThrow('host or settlement changed');
  rmSync(receipt);
  writeFileSync(verdict, 'changed');
  await expect(reserve()).rejects.toThrow('verdict changed');
  writeFileSync(verdict, 'accepted verdict');
  const record = JSON.parse(readFileSync((await reserve()).path, 'utf8'));
  expect(record).toMatchObject({ restart_from: first.path, preceding_verdict_digest: sha('accepted verdict') });
  expect(record).not.toHaveProperty('preceding_settlement_digest');
});

test.each([true, false])('settlement deferred across publication continuation respects invalidation: %s', async invalidated => {
  const first = await start(assignment(fixture(), 1, 'reviewer_a'));
  const { name, verdict, dispatch } = first.assignment;
  Object.assign(process.env, { SOFTWARE_FACTORY_WORKER_NAME: name, HERDR_PANE_ID: 'w1:p1', SOFTWARE_FACTORY_REVIEW_SESSION: session });
  const hooks = new Map<string, Function>();
  const journal: object[] = [];
  const ctx = { cwd, isIdle: () => true, sessionManager: { getBranch: () => journal, getSessionId: () => session, getSessionFile: () => undefined } };
  const prompt = reviewPrompt(first.assignment);
  let finish: () => void;
  const active = installReviewWorker(ompHost({ on: (event: string, cb: Function) => hooks.set(event, cb) } as unknown as Parameters<typeof factory>[0]),
    first.path, () => () => {}, (path, settle) => { expect(path).toBe(dispatch); finish = settle; });
  hooks.get('session_start')!({}, ctx);
  const input = { source: 'interactive', text: prompt };
  const guarded = (context = ctx) => hooks.get('input')!(input, { ...context, ui: { notify() {} } });
  expect(guarded({ ...ctx, isIdle: () => false })).toEqual({ handled: true });
  expect(guarded()).toBeUndefined();
  expect(guarded()).toEqual({ handled: true });
  hooks.get('before_agent_start')!({ reason: 'resume', prompt }, ctx);
  expect(active()).toBeUndefined();
  hooks.get('before_agent_start')!({ reason: 'prompt', prompt: 'another prompt' }, ctx);
  expect(active()).toBeUndefined();
  hooks.get('before_agent_start')!({ reason: 'prompt', prompt }, ctx);
  journal.push({ type: 'message', id: 'initial', message: { role: 'user', content: prompt } });
  hooks.get('agent_end')!({}, ctx);
  expect(active()).toBe(dispatch);
  const path = join(dirname(first.path), 'review-1.1.settled.json');
  expect(existsSync(path)).toBe(false);
  if (invalidated) hooks.get('session_shutdown')!({}, ctx);
  else writeFileSync(verdict, 'continued verdict');
  finish!();
  expect(active()).toBeUndefined();
  if (invalidated) {
    expect(existsSync(`${first.path}.invalidated`)).toBe(true);
    expect(existsSync(path)).toBe(false);
  } else expect(JSON.parse(readFileSync(path, 'utf8'))).toMatchObject({ turn: 'initial', verdictDigest: sha('continued verdict') });
});

test('shutdown before terminal agent end closes the fresh review span without settlement', () => {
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
  fire('session_shutdown', {});
  expect(spans()).toHaveLength(1);
  const attributes = spans()[0]!.attributes;
  expect(attributes['software_factory.assignment_settled']).toBeUndefined();
  expect(attributes['software_factory.preceding_assignment_id']).toBeUndefined();
});

test('a scope names the factory and this start only inside its container, and a malformed identity is refused', () => {
  const dir = mkdtempSync(join(tmpdir(), 'factory-identity-'));
  const identity = join(dir, 'identity');
  try {
    const outside = processScope(identity);
    expect(outside).toMatch(/^[a-f0-9-]{36}\/pid:\[\d+\]$/);
    const container = '0000000a-0000-4000-8000-000000000000/00000001-0000-4000-8000-000000000000';
    writeFileSync(identity, `${container}\n`);
    expect(processScope(identity)).toBe(`${outside}/${container}`);
    writeFileSync(identity, 'a 1');
    expect(() => processScope(identity)).toThrow('Malformed container identity');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
