import { context, isSpanContextValid, ROOT_CONTEXT, trace } from '@opentelemetry/api';
import type { Span } from '@opentelemetry/api';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { W3CTraceContextPropagator } from '@opentelemetry/core';
import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { fileURLToPath } from 'node:url';
import { agentName, digest, emit, emitWorkflowRecord, fingerprint, id, ordinal } from './records';
import { installAccessAudit } from './access';
import { installWriteGuard } from './write-guard';
import { randomUUID } from 'node:crypto';
import { lstatSync, writeFileSync } from 'node:fs';
import { continueReview, installReviewWorker, prepareReview, recordReviewNotSubmitted, reviewAttributes, reviewPrompt, verifyReviewHost } from './continuation';
import type { Reservation, ReviewParams } from './continuation';
import { installWorkerTools } from './worker-tools';
import { installRetirement, workerPrompt } from './retirement';
import { installContinuity, recordLaunchHost } from './continuity';
import { executionCommand, installExecutionGuard, reservedExecution, type Execution } from './execution';

const root = fileURLToPath(new URL('../../', import.meta.url));
const wrapper = `${root}bin/software-factory-omp`;
const layoutHelper = `${root}bin/factory-run-layout`;
const factory = `${root}bin/factory`;
const skill = `${root}skills/software-development/sdlc-herdr-orchestrator/SKILL.md`;
const quote = (value: string) => {
  if (/[\x00-\x1f\x7f]/.test(value)) throw new Error('Control characters cannot be sent to a Herdr pane');
  return `'${value.replaceAll("'", "'\\''")}'`;
};
const modelArg = (model?: string) => model === undefined ? '' : ` ${quote(`--model=${model}`)}`;
const modelId = /^[\w.-]+\/[^\s\x00-\x1f\x7f]+$/;

async function checkModel(requested: string | undefined, seat: string, reserved?: string) {
  if (reserved !== undefined && !modelId.test(reserved)) throw new Error('Invalid reserved provider/model');
  if (requested === undefined) return;
  const expected = reserved ?? (await Bun.file(`${root}bin/factory-models.json`).json())[seat];
  if (requested !== expected) throw new Error('Model conflicts with factory routing. Omit model; the factory selects the configured seat or reserved upgrade.');
}

function parentTrace(): string {
  if (process.env.HERDR_ENV !== '1' || !process.env.SOFTWARE_FACTORY_RUN_ID) throw new Error('Factory Herdr session and run ID are required');
  const span = trace.getSpan(context.active());
  if (!span || !isSpanContextValid(span.spanContext())) throw new Error('No active orchestrator trace span');
  const carrier: Record<string, string> = {};
  propagator.inject(context.active(), carrier, { set: (c: Record<string, string>, k: string, v: string) => { c[k] = v; } });
  if (!carrier.traceparent) throw new Error('Could not propagate orchestrator trace context');
  return carrier.traceparent;
}

async function startAgent(pane: string, name: string, command: string) {
  await herdr(['pane', 'run', pane, command]);
  const deadline = Date.now() + 30_000;
  while (Date.now() < deadline) {
    try {
      const info: { result: { agent: NonNullable<Parameters<typeof recordLaunchHost>[3]> } } =
        JSON.parse(await herdr(['agent', 'get', pane]));
      if (info.result.agent.agent_status === 'blocked') throw new Error('Worker is blocked during startup');
      if (info.result.agent.agent_status === 'idle' || info.result.agent.agent_status === 'done') {
        await herdr(['agent', 'rename', pane, agentName(name, pane)]);
        return info.result.agent;
      }
    } catch (error) {
      if (!(error instanceof Error) || !error.message.includes('agent_not_found')) throw error;
    }
    await Bun.sleep(250);
  }
  throw new Error('Worker did not become ready');
}

function prompt(dispatch: string): string {
  return `Read and follow the dispatch file ${dispatch}. Reply only with its assigned outcome path and status.`;
}

function detail(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

const propagator = new W3CTraceContextPropagator();
const getter = { keys: (carrier: Record<string, string>) => Object.keys(carrier), get: (carrier: Record<string, string>, key: string) => carrier[key] };

async function herdr(args: string[]): Promise<string> {
  const process = Bun.spawn(['herdr', ...args], { stdout: 'pipe', stderr: 'pipe', signal: AbortSignal.timeout(30_000) });
  const [stdout, stderr, code] = await Promise.all([new Response(process.stdout).text(), new Response(process.stderr).text(), process.exited]);
  if (code !== 0) throw new Error(`herdr ${args[0]} failed: ${stderr.trim()}`);
  return stdout;
}

async function reviewPaneLost(pane: string, workspace: string) {
  type Pane = { pane_id: string; workspace_id: string; agent?: string; agent_session?: unknown };
  // A reopened delivery can have a new workspace ID and the old workspace may no longer exist.
  const result: { panes?: Pane[] } = JSON.parse(await herdr(['pane', 'list'])).result;
  if (!Array.isArray(result?.panes) || result.panes.some(entry => typeof entry?.pane_id !== 'string' || !entry.pane_id ||
      typeof entry.workspace_id !== 'string' || !entry.workspace_id)) {
    throw new Error('Could not verify contextual reviewer pane loss');
  }
  const previous = result.panes.find(entry => entry.pane_id === pane);
  if (!previous) return true;
  if (previous.workspace_id !== workspace || previous.agent || previous.agent_session) return false;
  // An OMP session can exit while leaving its terminal shell behind.
  const info = JSON.parse(await herdr(['pane', 'process-info', '--pane', pane])).result?.process_info;
  return info?.pane_id === pane && Number.isSafeInteger(info.shell_pid) && info.shell_pid > 0 &&
    info.foreground_process_group_id === info.shell_pid && Array.isArray(info.foreground_processes) &&
    info.foreground_processes.length === 1 && info.foreground_processes[0]?.pid === info.shell_pid;
}

async function layout<T>(...args: string[]): Promise<T> {
  const proc = Bun.spawn(['python3', layoutHelper, ...args], { env: process.env, stdout: 'pipe', stderr: 'pipe', signal: AbortSignal.timeout(10_000) });
  const [stdout, stderr, code] = await Promise.all([new Response(proc.stdout).text(), new Response(proc.stderr).text(), proc.exited]);
  if (code !== 0) throw new Error(stderr.trim() || 'Could not verify the run layout');
  return JSON.parse(stdout);
}

type LayoutNavigation = { layout: string; run: string; ticket: string; record: string; delivery_root: string;
  factory_run: string | null; ticket_run: string; verification: string };

type DispatchPaths = { dispatch: string; outcome: string };

async function hasStructuredPrefix(path: string): Promise<boolean> {
  return (await Bun.file(path).slice(0, 3).text()) === '---';
}

function launchEnv() {
  return { ...process.env, SOFTWARE_FACTORY_COMPONENT: process.env.SOFTWARE_FACTORY_COMPONENT || 'factory_orchestrator',
    SOFTWARE_FACTORY_EXECUTION_PROTOCOL: '1' };
}

async function ticketCommand(cwd: string, ...args: string[]): Promise<Record<string, unknown>> {
  const signal = AbortSignal.timeout(60_000);
  const proc = Bun.spawn(['python3', factory, '--root', cwd, ...args],
    { env: args[1] === 'reserve-ticket' || args[1] === 'handover' ? launchEnv() : process.env, stdout: 'pipe', stderr: 'pipe', signal });
  const [stdout, stderr, code] = await Promise.all([new Response(proc.stdout).text(), new Response(proc.stderr).text(), proc.exited]);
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

async function inspectDispatch(cwd: string, dispatch: string, reserveDigest?: string): Promise<Record<string, string>> {
  const args = reserveDigest ? ['reserve', dispatch, '--digest', reserveDigest] : ['inspect', dispatch];
  const signal = AbortSignal.timeout(60_000);
  const proc = Bun.spawn(['python3', factory, '--root', cwd, 'dispatch', ...args],
    { env: reserveDigest ? launchEnv() : process.env, stdout: 'pipe', stderr: 'pipe', signal });
  const [stdout, stderr, code] = await Promise.all([new Response(proc.stdout).text(), new Response(proc.stderr).text(), proc.exited]);
  if (signal.aborted) throw new Error(`Dispatch ${args[0]} timed out after 60s. ${reserveDigest
    ? 'Reservation uncertain; reconcile the launch claim before retrying.' : 'Inspection did not reserve this attempt.'}`);
  if (code !== 0) throw new Error(`Structured dispatch ${args[0]} failed: ${stderr.trim() || stdout.trim() || `exit ${code}`}`);
  const response = JSON.parse(stdout);
  if (!response.ok || !response.data || typeof response.data !== 'object') throw new Error('Invalid structured dispatch inspection result');
  return response.data;
}

function reviewPacket(inspected: Record<string, string>, supplied: { review_pair_id?: string; audit_manifest?: string }) {
  const { run, ticket, gate, round, review_binding_id, audit_manifest } = inspected;
  const pair = fingerprint(run, ticket, gate, round, review_binding_id);
  if ((supplied.review_pair_id && supplied.review_pair_id !== pair) ||
      (supplied.audit_manifest && supplied.audit_manifest !== audit_manifest)) {
    throw new Error('Use the generated review pair and access manifest; omit review_pair_id and audit_manifest');
  }
  emitWorkflowRecord('review_pair', JSON.stringify({ gate, round, review_binding_id,
    expected_modes: inspected.workflow_mode === 'light' ? 'independent' : 'contextual,fresh',
    review_policy_version: 'sdlc-v1' }), run, ticket);
  return { review_pair_id: pair, audit_manifest };
}

function reserveAttempt(paths: DispatchPaths, name: string, assignment?: string) {
  const claim = `${paths.dispatch}.launch.json`;
  try {
    writeFileSync(claim, JSON.stringify({ ...paths, name, assignment }), { flag: 'wx', mode: 0o600 });
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'EEXIST') throw new Error(`Dispatch attempt is already reserved; inspect ${claim} and reconcile before retrying`);
    throw error;
  }
}

async function checkRoundDispatch(cwd: string, params: {
  assignment_id?: string; gate?: string; round?: string; attempt?: string; assignment_role?: string; review_mode?: string;
  review_scope?: string; round_scope?: string; dispatch: string; verdict?: string;
}) {
  const record = process.env.SOFTWARE_FACTORY_DELIVERY_RECORD;
  const ticket = process.env.SOFTWARE_FACTORY_TICKET_ID;
  if (!record || !ticket) throw new Error('A verified delivery pin is required. Dispatched tickets must recover the original assignment; only standalone sessions may use factory_bind_delivery.');
  const reviewLanes: Record<string, string> = { contextual: 'contextual-a', fresh: 'fresh-b', independent: 'independent' };
  const role = params.assignment_role === 'reviewer' ? reviewLanes[params.review_mode ?? ''] : params.assignment_role === 'planner' ? 'author' : params.assignment_role;
  if (!role || !params.assignment_id || !params.gate || !params.round || !params.attempt) throw new Error('Pinned runs require an assignment, gate, round, role and attempt');
  const scope = params.review_scope === 'ticket' || params.review_scope === 'cumulative' ? undefined : params.review_scope;
  if (params.review_scope && params.round_scope && scope !== params.round_scope) throw new Error('Review and directory scope do not match');
  const roundScope = scope ?? params.round_scope;
  const expected = await layout<DispatchPaths & { round: string; run: string; ticket: string }>('paths', record, params.gate, params.round,
    '--worktree', cwd, '--role', role, '--attempt', params.attempt, ...(roundScope ? ['--scope', roundScope] : []));
  if (expected.run !== process.env.SOFTWARE_FACTORY_RUN_ID || expected.ticket !== ticket) throw new Error('Delivery pin does not match the active run and ticket');
  if (expected.dispatch !== params.dispatch || (params.verdict && params.verdict !== expected.outcome)) throw new Error('Dispatch or verdict does not match the pinned attempt');
  if (!await Bun.file(expected.round).exists() || !await Bun.file(expected.dispatch).exists()) throw new Error('Write the round record and original dispatch before submission');
  if (lstatSync(expected.outcome, { throwIfNoEntry: false })) throw new Error('An original outcome already exists; reconcile it instead of resubmitting');
  return expected;
}

// A workspace has one ticket orchestrator. Serialize its parallel launches through
// pane creation so a pending agent counts toward the limit before it starts.
const preparingReplacement = new Set<string>();
let workerLayout = Promise.resolve();
function reserveWorkerPane(role: string | undefined, cwd: string, beforeCreate: () => Promise<string[]>): Promise<string> {
  const reserve = workerLayout.then(async () => {
    const workspace = process.env.HERDR_WORKSPACE_ID;
    if (!workspace) throw new Error('Herdr caller workspace is required');
    const label = role === 'planning' ? 'Planning' : role === 'review' ? 'Review' : 'Implementation';
    const suffix = new RegExp(`^${label} ([2-9]|[1-9]\\d+)$`);
    const listed: { result: { tabs: { label: string; tab_id: string; pane_count: number }[] } } = JSON.parse(await herdr(['tab', 'list', '--workspace', workspace]));
    const tabs = listed.result.tabs.flatMap(tab => {
      const number = tab.label === label ? 1 : Number(suffix.exec(tab.label)?.[1]);
      return number ? [{ ...tab, number }] : [];
    }).sort((a, b) => a.number - b.number);
    const available = tabs.find(tab => tab.pane_count > 0 && tab.pane_count < 4);
    if (!available) {
      const next = (tabs.at(-1)?.number ?? 0) + 1;
      const env = await beforeCreate();
      const created: { result: { root_pane: { pane_id: string } } } = JSON.parse(await herdr([
        'tab', 'create', '--workspace', workspace, '--label', next === 1 ? label : `${label} ${next}`, '--cwd', cwd, ...env, '--no-focus',
      ]));
      return created.result.root_pane.pane_id;
    }
    const listedPanes: { result: { panes: { tab_id: string; pane_id: string }[] } } = JSON.parse(await herdr(['pane', 'list', '--workspace', workspace]));
    const first = listedPanes.result.panes.find(pane => pane.tab_id === available.tab_id);
    if (!first) throw new Error('Worker tab no longer has its expected panes');
    const { result: { layout } }: { result: { layout: { panes: { pane_id: string; rect: { x: number; y: number } }[] } } } = JSON.parse(await herdr(['pane', 'layout', '--pane', first.pane_id]));
    if (layout.panes.length !== available.pane_count) throw new Error('Worker tab layout changed before reservation');
    const panes = layout.panes.sort((a, b) => a.rect.x - b.rect.x || a.rect.y - b.rect.y);
    const target = (panes.length === 3 ? panes.at(-1)! : panes[0]).pane_id;
    const env = await beforeCreate();
    const split: { result: { pane: { pane_id: string } } } = JSON.parse(await herdr([
      'pane', 'split', target, '--direction', panes.length === 1 ? 'right' : 'down', '--cwd', cwd, ...env, '--no-focus',
    ]));
    return split.result.pane.pane_id;
  });
  workerLayout = reserve.then(() => {}, () => {});
  return reserve;
}

const reviewMode = /^(contextual|fresh|independent)$/;
const assignmentFields = ['assignment_id', 'gate', 'round', 'assignment_role', 'attempt', 'review_mode', 'review_pair_id', 'workflow_version', 'workflow_mode'] as const;
const reviewPath = /^\/[^\x00-\x1f\x7f]+$/;

function assignmentEnv(params: Partial<Record<typeof assignmentFields[number], string>>, component: string): string[] {
  return [
    `SOFTWARE_FACTORY_COMPONENT=${component}`,
    `SOFTWARE_FACTORY_PARENT_BUILD=${process.env.SOFTWARE_FACTORY_BUILD ?? ''}`,
    `SOFTWARE_FACTORY_PARENT_SOURCE_REVISION=${process.env.SOFTWARE_FACTORY_SOURCE_REVISION ?? ''}`,
    ...assignmentFields.flatMap(key => params[key] ? [`SOFTWARE_FACTORY_${key.toUpperCase()}=${params[key]}`] : []),
  ];
}

async function observeLaunch<T>(fields: Record<string, string | number>, launch: (prompting: () => void) => Promise<T>): Promise<T> {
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

export default function (pi: ExtensionAPI) {
  const startupModel = process.env.SOFTWARE_FACTORY_STARTUP_MODEL;
  if (startupModel) {
    pi.on('session_start', (_event, ctx) => {
      const actual = ctx.model && `${ctx.model.provider}/${ctx.model.id}`;
      if (actual !== startupModel) {
        process.stderr.write(`software-factory-omp: required model ${startupModel}, OMP selected ${actual ?? 'none'}\n`);
        process.exit(1);
      }
      if (ctx.agent.kind !== 'main') return;
      if (component === 'factory_orchestrator') {
        const session = ctx.sessionManager.getSessionFile();
        if (session) process.env.SOFTWARE_FACTORY_OWNER_SESSION = session;
      }
      const required = component === 'ticket_orchestrator' ? ['herdr_spawn', 'herdr_review_continue', 'factory_telemetry']
        : component === 'factory_orchestrator' ? ['herdr_ticket_spawn', 'factory_telemetry']
        : !dispatch ? []
        : assignment.assignment_role === 'reviewer'
          ? ['factory_assignment_context', 'factory_review_source', 'factory_submit_verdict']
          : ['factory_assignment_context', 'factory_capture_evidence', 'factory_submit_outcome', 'factory_report_blocker'];
      const active = pi.getActiveTools();
      const missing = required.filter(name => !active.includes(name));
      if (missing.length) {
        process.stderr.write(`software-factory-omp: missing native tools for ${component}: ${missing.join(', ')}\n`);
        process.exit(1);
      }
    });
  }
  const traceparent = process.env.SOFTWARE_FACTORY_TRACEPARENT;
  let installed = false;
  let workerSpan: Span | undefined;
  const component = process.env.SOFTWARE_FACTORY_COMPONENT ?? (traceparent ? 'worker' : 'factory_orchestrator');
  installWriteGuard(pi, component);
  installContinuity(pi, factory, component);
  const channel = process.env.SOFTWARE_FACTORY_CUSTOMER_CHANNEL;
  if (component === 'factory_orchestrator' && (channel === 'message' || channel === 'message-reset')) {
    pi.on('tool_call', async (event, ctx) => {
      if (event.toolName !== 'ask') return;
      if (channel === 'message-reset') {
        const html = event.input.html;
        const request = typeof html === 'string' && /^<form><p>Retry request ([a-f0-9]{64})<\/p><p>([\w-]+) \//.exec(html);
        if (request) {
          const data = await ticketCommand(ctx.cwd, 'retry', 'reset-form', request[2], '--request', request[1])
            .catch(() => undefined);
          if (data?.form === html) return;
        }
      }
      return { block: true, reason: 'Message-only customer. Ask in your final reply and wait for their response.' };
    });
  }
  const dispatch = process.env.SOFTWARE_FACTORY_DISPATCH;
  let activeDispatch: () => string | undefined = () => dispatch;
  const assignment = Object.fromEntries(assignmentFields.flatMap(key => {
    const value = process.env[`SOFTWARE_FACTORY_${key.toUpperCase()}`];
    return value ? [[key, key === 'round' || key === 'attempt' ? Number(value) : value]] : [];
  }));
  const audit = traceparent && component === 'worker' && typeof assignment.review_mode === 'string'
    ? installAccessAudit(pi) : undefined;
  if (traceparent) {
    const workerName = process.env.SOFTWARE_FACTORY_WORKER_NAME;
    if (!workerName || !/^[a-z][a-z0-9_-]{0,31}$/.test(workerName)) throw new Error('Invalid software factory worker name');
    const parent = propagator.extract(ROOT_CONTEXT, { traceparent }, getter);
    const remote = trace.getSpanContext(parent);
    if (!remote || !isSpanContextValid(remote)) throw new Error('Invalid software factory trace parent');
    let fallback = ROOT_CONTEXT;
    const setParent = (span: Span) => {
      fallback = trace.setSpan(parent, span);
      if (installed) return;
      // ponytail: process-wide fallback until OMP exposes remote root contexts.
      class RemoteParentManager extends AsyncLocalStorageContextManager {
        active() {
          const active = super.active();
          return trace.getSpanContext(active) ? active : fallback;
        }
      }
      context.disable();
      if (!context.setGlobalContextManager(new RemoteParentManager().enable())) throw new Error('Could not install worker trace context');
      installed = true;
    };
    const startSpan = (fields: Record<string, string | number>) =>
      trace.getTracer('@software-factory/worker').startSpan(component === 'worker' ? 'factory.assignment' : 'factory.ticket', {
        attributes: { 'gen_ai.agent.name': workerName, 'software_factory.worker.name': workerName, ...(process.env.SOFTWARE_FACTORY_TICKET_ID ? { 'software_factory.ticket.id': process.env.SOFTWARE_FACTORY_TICKET_ID } : {}), ...Object.fromEntries(Object.entries(fields).map(([key, value]) => [`software_factory.${key}`, value])) },
      }, parent);
    const startRecord = process.env.SOFTWARE_FACTORY_REVIEW_START;
    if (startRecord) {
      activeDispatch = installReviewWorker(pi, startRecord, (fields, manifest, manifestDigest) => {
        const span = startSpan(fields);
        setParent(span);
        context.with(fallback, () => audit?.(fields, manifest, manifestDigest));
        return settled => {
          for (const [key, value] of Object.entries(settled ?? {})) span.setAttribute(`software_factory.${key}`, value);
          if (settled?.dispatch_turn_id) span.setAttribute('software_factory.assignment_settled', true);
          audit?.();
          fallback = ROOT_CONTEXT;
          span.end();
        };
      });
    } else {
      pi.on('before_agent_start', () => {
        if (installed) return;
        workerSpan = startSpan(assignment);
        setParent(workerSpan);
        context.with(fallback, () => audit?.({ ...assignment, session_start_mode: 'new' },
          process.env.SOFTWARE_FACTORY_AUDIT_MANIFEST, process.env.SOFTWARE_FACTORY_AUDIT_SHA256));
      });
      if (component === 'worker' && assignment.assignment_role === 'reviewer') {
        pi.on('agent_end', event => {
          if (!workerSpan || event.willContinue || event.awaitingAsyncWork) return;
          workerSpan.setAttribute('software_factory.assignment_settled', true);
          audit?.();
          fallback = parent;
          workerSpan.end();
          workerSpan = undefined;
        });
      }
      pi.on('session_shutdown', () => { workerSpan?.end(); });
    }
  }

  installExecutionGuard(pi, factory, component, activeDispatch);

  if (component === 'factory_orchestrator') {
    pi.registerTool({
      name: 'factory_bind_delivery',
      label: 'Bind standalone delivery run',
      description: 'Activate this standalone orchestrator’s pinned layout.json before worker dispatch or ticket telemetry.',
      parameters: pi.zod.object({ record: pi.zod.string().regex(reviewPath) }),
      async execute(_toolCallId, params, _signal, _update, ctx) {
        const delivery = await layout<LayoutNavigation>('open', params.record, '--worktree', ctx.cwd);
        const record = process.env.SOFTWARE_FACTORY_DELIVERY_RECORD;
        const ticket = process.env.SOFTWARE_FACTORY_TICKET_ID;
        if (delivery.factory_run !== null || delivery.run !== process.env.SOFTWARE_FACTORY_RUN_ID ||
            (record && record !== delivery.record) || (ticket && ticket !== delivery.ticket)) {
          throw new Error('Standalone delivery must match this run, worktree and any existing binding');
        }
        process.env.SOFTWARE_FACTORY_DELIVERY_RECORD = delivery.record;
        process.env.SOFTWARE_FACTORY_TICKET_ID = delivery.ticket;
        return { content: [{ type: 'text', text: JSON.stringify(delivery) }] };
      },
    });
  }
  if (component !== 'worker') {
    pi.registerTool({
      name: 'factory_telemetry',
      label: 'Record factory workflow telemetry',
      description: 'Emit a review_pair, handoff, finding or adjudication record from validated workflow evidence. Use only the documented identifiers and enums, not payload text or paths.',
      parameters: pi.zod.object({ kind: pi.zod.string().regex(/^(review_pair|handoff|finding|adjudication)$/), record: pi.zod.string() }),
      async execute(_toolCallId, params) {
        const run = process.env.SOFTWARE_FACTORY_RUN_ID;
        const ticket = process.env.SOFTWARE_FACTORY_TICKET_ID;
        if (!run || !ticket) throw new Error('Factory run and ticket are required');
        return { content: [{ type: 'text', text: emitWorkflowRecord(params.kind, params.record, run, ticket) }] };
      },
    });
    pi.registerTool({
      name: 'herdr_review_continue',
      label: 'Continue verified contextual reviewer',
      description: 'Continue contextual Reviewer A using only the new dispatch path. The factory verifies the settled predecessor and live session. Never repeat an ambiguous submission.',
      parameters: pi.zod.object({ dispatch: pi.zod.string().regex(reviewPath) }),
      async execute(_toolCallId, { dispatch }, _signal, _update, ctx) {
        parentTrace();
        const record = process.env.SOFTWARE_FACTORY_DELIVERY_RECORD;
        if (!record) throw new Error('A verified delivery pin is required');
        const inspected = await inspectDispatch(ctx.cwd, dispatch);
        if (inspected.model) throw new Error('An upgrade requires a new worker with the reserved model');
        if (inspected.record !== record || inspected.dispatch !== dispatch ||
            inspected.run !== process.env.SOFTWARE_FACTORY_RUN_ID || inspected.ticket !== process.env.SOFTWARE_FACTORY_TICKET_ID ||
            inspected.assignment_role !== 'reviewer' || inspected.review_mode !== 'contextual') {
          throw new Error('Expected a contextual review dispatch for this delivery pin');
        }
        const { name, assignment_id, attempt, gate, round, review_scope, review_binding_id, verdict } = inspected;
        const expected = await checkRoundDispatch(ctx.cwd, { ...inspected, dispatch });
        if (expected.round !== inspected.round_record) throw new Error('Unexpected contextual round');
        let host: Parameters<typeof recordLaunchHost>[3];
        const result = await continueReview(ctx.cwd, { name, assignment_id, attempt, gate, round, review_scope,
          review_binding_id, dispatch, verdict, ...reviewPacket(inspected, {}) },
          async pane => {
            const agent = JSON.parse(await herdr(['agent', 'get', pane])).result.agent;
            host = agent;
            return agent;
          },
          async (assignment, pane) => observeLaunch(reviewAttributes(assignment), async prompting => {
            const execution = reservedExecution(dispatch);
            recordLaunchHost(dispatch, pane, process.env.HERDR_WORKSPACE_ID!, host);
            await executionCommand(factory, ctx.cwd, 'activate', execution);
            prompting();
            try { await herdr(['agent', 'prompt', agentName(name, pane), reviewPrompt(assignment)]); }
            catch (error) { throw new Error(`Contextual reviewer ${name}: ${detail(error)}; inspect before retrying`); }
          }), () => inspectDispatch(ctx.cwd, dispatch, inspected.sha256));
        return { content: [{ type: 'text', text: JSON.stringify(result) }] };
      },
    });
  }

  if (component === 'worker') {
    if (dispatch && traceparent) {
      const submitted = assignment.review_mode === 'contextual' ? undefined : installRetirement(pi, dispatch);
      installWorkerTools(pi, factory, assignment.assignment_role, activeDispatch, submitted, audit?.readSource);
    }
    return;
  }

  pi.registerTool({
    name: 'herdr_spawn',
    label: 'Start traced Herdr worker',
    description: 'Start a traced worker for an attempt in the pinned ticket delivery worktree. Role selects the planning, implementation (default), or review tab.',
    parameters: pi.zod.object({
      name: pi.zod.string().regex(/^[a-z][a-z0-9_-]{0,31}$/),
      dispatch: pi.zod.string().min(1),
      round_record: pi.zod.string().regex(reviewPath).optional(),
      model: pi.zod.string().regex(modelId).optional(),
      role: pi.zod.string().regex(/^(planning|implementation|review)$/).optional(),
      assignment_id: pi.zod.string().regex(id).optional(),
      gate: pi.zod.string().regex(id).optional(),
      round: pi.zod.string().regex(ordinal).optional(),
      assignment_role: pi.zod.string().regex(/^(author|reviewer|fixer|planner|verifier)$/).optional(),
      attempt: pi.zod.string().regex(ordinal).optional(),
      review_mode: pi.zod.string().regex(reviewMode).optional(),
      review_pair_id: pi.zod.string().regex(digest).optional(),
      audit_manifest: pi.zod.string().optional(),
      review_scope: pi.zod.string().regex(id).optional(),
      review_binding_id: pi.zod.string().regex(digest).optional(),
      round_scope: pi.zod.string().regex(/^(plan|slice-[0-9]{2,6})$/).optional(),
      verdict: pi.zod.string().regex(reviewPath).optional(),
      restart_from: pi.zod.string().regex(reviewPath).optional(),
      restart_approval: pi.zod.string().regex(reviewPath).optional(),
      preceding_verdict_digest: pi.zod.string().regex(digest).optional(),
      workflow_mode: pi.zod.string().regex(/^(light|full)$/).optional(),
      workflow_version: pi.zod.string().regex(id).optional(),
    }),
    async execute(_toolCallId, params, _signal, _update, ctx) {
      if (await hasStructuredPrefix(params.dispatch) && !params.round_record) throw new Error('Structured dispatch requires round_record and verified inspection');
      let dispatchDigest: string | undefined;
      let auditDigest: string | undefined;
      if (params.round_record) {
        const inspected = await inspectDispatch(ctx.cwd, params.dispatch);
        dispatchDigest = inspected.sha256;
        if (inspected.round_record !== params.round_record || inspected.record !== process.env.SOFTWARE_FACTORY_DELIVERY_RECORD ||
            inspected.run !== process.env.SOFTWARE_FACTORY_RUN_ID || inspected.ticket !== process.env.SOFTWARE_FACTORY_TICKET_ID) {
          throw new Error('Structured dispatch does not match the active round, run and delivery pin');
        }
        const keys = ['name', 'dispatch', 'role', 'assignment_id', 'gate', 'round', 'assignment_role', 'attempt',
          'review_mode', 'review_binding_id', 'review_scope', 'round_scope', 'verdict', 'workflow_mode', 'workflow_version'] as const;
        for (const key of keys) {
          if (params[key] !== undefined && params[key] !== inspected[key]) throw new Error(`Structured dispatch conflicts with ${key}`);
        }
        await checkModel(params.model, inspected.gate === 'architecture' ? 'architecture' : 'worker', inspected.model);
        params.model = inspected.model;
        if (!/^[a-z][a-z0-9_-]{0,31}$/.test(inspected.name)) throw new Error('Structured dispatch writer is not a valid worker name');
        if (inspected.assignment_role === 'reviewer') {
          params = { ...params, ...reviewPacket(inspected, params) };
          auditDigest = inspected.audit_sha256;
        }
        params = { ...params, ...Object.fromEntries(keys.filter(key => inspected[key] !== undefined).map(key => [key, inspected[key]])) };
      }
      const fields = Object.fromEntries(assignmentFields.flatMap(key => params[key] ? [[key, key === 'round' || key === 'attempt' ? Number(params[key]) : params[key]]] : []));
      const traceparent = parentTrace();
      const expected = await checkRoundDispatch(ctx.cwd, params);
      if (await hasStructuredPrefix(expected.round) && !params.round_record) {
        throw new Error('Structured round requires round_record and verified dispatch inspection');
      }
      const ticket = process.env.SOFTWARE_FACTORY_TICKET_ID;
      if (ticket) fields['ticket.id'] = ticket;
      const managed = params.review_mode === 'contextual';
      if (managed && (params.assignment_role !== 'reviewer' || params.role !== 'review' || !params.review_scope || !params.verdict ||
          !params.review_pair_id || !params.review_binding_id)) throw new Error('Reviewer A requires a managed startup with scope, pair, binding and verdict');
      if (!managed && (params.review_scope || params.verdict || params.restart_from || params.restart_approval || params.preceding_verdict_digest)) {
        throw new Error('Only a contextual reviewer can start or replace a review series');
      }
      let review: Reservation | undefined;
      let execution: Execution | undefined;
      const session = randomUUID();
      return observeLaunch(fields, async prompting => {
        const command = `exec ${quote(wrapper)}${modelArg(params.model)} ${quote(`--session-id=${session}`)}`;
        const state = process.env.XDG_STATE_HOME || `${process.env.HOME}/.local/state`;
        const env = ['--env', `XDG_STATE_HOME=${state}`, '--env', `SOFTWARE_FACTORY_RUN_ID=${process.env.SOFTWARE_FACTORY_RUN_ID}`, '--env', `SOFTWARE_FACTORY_TRACEPARENT=${traceparent}`, '--env', `SOFTWARE_FACTORY_WORKER_NAME=${params.name}`];
        if (process.env.SOFTWARE_FACTORY_TICKET_ID) env.push('--env', `SOFTWARE_FACTORY_TICKET_ID=${process.env.SOFTWARE_FACTORY_TICKET_ID}`);
        for (const value of assignmentEnv(params, 'worker')) env.push('--env', value);
        if (dispatchDigest) env.push('--env', `SOFTWARE_FACTORY_DISPATCH=${params.dispatch}`);
        const feedback = process.env.SOFTWARE_FACTORY_FEEDBACK_ROOT;
        if (feedback) env.push('--env', `SOFTWARE_FACTORY_FEEDBACK_ROOT=${feedback}`);
        if (params.audit_manifest) env.push('--env', `SOFTWARE_FACTORY_AUDIT_MANIFEST=${params.audit_manifest}`);
        if (auditDigest) env.push('--env', `SOFTWARE_FACTORY_AUDIT_SHA256=${auditDigest}`);
        const pane = await reserveWorkerPane(params.role, ctx.cwd, async () => {
          const claim = async () => {
            if (dispatchDigest) {
              await inspectDispatch(ctx.cwd, params.dispatch, dispatchDigest);
              execution = reservedExecution(params.dispatch);
              for (const [key, value] of Object.entries(execution.env)) env.push('--env', `${key}=${value}`);
            } else reserveAttempt(expected, params.name, params.assignment_id);
          };
          if (managed) {
            review = await prepareReview(ctx.cwd, params as ReviewParams, reviewPaneLost, claim);
            Object.assign(fields, reviewAttributes(review.assignment));
          } else await claim();
          if (review) env.push('--env', `SOFTWARE_FACTORY_REVIEW_START=${review.path}`, '--env', `SOFTWARE_FACTORY_REVIEW_SESSION=${session}`);
          return env;
        });
        const target = { name: params.name, pane, session, workspace: process.env.HERDR_WORKSPACE_ID! };
        let promptAttempted = false;
        let closeOnFailure = !execution;
        try {
          const started = await startAgent(pane, params.name, command);
          const agent = review ? JSON.parse(await herdr(['agent', 'get', pane])).result.agent : started;
          if (execution) recordLaunchHost(params.dispatch, pane, target.workspace, agent, session);
          if (review) {
            // The host is identified, but its review guard may never have acknowledged startup.
            closeOnFailure = true;
            verifyReviewHost(review, target, agent);
            closeOnFailure = false;
          }
          if (execution) await executionCommand(factory, ctx.cwd, 'activate', execution);
          promptAttempted = true;
          prompting();
          const message = review ? reviewPrompt(review.assignment) :
            dispatchDigest ? workerPrompt(params.dispatch, params.assignment_role === 'reviewer') : prompt(params.dispatch);
          await herdr(['agent', 'prompt', agentName(params.name, pane), message]);
          return { content: [{ type: 'text', text: JSON.stringify({ name: params.name, pane,
            ...(params.review_pair_id ? { review_pair_id: params.review_pair_id } : {}),
            ...(review ? { host_session_id: session, review_series_id: review.assignment.series, review_reservation: review.path } : {}) }) }] };
        } catch (error) {
          if (!promptAttempted && closeOnFailure) {
            try {
              await herdr(['pane', 'close', pane]);
              if (review) recordReviewNotSubmitted(review, target);
            } catch { /* Without confirmed closure keep writer availability unknown. */ }
          }
          throw new Error(`Worker ${params.name} in pane ${pane}: ${detail(error)}${promptAttempted || execution ? '; inspect before retrying' : ''}`);
        }
      });
    },
  });

  pi.registerTool({
    name: 'herdr_ticket_spawn',
    label: 'Start traced ticket orchestrator',
    description: 'Pin a round-first delivery worktree before launching. A replacement requires the original worktree, its workspace and pane, and a new attempt.',
    parameters: pi.zod.object({
      name: pi.zod.string().regex(/^[a-z][a-z0-9_-]{0,31}$/).optional(),
      ticket: pi.zod.string().min(1),
      repository: pi.zod.string().min(1).optional(),
      branch: pi.zod.string().min(1).optional(),
      base: pi.zod.string().min(1).optional(),
      dispatch: pi.zod.string().regex(reviewPath).optional(),
      factory_run: pi.zod.string().regex(reviewPath),
      model: pi.zod.string().regex(modelId).optional(),
      workspace: pi.zod.string().min(1).optional(),
      pane: pi.zod.string().min(1).optional(),
      worktree: pi.zod.string().min(1).optional(),
      attempt: pi.zod.string().regex(ordinal).optional(),
      workflow_mode: pi.zod.string().regex(/^(light|full)$/).optional(),
      workflow_version: pi.zod.string().regex(id).optional(),
    }),
    async execute(_toolCallId, request, _signal, _update, ctx) {
      const identifiers = [request.workspace, request.pane, request.worktree];
      if (identifiers.some(value => value !== undefined) && identifiers.some(value => !value)) throw new Error('Retry requires workspace, pane and worktree together');
      const attempt = request.attempt ?? '1';
      if (attempt === '1') await checkModel(request.model, 'ticketOrchestrator');
      return observeLaunch({ 'ticket.id': request.ticket, attempt: Number(attempt) }, async prompting => {
        const traceparent = parentTrace();
        const run = process.env.SOFTWARE_FACTORY_RUN_ID!;
        const inspection = ['assignment', 'inspect-ticket', request.factory_run, run, request.ticket, '--attempt', attempt, '--launch'];
        const original = await ticketCommand(ctx.cwd, ...inspection);
        const required = (key: string) => {
          const value = original[key];
          if (typeof value !== 'string' || !value) throw new Error(`Missing ticket ${key}`);
          return value;
        };
        const pinned = { name: required('orchestrator'), repository: required('repository'), branch: required('branch'),
          base: required('base'), dispatch: required('dispatch') };
        for (const field of Object.keys(pinned) as (keyof typeof pinned)[]) {
          if (request[field] !== undefined && request[field] !== pinned[field]) throw new Error(`Conflicting ticket ${field}`);
        }
        const params = { ...request, ...pinned, attempt };
        const dispatchDigest = required('sha256');
        const reservation = ['assignment', 'reserve-ticket', request.factory_run, run, request.ticket,
          '--attempt', attempt, '--digest', dispatchDigest];
        const ticketAssignment = required('assignment');
        if (!id.test(ticketAssignment) || !/^[a-z][a-z0-9_-]{0,31}$/.test(params.name)) throw new Error('Invalid ticket assignment');
        const planned = { dispatch: params.dispatch, record: required('record'), outcome: required('outcome'), feedback: required('feedback') };
        if (lstatSync(planned.outcome, { throwIfNoEntry: false })) throw new Error('Ticket already has an outcome');
        if (params.worktree ? attempt === '1' : attempt !== '1' || lstatSync(planned.record, { throwIfNoEntry: false })) {
          throw new Error('Ticket delivery is already assigned or is a retry; inspect the recorded attempt and worktree before launching');
        }
        let navigation: LayoutNavigation | undefined;
        const model = modelArg(params.model);
        const state = process.env.XDG_STATE_HOME || `${process.env.HOME}/.local/state`;
        const env = [
          `XDG_STATE_HOME=${state}`,
          `SOFTWARE_FACTORY_RUN_ID=${process.env.SOFTWARE_FACTORY_RUN_ID}`,
          `SOFTWARE_FACTORY_TRACEPARENT=${traceparent}`,
          `SOFTWARE_FACTORY_WORKER_NAME=${params.name}`,
          `SOFTWARE_FACTORY_TICKET_ID=${params.ticket}`,
          ...assignmentEnv(params, 'ticket_orchestrator'),
        ];
        let workspace: string;
        let pane: string;
        let worktree: string;
        if (params.workspace && params.pane && params.worktree) {
          workspace = params.workspace;
          worktree = params.worktree;
          const workspaceInfo: { result: { workspace: { workspace_id: string, worktree: { checkout_path: string, is_linked_worktree: boolean } | null } } } = JSON.parse(await herdr(['workspace', 'get', workspace]));
          const paneInfo: { result: { pane: { pane_id: string, workspace_id: string } } } = JSON.parse(await herdr(['pane', 'get', params.pane]));
          if (workspaceInfo.result.workspace.workspace_id !== workspace || !workspaceInfo.result.workspace.worktree?.is_linked_worktree || workspaceInfo.result.workspace.worktree.checkout_path !== worktree || paneInfo.result.pane.pane_id !== params.pane || paneInfo.result.pane.workspace_id !== workspace) {
            throw new Error('Retry workspace, pane and worktree do not match Herdr metadata');
          }
          navigation = await layout<LayoutNavigation>('open', planned.record, '--worktree', worktree);
          if (navigation.run !== run || navigation.ticket !== params.ticket) throw new Error('Pinned delivery identity does not match the ticket');
          // A shell is not a launch. Serialize preparation without claiming or transferring the ticket.
          if (preparingReplacement.has(planned.dispatch)) throw new Error('Ticket split already reserved; inspect before retrying');
          preparingReplacement.add(planned.dispatch);
          try {
            if (lstatSync(`${planned.dispatch}.launch.json`, { throwIfNoEntry: false })) throw new Error('Ticket already reserved');
            const splitArgs = ['pane', 'split', '--pane', params.pane, '--direction', 'right', '--cwd', worktree];
            for (const value of env) splitArgs.push('--env', value);
            const split = JSON.parse(await herdr([...splitArgs, '--no-focus'])).result.pane;
            pane = split.pane_id;
            if (!pane || split.workspace_id !== workspace || pane === params.pane) throw new Error('Unexpected split pane');
            const checked = await ticketCommand(ctx.cwd, ...inspection, '--worktree', worktree);
            if (checked.sha256 !== dispatchDigest) throw new Error('Ticket dispatch changed during split');
            if (lstatSync(navigation.ticket_run, { throwIfNoEntry: false })) {
              await ticketCommand(worktree, 'run', 'handover', planned.record, '--attempt', attempt,
                '--owner', params.name, '--dispatch-sha256', dispatchDigest, '--reserve');
            } else {
              await ticketCommand(ctx.cwd, ...reservation, '--worktree', worktree);
            }
          } catch (error) {
            throw new Error(`Could not prepare replacement in workspace ${workspace}: ${detail(error)}; inspect before retrying`);
          } finally {
            preparingReplacement.delete(planned.dispatch);
          }
        } else {
          await ticketCommand(ctx.cwd, ...reservation);
          const created: { result: { workspace: { workspace_id: string }, root_pane: { pane_id: string }, worktree: { path: string } } } = JSON.parse(await herdr(['worktree', 'create', '--cwd', params.repository, '--branch', params.branch, '--base', params.base, '--label', params.name, '--no-focus']));
          workspace = created.result.workspace.workspace_id;
          pane = created.result.root_pane.pane_id;
          worktree = created.result.worktree.path;
        }
        let promptAttempted = false;
        try {
          if (!navigation) {
            const checked = await ticketCommand(ctx.cwd, ...inspection, '--worktree', worktree);
            if (checked.sha256 !== dispatchDigest) throw new Error('Ticket dispatch changed during launch');
            navigation = await layout<LayoutNavigation>('pin', run, params.ticket, worktree, '--factory-run', params.factory_run);
          }
          const delivery = await ticketCommand(worktree, 'run', 'inspect', navigation.record, '--attempt', attempt);
          if (delivery.planning_root !== original.planning_root || delivery.factory_run !== params.factory_run ||
              delivery.record !== planned.record || delivery.worktree !== worktree) {
            throw new Error('Delivery checkout or planning association differs from the dispatch');
          }
          env.push(`SOFTWARE_FACTORY_DELIVERY_RECORD=${navigation.record}`, `SOFTWARE_FACTORY_FEEDBACK_ROOT=${planned.feedback}`);
          env.push(`SOFTWARE_FACTORY_ASSIGNMENT_ID=${ticketAssignment}`);
          const execution = reservedExecution(planned.dispatch);
          for (const [key, value] of Object.entries(execution.env)) env.push(`${key}=${value}`);
          const instructions = `Use the sdlc-herdr-orchestrator skill. Read its instructions at ${skill} and follow them for this session. ` +
            `Factory dispatch: use ${factory} with --root for the operation below. Open the existing pin with run inspect; ` +
            `if the brief is absent use run init RUN TICKET --record RECORD --owner ${params.name}. Never initialize or bind standalone. ` +
            `Startup checks this seat's active OMP tools. Worker context and publication tools are checked in each assigned worker at startup, not in your shell or tool list. ` +
            `Record preflight and proof judgments with run brief RECORD --body FILE, not direct edits. ` +
            `After Done use assignment submit-ticket RECORD --body FILE; for blockers use assignment block-ticket. Never write the outcome directly. ` +
            `Other planning writes only: authorized assigned ticket updates, question create and own assignment feedback file. ` +
            `Do not edit factory records or other tickets. Checkout access: ${JSON.stringify(delivery.access)}`;
          const session = randomUUID();
          const agent = await startAgent(pane, params.name, `exec env ${env.map(quote).join(' ')} ${quote(wrapper)}${model} ${quote(`--session-id=${session}`)} --append-system-prompt ${quote(instructions)}`);
          recordLaunchHost(planned.dispatch, pane, workspace, agent, session);
          await executionCommand(factory, worktree, 'activate', execution);
          promptAttempted = true;
          prompting();
          await herdr(['agent', 'prompt', agentName(params.name, pane), prompt(params.dispatch)]);
          return { content: [{ type: 'text', text: JSON.stringify({ name: params.name, ticket: params.ticket, workspace, pane, worktree, delivery }) }] };
        } catch (error) {
          throw new Error(`Ticket ${params.ticket} in workspace ${workspace}, pane ${pane}, worktree ${worktree}: ${detail(error)}${promptAttempted ? '; inspect before retrying' : '; workspace and worktree preserved'}`);
        }
      });
    },
  });
}
