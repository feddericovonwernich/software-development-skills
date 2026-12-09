import { afterEach, expect, test } from 'bun:test';
import { createHash } from 'node:crypto';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { context, trace } from '@opentelemetry/api';
import { InMemorySpanExporter, SimpleSpanProcessor, TracerProvider } from '@opentelemetry/sdk-trace';
import { continueReview, prepareReview, reviewPrompt } from './continuation';
import factory from './index';

const saved = { ...process.env };
let cwd: string;
afterEach(() => {
  context.disable(); trace.disable(); process.env = { ...saved };
  rmSync(cwd, { recursive: true, force: true });
});

test('two corrections retain one verified session and isolate execution, audit, and transcript turns', async () => {
  cwd = mkdtempSync(join(tmpdir(), 'factory-continuation-'));
  const run = 'a'.repeat(32);
  const ticket = 'TASK-1';
  const name = 'reviewer_a';
  const pane = 'w1:p1';
  let session = '01910000-0000-7000-8000-000000000000';
  const root = join(cwd, '.sdlc/orchestrations', run);
  mkdirSync(root, { recursive: true });
  Object.assign(process.env, { SOFTWARE_FACTORY_RUN_ID: run, SOFTWARE_FACTORY_TICKET_ID: ticket, SOFTWARE_FACTORY_WORKER_NAME: name,
    SOFTWARE_FACTORY_REVIEW_MODE: 'contextual', SOFTWARE_FACTORY_COMPONENT: 'worker', HERDR_WORKSPACE_ID: 'w1', HERDR_PANE_ID: pane,
    SOFTWARE_FACTORY_TRACEPARENT: '00-1234567890abcdef1234567890abcdef-1234567890abcdef-01' });
  const sha = (text: string) => createHash('sha256').update(text).digest('hex');
  const input = join(root, 'review-input');
  const make = (n: number) => {
    const dispatch = join(root, `dispatch-${n}.md`);
    const verdict = join(root, `verdict-${n}.md`);
    const audit_manifest = join(root, `audit-${n}.json`);
    writeFileSync(dispatch, `Review binding ${n}`);
    writeFileSync(audit_manifest, JSON.stringify({ version: 'sdlc-v1', sources: [
      { path_ref: sha(input), source_kind: 'current_evidence', source_ref: sha(`source-${n}`), allowed: n !== 2 },
    ] }));
    return { assignment_id: `review-${n}`, attempt: '1', gate: 'code', round: String(n), review_scope: 'slice-01',
      review_pair_id: sha(`pair-${n}`), review_binding_id: sha(`binding-${n}`), dispatch, verdict, audit_manifest };
  };
  const rounds = [1, 2, 3, 4, 5].map(make);
  const first = prepareReview(cwd, rounds[0]!);
  process.env.SOFTWARE_FACTORY_REVIEW_START = first.path;
  process.env.SOFTWARE_FACTORY_REVIEW_SESSION = session;
  writeFileSync(input, 'evidence');
  const exporter = new InMemorySpanExporter();
  trace.setGlobalTracerProvider(new TracerProvider({ spanProcessors: [new SimpleSpanProcessor({ exporter })] }));
  context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable());
  type Handler = (data: unknown, ctx: unknown) => unknown;
  const handlers = new Map<string, Handler[]>();
  const fake = {
    on(event: string, cb: Handler) { handlers.set(event, [...(handlers.get(event) ?? []), cb]); },
    registerTool() {}, zod: { object: () => ({}), string: () => schema },
  };
  const schema = { regex: () => schema, min: () => schema, optional: () => schema };
  factory(fake as unknown as Parameters<typeof factory>[0]);
  const journal: { id: string; type: string; message: { role: string; content: string } }[] = [];
  const ctx = { cwd, isIdle: () => true, ui: { notify() {} }, sessionManager: { getSessionId: () => session,
    getSessionFile: () => join(cwd, 'host-transcript'), getBranch: () => journal, getLeafId: () => journal.at(-1)?.id ?? null } };
  const fire = (event: string, data: unknown) => handlers.get(event)?.map(cb => cb(data, ctx));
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
    expect(exporter.getFinishedSpans().filter(span => span.name === 'factory.assignment')).toHaveLength(submitted - 1);
    fire('agent_end', {});
  };
  await submit(first.assignment);
  const live = async () => ({ name, pane_id: pane, workspace_id: 'w1', agent_status: 'idle',
    agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'id', value: session } });
  const params = (n: number) => ({ ...rounds[n - 1]!, name, pane, host_session_id: session,
    preceding_attempt: '1', preceding_assignment_id: `review-${n - 1}`, preceding_verdict_digest: sha(`original-${n - 1}`) });
  // The original exists, but loss of the live host or a stale predecessor digest never submits work.
  await expect(continueReview(cwd, { ...params(2), preceding_verdict_digest: sha('stale') }, live, submit)).rejects.toThrow('did not verify');
  await expect(continueReview(cwd, params(2), async () => ({ ...await live(), agent_session: undefined }), submit)).rejects.toThrow('not the recorded settled');
  expect(submitted).toBe(1);
  await continueReview(cwd, params(2), live, submit);
  await continueReview(cwd, params(3), live, submit);
  // No ledger/index is involved: a written original and a durable reservation prevent duplicate dispatch.
  await expect(continueReview(cwd, params(3), live, submit)).rejects.toThrow('already has an original');
  let ambiguous = 0;
  await expect(continueReview(cwd, params(4), live, async () => { ambiguous++; throw new Error('ambiguous Herdr response'); })).rejects.toThrow('ambiguous');
  await expect(continueReview(cwd, params(4), live, submit)).rejects.toThrow('EEXIST');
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

  const prior = join(dirname(first.path), 'review-3.1.next.json');
  const original = readFileSync(prior, 'utf8');
  const approval = join(root, 'owner-answer.md');
  writeFileSync(approval, 'Owner approved retiring the old session and replacing this attempt.');
  const replacement = { ...rounds[3]!, attempt: '2', dispatch: join(root, 'restart-dispatch.md'),
    verdict: join(root, 'restart-verdict.md'), restart_from: prior, restart_approval: approval };
  writeFileSync(replacement.dispatch, 'New dispatch on same binding, no carried approval.');
  expect(() => prepareReview(cwd, { ...replacement, restart_approval: undefined })).toThrow('recorded owner approval');
  expect(() => prepareReview(cwd, replacement)).toThrow('still live');
  fire('session_shutdown', {});
  const restart = prepareReview(cwd, replacement);
  expect(restart.path).not.toBe(prior);
  expect(readFileSync(prior, 'utf8')).toBe(original);
  expect(() => prepareReview(cwd, replacement)).toThrow('EEXIST');
  const oldSession = session;
  session = '01910000-0000-7000-8000-000000000001';
  process.env.SOFTWARE_FACTORY_REVIEW_START = restart.path;
  process.env.SOFTWARE_FACTORY_REVIEW_SESSION = session;
  journal.length = 0;
  handlers.clear();
  factory(fake as unknown as Parameters<typeof factory>[0]);
  await submit(restart.assignment);
  expect(session).not.toBe(oldSession);
  const restarted = exporter.getFinishedSpans().filter(span => span.name === 'factory.assignment').at(-1);
  expect(restarted?.attributes).toMatchObject({
    'software_factory.host_session_id': session,
    'software_factory.session_start_mode': 'restarted',
    'software_factory.review_series_id': first.assignment.series,
    'software_factory.preceding_assignment_id': 'review-4',
    'software_factory.dispatch_turn_id': 'turn-4',
    'software_factory.restart_approval_digest': sha(readFileSync(approval, 'utf8')),
  });
  await continueReview(cwd, { ...params(5), preceding_attempt: '2' }, live, submit);
  expect(exporter.getFinishedSpans().filter(span => span.name === 'factory.assignment').at(-1)?.attributes).toMatchObject({
    'software_factory.host_session_id': session, 'software_factory.session_start_mode': 'resumed', 'software_factory.preceding_attempt': 2,
  });

  const failed = prepareReview(cwd, { ...rounds[3]!, review_scope: 'ticket' });
  const retry = prepareReview(cwd, { ...replacement, review_scope: 'ticket', restart_from: failed.path,
    verdict: join(root, 'startup-retry-verdict.md') });
  expect(retry.assignment.preceding_attempt).toBe('1');
  expect(readFileSync(failed.path, 'utf8')).toContain(rounds[3]!.dispatch);
});
