// Trace export for a lane host that is not the harness's own process (ADR-031). On OMP the harness's
// OpenTelemetry SDK exports the factory's spans; a Claude Code lane host has none, so it installs this one:
// OTLP/HTTP JSON to the endpoint and headers of the factory's telemetry configuration, with the resource
// attributes the launcher built. Claude Code removes every OTEL_* variable from its MCP servers' environment,
// so the launcher hands the attributes over as SOFTWARE_FACTORY_TRACE_RESOURCE, and the host reads the
// configuration file itself: the credentials never enter an environment the agent's commands see. Each tool
// call runs in a span of its own, the active span the spawn tools hand to the lanes they launch.
import { lstatSync, readFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { context, SpanKind, trace } from '@opentelemetry/api';
import type { AttributeValue, Context, HrTime } from '@opentelemetry/api';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { ExportResultCode } from '@opentelemetry/core';
import type { ExportResult } from '@opentelemetry/core';
import { SimpleSpanProcessor, TracerProvider } from '@opentelemetry/sdk-trace';
import type { ReadableSpan, SpanExporter } from '@opentelemetry/sdk-trace';

export const SERVICE = 'software-factory-lane';
type Post = (url: string, init: { method: string; headers: Record<string, string>; body: string }) => Promise<{ ok: boolean }>;

// `key=value` pairs separated by commas, values percent-encoded (the OTEL_* environment convention).
export function pairs(text: string | undefined): Record<string, string> {
  const result: Record<string, string> = {};
  for (const item of (text ?? '').split(',')) {
    const at = item.indexOf('=');
    if (at <= 0) continue;
    try { result[item.slice(0, at).trim()] = decodeURIComponent(item.slice(at + 1).trim()); } catch { /* Skipped. */ }
  }
  return result;
}

function value(item: AttributeValue | undefined): Record<string, unknown> | undefined {
  if (typeof item === 'string') return { stringValue: item };
  if (typeof item === 'boolean') return { boolValue: item };
  if (typeof item === 'number') return Number.isInteger(item) ? { intValue: String(item) } : { doubleValue: item };
  if (Array.isArray(item)) return { arrayValue: { values: item.flatMap(entry => value(entry ?? undefined) ?? []) } };
  return undefined;
}
const attributes = (fields: Record<string, AttributeValue | undefined>) =>
  Object.entries(fields).flatMap(([key, item]) => { const encoded = value(item); return encoded ? [{ key, value: encoded }] : []; });
const nanos = ([seconds, fraction]: HrTime) => String(BigInt(seconds) * 1_000_000_000n + BigInt(fraction));

// One OTLP/HTTP JSON request body (opentelemetry-proto, trace/v1) for finished spans.
export function otlpBody(spans: ReadableSpan[], resource: Record<string, string>) {
  const scopes = new Map<string, ReadableSpan[]>();
  for (const span of spans) {
    const key = JSON.stringify([span.instrumentationScope.name, span.instrumentationScope.version ?? '']);
    scopes.set(key, [...scopes.get(key) ?? [], span]);
  }
  return { resourceSpans: [{
    resource: { attributes: attributes(resource) },
    scopeSpans: [...scopes.entries()].map(([key, group]) => {
      const [name, version] = JSON.parse(key) as [string, string];
      return { scope: { name, ...(version ? { version } : {}) }, spans: group.map(span => {
        const { traceId, spanId } = span.spanContext();
        const parent = span.parentSpanContext?.spanId;
        return { traceId, spanId, ...(parent ? { parentSpanId: parent } : {}), name: span.name, kind: span.kind + 1,
          startTimeUnixNano: nanos(span.startTime), endTimeUnixNano: nanos(span.endTime),
          attributes: attributes(span.attributes),
          events: span.events.map(event => ({ name: event.name, timeUnixNano: nanos(event.time), attributes: attributes(event.attributes ?? {}) })),
          status: { code: span.status.code, ...(span.status.message ? { message: span.status.message } : {}) } };
      }) };
    }),
  }] };
}

export function otlpExporter(endpoint: string, headers: Record<string, string>, resource: Record<string, string>,
  post: Post = (url, init) => fetch(url, init)): SpanExporter {
  const pending = new Set<Promise<unknown>>();
  return {
    export(spans: ReadableSpan[], done: (result: ExportResult) => void) {
      const sent = post(endpoint, { method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' },
        body: JSON.stringify(otlpBody(spans, resource)) })
        .then(response => done({ code: response.ok ? ExportResultCode.SUCCESS : ExportResultCode.FAILED }),
          error => done({ code: ExportResultCode.FAILED, error }));
      pending.add(sent);
      void sent.finally(() => pending.delete(sent));
    },
    async forceFlush() { await Promise.allSettled([...pending]); },
    async shutdown() { await Promise.allSettled([...pending]); },
  };
}

export const ENDPOINT = 'http://localhost:3037/api/public/otel/v1/traces';

// The trace endpoint and headers of the factory's telemetry configuration, held to the checks the launchers make.
export function telemetryConfig(path: string): { endpoint: string; headers: Record<string, string> } {
  const stat = lstatSync(path);
  if (!stat.isFile() || stat.uid !== process.getuid?.() || (stat.mode & 0o777) !== 0o600) throw new Error('Telemetry configuration unavailable or invalid');
  const values = new Map(readFileSync(path, 'utf8').split('\n').flatMap(line => {
    // As the launchers source it: `export` is optional, and a value may be quoted.
    const match = /^(?:export\s+)?(OTEL_EXPORTER_OTLP_TRACES_(?:ENDPOINT|HEADERS))=(['"]?)(\S+?)\2$/.exec(line.trim());
    return match ? [[match[1]!, match[3]!] as const] : [];
  }));
  const endpoint = values.get('OTEL_EXPORTER_OTLP_TRACES_ENDPOINT');
  const headers = pairs(values.get('OTEL_EXPORTER_OTLP_TRACES_HEADERS'));
  if (endpoint !== ENDPOINT || !/^Basic [A-Za-z0-9+/]+={0,2}$/.test(headers.Authorization ?? '') ||
      headers['x-langfuse-ingestion-version'] !== '4') throw new Error('Telemetry configuration unavailable or invalid');
  return { endpoint, headers };
}

// Installs the exporting tracer provider when the launcher handed over the lane's resource attributes. Returns the
// host's stop: `close` ends what the lane holds open, then the spans still being sent are awaited. Claude Code
// interrupts, then terminates, its MCP servers when it exits, so either signal stops the host the same way.
// Without the attributes the factory's spans stay no-ops, as before, and the host keeps the default signals.
export function installTraceExport(close: () => Promise<void>, env: Record<string, string | undefined> = process.env):
  (() => Promise<void>) | undefined {
  const attributes = env.SOFTWARE_FACTORY_TRACE_RESOURCE;
  if (!attributes) return undefined;
  const { endpoint, headers } = telemetryConfig(join(env.XDG_STATE_HOME || join(homedir(), '.local/state'), 'software-factory/telemetry.env'));
  const exporter = otlpExporter(endpoint, headers, { ...pairs(attributes), 'service.name': SERVICE });
  const provider = new TracerProvider({ spanProcessors: [new SimpleSpanProcessor({ exporter })] });
  if (!trace.setGlobalTracerProvider(provider)) throw new Error('Could not install the lane host trace export');
  context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable());
  let stopping: Promise<void> | undefined;
  const stop = () => stopping ??= close().catch(() => undefined).then(() => provider.shutdown());
  for (const signal of ['SIGINT', 'SIGTERM'] as const) process.on(signal, () => { void stop().finally(() => process.exit(0)); });
  return stop;
}

// A tool call in its own GenAI tool span, active while it runs, as OMP runs each tool inside its tool span.
export async function inToolSpan<T>(tool: string, run: () => Promise<T>, parent: Context = context.active()): Promise<T> {
  const span = trace.getTracer('@software-factory/lane').startSpan(`execute_tool ${tool}`, { kind: SpanKind.INTERNAL,
    attributes: { 'gen_ai.operation.name': 'execute_tool', 'gen_ai.tool.name': tool } }, parent);
  try {
    return await context.with(trace.setSpan(parent, span), run);
  } catch (error) {
    span.setStatus({ code: 2, message: error instanceof Error ? error.message : String(error) });
    throw error;
  } finally {
    span.end();
  }
}
