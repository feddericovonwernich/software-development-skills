// What every launch tool shares: installed paths, shell quoting, model routing, the run layout, ticket
// commands through the CLI, the assignment environment and the launch record.
import { factory as factoryCli, LAYOUT, ROOT, runProgram } from './cli';
import { emit, fingerprint } from './records';
import { existsSync } from 'node:fs';
import { basename } from 'node:path';
import { components } from './vocabulary';

const root = ROOT;
// Every lane starts through the neutral entry point, which execs its harness's launcher (ADR-030).
export const wrapper = `${root}bin/software-factory-lane`;
// Shipped resources sit beside the code when installed, and in resources/ beside src/ in a checkout.
const checkout = basename(root) === 'src' && existsSync(`${root}../resources`);
const resources = checkout ? `${root}../resources/` : root;
const models = checkout ? `${resources}factory-models.json` : `${root}bin/factory-models.json`;
export const skill = `${resources}skills/software-development/sdlc-herdr-orchestrator/SKILL.md`;
export const quote = (value: string) => {
  if (/[\x00-\x1f\x7f]/.test(value)) throw new Error('Control characters cannot be sent to a Herdr pane');
  return `'${value.replaceAll("'", "'\\''")}'`;
};
export const modelArg = (model?: string) => model === undefined ? '' : ` ${quote(`--model=${model}`)}`;
// An exact model id on either harness: OMP's `provider/model` or a Claude Code id. The same pattern as the retry
// ledger's MODEL_ID (delivery/retry/model.py, ADR-034): a reserved upgrade on either harness launches.
export const modelId = /^(?:[a-zA-Z0-9_.-]+\/[^\s\x00-\x1f\x7f\ufeff]+|claude-[a-z0-9]+(?:[-.][a-z0-9]+)*)$/;
const claudeId = /^claude-[a-z0-9]+(?:[-.][a-z0-9]+)*$/;
export const reviewPath = /^\/[^\x00-\x1f\x7f]+$/;
export const assignmentFields = ['assignment_id', 'gate', 'round', 'assignment_role', 'attempt', 'review_mode', 'review_pair_id', 'workflow_version', 'workflow_mode'] as const;

export async function checkModel(requested: string | undefined, seat: string, reserved?: string) {
  if (reserved !== undefined && !modelId.test(reserved)) throw new Error('Invalid reserved model id');
  if (requested === undefined) return;
  // A seat is a provider/model string or, naming its harness, an object with its model (ADR-030).
  const configured = (await Bun.file(models).json())[seat];
  const expected = reserved ?? (typeof configured === 'string' ? configured : configured?.model);
  if (requested !== expected) throw new Error('Model conflicts with factory routing. Omit model; the factory selects the configured seat or reserved upgrade.');
}

// A ticket orchestrator's model: its seat's model or, only for a replacement attempt the factory upgrades, the upgrade
// target of the harness its seat runs on (retryUpgradeModel, ADR-034). Checked before any claim, split or handover.
export async function checkTicketModel(requested: string | undefined, attempt: string, installed?: Record<string, any>) {
  if (requested === undefined) return;
  const map = installed ?? await Bun.file(models).json();
  const seat = map.ticketOrchestrator;
  const configured = typeof seat === 'string' ? seat : seat?.model;
  const harness = typeof seat === 'string' ? 'omp' : seat?.harness;
  const upgrades = map.retryUpgradeModel;
  // Each id is the target of the harness that runs it: a Claude Code id, or OMP's provider/model
  // (runtime.model_harness), also under its harness's key in the object form.
  const candidate = typeof upgrades === 'string' ? upgrades : upgrades?.[harness];
  const target = typeof candidate === 'string' && (claudeId.test(candidate) ? 'claude' : 'omp') === harness
    ? candidate : undefined;
  if (requested === configured || (attempt !== '1' && requested === target)) return;
  throw new Error('Model conflicts with factory routing. Omit model, or for an upgraded replacement name the upgrade ' +
    'target of the ticket orchestrator\'s harness.');
}

export function prompt(dispatch: string): string {
  return `Read and follow the dispatch file ${dispatch}. Reply only with its assigned outcome path and status.`;
}

export function detail(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export async function layout<T>(...args: string[]): Promise<T> {
  const { stdout, stderr, code } = await runProgram(LAYOUT, args, { env: process.env, timeout: 10_000 });
  if (code !== 0) throw new Error(stderr.trim() || 'Could not verify the run layout');
  return JSON.parse(stdout);
}

export type LayoutNavigation = { layout: string; run: string; ticket: string; record: string; delivery_root: string;
  factory_run: string | null; ticket_run: string; verification: string };

export function launchEnv() {
  return { ...process.env, SOFTWARE_FACTORY_COMPONENT: process.env.SOFTWARE_FACTORY_COMPONENT || components.factory_orchestrator,
    SOFTWARE_FACTORY_EXECUTION_PROTOCOL: '1' };
}

export async function ticketCommand(cwd: string, ...args: string[]): Promise<Record<string, unknown>> {
  const signal = AbortSignal.timeout(60_000);
  const { stdout, stderr, code } = await factoryCli(cwd, args,
    { env: args[1] === 'reserve-ticket' || args[1] === 'handover' ? launchEnv() : { ...process.env }, signal });
  const operation = args.slice(0, 2).join(' ');
  if (signal.aborted) throw new Error(`Ticket ${operation} timed out after 60s. ${
    args[1] === 'reserve-ticket' || args[1] === 'handover'
      ? 'Reservation or ownership transfer uncertain; reconcile the existing claim and pin before retrying.'
      : 'This inspection did not reserve or transfer the ticket; earlier launch steps may already have run.'}`);
  if (code !== 0) throw new Error(`Ticket ${operation} failed: ${stderr.trim() || stdout.trim()}`);
  const response = JSON.parse(stdout);
  if (!response.ok || !response.data || typeof response.data !== 'object') throw new Error('Invalid ticket dispatch inspection result');
  return response.data;
}

// The harness the CLI resolved for a lane, pinned in its environment so that the launcher, and every later
// lookup of its session, uses the same one (ADR-030). An answer without one is OMP's (ADR-027).
export function harnessEnv(harness: unknown): string {
  if (harness !== undefined && (typeof harness !== 'string' || !/^[a-z]+$/.test(harness))) throw new Error('Invalid lane harness');
  return `SOFTWARE_FACTORY_HARNESS=${harness ?? 'omp'}`;
}

export function assignmentEnv(params: Partial<Record<typeof assignmentFields[number], string>>, component: string): string[] {
  return [
    `SOFTWARE_FACTORY_COMPONENT=${component}`,
    `SOFTWARE_FACTORY_PARENT_BUILD=${process.env.SOFTWARE_FACTORY_BUILD ?? ''}`,
    `SOFTWARE_FACTORY_PARENT_SOURCE_REVISION=${process.env.SOFTWARE_FACTORY_SOURCE_REVISION ?? ''}`,
    ...assignmentFields.flatMap(key => params[key] ? [`SOFTWARE_FACTORY_${key.toUpperCase()}=${params[key]}`] : []),
  ];
}

export async function observeLaunch<T>(fields: Record<string, string | number>, launch: (prompting: () => void) => Promise<T>): Promise<T> {
  let status = 'failed';
  let reason = 'startup_failed';
  const start = Date.now();
  try {
    const result = await launch(() => { status = 'unknown'; reason = 'ambiguous_submission'; });
    status = 'submitted';
    return result;
  } finally {
    const recordId = fingerprint(process.env.SOFTWARE_FACTORY_RUN_ID ?? '', fields['ticket.id']?.toString() ?? process.env.SOFTWARE_FACTORY_TICKET_ID ?? '', fields.assignment_id?.toString() ?? '', fields.attempt?.toString() ?? '', status);
    emit('launch', { ...fields, record_id: recordId, execution_status: status, ...(status === 'submitted' ? {} : { reason_code: reason }), launch_duration_ms: Date.now() - start });
  }
}
