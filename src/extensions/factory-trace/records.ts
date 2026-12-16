import { createHash } from 'node:crypto';
import { trace } from '@opentelemetry/api';

export const id = /^[a-zA-Z0-9_-]{1,96}$/;
export const digest = /^[a-f0-9]{64}$/;
export const ordinal = /^[1-9][0-9]{0,5}$/;
const mode = /^(contextual|fresh|independent)$/;

export function fingerprint(...values: string[]): string {
  return createHash('sha256').update(JSON.stringify(values)).digest('hex');
}

// Writers are local to a delivery; live Herdr names share a 32-character namespace.
export function agentName(writer: string, pane: string): string {
  return `${writer.slice(0, 19)}-${fingerprint(writer, pane).slice(0, 12)}`;
}

export function emit(kind: string, fields: Record<string, string | number | boolean>): void {
  trace.getTracer('@software-factory/telemetry').startSpan(`factory.${kind}`, { attributes: Object.fromEntries(Object.entries(fields).map(([key, value]) => [`software_factory.${key}`, value])) }).end();
}

const pair = { review_pair_id: digest, review_binding_id: digest };
const location = { gate: id, round: ordinal };
const seat = { ...pair, assignment_id: id, attempt: ordinal, review_mode: mode };
const contracts = {
  review_pair: { ...location, review_binding_id: digest, expected_modes: /^(independent|contextual,fresh)$/, review_policy_version: id },
  handoff: { ...location, assignment_id: id, attempt: ordinal,
    execution_status: /^(finished|failed|unknown)$/, outcome_status: /^(complete|blocked|missing|invalid|stale)$/, reason_code: /^(worker_failed|ambiguous|missing_file|invalid_file|stale_binding)$/,
    outcome_ref: digest, ...pair, review_mode: mode, verdict: /^(approved|request_changes|blocked)$/ },
  finding: { ...seat, finding_id: id, severity: /^(critical|important|minor|question)$/, evidence_ref: digest },
  adjudication: { review_pair_id: digest, first_finding_ref: digest, second_finding_ref: digest, disposition: /^(valid|duplicate|unsupported)$/, actionable: /^(true|false)$/ },
} satisfies Record<string, Record<string, RegExp>>;

export function emitWorkflowRecord(kind: string, json: string, run: string, ticket: string): string {
  if (!Object.hasOwn(contracts, kind) || json.length > 4096) throw new Error('Invalid factory telemetry record');
  const parsed: unknown = JSON.parse(json);
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('Invalid factory telemetry fields');
  const fields = parsed as Record<string, string>;
  const rules: Record<string, RegExp> = contracts[kind as keyof typeof contracts];
  for (const [key, value] of Object.entries(fields)) {
    if (!Object.hasOwn(rules, key) || typeof value !== 'string' || !rules[key]!.test(value)) throw new Error('Invalid factory telemetry field');
  }
  const requireFields = (...keys: string[]) => {
    if (keys.some(key => !Object.hasOwn(fields, key))) throw new Error('Missing factory telemetry field');
  };
  if (kind === 'review_pair' || kind === 'finding') requireFields(...Object.keys(rules));
  if (kind === 'handoff') {
    requireFields('gate', 'round', 'assignment_id', 'attempt', 'execution_status', 'outcome_status');
    const accepted = fields.outcome_status === 'complete' || fields.outcome_status === 'blocked';
    if (accepted) requireFields('outcome_ref');
    if (fields.review_mode || fields.review_pair_id || fields.review_binding_id || fields.verdict) {
      requireFields('review_mode', 'review_pair_id', 'review_binding_id');
      if (accepted) requireFields('verdict');
    }
    if ((!accepted && (fields.verdict || fields.outcome_ref)) ||
        (fields.verdict && (fields.verdict === 'blocked') !== (fields.outcome_status === 'blocked'))) throw new Error('Verdict does not match handoff state');
  }
  if (kind === 'adjudication') {
    requireFields('review_pair_id', 'first_finding_ref', 'disposition', 'actionable');
    if (fields.disposition === 'duplicate') requireFields('second_finding_ref');
    if ((fields.disposition !== 'valid' && fields.actionable !== 'false') || fields.second_finding_ref === fields.first_finding_ref) throw new Error('Invalid finding disposition');
    if (fields.second_finding_ref && fields.first_finding_ref! > fields.second_finding_ref) {
      [fields.first_finding_ref, fields.second_finding_ref] = [fields.second_finding_ref, fields.first_finding_ref!];
    }
  }
  if (kind === 'review_pair') fields.review_pair_id = fingerprint(run, ticket, fields.gate!, fields.round!, fields.review_binding_id!);
  const recordId = fingerprint(run, ticket, kind, JSON.stringify(Object.entries(fields).sort(([a], [b]) => a.localeCompare(b))));
  const attributes: Record<string, string | number | boolean> = { ...fields, 'ticket.id': ticket, record_id: recordId };
  if (fields.round) attributes.round = Number(fields.round);
  if (fields.attempt) attributes.attempt = Number(fields.attempt);
  if (fields.actionable) attributes.actionable = fields.actionable === 'true';
  emit(kind, attributes);
  return kind === 'review_pair' ? fields.review_pair_id! : recordId;
}
