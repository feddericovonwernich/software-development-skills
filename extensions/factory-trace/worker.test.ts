import { afterAll, expect, test } from 'bun:test';
import { context, trace } from '@opentelemetry/api';
import { InMemorySpanExporter, SimpleSpanProcessor, TracerProvider } from '@opentelemetry/sdk-trace';
import factory from './index';

afterAll(() => { context.disable(); trace.disable(); delete process.env.SOFTWARE_FACTORY_TRACEPARENT; delete process.env.SOFTWARE_FACTORY_WORKER_NAME; });

test('one worker span parents every turn and ends at shutdown', async () => {
  const exporter = new InMemorySpanExporter();
  const provider = new TracerProvider({ spanProcessors: [new SimpleSpanProcessor({ exporter })] });
  expect(trace.setGlobalTracerProvider(provider)).toBe(true);
  process.env.SOFTWARE_FACTORY_TRACEPARENT = '00-1234567890abcdef1234567890abcdef-1234567890abcdef-01';
  process.env.SOFTWARE_FACTORY_WORKER_NAME = 'reviewer_a';
  const handlers = new Map<string, () => void>();
  const stringSchema = { regex: () => stringSchema, min: () => stringSchema };
  const host = { on: (event: string, handler: () => void) => handlers.set(event, handler), registerTool: () => {}, zod: { object: () => ({}), string: () => stringSchema } };
  // The test host supplies only the extension methods used by this factory.
  factory(host as unknown as Parameters<typeof factory>[0]);
  handlers.get('before_agent_start')?.();
  const tracer = trace.getTracer('test');
  tracer.startSpan('turn one').end();
  handlers.get('before_agent_start')?.();
  tracer.startSpan('turn two').end();
  handlers.get('session_shutdown')?.();
  await provider.forceFlush();
  const spans = exporter.getFinishedSpans();
  const worker = spans.find(span => span.name === 'worker reviewer_a');
  expect(worker?.parentSpanContext?.spanId).toBe('1234567890abcdef');
  expect(worker?.spanContext().traceId).toBe('1234567890abcdef1234567890abcdef');
  expect(spans.filter(span => span.name.startsWith('turn ')).map(span => span.parentSpanContext?.spanId)).toEqual([worker?.spanContext().spanId, worker?.spanContext().spanId]);
});
