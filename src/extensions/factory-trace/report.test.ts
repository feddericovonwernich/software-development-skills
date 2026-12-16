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
