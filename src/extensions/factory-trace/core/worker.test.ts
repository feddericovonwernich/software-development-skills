import { afterAll, expect, test } from 'bun:test';
import { createHash } from 'node:crypto';
import { mkdtempSync, realpathSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { context, trace } from '@opentelemetry/api';
import { InMemorySpanExporter, SimpleSpanProcessor, TracerProvider } from '@opentelemetry/sdk-trace';
import factory from '../index';

const fixture = mkdtempSync(join(tmpdir(), 'factory-telemetry-read-'));

afterAll(() => {
  context.disable();
  trace.disable();
  for (const key of ['TRACEPARENT', 'WORKER_NAME', 'TICKET_ID', 'ASSIGNMENT_ID', 'ASSIGNMENT_ROLE', 'REVIEW_MODE', 'ATTEMPT']) delete process.env[`SOFTWARE_FACTORY_${key}`];
  delete process.env.SOFTWARE_FACTORY_AUDIT_MANIFEST;
  rmSync(fixture, { recursive: true, force: true });
});

test('fresh review settles once at terminal agent end without losing trace parentage', async () => {
  const exporter = new InMemorySpanExporter();
  const provider = new TracerProvider({ spanProcessors: [new SimpleSpanProcessor({ exporter })] });
  expect(trace.setGlobalTracerProvider(provider)).toBe(true);
  process.env.SOFTWARE_FACTORY_TRACEPARENT = '00-1234567890abcdef1234567890abcdef-1234567890abcdef-01';
  process.env.SOFTWARE_FACTORY_WORKER_NAME = 'reviewer_a';
  process.env.SOFTWARE_FACTORY_TICKET_ID = 'PAY-1';
  process.env.SOFTWARE_FACTORY_ASSIGNMENT_ID = 'code-2-review-b';
  process.env.SOFTWARE_FACTORY_ASSIGNMENT_ROLE = 'reviewer';
  process.env.SOFTWARE_FACTORY_REVIEW_MODE = 'fresh';
  process.env.SOFTWARE_FACTORY_ATTEMPT = '2';
  const policy = join(fixture, 'policy.json');
  const allowed = join(fixture, 'current-evidence');
  const prohibited = join(fixture, 'prior-verdict');
  writeFileSync(allowed, 'synthetic evidence');
  writeFileSync(prohibited, 'synthetic forbidden evidence');
  const alias = join(fixture, 'mutable-link');
  symlinkSync(prohibited, alias);
  const pathRef = (path: string) => createHash('sha256').update(realpathSync(path)).digest('hex');
  writeFileSync(policy, JSON.stringify({ version: 'sdlc-v1', sources: [
    { path_ref: pathRef(allowed), allowed: true, source_kind: 'current_evidence', source_ref: 'a'.repeat(64) },
    { path_ref: pathRef(prohibited), allowed: false, source_kind: 'prior_verdict', source_ref: 'b'.repeat(64) },
  ] }));
  process.env.SOFTWARE_FACTORY_AUDIT_MANIFEST = policy;
  const handlers = new Map<string, (event?: unknown, ctx?: unknown) => void>();
  const stringSchema = { regex: () => stringSchema, min: () => stringSchema, optional: () => stringSchema };
  const host = {
    on(event: string, handler: (data?: unknown, ctx?: unknown) => void) {
      const previous = handlers.get(event);
      handlers.set(event, (data, ctx) => { previous?.(data, ctx); handler(data, ctx); });
    },
    registerTool: () => {}, zod: { object: () => ({}), string: () => stringSchema },
  };
  // The test host supplies only the extension methods used by this factory.
  factory(host as unknown as Parameters<typeof factory>[0]);
  handlers.get('before_agent_start')?.();
  for (const [path, isError] of [[allowed, false], [prohibited, false], [prohibited, true]]) {
    // A requested path is not proof of the source OMP resolved and returned.
    handlers.get('tool_result')?.({ toolName: 'read', input: { path: allowed }, isError, details: { meta: { source: { type: 'path', value: path } }, displayContent: { text: 'synthetic' } } }, { cwd: fixture });
  }
  handlers.get('tool_result')?.({ toolName: 'read', input: { path: prohibited }, isError: false, details: { resolvedPath: prohibited } }, { cwd: fixture });
  for (const content of ['[Line 2] Prior verdict', '[Range 20-25 is beyond end of file (2 lines total); skipped]']) {
    handlers.get('tool_result')?.({ toolName: 'read', isError: false, details: { raw: true, resolvedPath: prohibited }, content: [{ type: 'text', text: content }] });
  }
  handlers.get('tool_result')?.({ toolName: 'read', isError: false, details: { resolvedPath: alias, displayContent: { text: 'synthetic bytes' } } });
  const tracer = trace.getTracer('test');
  tracer.startSpan('turn one').end();
  handlers.get('agent_end')?.({ willContinue: true });
  handlers.get('agent_end')?.({ awaitingAsyncWork: true });
  expect(exporter.getFinishedSpans().filter(span => span.name === 'factory.assignment')).toHaveLength(0);
  handlers.get('before_agent_start')?.();
  tracer.startSpan('turn two').end();
  handlers.get('agent_end')?.({});
  expect(exporter.getFinishedSpans().find(span => span.name === 'factory.assignment')
    ?.attributes['software_factory.assignment_settled']).toBe(true);
  tracer.startSpan('after settlement').end();
  handlers.get('session_shutdown')?.();
  await provider.forceFlush();
  const spans = exporter.getFinishedSpans();
  const worker = spans.find(span => span.name === 'factory.assignment');
  expect(spans.filter(span => span.name === 'factory.assignment')).toHaveLength(1);
  expect(worker?.parentSpanContext?.spanId).toBe('1234567890abcdef');
  expect(spans.find(span => span.name === 'after settlement')?.parentSpanContext?.spanId).toBe('1234567890abcdef');
  expect(worker?.spanContext().traceId).toBe('1234567890abcdef1234567890abcdef');
  expect(worker?.attributes['software_factory.ticket.id']).toBe('PAY-1');
  expect(worker?.attributes['software_factory.assignment_id']).toBe('code-2-review-b');
  expect(worker?.attributes['software_factory.review_mode']).toBe('fresh');
  expect(worker?.attributes['software_factory.preceding_assignment_id']).toBeUndefined();
  expect(spans.find(span => span.name === 'factory.context_policy')?.attributes['software_factory.audit_coverage']).toBe('partial');
  const accesses = spans.filter(span => span.name === 'factory.context_access');
  expect(accesses.map(span => [span.attributes['software_factory.policy_decision'], span.attributes['software_factory.result']]))
    .toEqual([['allow', 'delivered'], ['deny', 'delivered'], ['deny', 'failed'], ['deny', 'unknown'], ['deny', 'delivered'], ['deny', 'unknown'], ['unknown', 'delivered']]);
  expect(JSON.stringify(accesses.map(span => span.attributes))).not.toContain(fixture);
  expect(accesses.every(span => span.attributes['software_factory.attempt'] === 2)).toBe(true);
  expect(spans.filter(span => span.name.startsWith('turn ')).map(span => span.parentSpanContext?.spanId)).toEqual([worker?.spanContext().spanId, worker?.spanContext().spanId]);
});
