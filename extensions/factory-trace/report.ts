type Value = string | number | boolean;
type Observation = {
  id: string; traceId?: string; parentObservationId?: string; sessionId?: string; name?: string; type?: string; startTime?: string | null; endTime?: string | null;
  metadata?: Record<string, Value>; usageDetails?: Record<string, number>; costDetails?: Record<string, number>; totalCost?: number;
};

function attr(row: Observation, key: string) { return row.metadata?.[`attributes.software_factory.${key}`]; }
function resource(row: Observation, key: string) { return row.metadata?.[`resourceAttributes.${key}`]; }
function identity(row: Observation, assignment: Value | undefined) {
  return JSON.stringify([resource(row, 'langfuse.trace.metadata.factory_run_id'),
    attr(row, 'ticket.id') ?? resource(row, 'langfuse.trace.metadata.ticket_id'), assignment]);
}
function assignmentMilliseconds(row: Observation | undefined) {
  if (!row?.startTime || !row.endTime) return null;
  // Older managed spans have a dispatch turn ID only when settlement was recorded.
  const turn = attr(row, 'dispatch_turn_id');
  const settled = attr(row, 'assignment_settled') === true ||
    (attr(row, 'review_series_id') && typeof turn === 'string' && turn.length > 0);
  if (!settled) return null;
  const value = Date.parse(row.endTime) - Date.parse(row.startTime);
  return Number.isFinite(value) && value >= 0 ? value : null;
}
function measuredTotal(values: (number | undefined)[]) {
  return values.length && values.every(value => typeof value === 'number' && Number.isFinite(value))
    ? values.reduce<number>((sum, value) => sum + value!, 0) : null;
}

export function compareReviews(observations: Observation[]) {
  const records = new Map<Value, Observation>();
  const assignments = new Map<string, Observation[]>();
  const workers: Observation[] = [];
  const children = new Map<string, Observation[]>();
  const seen = new Set<string>();
  for (const row of observations) {
    if (seen.has(row.id)) continue;
    seen.add(row.id);
    if (row.name === 'factory.assignment') workers.push(row);
    if (row.traceId && row.parentObservationId) {
      const parent = `${row.traceId}:${row.parentObservationId}`;
      const group = children.get(parent);
      if (group) group.push(row); else children.set(parent, [row]);
    }
    const record = attr(row, 'record_id');
    const previous = record && records.get(record);
    if (record && (!previous || (row.startTime && (!previous.startTime || row.startTime < previous.startTime)))) records.set(record, row);
    const assignment = attr(row, 'assignment_id') ?? resource(row, 'software_factory.assignment_id');
    if (!assignment) continue;
    const key = identity(row, assignment);
    const group = assignments.get(key);
    if (group) group.push(row); else assignments.set(key, [row]);
  }
  const byPair = new Map<Value, Observation[]>();
  for (const row of [...records.values(), ...workers]) {
    const pair = attr(row, 'review_pair_id');
    if (!pair) continue;
    const group = byPair.get(pair);
    if (group) group.push(row); else byPair.set(pair, [row]);
  }

  const pairs = [...byPair.entries()].flatMap(([pair, rows]) => {
    const expected = rows.find(row => row.name === 'factory.review_pair' && attr(row, 'expected_modes') === 'contextual,fresh');
    if (!expected) return [];
    const binding = attr(expected, 'review_binding_id');
    const completed = new Map<string, Observation>();
    const seats = ['contextual', 'fresh'].map(mode => {
      const candidates = rows.filter(row => row.name === 'factory.handoff' && attr(row, 'review_mode') === mode && attr(row, 'review_binding_id') === binding);
      candidates.sort((a, b) => Number(attr(b, 'attempt')) - Number(attr(a, 'attempt')) || (b.startTime ?? '').localeCompare(a.startTime ?? ''));
      const outcome = candidates[0];
      const execution = rows.filter(row => (row.name === 'factory.launch' || row.name === 'factory.assignment') && attr(row, 'review_mode') === mode)
        .sort((a, b) => Number(attr(b, 'attempt')) - Number(attr(a, 'attempt')) || (b.startTime ?? '').localeCompare(a.startTime ?? ''))[0];
      const currentOutcome = execution && (!outcome || Number(attr(execution, 'attempt')) > Number(attr(outcome, 'attempt'))) ? undefined : outcome;
      const seat = currentOutcome ?? execution;
      const assignment = seat && attr(seat, 'assignment_id');
      const attempt = seat && attr(seat, 'attempt');
      if (currentOutcome && attr(currentOutcome, 'outcome_status') === 'complete') completed.set(mode, currentOutcome);
      const all = assignment ? assignments.get(identity(expected, assignment)) ?? [] : [];
      const current = all.filter(row => String(attr(row, 'attempt') ?? resource(row, 'software_factory.attempt')) === String(attempt));
      const assignmentSpan = current.find(row => row.name === 'factory.assignment');
      const managed = assignmentSpan && attr(assignmentSpan, 'review_series_id');
      const session = assignmentSpan && attr(assignmentSpan, 'host_session_id');
      const nativeAgents: Observation[] = [];
      const linkedGenerations: Observation[] = [];
      if (managed && assignmentSpan.traceId && typeof session === 'string' && session) {
        const seenDescendants = new Set([assignmentSpan.id]);
        const queue = (children.get(`${assignmentSpan.traceId}:${assignmentSpan.id}`) ?? []).map(row => ({ row, linked: false }));
        for (const { row, linked } of queue) {
          if (seenDescendants.has(row.id)) continue;
          seenDescendants.add(row.id);
          const explicitAssignment = attr(row, 'assignment_id') ?? resource(row, 'software_factory.assignment_id');
          const explicitAttempt = attr(row, 'attempt') ?? resource(row, 'software_factory.attempt');
          if ((explicitAssignment && explicitAssignment !== assignment) || (explicitAttempt && String(explicitAttempt) !== String(attempt)) ||
              (row.type === 'AGENT' ? row.sessionId !== session : row.sessionId && row.sessionId !== session)) continue;
          if (row.type === 'AGENT') nativeAgents.push(row);
          if (linked && row.type === 'GENERATION') linkedGenerations.push(row);
          for (const child of children.get(`${assignmentSpan.traceId}:${row.id}`) ?? []) queue.push({ row: child, linked: linked || row.type === 'AGENT' });
        }
      }
      const generations = managed ? nativeAgents.length === 1 ? linkedGenerations : [] : current.filter(row => row.type === 'GENERATION');
      const delivered = current.filter(row => row.name === 'factory.context_access' && attr(row, 'policy_decision') === 'deny' && attr(row, 'result') === 'delivered').length;
      const denied = current.filter(row => row.name === 'factory.context_access' && attr(row, 'result') === 'denied').length;
      const coverage = current.some(row => row.name === 'factory.context_policy' && attr(row, 'audit_coverage') === 'partial') ? 'partial' : 'unknown';
      return { mode, assignment: assignment ?? null, status: currentOutcome ? attr(currentOutcome, 'outcome_status') : 'missing',
        elapsed_ms: assignmentMilliseconds(assignmentSpan), tokens: measuredTotal(generations.map(row => row.usageDetails?.total)),
        cost_usd: measuredTotal(generations.map(row => row.costDetails && Object.keys(row.costDetails).length ? row.totalCost : undefined)),
        estimated_cost_usd: measuredTotal(generations.map(row => {
          const value = row.metadata?.['attributes.omp.gen_ai.cost.estimated_usd'];
          return typeof value === 'number' ? value : undefined;
        })),
        prohibited_deliveries: delivered, observed_denied_attempts: denied,
        unknown_deliveries: current.filter(row => row.name === 'factory.context_access' &&
          (attr(row, 'result') === 'unknown' || (attr(row, 'result') === 'delivered' && attr(row, 'policy_decision') === 'unknown'))).length,
        session_start_mode: assignmentSpan ? attr(assignmentSpan, 'session_start_mode') ?? null : null,
        host_session_id: managed ? session ?? null : null,
        dispatch_turn_id: assignmentSpan ? attr(assignmentSpan, 'dispatch_turn_id') ?? null : null,
        native_agent_observation_id: nativeAgents.length === 1 ? nativeAgents[0]!.id : null,
        audit_coverage: coverage, isolation: delivered ? 'contaminated' : 'unknown' };
    });
    const findings = new Map(rows.filter(row => {
      const outcome = completed.get(String(attr(row, 'review_mode')));
      return row.name === 'factory.finding' && outcome && attr(row, 'review_binding_id') === binding &&
        attr(row, 'assignment_id') === attr(outcome, 'assignment_id') && attr(row, 'attempt') === attr(outcome, 'attempt');
    }).map(row => [attr(row, 'record_id')!, row]));
    const clusters = new Map([...findings.keys()].map(ref => [ref, new Set([ref])]));
    let duplicate_links = 0;
    const actionable = new Set<Value>();
    const nonActionable = new Set<Value>();
    const unsupported = new Set<Value>();
    for (const row of rows) {
      if (row.name !== 'factory.adjudication') continue;
      const first = attr(row, 'first_finding_ref');
      const second = attr(row, 'second_finding_ref');
      if (!first || !findings.has(first) || (second && !findings.has(second))) continue;
      if (attr(row, 'disposition') === 'duplicate' && second) {
        const cluster = clusters.get(first)!;
        const other = clusters.get(second)!;
        duplicate_links++;
        if (cluster === other) continue;
        for (const ref of other) { cluster.add(ref); clusters.set(ref, cluster); }
      } else if (attr(row, 'disposition') === 'unsupported') {
        unsupported.add(first);
        if (second) unsupported.add(second);
      } else if (attr(row, 'disposition') === 'valid') {
        const decisions = attr(row, 'actionable') === true ? actionable : nonActionable;
        decisions.add(first);
        if (second) decisions.add(second);
      }
    }
    const counts = { contextual_only: 0, fresh_only: 0, shared: 0, unadjudicated: 0, unsupported: 0, conflicting: 0, duplicate_links };
    for (const cluster of new Set(clusters.values())) {
      const refs = [...cluster];
      const hasActionable = refs.some(ref => actionable.has(ref));
      const hasNonActionable = refs.some(ref => nonActionable.has(ref));
      const hasUnsupported = refs.some(ref => unsupported.has(ref));
      if ((hasActionable && hasNonActionable) || ((hasActionable || hasNonActionable) && hasUnsupported)) counts.conflicting++;
      else if (hasUnsupported) counts.unsupported++;
      else if (!hasActionable && !hasNonActionable) counts.unadjudicated++;
      else if (completed.size === 2 && hasActionable) {
        const modes = new Set(refs.map(ref => attr(findings.get(ref)!, 'review_mode')));
        if (modes.size === 2) counts.shared++;
        else if (modes.has('fresh')) counts.fresh_only++;
        else counts.contextual_only++;
      }
    }
    const start = Date.parse(expected.startTime ?? '');
    const ends = [...completed.values()].map(row => Date.parse(row.endTime ?? row.startTime ?? ''));
    const gate_elapsed_ms = ends.length === 2 && ends.every(end => end >= start) ? Math.max(...ends) - start : null;
    return [{ pair, gate: attr(expected, 'gate'), round: attr(expected, 'round'), complete: completed.size === 2,
      adjudicated: completed.size === 2 && findings.size > 0 && counts.unadjudicated === 0 && counts.conflicting === 0,
      gate_elapsed_ms, seats, findings: counts }];
  });
  return { expected_pairs: pairs.length, completed_pairs: pairs.filter(pair => pair.complete).length,
    adjudicated_pairs: pairs.filter(pair => pair.adjudicated).length, pairs };
}

if (import.meta.main) {
  const rows: Observation[] = [];
  const seenCursors = new Set<string>();
  let cursor: string | null = null;
  let started = false;
  for (const line of (await Bun.stdin.text()).split('\n')) {
    if (!line.trim()) continue;
    const page = JSON.parse(line) as { request_cursor?: string | null; data?: Observation[]; meta?: { cursor?: string | null } };
    if ((started && cursor === null) || page.request_cursor !== cursor || !Array.isArray(page.data) || !page.meta) throw new Error('Expected a contiguous Langfuse cursor export');
    for (const row of page.data) rows.push(row);
    started = true;
    cursor = page.meta.cursor ?? null;
    if (cursor !== null) {
      if (typeof cursor !== 'string' || !cursor || seenCursors.has(cursor)) throw new Error('Invalid Langfuse cursor');
      seenCursors.add(cursor);
    }
  }
  if (!started || cursor !== null) throw new Error('Expected a complete Langfuse export ending on a page without a cursor');
  console.log(JSON.stringify(compareReviews(rows), null, 2));
}
