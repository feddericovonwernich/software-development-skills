import { expect, test } from 'bun:test';
import { trace } from '@opentelemetry/api';
import { InMemorySpanExporter, SimpleSpanProcessor, TracerProvider } from '@opentelemetry/sdk-trace';
import factory from './index';

import { compareReviews } from './report';

test('expected review pairs export before verdicts; stale, malformed and duplicate records stay distinguishable', async () => {
  const sink = new InMemorySpanExporter();
  const provider = new TracerProvider({ spanProcessors: [new SimpleSpanProcessor({ exporter: sink })] });
  trace.setGlobalTracerProvider(provider);
  const run = process.env.SOFTWARE_FACTORY_RUN_ID;
  const ticket = process.env.SOFTWARE_FACTORY_TICKET_ID;
  process.env.SOFTWARE_FACTORY_RUN_ID = 'a'.repeat(32);
  process.env.SOFTWARE_FACTORY_TICKET_ID = 'SYNTHETIC-1';
  try {
    type Tool = { name: string; execute: (id: string, params: { kind: string; record: string }) => Promise<{ content: { text: string }[] }> };
    const tools = new Map<string, Tool>();
    const string = { regex: () => string, min: () => string, optional: () => string };
    factory({ on: () => {}, registerTool: (tool: Tool) => tools.set(tool.name, tool), zod: { object: () => ({}), string: () => string } } as unknown as Parameters<typeof factory>[0]);
    const send = async (kind: string, record: Record<string, string>) => {
      const tool = tools.get('factory_telemetry');
      if (!tool) throw new Error('Telemetry tool missing');
      return (await tool.execute('call', { kind, record: JSON.stringify(record) })).content[0]!.text;
    };
    const binding = 'b'.repeat(64);
    const expected = { gate: 'code', round: '2', review_binding_id: binding, expected_modes: 'contextual,fresh', review_policy_version: 'v1' };
    const pair = await send('review_pair', expected);
    expect(await send('review_pair', expected)).toBe(pair);
    const staleBinding = 'c'.repeat(64);
    const missingPair = await send('review_pair', { ...expected, review_binding_id: staleBinding });
    expect(missingPair).not.toBe(pair);
    const handoff = { gate: 'code', round: '2', assignment_id: 'code-2-review-a', attempt: '2', execution_status: 'finished', review_pair_id: pair, review_binding_id: binding, review_mode: 'contextual' };
    await send('handoff', { ...handoff, outcome_status: 'complete', verdict: 'request_changes', outcome_ref: 'd'.repeat(64) });
    const fresh = { ...handoff, assignment_id: 'code-2-review-b', review_mode: 'fresh' };
    await send('handoff', { ...fresh, outcome_status: 'complete', verdict: 'request_changes', outcome_ref: 'e'.repeat(64) });
    await send('handoff', { ...handoff, review_pair_id: missingPair, review_binding_id: staleBinding, outcome_status: 'stale' });
    const finding = { review_pair_id: pair, review_binding_id: binding, attempt: '2', severity: 'important', evidence_ref: 'f'.repeat(64) };
    const first = await send('finding', { ...finding, assignment_id: handoff.assignment_id, review_mode: 'contextual', finding_id: 'A1' });
    const duplicate = await send('finding', { ...finding, assignment_id: fresh.assignment_id, review_mode: 'fresh', finding_id: 'B1' });
    const unique = await send('finding', { ...finding, assignment_id: fresh.assignment_id, review_mode: 'fresh', finding_id: 'B2' });
    await send('adjudication', { review_pair_id: pair, first_finding_ref: first, second_finding_ref: duplicate, disposition: 'duplicate', actionable: 'false' });
    for (const ref of [first, unique]) await send('adjudication', { review_pair_id: pair, first_finding_ref: ref, disposition: 'valid', actionable: 'true' });
    await expect(send('handoff', { ...handoff, outcome_status: 'stale', verdict: 'approved' })).rejects.toThrow();
    await expect(send('review_pair', { ...expected, prompt: 'not exportable' })).rejects.toThrow();
    await provider.forceFlush();
    const spans = sink.getFinishedSpans();
    const pairs = spans.filter(span => span.name === 'factory.review_pair');
    expect(new Set(pairs.map(span => span.attributes['software_factory.record_id'])).size).toBe(2);
    const handoffs = spans.filter(span => span.name === 'factory.handoff');
    expect(handoffs.map(span => [span.attributes['software_factory.outcome_status'], span.attributes['software_factory.verdict']])).toEqual([['complete', 'request_changes'], ['complete', 'request_changes'], ['stale', undefined]]);
    const page = spans.map((span, index) => ({
      id: span.spanContext().spanId, name: span.name, startTime: new Date(index).toISOString(),
      metadata: Object.fromEntries(Object.entries(span.attributes).map(([key, value]) => [`attributes.${key}`, value as string | number | boolean])),
    }));
    const report = compareReviews(page);
    expect([report.expected_pairs, report.completed_pairs, report.adjudicated_pairs]).toEqual([2, 1, 1]);
    const pairReport = report.pairs.find(item => item.pair === pair)!;
    expect(pairReport.findings).toMatchObject({ shared: 1, fresh_only: 1, contextual_only: 0 });
    expect(pairReport.seats.find(seat => seat.mode === 'fresh')).toMatchObject({ isolation: 'unknown', cost_usd: null });
    const syntheticRow = (name: string, fields: Record<string, string | number | boolean>, index: number) => ({
      name, id: `extra-${index}`, startTime: new Date(index).toISOString(),
      metadata: { 'resourceAttributes.langfuse.trace.metadata.ticket_id': 'SYNTHETIC-1',
        ...Object.fromEntries(Object.entries(fields).map(([key, value]) => [`attributes.software_factory.${key}`, value])) },
    });
    const audit = { assignment_id: fresh.assignment_id, policy_decision: 'deny', result: 'delivered' };
    const previousAttempt = syntheticRow('factory.context_access', { ...audit, attempt: 1 }, 100);
    const freshSeat = (rows: typeof page) => compareReviews(rows).pairs.find(item => item.pair === pair)?.seats.find(seat => seat.mode === 'fresh');
    expect(freshSeat([...page, previousAttempt])?.isolation).toBe('unknown');
    const observed = syntheticRow('factory.context_access', { ...audit, attempt: 2 }, 101);
    expect(freshSeat([...page, observed])?.isolation).toBe('contaminated');
    const conflicting = syntheticRow('factory.adjudication', { record_id: 'conflicting', review_pair_id: pair, first_finding_ref: unique, disposition: 'valid', actionable: false }, 102);
    expect(compareReviews([...page, conflicting]).pairs.find(item => item.pair === pair)?.findings).toMatchObject({ conflicting: 1, fresh_only: 0 });
    const orphan = syntheticRow('factory.assignment', { assignment_id: 'code-2-review-orphan', review_pair_id: missingPair, review_mode: 'fresh', attempt: 1 }, 103);
    const missing = compareReviews([...page, orphan]).pairs.find(item => item.pair === missingPair);
    expect(missing?.seats.find(seat => seat.mode === 'fresh')).toMatchObject({ status: 'missing', assignment: 'code-2-review-orphan' });
    const third = syntheticRow('factory.finding', { ...finding, attempt: 2, record_id: 'extra-finding', assignment_id: fresh.assignment_id, review_mode: 'fresh' }, 104);
    const link = (ref: string, index: number) => syntheticRow('factory.adjudication', {
      record_id: `link-${index}`, review_pair_id: pair, first_finding_ref: 'extra-finding', second_finding_ref: ref, disposition: 'duplicate',
    }, index);
    expect(compareReviews([...page, third, link(first, 105), link(duplicate, 106)]).pairs.find(item => item.pair === pair)?.findings.duplicate_links).toBe(3);
    const assignment = { ...syntheticRow('factory.assignment', {
      assignment_id: handoff.assignment_id, attempt: 2, review_pair_id: pair, review_mode: 'contextual',
      review_series_id: 'series', host_session_id: 'reused-session', dispatch_turn_id: 'prompt-2', session_start_mode: 'resumed',
    }, 107), traceId: 'trace' };
    const native = { id: 'native-agent', traceId: 'trace', parentObservationId: assignment.id, type: 'AGENT',
      startTime: assignment.startTime, sessionId: 'reused-session' };
    const generation = { id: 'generation', traceId: 'trace', parentObservationId: native.id, type: 'GENERATION',
      startTime: assignment.startTime, usageDetails: { total: 5 }, costDetails: { total: 0.5 }, totalCost: 0.5 };
    const old = { ...native, id: 'old-agent', parentObservationId: 'previous-assignment' };
    const wrong = { ...native, id: 'wrong-agent', sessionId: 'other-session' };
    const direct = { ...generation, id: 'direct-generation', parentObservationId: assignment.id, usageDetails: { total: 100 } };
    const rows = [...page, assignment, generation, direct, old, wrong];
    const contextual = (observations: Parameters<typeof compareReviews>[0]) => compareReviews(observations).pairs
      .find(item => item.pair === pair)?.seats.find(seat => seat.mode === 'contextual');
    const unknown = { native_agent_observation_id: null, tokens: null, cost_usd: null };
    expect(contextual(rows)).toMatchObject(unknown);
    expect(contextual([...rows, { ...native, sessionId: undefined }])).toMatchObject(unknown);
    expect(contextual([...rows, native])).toMatchObject({
      native_agent_observation_id: 'native-agent', dispatch_turn_id: 'prompt-2', session_start_mode: 'resumed', tokens: 5, cost_usd: 0.5,
    });
    expect(contextual([...rows, native, { ...native, id: 'ambiguous-agent' }])).toMatchObject(unknown);
  } finally {
    await provider.shutdown();
    trace.disable();
    if (run === undefined) delete process.env.SOFTWARE_FACTORY_RUN_ID; else process.env.SOFTWARE_FACTORY_RUN_ID = run;
    if (ticket === undefined) delete process.env.SOFTWARE_FACTORY_TICKET_ID; else process.env.SOFTWARE_FACTORY_TICKET_ID = ticket;
  }
});
