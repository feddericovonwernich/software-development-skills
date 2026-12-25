// Workflow vocabulary, generated from its Python owners (ADR-007). The only module that reads vocabulary.json.
// Regenerate: src/bin/factory vocabulary | jq .data > src/extensions/factory-trace/vocabulary.json
import { dirname, join } from 'node:path';
import vocabulary from '../vocabulary.json' with { type: 'json' };

type Enum = [string, ...string[]];

export const components = vocabulary.components;
export const roles = vocabulary.roles;
export const writerLanes: readonly string[] = vocabulary.writer_lanes;
export const verdicts = vocabulary.verdicts as Enum;
export const findingMarks = vocabulary.finding_marks as Enum;
export const rulingStates = vocabulary.ruling_states as Enum;
export const dispositions = { ...vocabulary.dispositions, outcome: vocabulary.dispositions.outcome as Enum };
const records = vocabulary.records;
const reviewModes: Record<string, string> = vocabulary.review_modes;
const reviewSeats: Record<string, string[]> = vocabulary.review_seats;
const reviewLanes: Record<string, string> = Object.fromEntries(Object.entries(reviewModes).map(([lane, mode]) => [mode, lane]));

function fill(template: string, values: Record<string, string>) {
  return template.replace(/\{(\w+)\}/g, (_, key: string) => {
    if (!Object.hasOwn(values, key)) throw new Error(`Record name ${template} needs ${key}`);
    return values[key];
  });
}

export const launchClaim = (dispatch: string) => fill(records.launch_claim, { dispatch });
export const launchHost = (dispatch: string) => fill(records.launch_host, { dispatch });
export const executionEvent = (dispatch: string, state: string) => fill(records.execution_event, { dispatch, state });
export const settlementPath = (dispatch: string) => fill(records.settlement, { dispatch });
export const continuityMarker = (dispatch: string, marker: string) => fill(records.continuity_marker, { dispatch, marker });
export const receiptPath = (outcome: string) => fill(records.receipt, { outcome });
export const reviewHostPath = (reservation: string) => fill(records.review_host, { reservation });
export const reviewSettlementPath = (dir: string, assignment: string, attempt: string) =>
  join(dir, fill(records.review_settlement, { assignment, attempt }));

// The outcome or verdict an assignment publishes, beside its round's dispatch.
export const outcomeFor = (dispatch: string, reviewer: boolean) =>
  join(dirname(dispatch), reviewer ? records.verdict : records.outcome);
export const isVerdict = (outcome: string) => outcome.endsWith(`/${records.verdict}`);

// The lane a dispatch was prepared for, from the assignment role and review mode it reports.
export function laneFor(role: string | undefined, mode: string | undefined) {
  if (role === roles.reviewer) return mode !== undefined && Object.hasOwn(reviewLanes, mode) ? reviewLanes[mode] : undefined;
  return role === roles.planner ? vocabulary.planner_lane : role;
}

export const reviewMode = new RegExp(`^(${Object.values(reviewModes).join('|')})$`);

// The tool with which a session of this review mode publishes: the checker rules, every other reviewer gives a verdict.
export const isChecker = (mode: unknown) => mode === reviewModes[vocabulary.checker_lane];
export const submissionTool = (mode: unknown) => isChecker(mode) ? 'factory_submit_ruling' : 'factory_submit_verdict';

// The review modes a workflow mode expects, comma-separated. Any mode but light reviews in full.
export function expectedReviewModes(workflowMode: string | undefined) {
  const lanes = workflowMode !== undefined && Object.hasOwn(reviewSeats, workflowMode) ? reviewSeats[workflowMode] : reviewSeats.full;
  return lanes.map(lane => reviewModes[lane]).join(',');
}
