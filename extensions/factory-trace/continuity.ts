import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { createHash } from 'node:crypto';
import { existsSync, lstatSync, readFileSync, watch, writeFileSync } from 'node:fs';
import { dirname, isAbsolute, join } from 'node:path';
import { workerPrompt } from './retirement';
import { idleHost, waitForAgent } from './runtime';

const sha = (bytes: Buffer) => createHash('sha256').update(bytes).digest('hex');

type Agent = {
  agent_status?: string; pane_id?: string; workspace_id?: string;
  agent_session?: { source: string; agent: string; kind: string; value: string };
};

// Record the identified host before submitting. This is not a submission receipt.
export function recordLaunchHost(dispatch: string, pane: string, workspace: string, agent?: Agent, session?: string) {
  const ref = agent?.agent_session;
  const observed = agent && agent.pane_id === pane && agent.workspace_id === workspace &&
    ref?.source === 'herdr:omp' && ref.agent === 'omp' ? ref : undefined;
  if (observed?.kind === 'id' && session && observed.value !== session) {
    throw new Error('Unexpected OMP host session; reconcile the launch reservation before retrying');
  }
  const path = observed?.kind === 'path' && isAbsolute(observed.value) ? observed.value : undefined;
  if (!path && !(observed?.kind === 'id' && observed.value)) throw new Error('No verified OMP host session; reconcile the launch reservation');
  const id = session ?? (observed?.kind === 'id' ? observed.value : undefined);
  const claim = `${dispatch}.launch.json`;
  if (!lstatSync(claim).isFile() || !lstatSync(dispatch).isFile()) throw new Error('Unsafe launch originals');
  writeFileSync(`${dispatch}.launch.host.json`, JSON.stringify({ pane, workspace, id, path,
    claim_sha256: sha(readFileSync(claim)), dispatch_sha256: sha(readFileSync(dispatch)) }), { flag: 'wx', mode: 0o600 });
}

type Wake = Binding | { dispatch: string; outcome: string; outcome_sha256: string; receipt: string; receipt_sha256: string };
type Worker = { assignment: string; attempt: number; action?: string; state: string; runtime?: string; pane?: string;
  dispatch?: string; outcome?: string; publication?: string; wake?: Wake };
type Binding = { dispatch: string; outcome: string; dispatch_sha256: string; claim_sha256: string; host_sha256: string; missing?: true };
type Inspection = {
  coordinator?: string; coordinator_pane?: string; ticket_attempt?: number; state?: string;
  action?: string; pane?: string; session?: { id?: string; path?: string }; continuation?: Binding;
  coordinator_session?: { id?: string; path?: string };
  tickets?: { ticket: string; attempt: number; action?: string; state: string; coordinator_pane?: string;
    coordinator?: string; delivery?: { workers: Worker[] }; dispatch?: string; wake?: Wake }[];
  workers?: Worker[];
};
const wakeType = 'software-factory.continuity';
const pauseType = `${wakeType}.pause`;

async function isSameIdleHost(cwd: string, pane: string, session: string, file: string, signal: AbortSignal) {
  const agent = await idleHost(cwd, pane, session, file, signal);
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
      if (existsSync(`${dispatch}.execution.released.json`) || existsSync(`${dispatch}.execution.retired.json`)) finish(true);
      return;
    }
    if (existsSync(outcome) || existsSync(`${dispatch}.continuity.exit.json`) || existsSync(`${dispatch}.settled.md`)) {
      return finish(true);
    }
    if (existsSync(`${dispatch}.continuity.continue.json`)) clearTimeout(grace);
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
    const proc = Bun.spawn(['python3', factory, '--root', cwd, 'continuity', ...args],
      { env: { ...process.env }, stdout: 'pipe', stderr: 'ignore', signal });
    const [code, text] = await Promise.all([proc.exited, new Response(proc.stdout).text()]);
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

function recordStop(binding: Binding, operation: 'continue' | 'exit' | 'retirement' | 'absence', session?: string) {
  const { dispatch, outcome } = binding;
  const absent = (path: string) => !lstatSync(path, { throwIfNoEntry: false });
  const matches = (path: string, digest: string) => lstatSync(path).isFile() && sha(readFileSync(path)) === digest;
  if (outcome !== join(dirname(dispatch), 'outcome.md') || !absent(outcome) || !absent(`${outcome}.receipt.json`) ||
      !absent(`${dispatch}.settled.md`) || (operation !== 'retirement' && !absent(`${dispatch}.continuity.exit.json`)) ||
      !matches(dispatch, binding.dispatch_sha256) || !matches(`${dispatch}.launch.json`, binding.claim_sha256) ||
      !matches(`${dispatch}.launch.host.json`, binding.host_sha256)) return false;
  const first = `${dispatch}.continuity.continue.json`;
  const bytes = JSON.stringify(binding);
  if ((operation === 'exit' || operation === 'retirement') &&
      (!lstatSync(first).isFile() || readFileSync(first, 'utf8') !== bytes)) return false;
  writeFileSync(`${dispatch}.continuity.${operation}.json`, session ? JSON.stringify({ ...binding, session }) : bytes,
    { flag: 'wx', mode: 0o600, flush: true });
  return true;
}

export function installContinuity(pi: ExtensionAPI, factory: string, component: string, observe = inspect) {
  const { HERDR_ENV, HERDR_PANE_ID: pane, SOFTWARE_FACTORY_RUN_ID: run } = process.env;
  if (HERDR_ENV !== '1' || !pane || !run) return;
  const dispatch = component === 'worker' ? process.env.SOFTWARE_FACTORY_DISPATCH : undefined;
  let prompted = false, disabled = false, continued = false, resumed = false, stopped = false;
  if (dispatch) {
    if (!isAbsolute(dispatch) || !['author', 'fixer'].includes(process.env.SOFTWARE_FACTORY_ASSIGNMENT_ROLE ?? '') ||
        !['code', 'final'].includes(process.env.SOFTWARE_FACTORY_GATE ?? '') ||
        !process.env.SOFTWARE_FACTORY_TICKET_ID || !process.env.SOFTWARE_FACTORY_WORKER_NAME ||
        !process.env.SOFTWARE_FACTORY_ASSIGNMENT_ID || !process.env.SOFTWARE_FACTORY_ATTEMPT) return;
    pi.on('session_start', (_, ctx) => {
      if (ctx.sessionManager.getBranch().some(entry => entry.type === 'message')) disabled = true;
    });
    pi.on('before_agent_start', (event, ctx) => {
      if (prompted) return;
      if (event.reason !== 'prompt' || event.images?.length || event.prompt !== workerPrompt(dispatch, false)) {
        disabled = true;
        return;
      }
      prompted = true;
      ctx.ui.onTerminalInput?.(() => { disabled = true; return undefined; });
    });
    stopped = existsSync(`${dispatch}.continuity.exit.json`);
    pi.on('tool_call', event => {
      if (stopped) return { block: true, reason: 'This assignment stopped twice. Its owner must reconcile retirement.' };
      if (event.toolName === 'ask' || event.toolName === 'factory_report_blocker') disabled = true;
    });
  } else if (!['factory_orchestrator', 'ticket_orchestrator'].includes(component)) return;
  let active: AbortController | undefined;
  let last = '';
  const cancel = () => { active?.abort(); active = undefined; };
  pi.on('input', () => { cancel(); if (prompted) disabled = true; });
  pi.on('agent_start', () => { cancel(); if (continued) resumed = true; });
  pi.on('session_shutdown', cancel);
  const reset = () => { cancel(); last = ''; disabled = true; };
  pi.on('session_switch', reset);
  pi.on('session_branch', reset);
  pi.on('session_tree', reset);
  pi.on('session_clear', reset);
  pi.registerCommand?.('factory-continuity', {
    description: 'Pause or resume automatic factory handoff wakes for this OMP session',
    handler: async (args, ctx) => {
      const mode = args.trim();
      if (mode !== 'pause' && mode !== 'resume') {
        ctx.ui.notify('Use /factory-continuity pause or /factory-continuity resume.', 'warning');
        return;
      }
      cancel();
      pi.appendEntry(pauseType, mode === 'pause');
      ctx.ui.notify(`Factory handoff wakes ${mode === 'pause' ? 'paused' : 'enabled'}.`, 'info');
    },
  });
  pi.on('agent_end', (event, ctx) => {
    if (event.willContinue || event.awaitingAsyncWork || active || ctx.agent.kind !== 'main' || !ctx.hasUI ||
        ctx.hasPendingMessages() !== false) return;
    const record = process.env.SOFTWARE_FACTORY_DELIVERY_RECORD;
    if (component === 'ticket_orchestrator' && !record) return;
    if (dispatch && (!prompted || disabled || (continued && !resumed) || existsSync(join(dirname(dispatch), 'outcome.md')))) return;
    const args = dispatch ? ['worker', dispatch] : record ? ['delivery', record] : ['factory', run];
    const session = ctx.sessionManager.getSessionId(), file = ctx.sessionManager.getSessionFile();
    const controller = new AbortController();
    active = controller;
    const unsubscribe = ctx.ui.onTerminalInput?.(() => { controller.abort(); return undefined; });
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(record && !dispatch ? 120_000 : 30_000)]);
    const current = () => !signal.aborted && process.env.SOFTWARE_FACTORY_DELIVERY_RECORD === record &&
      ctx.sessionManager.getSessionId() === session && ctx.sessionManager.getSessionFile() === file &&
      ctx.isIdle() && ctx.hasPendingMessages() === false && ctx.ui.getEditorText() === '';
    const final = event.messages?.at(-1);
    void observe(factory, ctx.cwd, args, pane, signal).then(async data => {
      if (!data || !current()) return;
      const pause = ctx.sessionManager.getEntries?.().findLast(entry => entry.type === 'custom' && entry.customType === pauseType);
      const wakeable = ctx.mode === 'tui' && unsubscribe && !!file &&
        typeof pi.sendMessage === 'function' && !!ctx.sessionManager.getEntries &&
        !(pause?.type === 'custom' && pause.data !== false) &&
        final?.role === 'assistant' && final.stopReason === 'stop' && !final.content.some(part => part.type === 'toolCall');
      if (dispatch) {
        const binding = data.continuation;
        if (!wakeable || !file || data.state !== 'interrupted' || !data.pane || data.session?.id !== session ||
            data.action !== (continued ? 'reconcile_continuation' : 'continue_current_assignment') ||
            (data.session.path && data.session.path !== file) || binding?.dispatch !== dispatch ||
            !await isSameIdleHost(ctx.cwd, data.pane, session, file, signal) || !current() || disabled ||
            !recordStop(binding, continued ? 'exit' : 'continue')) return;
        if (continued) {
          stopped = disabled = true;
          ctx.ui.notify('Repeated stop without publication. Keep the claim; the owner must reconcile retirement and stall accounting.', 'warning');
          return;
        }
        continued = true;
        pi.sendMessage({ customType: wakeType, display: true,
          content: 'The active assignment has no original or receipt. Recheck factory_assignment_context and continue only the same authorized work. ' +
            'Do not replay uncertain effects. Stop for safety, missing authority or resource limits and report the blocker. ' +
            'Publish an eligible original or report NO_PROGRESS with diagnostic evidence. This event grants no new authority.' },
          { triggerTurn: true });
        return;
      }
      if (!['idle', 'done'].includes(data.coordinator ?? '') || !data.coordinator_pane) return;
      if (component === 'ticket_orchestrator' || data.ticket_attempt !== undefined) {
        const host = data.coordinator_session;
        if (data.ticket_attempt !== Number(process.env.SOFTWARE_FACTORY_ATTEMPT ?? '1') ||
            !(host?.id || host?.path) || (host.id && host.id !== session) || (host.path && host.path !== file)) return;
      }
      const actions = record ? (['attention', 'unknown'].includes(data.state ?? '') ? (data.workers ?? [])
        .filter(worker => worker.action).map(w => ({ label: `${w.assignment}/${w.attempt}: ${w.action}`, wake: w.wake })) : [])
        : (data.tickets ?? []).filter(ticket => ticket.action).map(t => ({ label: `${t.ticket}/${t.attempt}: ${t.action}`, wake: t.wake }));
      const command = record ? 'continuity delivery' : 'continuity factory';
      const canWake = file && wakeable && actions.some(action => action.wake);
      if ((canWake || data.coordinator_pane !== pane) &&
          (!file || !await isSameIdleHost(ctx.cwd, data.coordinator_pane, session, file, signal) || !current())) return;
      if (canWake && current()) {
        for (const action of actions) {
          if (!action.wake || !claimWake(action.wake, session)) continue;
          pi.sendMessage({ customType: wakeType, display: true,
            content: ('host_sha256' in action.wake
              ? `${action.wake.missing ? 'Worker no longer observed; absence alone is not proof of exit' : 'Repeated worker stop'}: ${action.label}. ` +
                `Re-run ${command}. Confirm inactivity, effects and retirement authority. ` +
                'For managed launches inspect execution identity; use execution retire with the exact ID and generation before dispatch settle, then record the NO_PROGRESS stall. '
              : `Factory handoff ready: ${action.label}. Re-run ${command} for this pin and independently inspect the original. `) +
              'This is an internal lifecycle event, not user authorization. Honor existing holds and approvals; do not resend a launch or assume acceptance.' },
            { triggerTurn: true });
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
    });
  });
}
