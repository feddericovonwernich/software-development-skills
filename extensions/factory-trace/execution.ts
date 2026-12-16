import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { existsSync, lstatSync, readFileSync } from 'node:fs';
import { isAbsolute } from 'node:path';

function record(path: string) {
  if (!lstatSync(path).isFile()) throw new Error('Unsafe execution record');
  return JSON.parse(readFileSync(path, 'utf8'));
}

export type Execution = {
  outcome: string;
  env: { SOFTWARE_FACTORY_EXECUTION_ID: string; SOFTWARE_FACTORY_EXECUTION_GENERATION: string; SOFTWARE_FACTORY_EXECUTION_DISPATCH: string };
};

export function reservedExecution(dispatch: string): Execution {
  const claim = record(`${dispatch}.launch.json`);
  const { execution_id, generation, outcome } = claim;
  if (claim.dispatch !== dispatch || typeof execution_id !== 'string' || !/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(execution_id) ||
      !Number.isSafeInteger(generation) || generation < 1 || typeof outcome !== 'string' || !isAbsolute(outcome)) {
    throw new Error('Missing or invalid execution reservation; reconcile before retrying');
  }
  return { outcome, env: { SOFTWARE_FACTORY_EXECUTION_ID: execution_id, SOFTWARE_FACTORY_EXECUTION_GENERATION: String(generation),
    SOFTWARE_FACTORY_EXECUTION_DISPATCH: dispatch } };
}

export async function executionCommand(factory: string, cwd: string, action: 'activate' | 'guard' | 'release', execution: Execution) {
  const env = { ...process.env };
  if (action === 'activate') Object.assign(env, execution.env);
  else if (Object.entries(execution.env).some(([key, value]) => env[key] !== value)) throw new Error('Execution identity changed');
  const proc = Bun.spawn(['python3', factory, '--root', cwd, 'execution', action, execution.env.SOFTWARE_FACTORY_EXECUTION_DISPATCH],
    { env, stdout: 'pipe', stderr: 'pipe', signal: AbortSignal.timeout(60_000) });
  const [stdout, stderr, code] = await Promise.all([new Response(proc.stdout).text(), new Response(proc.stderr).text(), proc.exited]);
  if (code !== 0 || JSON.parse(stdout).ok !== true) throw new Error(`Execution ${action} failed: ${stderr.trim() || stdout.trim()}`);
}

// Guard every tool, including shells. A published result does not end an agent's turn.
export function installExecutionGuard(pi: ExtensionAPI, factory: string, component: string, activeDispatch: () => string | undefined) {
  const worker = component === 'worker';
  if (!worker && component !== 'ticket_orchestrator') return;
  const initial = process.env.SOFTWARE_FACTORY_EXECUTION_DISPATCH;
  if (!initial && !process.env.SOFTWARE_FACTORY_EXECUTION_ID && !process.env.SOFTWARE_FACTORY_EXECUTION_GENERATION &&
      (process.env.SOFTWARE_FACTORY_EXECUTION_PROTOCOL !== '1' || (worker && !process.env.SOFTWARE_FACTORY_DISPATCH))) return;
  const contextual = worker && !!process.env.SOFTWARE_FACTORY_REVIEW_START;
  const dispatch = worker ? activeDispatch : () => initial;
  let current: Execution | undefined;
  let state: 'running' | 'held' | 'released' = 'running';
  const hold = () => { state = 'held'; };
  pi.on('session_switch', hold);
  pi.on('session_branch', hold);
  pi.on('session_tree', hold);
  pi.on('session_clear', hold);
  pi.on('session_shutdown', hold);
  pi.on('before_agent_start', (_event, ctx) => {
    if (ctx.agent.kind !== 'main' || state === 'held') return;
    const path = dispatch();
    if (!path || current?.env.SOFTWARE_FACTORY_EXECUTION_DISPATCH === path) return;
    const next = current && contextual && state === 'released';
    hold();
    if (!next && (current || path !== initial)) return;
    const binding = reservedExecution(path);
    const host = record(`${path}.launch.host.json`);
    if ((!host.id && !host.path) || (host.id && host.id !== ctx.sessionManager.getSessionId()) ||
        (host.path && host.path !== ctx.sessionManager.getSessionFile())) return;
    // Only the verified review continuation can advance an existing OMP session.
    if (next) Object.assign(process.env, binding.env);
    current = binding;
    state = 'running';
  });
  pi.on('tool_call', async (_event, ctx) => {
    const binding = current;
    if (state === 'running' && binding && binding.env.SOFTWARE_FACTORY_EXECUTION_DISPATCH === dispatch()) {
      try {
        await executionCommand(factory, ctx.cwd, 'guard', binding);
        if (state === 'running' && current === binding) return;
      } catch {
        // A transient runtime conflict denies this call. Only a fresh successful
        // guard may admit another; session changes and release remain fenced.
      }
    }
    return { block: true, reason: 'Execution is not active for this assignment. Stop and reconcile the original launch.' };
  });
  pi.on('agent_end', async (event, ctx) => {
    if (state !== 'running' || !current || ctx.agent.kind !== 'main' || event.willContinue || event.awaitingAsyncWork ||
        ctx.hasPendingMessages() !== false || !existsSync(current.outcome)) return;
    const last = event.messages.at(-1);
    if (last?.role !== 'assistant' || last.stopReason !== 'stop' || last.content.some(part => part.type === 'toolCall')) return;
    // Fence locally before awaiting the CLI, even if its release response is lost.
    hold();
    try {
      await executionCommand(factory, ctx.cwd, 'release', current);
      state = 'released';
    } catch {
      ctx.ui.notify('Execution release uncertain. Reconcile the original assignment before continuing.', 'warning');
    }
  });
}
