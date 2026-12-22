// Launching a traced worker for an attempt in the pinned delivery: herdr_spawn, and herdr_review_continue for
// the contextual reviewer. Checks the dispatch against the CLI's inspection and reserves the attempt first.
import { factory as factoryCli, FACTORY } from './cli';
import { digest, emitWorkflowRecord, fingerprint, id, ordinal } from './records';
import { randomUUID } from 'node:crypto';
import { lstatSync, writeFileSync } from 'node:fs';
import { prepareReview, recordReviewNotSubmitted, reviewAttributes, reviewDecision, reviewPrompt, verifyReviewHost } from './continuation';
import type { Reservation, ReviewParams } from './continuation';
import { workerPrompt } from './retirement';
import { recordLaunchHost } from './continuity';
import { executionCommand, reservedExecution, type Execution } from './execution';
import type { Host, ToolContext } from './host';
import { closeUnsubmitted, idleHost, locate, nonDefault, ownHarness, promptAgent, promptLegacy, requireUnusedName, reserveWorkerPane,
  startAgent } from './runtime';
import { components, expectedReviewModes, laneFor, launchClaim, roles } from './vocabulary';
import { assignmentEnv, assignmentFields, checkModel, detail, harnessEnv, launchEnv, layout, modelArg, modelId, observeLaunch, prompt,
  quote, reviewPath, ticketCommand, wrapper } from './launch';
import { parentTrace } from './tracing';

const factory = FACTORY;

type DispatchPaths = { dispatch: string; outcome: string };

async function hasStructuredPrefix(path: string): Promise<boolean> {
  return (await Bun.file(path).slice(0, 3).text()) === '---';
}

async function inspectDispatch(cwd: string, dispatch: string, reserveDigest?: string, reviewToken?: string): Promise<Record<string, string>> {
  const args = reserveDigest ? ['reserve', dispatch, '--digest', reserveDigest] : ['inspect', dispatch];
  if (reviewToken) args.push('--review-token', reviewToken);
  const signal = AbortSignal.timeout(60_000);
  const { stdout, stderr, code } = await factoryCli(cwd, ['dispatch', ...args],
    { env: reserveDigest ? launchEnv() : { ...process.env }, signal });
  if (signal.aborted) throw new Error(`Dispatch ${args[0]} timed out after 60s. ${reserveDigest
    ? 'Reservation uncertain; reconcile the launch claim before retrying.' : 'Inspection did not reserve this attempt.'}`);
  if (code !== 0) throw new Error(`Structured dispatch ${args[0]} failed: ${stderr.trim() || stdout.trim() || `exit ${code}`}`);
  const response = JSON.parse(stdout);
  if (!response.ok || !response.data || typeof response.data !== 'object') throw new Error('Invalid structured dispatch inspection result');
  if (reviewToken && response.data.review_decision?.token !== reviewToken) {
    throw new Error('Contextual reservation did not confirm the resolved reviewer; reconcile the claim before retrying');
  }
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
    expected_modes: expectedReviewModes(inspected.workflow_mode),
    review_policy_version: 'sdlc-v1' }), run, ticket);
  return { review_pair_id: pair, audit_manifest };
}

function reserveAttempt(paths: DispatchPaths, name: string, assignment?: string) {
  const claim = launchClaim(paths.dispatch);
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
  const role = laneFor(params.assignment_role, params.review_mode);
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

const reviewMode = /^(contextual|fresh|independent)$/;

// Registers herdr_review_continue, then herdr_spawn.
export function installWorkerSpawn(host: Host) {
  const z = host.zod;
  host.registerTool({
    name: 'herdr_review_continue',
    label: 'Start, continue or replace contextual reviewer',
    description: 'Provide only the new contextual Reviewer A dispatch. The factory resolves the reviewer, checks authority and launches the permitted action. Never repeat an ambiguous submission.',
    parameters: z.object({ dispatch: z.string().regex(reviewPath) }).strict(),
    async execute({ dispatch }, ctx) {
      if (!process.env.SOFTWARE_FACTORY_DELIVERY_RECORD) throw new Error('A verified delivery pin is required');
      const inspected = await inspectDispatch(ctx.cwd, dispatch);
      if (inspected.assignment_role !== roles.reviewer || inspected.review_mode !== 'contextual') {
        throw new Error('Expected a contextual review dispatch for this delivery pin');
      }
      return launchWorker({ dispatch, name: inspected.name, round_record: inspected.round_record }, ctx, inspected);
    },
  });

  const workerParameters = z.object({
    name: z.string().regex(/^[a-z][a-z0-9_-]{0,31}$/).optional(),
    dispatch: z.string().min(1),
    round_record: z.string().regex(reviewPath).optional(),
    model: z.string().regex(modelId).optional(),
    role: z.string().regex(/^(planning|implementation|review)$/).optional(),
    assignment_id: z.string().regex(id).optional(),
    gate: z.string().regex(id).optional(),
    round: z.string().regex(ordinal).optional(),
    assignment_role: z.string().regex(/^(author|reviewer|fixer|planner|verifier)$/).optional(),
    attempt: z.string().regex(ordinal).optional(),
    review_mode: z.string().regex(reviewMode).optional(),
    review_pair_id: z.string().regex(digest).optional(),
    audit_manifest: z.string().optional(),
    review_binding_id: z.string().regex(digest).optional(),
    round_scope: z.string().regex(/^(plan|slice-[0-9]{2,6})$/).optional(),
    workflow_mode: z.string().regex(/^(light|full)$/).optional(),
    workflow_version: z.string().regex(id).optional(),
  }).strict();

  async function launchWorker(params: typeof workerParameters._output & { review_scope?: string; verdict?: string },
    ctx: ToolContext, contextual?: Record<string, string>) {
    const { dispatch } = params;
    if (!params.round_record && await hasStructuredPrefix(dispatch)) throw new Error('Structured dispatch requires round_record and verified inspection');
    let dispatchDigest: string | undefined;
    let auditDigest: string | undefined;
    // The lane's harness, as the CLI resolved it for the dispatch's seat (ADR-030).
    let harness: string | undefined;
    if (params.round_record) {
      const inspected = contextual ?? await inspectDispatch(ctx.cwd, dispatch);
      dispatchDigest = inspected.sha256;
      harness = inspected.harness;
      if (inspected.round_record !== params.round_record || inspected.record !== process.env.SOFTWARE_FACTORY_DELIVERY_RECORD ||
          inspected.run !== process.env.SOFTWARE_FACTORY_RUN_ID || inspected.ticket !== process.env.SOFTWARE_FACTORY_TICKET_ID) {
        throw new Error('Structured dispatch does not match the active round, run and delivery pin');
      }
      if (!contextual && inspected.review_mode === 'contextual') {
        throw new Error('For contextual Reviewer A use herdr_review_continue with only the structured dispatch');
      }
      const keys = ['name', 'dispatch', 'role', 'assignment_id', 'gate', 'round', 'assignment_role', 'attempt',
        'review_mode', 'review_binding_id', 'review_scope', 'round_scope', 'verdict', 'workflow_mode', 'workflow_version'] as const;
      for (const key of keys) {
        if (params[key] !== undefined && params[key] !== inspected[key]) throw new Error(`Structured dispatch conflicts with ${key}`);
      }
      await checkModel(params.model, inspected.seat, inspected.model);
      params.model = inspected.model;
      if (!/^[a-z][a-z0-9_-]{0,31}$/.test(inspected.name)) throw new Error('Structured dispatch writer is not a valid worker name');
      if (inspected.assignment_role === roles.reviewer) {
        params = { ...params, ...reviewPacket(inspected, params) };
        auditDigest = inspected.audit_sha256;
      }
      params = { ...params, ...Object.fromEntries(keys.filter(key => inspected[key] !== undefined).map(key => [key, inspected[key]])) };
    } else {
      // The review mode chooses a reviewer's seat and harness: no other role may name one (ADR-034).
      const reviewer = (params.assignment_role ?? (params.role === 'review' ? roles.reviewer : undefined)) === roles.reviewer;
      if (params.review_mode !== undefined && !reviewer) {
        throw new Error('Only a reviewer assignment names a review mode');
      }
    }
    // A structured dispatch records the session's name, from the factory (ADR-044); only an unstructured one takes the
    // caller's.
    const name = params.name;
    if (!name) throw new Error('Name the session of an unstructured dispatch; a structured one runs under the name it records');
    if (!params.round_record && params.model !== undefined) {
      // An unstructured attempt has no retry reservation to verify: it runs its seat's configured model, checked
      // before the attempt is claimed (ADR-034).
      const lane = await ticketCommand(ctx.cwd, 'runtime', 'lane', components.worker, '--gate', params.gate ?? '',
        '--review-mode', params.review_mode ?? '');
      if (params.model !== lane.model) throw new Error('Model conflicts with factory routing. Omit model; the factory selects the configured seat or reserved upgrade.');
    }
    const traceparent = parentTrace();
    const expected = await checkRoundDispatch(ctx.cwd, params);
    if (!params.round_record && await hasStructuredPrefix(expected.round)) {
      throw new Error('Structured round requires round_record and verified dispatch inspection');
    }
    if (params.review_mode === 'contextual' && !contextual) {
      throw new Error('Contextual review requires a structured dispatch; use herdr_review_continue with the prepared dispatch');
    }
    if (contextual && (!dispatchDigest || params.role !== 'review' || !params.review_scope || !params.verdict ||
        !params.review_pair_id || !params.review_binding_id)) throw new Error('Incomplete contextual review dispatch');
    const decision = contextual ? reviewDecision(await ticketCommand(ctx.cwd, 'review', 'resolve', dispatch), name) : undefined;
    const fields = Object.fromEntries(assignmentFields.flatMap(key => params[key] ? [[key, key === 'round' || key === 'attempt' ? Number(params[key]) : params[key]]] : []));
    const ticket = process.env.SOFTWARE_FACTORY_TICKET_ID;
    if (ticket) fields['ticket.id'] = ticket;
    let execution: Execution | undefined;
    const claim = async () => {
      if (!dispatchDigest) return reserveAttempt(expected, name, params.assignment_id);
      await inspectDispatch(ctx.cwd, dispatch, dispatchDigest, decision?.token);
      execution = reservedExecution(dispatch);
    };
    return observeLaunch(fields, async prompting => {
      if (decision?.action === 'continue') {
        // A continued reviewer stays on the harness its host recorded, not the one the map names now.
        const { pane, session, session_file: path } = decision;
        const recorded = nonDefault(decision.harness);
        const retained = await prepareReview(ctx.cwd, params as ReviewParams, decision, claim);
        Object.assign(fields, reviewAttributes(retained.assignment));
        const host = await idleHost(ctx.cwd, pane, session, path, undefined, recorded);
        if (host.pane_id !== pane) throw new Error('Selected reviewer moved after reservation; reconcile the claim');
        recordLaunchHost(dispatch, pane, host.workspace_id, host, session, recorded);
        await executionCommand(factory, ctx.cwd, 'activate', execution!);
        prompting();
        try {
          await promptAgent(ctx.cwd, pane, session, reviewPrompt(retained.assignment), { pane, path }, recorded);
        } catch (error) {
          throw new Error(`Contextual reviewer ${name}: ${detail(error)}; inspect before retrying`);
        }
        return { content: [{ type: 'text', text: JSON.stringify({ name, pane, host_session_id: session,
          review_series_id: retained.assignment.series, review_pair_id: params.review_pair_id, review_reservation: retained.path }) }] };
      }
      await requireUnusedName(name);
      const session = randomUUID();
      const command = `exec ${quote(wrapper)}${modelArg(params.model)} ${quote(`--session-id=${session}`)}`;
      const state = process.env.XDG_STATE_HOME || `${process.env.HOME}/.local/state`;
      const env = ['--env', `XDG_STATE_HOME=${state}`, '--env', `SOFTWARE_FACTORY_RUN_ID=${process.env.SOFTWARE_FACTORY_RUN_ID}`, '--env', `SOFTWARE_FACTORY_TRACEPARENT=${traceparent}`, '--env', `SOFTWARE_FACTORY_WORKER_NAME=${name}`];
      if (ticket) env.push('--env', `SOFTWARE_FACTORY_TICKET_ID=${ticket}`);
      for (const value of assignmentEnv(params, components.worker)) env.push('--env', value);
      if (dispatchDigest) env.push('--env', `SOFTWARE_FACTORY_DISPATCH=${dispatch}`, '--env', harnessEnv(harness));
      const lane = nonDefault(harness);
      const feedback = process.env.SOFTWARE_FACTORY_FEEDBACK_ROOT;
      if (feedback) env.push('--env', `SOFTWARE_FACTORY_FEEDBACK_ROOT=${feedback}`);
      if (params.audit_manifest) env.push('--env', `SOFTWARE_FACTORY_AUDIT_MANIFEST=${params.audit_manifest}`);
      if (auditDigest) env.push('--env', `SOFTWARE_FACTORY_AUDIT_SHA256=${auditDigest}`);
      let workspace = process.env.HERDR_WORKSPACE_ID!;
      if (ctx.session && process.env.HERDR_PANE_ID) {
        const { agent } = await locate(ctx.cwd, process.env.HERDR_PANE_ID,
          ctx.session.id(), ctx.session.file(), undefined, ownHarness());
        if (!agent) throw new Error('Cannot uniquely resolve the launching coordinator in this checkout');
        workspace = agent.workspace_id;
      }
      let review: Reservation | undefined;
      const pane = await reserveWorkerPane(params.role, ctx.cwd, workspace, async () => {
        if (decision) {
          review = await prepareReview(ctx.cwd, params as ReviewParams, decision, claim);
          Object.assign(fields, reviewAttributes(review.assignment));
          env.push('--env', `SOFTWARE_FACTORY_REVIEW_START=${review.path}`, '--env', `SOFTWARE_FACTORY_REVIEW_SESSION=${session}`);
        } else await claim();
        if (execution) {
          for (const [key, value] of Object.entries(execution.env)) env.push('--env', `${key}=${value}`);
        }
        return env;
      });
      const target = { name, pane, session, workspace };
      let promptAttempted = false;
      let closeOnFailure = !execution;
      try {
        const agent = await startAgent(ctx.cwd, pane, name, command, execution ? session : undefined, lane);
        if (execution) recordLaunchHost(dispatch, agent.pane_id, agent.workspace_id, agent, session, lane);
        let sessionFile: string | undefined;
        if (review) {
          // The host is identified, but its review guard may never have acknowledged startup.
          closeOnFailure = true;
          sessionFile = verifyReviewHost(review, target).sessionFile;
          closeOnFailure = false;
        }
        if (execution) await executionCommand(factory, ctx.cwd, 'activate', execution);
        promptAttempted = true;
        prompting();
        const message = review ? reviewPrompt(review.assignment) :
          dispatchDigest ? workerPrompt(dispatch, params.assignment_role === roles.reviewer) : prompt(dispatch);
        const routed = execution
          ? await promptAgent(ctx.cwd, pane, session, message, review ? { pane, path: sessionFile } : undefined, lane) : undefined;
        if (!execution) await promptLegacy(name, message);
        return { content: [{ type: 'text', text: JSON.stringify({ name, pane: routed?.pane_id ?? pane,
          ...(params.review_pair_id ? { review_pair_id: params.review_pair_id } : {}),
          ...(review ? { host_session_id: session, review_series_id: review.assignment.series, review_reservation: review.path } : {}) }) }] };
      } catch (error) {
        if (!promptAttempted && closeOnFailure) {
          try {
            await closeUnsubmitted(ctx.cwd, pane, execution ? session : undefined, lane);
            if (review) recordReviewNotSubmitted(review, target);
          } catch { /* Without confirmed closure keep writer availability unknown. */ }
        }
        throw new Error(`Worker ${name} in pane ${pane}: ${detail(error)}${promptAttempted || execution ? '; inspect before retrying' : ''}`);
      }
    });
  }

  host.registerTool({
    name: 'herdr_spawn',
    label: 'Start traced Herdr worker',
    description: 'Start a traced worker for an attempt in the pinned ticket delivery worktree. A structured dispatch runs under the name the factory recorded in it: omit name. For contextual Reviewer A use herdr_review_continue with just the dispatch.',
    parameters: workerParameters,
    execute(params, ctx) { return launchWorker(params, ctx); },
  });
}
