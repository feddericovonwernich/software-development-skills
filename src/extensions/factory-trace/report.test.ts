import { expect, test } from 'bun:test';
import { fileURLToPath } from 'node:url';
import { compareReviews } from './report';

const at = (ms: number) => new Date(ms).toISOString();
const pair = { review_pair_id: 'pair', review_binding_id: 'binding' };
const seat = (mode: string, attempt = 1) => ({ ...pair, assignment_id: mode, review_mode: mode, attempt });
const row = (id: string, name: string, fields: Record<string, string | number | boolean>, start: number, end?: number) => ({
  id, name, startTime: at(start), endTime: end === undefined ? undefined : at(end),
  metadata: Object.fromEntries(Object.entries(fields).map(([key, value]) => [`attributes.software_factory.${key}`, value])),
});
const expected = row('pair', 'factory.review_pair', { ...pair, record_id: 'pair', expected_modes: 'contextual,fresh' }, 0);
const handoff = (mode: string, time: number, attempt = 1) =>
  row(`${mode}-handoff`, 'factory.handoff', { ...seat(mode, attempt), record_id: `${mode}-handoff`, outcome_status: 'complete' }, time, time);

test('review seats use assignment settlement, not later handoffs or pane shutdown', () => {
  const contextual = row('contextual', 'factory.assignment', {
    ...seat('contextual'), review_series_id: 'series', dispatch_turn_id: 'turn',
  }, 10, 40);
  const fresh = row('fresh', 'factory.assignment', { ...seat('fresh'), assignment_settled: true }, 20, 50);
  const shutdown = { id: 'shutdown', type: 'AGENT', startTime: at(5), endTime: at(10_000), metadata: fresh.metadata };
  const observations = [expected, contextual, fresh, handoff('contextual', 80), handoff('fresh', 90)];
  for (const rows of [observations, [...observations, shutdown]]) {
    expect(compareReviews(rows).pairs[0]).toMatchObject({
      gate_elapsed_ms: 90,
      seats: [{ mode: 'contextual', elapsed_ms: 30 }, { mode: 'fresh', elapsed_ms: 30 }],
    });
  }
});

test('unavailable settlement endpoints stay unknown for the selected attempt', () => {
  const previous = row('prior', 'factory.assignment', { ...seat('fresh'), assignment_settled: true }, 10, 20);
  const current = row('current', 'factory.assignment', { ...seat('fresh', 2), assignment_settled: true }, 30, 40);
  const legacyShutdown = row('current', 'factory.assignment', seat('fresh', 2), 30, 10_000);
  const launch = row('launch', 'factory.launch', { ...seat('fresh', 2), record_id: 'launch' }, 35, 35);
  const observations = [expected, previous, launch, handoff('fresh', 90, 2)];
  for (const spans of [[], [legacyShutdown], [{ ...current, endTime: null }],
    [{ ...current, startTime: null }], [{ ...current, endTime: at(29) }]]) {
    expect(compareReviews([...observations, ...spans]).pairs[0]?.seats[1]).toMatchObject({
      mode: 'fresh', status: 'complete', elapsed_ms: null,
    });
  }
  expect(compareReviews([...observations, current]).pairs[0]?.seats[1]?.elapsed_ms).toBe(10);
});

test('fresh usage includes only descendants of the review assignment', () => {
  const assignment = { ...row('fresh-assignment', 'factory.assignment', {
    ...seat('fresh'), assignment_settled: true,
  }, 20, 50), traceId: 'trace' };
  const agent = { id: 'fresh-agent', type: 'AGENT', traceId: 'trace', parentObservationId: assignment.id };
  const generation = { id: 'fresh-generation', type: 'GENERATION', traceId: 'trace', parentObservationId: agent.id,
    metadata: { 'resourceAttributes.software_factory.assignment_id': 'fresh', 'resourceAttributes.software_factory.attempt': 1 },
    usageDetails: { total: 5 }, costDetails: { total: 0.5 }, totalCost: 0.5 };
  const later = { ...generation, id: 'later-generation', parentObservationId: 'launch-parent', usageDetails: { total: 90 }, totalCost: 9 };
  const rows = [expected, handoff('fresh', 90), assignment, generation, later];
  expect(compareReviews(rows).pairs[0]?.seats[1]).toMatchObject({ elapsed_ms: 30, tokens: null, cost_usd: null });
  expect(compareReviews([...rows, agent]).pairs[0]?.seats[1]).toMatchObject({ elapsed_ms: 30, tokens: 5, cost_usd: 0.5 });
});

test('projected native usage excludes conflicting sessions without leaking raw values', () => {
  const assignment = { ...row('contextual', 'factory.assignment', {
    ...seat('contextual'), review_series_id: 'series', host_session_id: 'host',
  }, 20, 50), traceId: 'trace' };
  const agent = { id: 'agent', type: 'AGENT', traceId: 'trace', parentObservationId: assignment.id, sessionId: 'host' };
  const generation = { id: 'matching', type: 'GENERATION', traceId: 'trace', parentObservationId: agent.id,
    sessionId: 'host', usageDetails: { total: 5 }, costDetails: { total: 0.5 }, totalCost: 0.5 };
  const conflict = { ...generation, id: 'wrong-host', sessionId: 'different-host', usageDetails: { total: 90 }, totalCost: 9 };
  const malformed = { ...conflict, id: 'unsafe', sessionId: '/private/session.json',
    input: 'private prompt', output: 'private response', metadata: { excerpt: 'private tool excerpt' } };
  const absent = { ...generation, id: 'legacy', sessionId: undefined };
  const explicitNull = { ...generation, id: 'null-session', sessionId: null };
  const empty = { ...conflict, id: 'empty-session', sessionId: '' };
  const data = [expected, assignment, agent, generation, absent, explicitNull, conflict, malformed, empty];
  const projection = fileURLToPath(new URL('./project-observations.jq', import.meta.url));
  const result = Bun.spawnSync(['jq', '-ce', '--argjson', 'cursor', 'null', '-f', projection],
    { stdin: Buffer.from(JSON.stringify({ data, meta: { cursor: null } })) });
  expect(result.exitCode).toBe(0);
  const projected = result.stdout.toString();
  expect(projected).not.toContain('/private/session.json');
  expect(projected).not.toContain('private prompt');
  expect(projected).not.toContain('private response');
  expect(projected).not.toContain('private tool excerpt');
  const observations = JSON.parse(projected).data;
  expect(observations).toEqual(expect.arrayContaining([
    expect.objectContaining({ id: absent.id, sessionId: null }),
    expect.objectContaining({ id: explicitNull.id, sessionId: null }),
    expect.objectContaining({ id: malformed.id, sessionId: '!' }),
    expect.objectContaining({ id: empty.id, sessionId: '!' }),
  ]));
  expect(compareReviews(observations).pairs[0]?.seats[0]).toMatchObject({ tokens: 15, cost_usd: 1.5 });
});

// A Claude Code worker lane as Langfuse stored it (claude/observations.json, recorded with Claude Code 2.1.352 and
// the lane host, ADR-031; identities and account fields replaced): two interactions (a prompt, then /exit), one
// model call, the lane host's factory.assignment, and tool spans from a second recording.
const claudeRows = (await Bun.file(new URL('./claude/observations.json', import.meta.url)).json()) as Record<string, any>[];
const claudeRun = 'c1a0de5a0000400080000000000c1a0d';
function project(data: unknown[]) {
  const projection = fileURLToPath(new URL('./project-observations.jq', import.meta.url));
  const result = Bun.spawnSync(['jq', '-ce', '--argjson', 'cursor', 'null', '-f', projection],
    { stdin: Buffer.from(JSON.stringify({ data, meta: { cursor: null } })) });
  expect(result.exitCode).toBe(0);
  return JSON.parse(result.stdout.toString()).data;
}
// The recorded lane as one review seat of a pair: its factory.assignment gains the seat's attributes.
function claudeSeat(mode: string, fields: Record<string, string | number | boolean>, end?: string) {
  return claudeRows.map(row => row.name !== 'factory.assignment' ? row : { ...row, ...(end ? { endTime: end } : {}),
    metadata: { ...row.metadata, ...Object.fromEntries(Object.entries({ ...pair, review_mode: mode, ...fields })
      .map(([key, value]) => [`attributes.software_factory.${key}`, value])) } });
}
// The run and ticket of the recording, which every factory span of its lanes names.
const runRow = <T extends { metadata?: Record<string, unknown> }>(row: T) => ({ ...row, metadata: { ...row.metadata,
  'resourceAttributes.langfuse.trace.metadata.factory_run_id': claudeRun, 'resourceAttributes.langfuse.trace.metadata.ticket_id': 'EXP-1' } });

test('the projection counts a Claude Code call once, with its estimated cost, and leaves OMP rows as they were', () => {
  const rows = project(claudeRows);
  const generation = rows.find((row: any) => row.type === 'GENERATION');
  // Langfuse's total, 34727, counts the 11257 cache-write tokens twice; input 23313 plus output 157 is 23470.
  expect(generation).toMatchObject({ harness: 'claude', usageDetails: { total: 23470 }, estimatedCostUsd: 0.00245064, costDetails: {} });
  expect(rows.find((row: any) => row.name === 'factory.assignment')).not.toHaveProperty('harness');
  const omp = { id: 'omp', type: 'GENERATION', usageDetails: { input: 141, output: 131, input_cached_tokens: 101997,
    input_cache_creation: 0, total: 102269 }, costDetails: {}, totalCost: 0,
    metadata: { 'scope.name': 'oh-my-pi', 'attributes.omp.gen_ai.cost.estimated_usd': 0.0117917 } };
  expect(project([omp])[0]).toEqual({ id: 'omp', traceId: null, parentObservationId: null, type: 'GENERATION',
    startTime: null, endTime: null, sessionId: null, name: null, usageDetails: { total: 102269 }, costDetails: {},
    totalCost: 0, metadata: { 'attributes.omp.gen_ai.cost.estimated_usd': 0.0117917 } });
  const text = JSON.stringify(rows);
  for (const secret of ['<redacted>', 'user.email', 'organization', 'cost_usd']) expect(text).not.toContain(secret);
});

test('a Claude Code seat and an OMP seat of one run each count their own model calls', () => {
  const omp = { ...runRow(row('contextual-assignment', 'factory.assignment', { ...seat('contextual'), assignment_settled: true }, 20, 50)), traceId: 'omp-trace' };
  const agent = { id: 'omp-agent', type: 'AGENT', traceId: 'omp-trace', parentObservationId: omp.id };
  const call = { id: 'omp-call', type: 'GENERATION', traceId: 'omp-trace', parentObservationId: agent.id, usageDetails: { total: 5 },
    costDetails: {}, totalCost: 0, metadata: { 'attributes.omp.gen_ai.cost.estimated_usd': 0.5 } };
  const fresh = claudeSeat('fresh', { assignment_settled: true });
  const reviewPair = runRow(expected);
  const handoffs = [runRow(handoff('contextual', 80)), runRow({ ...handoff('fresh', 90), metadata: {
    ...handoff('fresh', 90).metadata, 'attributes.software_factory.assignment_id': 'exp-claude-1' } })];
  const result = compareReviews(project([reviewPair, ...handoffs, omp, agent, call, ...fresh]));
  expect(result.pairs[0]?.seats).toMatchObject([
    { mode: 'contextual', status: 'complete', tokens: 5, estimated_cost_usd: 0.5 },
    { mode: 'fresh', assignment: 'exp-claude-1', status: 'complete', tokens: 23470, estimated_cost_usd: 0.00245064, cost_usd: null },
  ]);
});

test('a managed Claude Code seat counts the one interaction of its session during the assignment', () => {
  const session = claudeRows.find(row => row.sessionId)!.sessionId as string;
  const handoffs = [runRow({ ...handoff('contextual', 90), metadata: {
    ...handoff('contextual', 90).metadata, 'attributes.software_factory.assignment_id': 'exp-claude-1' } })];
  const managed = (end: string, host = session) => compareReviews(project([runRow(expected), ...handoffs,
    ...claudeSeat('contextual', { review_series_id: 'series', host_session_id: host, dispatch_turn_id: 'turn' }, end)])).pairs[0]?.seats[0];
  // Settled before /exit: the prompt's interaction alone overlaps the assignment.
  expect(managed('2026-12-17T18:40:20.000Z')).toMatchObject({ tokens: 23470, estimated_cost_usd: 0.00245064,
    native_agent_observation_id: '5fb58a6fbaf8e118' });
  // Open until /exit, it overlaps two interactions: which call served it is unknown.
  expect(managed('2026-12-17T18:40:29.230Z')).toMatchObject({ tokens: null, native_agent_observation_id: null });
  expect(managed('2026-12-17T18:40:20.000Z', 'another-session')).toMatchObject({ tokens: null });
});
