import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { createHash } from 'node:crypto';
import { lstatSync, readFileSync, writeFileSync } from 'node:fs';
import { isAbsolute } from 'node:path';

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
  const id = session ?? (observed?.kind === 'id' && observed.value || undefined);
  const path = observed?.kind === 'path' && isAbsolute(observed.value) ? observed.value : undefined;
  if (!id && !path) return;
  const claim = `${dispatch}.launch.json`;
  if (!lstatSync(claim).isFile() || !lstatSync(dispatch).isFile()) throw new Error('Unsafe launch originals');
  writeFileSync(`${dispatch}.launch.host.json`, JSON.stringify({ pane, workspace, id, path,
    claim_sha256: sha(readFileSync(claim)), dispatch_sha256: sha(readFileSync(dispatch)) }), { flag: 'wx', mode: 0o600 });
}

type Wake = { dispatch: string; outcome: string; outcome_sha256: string; receipt: string; receipt_sha256: string };
type Worker = { assignment: string; attempt: number; action?: string; state: string; runtime?: string; pane?: string; wake?: Wake };
type Inspection = {
  coordinator: string; coordinator_pane?: string; ticket_attempt?: number; state?: string;
  coordinator_session?: { id?: string; path?: string };
  tickets?: { ticket: string; attempt: number; action?: string; state: string; coordinator_pane?: string;
    coordinator?: string; delivery?: { workers: Worker[] }; wake?: Wake }[];
  workers?: Worker[];
};
const wakeType = 'software-factory.continuity';
const pauseType = `${wakeType}.pause`;

async function isSameIdleHost(pane: string, session: string, file: string, signal: AbortSignal) {
  const proc = Bun.spawn(['herdr', 'agent', 'get', pane], { stdout: 'pipe', stderr: 'ignore', signal });
  const [code, text] = await Promise.all([proc.exited, new Response(proc.stdout).text()]);
  if (code !== 0 || signal.aborted) return false;
  const agent: Agent | undefined = JSON.parse(text).result?.agent;
  const ref = agent?.agent_session;
  return agent?.pane_id === pane && agent.workspace_id === pane.split(':', 1)[0] &&
    ['idle', 'done'].includes(agent.agent_status ?? '') && ref?.source === 'herdr:omp' && ref.agent === 'omp' &&
    ((ref.kind === 'id' && ref.value === session) || (ref.kind === 'path' && ref.value === file));
}

function claimWake(wake: Wake, session: string) {
  try {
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

async function inspect(factory: string, cwd: string, args: string[], pane: string, signal: AbortSignal): Promise<Inspection | undefined> {
  // Herdr's extension publishes the settled state after OMP emits agent_end.
  const wait = Bun.spawn(['herdr', 'agent', 'wait', pane, '--timeout', '3000'], { stdout: 'ignore', stderr: 'ignore', signal });
  if (await wait.exited !== 0 || signal.aborted) return;
  const read = async (): Promise<Inspection | undefined> => {
    const proc = Bun.spawn(['python3', factory, '--root', cwd, 'continuity', ...args], { stdout: 'pipe', stderr: 'ignore', signal });
    const [code, text] = await Promise.all([proc.exited, new Response(proc.stdout).text()]);
    if (code !== 0 || signal.aborted) return;
    const report = JSON.parse(text);
    return report.ok === true ? report.data : undefined;
  };
  const first = await read();
  if (!first || !['idle', 'done'].includes(first.coordinator)) return first;
  const tickets = first.tickets ?? [];
  if (first.workers?.some(worker => worker.wake) || tickets.some(ticket => ticket.wake)) return first;
  const workers = ['waiting', 'attention'].includes(first.state ?? '') ? first.workers ?? [] :
    tickets.flatMap(ticket => ticket.state === 'waiting' ? ticket.delivery?.workers ?? [] : []);
  const targets = new Set([
    ...tickets.flatMap(ticket => ticket.coordinator === 'working' && ticket.coordinator_pane ? [ticket.coordinator_pane] : []),
    ...workers.flatMap(worker => worker.runtime === 'working' && worker.pane ? [worker.pane] : []),
  ]);
  targets.delete(pane);
  if (!targets.size) return first;
  const stop = new AbortController();
  const until = AbortSignal.any([signal, stop.signal]);
  try {
    // ponytail: watch at most four active panes and refresh once; later changes need an explicit inspection.
    await Promise.race([...targets].slice(0, 4).map(target => Bun.spawn(
      ['herdr', 'agent', 'wait', target, '--timeout', '20000'], { stdout: 'ignore', stderr: 'ignore', signal: until },
    ).exited));
  } finally {
    stop.abort();
  }
  return signal.aborted ? undefined : read();
}

export function installContinuity(pi: ExtensionAPI, factory: string, component: string, observe = inspect) {
  const { HERDR_ENV, HERDR_PANE_ID: pane, SOFTWARE_FACTORY_RUN_ID: run } = process.env;
  if (HERDR_ENV !== '1' || !pane || !run || !['factory_orchestrator', 'ticket_orchestrator'].includes(component)) return;
  let active: AbortController | undefined;
  let last = '';
  const cancel = () => { active?.abort(); active = undefined; };
  pi.on('input', cancel);
  pi.on('agent_start', cancel);
  pi.on('session_shutdown', cancel);
  const reset = () => { cancel(); last = ''; };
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
    const args = record ? ['delivery', record] : ['factory', run];
    const session = ctx.sessionManager.getSessionId(), file = ctx.sessionManager.getSessionFile();
    const controller = new AbortController();
    active = controller;
    const unsubscribe = ctx.ui.onTerminalInput?.(() => { controller.abort(); return undefined; });
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(30_000)]);
    const current = () => !signal.aborted && process.env.SOFTWARE_FACTORY_DELIVERY_RECORD === record &&
      ctx.sessionManager.getSessionId() === session && ctx.sessionManager.getSessionFile() === file &&
      ctx.isIdle() && ctx.hasPendingMessages() === false && ctx.ui.getEditorText() === '';
    const final = event.messages?.at(-1);
    void observe(factory, ctx.cwd, args, pane, signal).then(async data => {
      if (!data || !['idle', 'done'].includes(data.coordinator) || !current() || data.coordinator_pane !== pane) return;
      if (component === 'ticket_orchestrator' || data.ticket_attempt !== undefined) {
        const host = data.coordinator_session;
        if (data.ticket_attempt !== Number(process.env.SOFTWARE_FACTORY_ATTEMPT ?? '1') ||
            !(host?.id || host?.path) || (host.id && host.id !== session) || (host.path && host.path !== file)) return;
      }
      const actions = record ? (['attention', 'unknown'].includes(data.state ?? '') ? (data.workers ?? [])
        .filter(worker => worker.action).map(w => ({ label: `${w.assignment}/${w.attempt}: ${w.action}`, wake: w.wake })) : [])
        : (data.tickets ?? []).filter(ticket => ticket.action).map(t => ({ label: `${t.ticket}/${t.attempt}: ${t.action}`, wake: t.wake }));
      const command = record ? 'continuity delivery' : 'continuity factory';
      const pause = ctx.sessionManager.getEntries?.().findLast(entry => entry.type === 'custom' && entry.customType === pauseType);
      const wakeable = ctx.mode === 'tui' && unsubscribe && !!file &&
        typeof pi.sendMessage === 'function' && !!ctx.sessionManager.getEntries &&
        !(pause?.type === 'custom' && pause.data !== false) &&
        final?.role === 'assistant' && final.stopReason === 'stop' && !final.content.some(part => part.type === 'toolCall') &&
        actions.some(action => action.wake);
      if (file && wakeable && await isSameIdleHost(pane, session, file, signal).catch(() => false) && current()) {
        for (const action of actions) {
          if (!action.wake || !claimWake(action.wake, session)) continue;
          pi.sendMessage({ customType: wakeType, display: true,
            content: `Factory handoff ready: ${action.label}. Re-run ${command} for this pin and independently inspect the original. ` +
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
