// The lane host's trace export (ADR-031): what a Claude Code lane host sends Langfuse for the factory's spans.
import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { chmodSync, mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { context, isSpanContextValid, trace } from '@opentelemetry/api';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { SimpleSpanProcessor, TracerProvider } from '@opentelemetry/sdk-trace';
import { ENDPOINT, inToolSpan, installTraceExport, otlpExporter, pairs, SERVICE, telemetryConfig } from './export';

const RUN = 'c1a0de5a0000400080000000000c1a0d';
const RESOURCE = `langfuse.trace.metadata.factory_run_id=${RUN},software_factory.component=worker,software_factory.assignment_id=a-1,` +
  'software_factory.attempt=1,langfuse.trace.metadata.ticket_id=T%201';
const HEADERS = 'Authorization=Basic%20c2VjcmV0,x-langfuse-ingestion-version=4';
const signals = () => ({ SIGINT: process.listeners('SIGINT'), SIGTERM: process.listeners('SIGTERM') });
const before = signals();

afterEach(() => {
  mock.restore(); context.disable(); trace.disable();
  for (const [signal, kept] of Object.entries(before)) {
    for (const listener of process.listeners(signal as 'SIGINT')) if (!kept.includes(listener)) process.off(signal, listener);
  }
});

function config(content: string, mode = 0o600) {
  const state = mkdtempSync(join(tmpdir(), 'lane-export-'));
  mkdirSync(join(state, 'software-factory'));
  const path = join(state, 'software-factory/telemetry.env');
  writeFileSync(path, content);
  chmodSync(path, mode);
  return { state, path };
}
const valid = `export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=${ENDPOINT}\nexport OTEL_EXPORTER_OTLP_TRACES_HEADERS=${HEADERS}\n` +
  'export OTEL_EXPORTER_OTLP_TRACES_PROTOCOL=http/protobuf\n';

test('environment pairs are split on commas and percent-decoded', () => {
  expect(pairs(RESOURCE)).toEqual({ 'langfuse.trace.metadata.factory_run_id': RUN, 'software_factory.component': 'worker',
    'software_factory.assignment_id': 'a-1', 'software_factory.attempt': '1', 'langfuse.trace.metadata.ticket_id': 'T 1' });
  expect(pairs(HEADERS)).toEqual({ Authorization: 'Basic c2VjcmV0', 'x-langfuse-ingestion-version': '4' });
  expect(pairs(undefined)).toEqual({});
});

test('the configuration is read only from a private file naming the local Langfuse', () => {
  expect(telemetryConfig(config(valid).path)).toEqual({ endpoint: ENDPOINT,
    headers: { Authorization: 'Basic c2VjcmV0', 'x-langfuse-ingestion-version': '4' } });
  const quoted = valid.replace(/^export (\w+)=(.*)$/gm, "$1='$2'");
  expect(telemetryConfig(config(quoted).path).endpoint).toBe(ENDPOINT);
  for (const [content, mode] of [[valid, 0o644], [valid.replace('3037', '3038'), 0o600],
    [valid.replace(',x-langfuse-ingestion-version=4', ''), 0o600], [valid.replace('Basic%20', 'Bearer%20'), 0o600]] as const) {
    expect(() => telemetryConfig(config(content, mode).path)).toThrow('Telemetry configuration unavailable or invalid');
  }
});

test('a finished span is sent as OTLP/HTTP JSON with the lane resource and the configured headers', async () => {
  const sent: { url: string; init: { headers: Record<string, string>; body: string } }[] = [];
  const exporter = otlpExporter(ENDPOINT, pairs(HEADERS), { ...pairs(RESOURCE), 'service.name': SERVICE },
    async (url, init) => { sent.push({ url, init }); return { ok: true }; });
  const tracer = new TracerProvider({ spanProcessors: [new SimpleSpanProcessor({ exporter })] }).getTracer('@software-factory/worker');
  const parent = tracer.startSpan('factory.launch');
  const span = tracer.startSpan('factory.assignment', { attributes: { 'software_factory.attempt': 2, 'software_factory.gate': 'code',
    'software_factory.assignment_settled': true, ratio: 0.5, list: ['a', 'b'] } }, trace.setSpan(context.active(), parent));
  span.end();
  await exporter.forceFlush!();
  expect(sent).toHaveLength(1);
  expect(sent[0]!.url).toBe(ENDPOINT);
  expect(sent[0]!.init.headers).toEqual({ Authorization: 'Basic c2VjcmV0', 'x-langfuse-ingestion-version': '4', 'Content-Type': 'application/json' });
  const body = JSON.parse(sent[0]!.init.body);
  const resource = body.resourceSpans[0].resource.attributes;
  expect(resource).toContainEqual({ key: 'langfuse.trace.metadata.factory_run_id', value: { stringValue: RUN } });
  expect(resource).toContainEqual({ key: 'service.name', value: { stringValue: SERVICE } });
  const [scope] = body.resourceSpans[0].scopeSpans;
  expect(scope.scope).toEqual({ name: '@software-factory/worker' });
  const encoded = scope.spans[0];
  expect(encoded).toMatchObject({ traceId: parent.spanContext().traceId, spanId: span.spanContext().spanId,
    parentSpanId: parent.spanContext().spanId, name: 'factory.assignment', kind: 1, status: { code: 0 } });
  expect(encoded.startTimeUnixNano).toMatch(/^\d{19}$/);
  expect(encoded.attributes).toEqual([
    { key: 'software_factory.attempt', value: { intValue: '2' } },
    { key: 'software_factory.gate', value: { stringValue: 'code' } },
    { key: 'software_factory.assignment_settled', value: { boolValue: true } },
    { key: 'ratio', value: { doubleValue: 0.5 } },
    { key: 'list', value: { arrayValue: { values: [{ stringValue: 'a' }, { stringValue: 'b' }] } } },
  ]);
});

test('a lane host exports only when the launcher handed over its resource attributes', async () => {
  const { state } = config(valid);
  expect(installTraceExport(async () => {}, { XDG_STATE_HOME: state })).toBeUndefined();
  expect(() => installTraceExport(async () => {}, { XDG_STATE_HOME: config(valid, 0o644).state, SOFTWARE_FACTORY_TRACE_RESOURCE: RESOURCE }))
    .toThrow('Telemetry configuration unavailable or invalid');
  const posted: string[] = [];
  spyOn(globalThis, 'fetch').mockImplementation((async (_url: string, init: { body: string }) => {
    posted.push(init.body); return new Response('{}');
  }) as unknown as typeof fetch);
  const closed: string[] = [];
  let open: ReturnType<ReturnType<typeof trace.getTracer>['startSpan']> | undefined;
  const stop = installTraceExport(async () => { closed.push('close'); open?.end(); }, { XDG_STATE_HOME: state, SOFTWARE_FACTORY_TRACE_RESOURCE: RESOURCE })!;
  expect(process.listeners('SIGTERM').length).toBe(before.SIGTERM.length + 1);
  expect(process.listeners('SIGINT').length).toBe(before.SIGINT.length + 1);
  // A span the lane still holds open when the host stops is ended by its close, then sent before the host exits.
  open = trace.getTracer('@software-factory/worker').startSpan('factory.assignment');
  await Promise.all([stop(), stop()]);
  expect(closed).toEqual(['close']);
  expect(posted).toHaveLength(1);
  expect(JSON.parse(posted[0]!).resourceSpans[0].scopeSpans[0].spans[0].name).toBe('factory.assignment');
});

test('a tool call runs in its own active GenAI tool span, which records a failure', async () => {
  const finished: { name: string; attributes: Record<string, unknown>; status: { code: number }; parent?: string }[] = [];
  const exporter = otlpExporter(ENDPOINT, {}, {}, async (_url, init) => {
    for (const span of JSON.parse(init.body).resourceSpans[0].scopeSpans[0].spans) {
      finished.push({ name: span.name, attributes: Object.fromEntries(span.attributes.map((a: any) => [a.key, Object.values(a.value)[0]])),
        status: span.status, parent: span.parentSpanId });
    }
    return { ok: true };
  });
  trace.setGlobalTracerProvider(new TracerProvider({ spanProcessors: [new SimpleSpanProcessor({ exporter })] }));
  context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable());
  const active = await inToolSpan('herdr_spawn', async () => trace.getSpan(context.active())!.spanContext());
  expect(isSpanContextValid(active)).toBe(true);
  await expect(inToolSpan('factory_telemetry', async () => { throw new Error('Invalid factory telemetry record'); }))
    .rejects.toThrow('Invalid factory telemetry record');
  await exporter.forceFlush!();
  expect(finished).toEqual([
    { name: 'execute_tool herdr_spawn', attributes: { 'gen_ai.operation.name': 'execute_tool', 'gen_ai.tool.name': 'herdr_spawn' },
      status: { code: 0 }, parent: undefined },
    { name: 'execute_tool factory_telemetry', attributes: { 'gen_ai.operation.name': 'execute_tool', 'gen_ai.tool.name': 'factory_telemetry' },
      status: { code: 2, message: 'Invalid factory telemetry record' } as never, parent: undefined },
  ]);
});
