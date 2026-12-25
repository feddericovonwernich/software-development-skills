import { createHash } from 'node:crypto';
import { existsSync, lstatSync, readFileSync, watch, writeFileSync } from 'node:fs';
import { dirname, isAbsolute } from 'node:path';
import { reviewPrompt } from './continuation';
import { workerPrompt } from './retirement';
import { runProgram } from './cli';
import { deny, type Host } from './host';
import { harnessLabel, idleHost, nonDefault, ownHarness, promptAgent, waitForAgent } from './runtime';
import { components, continuityMarker, executionEvent, isVerdict, launchClaim, launchHost, outcomeFor, receiptPath, roles, settlementPath,
  submissionTool } from './vocabulary';

const sha = (bytes: Buffer) => createHash('sha256').update(bytes).digest('hex');

type Agent = {
  agent_status?: string; pane_id?: string; workspace_id?: string; agent?: string;
  agent_session?: { source: string; agent: string; kind: string; value: string };
};

// Record the identified host before submitting. This is not a submission receipt. On OMP, Herdr's reference
// identifies the session. A harness Herdr reports no reference for (Claude Code) was identified by the CLI from
// the session the launcher named, and its record names that harness (ADR-027, ADR-030).
export function recordLaunchHost(dispatch: string, pane: string, workspace: string, agent?: Agent, session?: string, harness?: string) {
  const ref = agent?.agent_session;
  const name = nonDefault(harness);
  const here = !!agent && agent.pane_id === pane && agent.workspace_id === workspace;
  const observed = here && ref?.source === `herdr:${name ?? 'omp'}` && ref.agent === (name ?? 'omp') ? ref
    : here && name && !ref && agent!.agent === name && session ? { kind: 'id', value: session } : undefined;
  if (observed?.kind === 'id' && session && observed.value !== session) {
    throw new Error(`Unexpected ${harnessLabel(name)} host session; reconcile the launch reservation before retrying`);
  }
  const path = observed?.kind === 'path' && isAbsolute(observed.value) ? observed.value : undefined;
  if (!path && !(observed?.kind === 'id' && observed.value)) {
    throw new Error(`No verified ${harnessLabel(name)} host session; reconcile the launch reservation`);
  }
  const id = session ?? (observed?.kind === 'id' ? observed.value : undefined);
  const claim = launchClaim(dispatch);
  if (!lstatSync(claim).isFile() || !lstatSync(dispatch).isFile()) throw new Error('Unsafe launch originals');
  writeFileSync(launchHost(dispatch), JSON.stringify({ pane, workspace, id, path, ...(name ? { harness: name } : {}),
    claim_sha256: sha(readFileSync(claim)), dispatch_sha256: sha(readFileSync(dispatch)) }), { flag: 'wx', mode: 0o600 });
}

type Wake = Binding | { dispatch: string; outcome: string; outcome_sha256: string; receipt: string; receipt_sha256: string };
type Worker = { assignment: string; attempt: number; action?: string; state: string; runtime?: string; pane?: string;
  dispatch?: string; outcome?: string; publication?: string; wake?: Wake };
type Binding = { dispatch: string; outcome: string; dispatch_sha256: string; claim_sha256: string; host_sha256: string; missing?: true };
type Inspection = {
  coordinator?: string; coordinator_pane?: string; ticket_attempt?: number; state?: string;
  action?: string; pane?: string; session?: { id?: string; path?: string }; continuation?: Binding; stop_sha256?: string;
  coordinator_session?: { id?: string; path?: string };
  tickets?: { ticket: string; attempt: number; action?: string; state: string; coordinator_pane?: string;
    coordinator?: string; delivery?: { workers: Worker[] }; dispatch?: string; wake?: Wake }[];
  workers?: Worker[];
};
const wakeType = 'software-factory.continuity';
const pauseType = `${wakeType}.pause`;

async function isSameIdleHost(cwd: string, pane: string, session: string, file: string, signal: AbortSignal) {
  const agent = await idleHost(cwd, pane, session, file, signal, ownHarness());
  return agent.pane_id === pane;
}

function claimWake(wake: Wake, session: string) {
  try {
    if ('host_sha256' in wake) {
      if (wake.missing) return recordStop(wake, 'absence', session);
      const last = `${wake.dispatch}.continuity.exit.json`;
      if (!lstatSync(last).isFile() || readFileSync(last, 'utf8') !== JSON.stringify(wake)) return false;
      return recordStop(wake, 'retirement', session);
    }
    if (!lstatSync(wake.outcome).isFile() || !lstatSync(wake.receipt).isFile() ||
        sha(readFileSync(wake.outcome)) !== wake.outcome_sha256 || sha(readFileSync(wake.receipt)) !== wake.receipt_sha256) return false;
    // Claim before sending. An interruption or uncertain send is never retried, even after process or session restart.
    writeFileSync(`${wake.dispatch}.continuity.wake.json`, JSON.stringify({ ...wake, session }),
      { flag: 'wx', mode: 0o600, flush: true });
    return true;
  } catch {
    return false;
  }
}

// Herdr reports idle before the worker can reconcile and publish its stop markers.
function waitForPublication(dispatch: string, outcome: string | undefined, signal: AbortSignal) {
  const { promise, resolve } = Promise.withResolvers<boolean>();
  const watcher = watch(dirname(dispatch), check);
  const grace = setTimeout(() => finish(false), 30_000);
  const refresh = setTimeout(() => finish(true), 80_000);
  const cancel = () => finish(false);
  function finish(changed: boolean) {
    clearTimeout(grace);
    clearTimeout(refresh);
    watcher.close();
    signal.removeEventListener('abort', cancel);
    resolve(changed);
  }
  function check() {
    if (signal.aborted) return cancel();
    if (!outcome) {
      if (existsSync(executionEvent(dispatch, 'released')) || existsSync(executionEvent(dispatch, 'retired'))) finish(true);
      return;
    }
    if (existsSync(outcome) || existsSync(continuityMarker(dispatch, 'exit')) || existsSync(settlementPath(dispatch))) {
      return finish(true);
    }
    if (existsSync(continuityMarker(dispatch, 'continue'))) clearTimeout(grace);
  }
  watcher.on('error', cancel);
  signal.addEventListener('abort', cancel, { once: true });
  check(); // Do not lose changes between inspection and subscribing.
  return promise;
}

async function inspect(factory: string, cwd: string, args: string[], pane: string, signal: AbortSignal): Promise<Inspection | undefined> {
  // Herdr's extension publishes the settled state after OMP emits agent_end.
  // The inherited route may have disappeared. Only the following inspection decides ownership.
  await waitForAgent(pane, 3000, signal);
  if (signal.aborted) return;
  const read = async (): Promise<Inspection | undefined> => {
    const { code, stdout: text } = await runProgram(factory, ['--root', cwd, 'continuity', ...args],
      { env: { ...process.env }, stderr: 'ignore', signal });
    if (code !== 0 || signal.aborted) return;
    const report = JSON.parse(text);
    return report.ok === true ? report.data : undefined;
  };
  const first = await read();
  if (!first || !['idle', 'done'].includes(first.coordinator ?? '')) return first;
  const tickets = first.tickets ?? [];
  if (first.workers?.some(worker => worker.wake) || tickets.some(ticket => ticket.wake)) return first;
  const workers = ['waiting', 'attention'].includes(first.state ?? '') ? first.workers ?? [] :
    tickets.flatMap(ticket => ticket.state === 'waiting' ? ticket.delivery?.workers ?? [] : []);
  const targets = new Set([
    ...tickets.flatMap(ticket => ticket.coordinator === 'working' && ticket.coordinator_pane ? [ticket.coordinator_pane] : []),
    ...workers.flatMap(worker => worker.runtime === 'working' && worker.pane ? [worker.pane] : []),
  ]);
  targets.delete(pane);
  let observation = first;
  if (targets.size) {
    const stop = new AbortController();
    const until = AbortSignal.any([signal, stop.signal]);
    try {
      await Promise.race([...targets].slice(0, 4).map(target => waitForAgent(target, 20_000, until)));
    } finally {
      stop.abort();
    }
    if (signal.aborted) return;
    const refreshed = await read();
    if (!refreshed) return;
    observation = refreshed;
  }
  if (observation.ticket_attempt && observation.coordinator_pane &&
      (observation.state === 'attention' || observation.state === 'waiting')) {
    const worker = observation.workers?.find(w => w.publication === 'missing' &&
      ((w.state === 'interrupted' && (w.action === 'reconcile_publication' || w.action === 'reconcile_continuation')) ||
        (w.state === 'working' && w.dispatch && existsSync(`${w.dispatch}.continuity.continue.json`))));
    if (worker?.dispatch && worker.outcome && await waitForPublication(worker.dispatch, worker.outcome, signal)) {
      if (signal.aborted) return;
      const refreshed = await read();
      if (!refreshed) return;
      observation = refreshed;
    }
  }
  const children = observation.tickets ?? observation.workers ?? [];
  if (!children.some(child => child.wake)) {
    const pending = children.filter(child => child.action === 'await_release' && child.dispatch);
    if (pending.length) {
      const stop = new AbortController();
      const until = AbortSignal.any([signal, stop.signal]);
      try {
        const changed = await Promise.race(pending.slice(0, 4).map(child => waitForPublication(child.dispatch!, undefined, until)));
        if (changed && !signal.aborted) return read();
      } finally {
        stop.abort();
      }
    }
  }
  return observation;
}

const absent = (path: string) => !lstatSync(path, { throwIfNoEntry: false });
const matches = (path: string, digest: string) => lstatSync(path).isFile() && sha(readFileSync(path)) === digest;

function unchanged(binding: Binding) {
  const { dispatch, outcome } = binding;
  return (outcome === outcomeFor(dispatch, false) || outcome === outcomeFor(dispatch, true)) &&
    absent(outcome) && absent(receiptPath(outcome)) && absent(settlementPath(dispatch)) &&
    matches(dispatch, binding.dispatch_sha256) && matches(launchClaim(dispatch), binding.claim_sha256) &&
    matches(launchHost(dispatch), binding.host_sha256);
}

function recordStop(binding: Binding, operation: 'retirement' | 'absence', session: string) {
  const { dispatch } = binding;
  const first = continuityMarker(dispatch, 'continue');
  if (!unchanged(binding) || (operation === 'absence' ? !absent(continuityMarker(dispatch, 'exit')) :
      !lstatSync(first).isFile() || readFileSync(first, 'utf8') !== JSON.stringify(binding))) return false;
  writeFileSync(continuityMarker(dispatch, operation), JSON.stringify({ ...binding, session }),
    { flag: 'wx', mode: 0o600, flush: true });
  return true;
}

type DeferSettlement = (dispatch: string, settle: () => void) => void;
const immediate: DeferSettlement = (_, settle) => settle();

export function installContinuity(host: Host, factory: string, component: string, observe = inspect): DeferSettlement {
  const { HERDR_ENV, HERDR_PANE_ID: pane, SOFTWARE_FACTORY_RUN_ID: run } = process.env;
  if (HERDR_ENV !== '1' || !pane || !run) return immediate;
  const initial = component === components.worker ? process.env.SOFTWARE_FACTORY_DISPATCH : undefined;
  const reviewer = process.env.SOFTWARE_FACTORY_ASSIGNMENT_ROLE === roles.reviewer;
  const contextual = reviewer && !!process.env.SOFTWARE_FACTORY_REVIEW_START;
  let prompt: string | undefined, continued: string | undefined;
  let pending: { dispatch: string; settle?: () => void } | undefined;
  let unsubscribeInput: (() => void) | undefined;
  let disabled = false, resumed = false;
  if (initial) {
    if (!isAbsolute(initial) || !process.env.SOFTWARE_FACTORY_TICKET_ID || !process.env.SOFTWARE_FACTORY_WORKER_NAME ||
        !process.env.SOFTWARE_FACTORY_ASSIGNMENT_ID || !process.env.SOFTWARE_FACTORY_ATTEMPT) return immediate;
    host.on('sessionStart', (_, ctx) => {
      if (ctx.session.branch().some(entry => entry.type === 'message')) disabled = true;
    });
    host.on('beforeAgentStart', (event, ctx) => {
      if (prompt) return;
      if (event.reason !== 'prompt' || event.images?.length) { disabled = true; return; }
      prompt = event.prompt;
      unsubscribeInput = ctx.ui.onTerminalInput?.(() => { disabled = true; return undefined; });
    });
    host.on('beforeToolCall', event => {
      if (!absent(`${process.env.SOFTWARE_FACTORY_DISPATCH}.continuity.exit.json`)) {
        return deny('This assignment stopped twice. Its owner must reconcile retirement.');
      }
      if (event.toolName === 'ask' || event.toolName === 'factory_report_blocker') disabled = true;
    });
  } else if (![components.factory_orchestrator, components.ticket_orchestrator].includes(component)) return immediate;
  // A harness that cannot start a turn after its agent stopped has its orchestrator woken through its idle Herdr
  // pane (ADR-030). A worker's continuation stays disarmed there: it needs terminal input to watch.
  const paneWake = host.paneWake === true && !initial;
  let active: AbortController | undefined;
  let last = '';
  const cancel = () => { active?.abort(); active = undefined; };
  host.on('userInput', () => { cancel(); if (prompt) disabled = true; });
  host.on('agentStart', () => { cancel(); if (continued) resumed = true; });
  host.on('sessionShutdown', cancel);
  const reset = () => { cancel(); last = ''; disabled = true; };
  host.on('sessionSwitch', reset);
  host.on('sessionBranch', reset);
  host.on('sessionTree', reset);
  host.on('sessionClear', reset);
  host.registerCommand?.('factory-continuity', {
    description: 'Pause or resume automatic factory handoff wakes for this OMP session',
    handler: async (args, ctx) => {
      const mode = args.trim();
      if (mode !== 'pause' && mode !== 'resume') {
        ctx.ui.notify('Use /factory-continuity pause or /factory-continuity resume.', 'warning');
        return;
      }
      cancel();
      host.appendEntry(pauseType, mode === 'pause');
      ctx.ui.notify(`Factory handoff wakes ${mode === 'pause' ? 'paused' : 'enabled'}.`, 'info');
    },
  });
  host.on('agentEnd', (event, ctx) => {
    if (event.willContinue || event.awaitingAsyncWork || active || ctx.agentKind !== 'main' || !(ctx.interactive || paneWake) ||
        ctx.pendingMessages() !== false) return;
    const record = process.env.SOFTWARE_FACTORY_DELIVERY_RECORD;
    if (component === components.ticket_orchestrator && !record) return;
    // Contextual sessions advance dispatch only after their native prompt guard has accepted it.
    const dispatch = contextual && initial ? process.env.SOFTWARE_FACTORY_DISPATCH : initial;
    if (initial && (!dispatch || !prompt || disabled || (continued && !resumed) ||
        prompt !== (contextual ? reviewPrompt({ dispatch, assignment_id: process.env.SOFTWARE_FACTORY_ASSIGNMENT_ID!,
          attempt: process.env.SOFTWARE_FACTORY_ATTEMPT! }) : workerPrompt(dispatch, reviewer, process.env.SOFTWARE_FACTORY_REVIEW_MODE)) ||
        existsSync(outcomeFor(dispatch, reviewer)))) return;
    const session = ctx.session.id(), file = ctx.session.file();
    const final = event.messages?.at(-1);
    const pause = ctx.session.entries?.().findLast(entry => entry.type === 'custom' && entry.customType === pauseType);
    const native = ctx.mode === 'tui' && !!ctx.ui.onTerminalInput && typeof host.wake === 'function' && !!ctx.session.entries;
    const wakeable = (native || paneWake) && !!file &&
      !(pause?.type === 'custom' && pause.data !== false) &&
      final?.role === 'assistant' && final.stopReason === 'stop' && !final.content.some(part => part.type === 'toolCall');
    if (dispatch && (!wakeable || !file || ctx.ui.editorText() !== '')) return;
    const args = dispatch ? [components.worker, dispatch, '--stop', session, file!, ...(continued ? ['--resumed', continued] : [])]
      : record ? ['delivery', record] : ['factory', run];
    const controller = new AbortController();
    active = controller;
    const unsubscribe = ctx.ui.onTerminalInput?.(() => { controller.abort(); return undefined; });
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(record && !dispatch ? 120_000 : 30_000)]);
    const current = () => !signal.aborted && process.env.SOFTWARE_FACTORY_DELIVERY_RECORD === record &&
      ctx.session.id() === session && ctx.session.file() === file &&
      ctx.idle() && ctx.pendingMessages() === false && ctx.ui.editorText() === '';
    if (dispatch && reviewer) pending = { dispatch };
    const review = pending;
    let sent = false;
    void observe(factory, ctx.cwd, args, pane, signal).then(async data => {
      if (!data || !current()) return;
      if (dispatch) {
        const binding = data.continuation;
        if (!unsubscribe || !file || !data.stop_sha256 || !data.pane || data.session?.id !== session ||
            (data.session.path && data.session.path !== file) || binding?.dispatch !== dispatch ||
            binding.outcome !== outcomeFor(dispatch, reviewer) ||
            !await isSameIdleHost(ctx.cwd, data.pane, session, file, signal) || !current() || disabled ||
            process.env.SOFTWARE_FACTORY_DISPATCH !== dispatch || !unchanged(binding) ||
            !absent(executionEvent(dispatch, 'closed'))) return;
        if (data.action === 'reconcile_retirement' && matches(continuityMarker(dispatch, 'exit'), data.stop_sha256)) {
          disabled = true;
          ctx.ui.notify('Repeated stop without publication. Keep the claim; the owner must reconcile retirement.', 'warning');
          return;
        }
        if (data.action !== 'continue_current_assignment' || !absent(`${dispatch}.continuity.exit.json`) ||
            !matches(`${dispatch}.continuity.continue.json`, data.stop_sha256)) return;
        continued = data.stop_sha256;
        host.wake!(wakeType,
          reviewer
            ? `No verdict original or receipt was published. Use ${submissionTool(process.env.SOFTWARE_FACTORY_REVIEW_MODE)} for your independent decision on this assignment. Chat is not a verdict. If publication is uncertain, stop and report it.`
            : 'The active assignment has no original or receipt. Recheck factory_assignment_context and continue only the same authorized work. ' +
              'Do not replay uncertain effects. Stop for safety, missing authority or resource limits and report the blocker. ' +
              'Publish an eligible original or report NO_PROGRESS with diagnostic evidence. This event grants no new authority.');
        sent = true;
        return;
      }
      if (!['idle', 'done'].includes(data.coordinator ?? '') || !data.coordinator_pane) return;
      if (component === components.ticket_orchestrator || data.ticket_attempt !== undefined) {
        const coordinator = data.coordinator_session;
        if (data.ticket_attempt !== Number(process.env.SOFTWARE_FACTORY_ATTEMPT ?? '1') ||
            !(coordinator?.id || coordinator?.path) || (coordinator.id && coordinator.id !== session) || (coordinator.path && coordinator.path !== file)) return;
      }
      const actions = record ? (['attention', 'unknown'].includes(data.state ?? '') ? (data.workers ?? [])
        .filter(worker => worker.action).map(w => ({ label: `${w.assignment}/${w.attempt}: ${w.action}`, wake: w.wake })) : [])
        : (data.tickets ?? []).filter(ticket => ticket.action).map(t => ({ label: `${t.ticket}/${t.attempt}: ${t.action}`, wake: t.wake }));
      const command = record ? 'continuity delivery' : 'continuity factory';
      const canWake = file && (unsubscribe || paneWake) && wakeable && actions.some(action => action.wake);
      if ((canWake || data.coordinator_pane !== pane) &&
          (!file || !await isSameIdleHost(ctx.cwd, data.coordinator_pane, session, file, signal) || !current())) return;
      // The same fixed message either way: the harness starts the turn, or the factory prompts the idle pane.
      const coordinator = data.coordinator_pane!;
      const deliver = async (content: string) => {
        if (!paneWake) return host.wake!(wakeType, content);
        await promptAgent(ctx.cwd, coordinator, session, content, { pane: coordinator, path: file }, ownHarness());
      };
      if (canWake && current()) {
        for (const action of actions) {
          if (!action.wake || !claimWake(action.wake, session)) continue;
          await deliver(
            ('host_sha256' in action.wake
              ? `${action.wake.missing ? 'Worker no longer observed; absence alone is not proof of exit' : 'Repeated worker stop'}: ${action.label}. ` +
                `Re-run ${command}. Confirm inactivity, effects and retirement authority. ` +
                'For managed launches inspect execution identity; use execution retire with the exact ID and generation before dispatch settle. ' +
                (isVerdict(action.wake.outcome) ? 'Reconcile the outstanding review; a missing verdict is not approval. '
                  : 'Then record the NO_PROGRESS stall. ')
              : `Factory handoff ready: ${action.label}. Re-run ${command} for this pin and independently inspect the original. `) +
              'This is an internal lifecycle event, not user authorization. Honor existing holds and approvals; do not resend a launch or assume acceptance.');
          return;
        }
      }
      if (!current()) return;
      const key = actions.map(action => action.label).join(', ');
      if (key && key !== last) ctx.ui.notify(`Factory continuity: ${key}. Check ${command} before resuming; nothing was submitted.`, 'warning');
      last = key;
    }).catch(() => { /* Observation failed; never replay an uncertain wake. */ }).finally(() => {
      unsubscribe?.();
      if (active === controller) active = undefined;
      if (review && pending === review) {
        pending = undefined;
        if (!sent) {
          try { review.settle?.(); }
          catch { ctx.ui.notify('Review settlement uncertain. Reconcile the original assignment.', 'warning'); }
        }
      }
    });
  });
  return (dispatch, settle) => {
    const finish = () => {
      unsubscribeInput?.();
      prompt = continued = undefined;
      resumed = false;
      settle();
    };
    if (pending?.dispatch === dispatch) pending.settle = finish;
    else if (!continued || resumed) finish();
  };
}
