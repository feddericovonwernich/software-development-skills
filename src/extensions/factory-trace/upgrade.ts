import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { randomUUID } from 'node:crypto';
import { dirname, join } from 'node:path';
import { reservedExecution } from './execution';
import { promptAgent, reserveWorkerPane, startAgent } from './runtime';

async function upgrade(factory: string, cwd: string, ...args: string[]) {
  const proc = Bun.spawn(['python3', factory, '--root', cwd, 'upgrade', ...args],
    { env: { ...process.env }, stdout: 'pipe', stderr: 'pipe', signal: AbortSignal.timeout(60_000) });
  const [stdout, stderr, code] = await Promise.all([new Response(proc.stdout).text(), new Response(proc.stderr).text(), proc.exited]);
  if (code !== 0) throw new Error(`Ticket upgrade: ${stderr.trim() || stdout.trim()}; inspect the original before retrying`);
  const report = JSON.parse(stdout);
  if (!report.ok || !report.data) throw new Error('Unverified ticket upgrade response');
  return report.data;
}

// Bind one native process, not just the execution variables inherited by every old host.
export function installUpgradeHost(pi: ExtensionAPI, factory: string) {
  if (!process.env.SOFTWARE_FACTORY_UPGRADE) return;
  pi.on('session_start', async (_event, ctx) => {
    if (ctx.agent.kind !== 'main') return;
    const dispatch = process.env.SOFTWARE_FACTORY_EXECUTION_DISPATCH;
    const path = ctx.sessionManager.getSessionFile();
    try {
      if (!dispatch || !path) throw new Error('Missing original ticket session');
      process.env.SOFTWARE_FACTORY_UPGRADE_INSTANCE = randomUUID();
      await upgrade(factory, ctx.cwd, 'attach', dispatch, '--id', ctx.sessionManager.getSessionId(), '--path', path);
    } catch (error) {
      process.stderr.write(`Cannot attach upgraded ticket host: ${error}\n`);
      process.exit(1);
    }
  });
}

export function installUpgrade(pi: ExtensionAPI, factory: string, parentTrace: () => string) {
  pi.registerTool({
    name: 'factory_resume_ticket',
    label: 'Resume unfinished ticket after upgrade',
    description: 'Inspect and resume the exact stopped ticket session in its original checkout. Never stops a live session or retries a committed prompt.',
    parameters: pi.zod.object({ dispatch: pi.zod.string().regex(/^\/[^\x00-\x1f\x7f]+$/) }).strict(),
    async execute(_toolCallId, { dispatch }, _signal, _update, ctx) {
      const command = (action: string, ...args: string[]) => upgrade(factory, ctx.cwd, action, dispatch, ...args);
      const plan = await command('inspect');
      if (plan.action !== 'resume' && plan.action !== 'prompt') {
        return { content: [{ type: 'text', text: JSON.stringify(plan) }] };
      }
      const trace = parentTrace();
      if (plan.action === 'resume') {
        const pane = await reserveWorkerPane('planning', plan.worktree, process.env.HERDR_WORKSPACE_ID!, async () => []);
        const launch = await command('resume', '--pane', pane);
        if (launch.worktree !== plan.worktree || launch.pane !== pane) throw new Error('Ticket startup target changed');
        const environment = {
          XDG_STATE_HOME: process.env.XDG_STATE_HOME || `${process.env.HOME}/.local/state`,
          SOFTWARE_FACTORY_COMPONENT: 'ticket_orchestrator', SOFTWARE_FACTORY_TRACEPARENT: trace,
          SOFTWARE_FACTORY_PARENT_BUILD: process.env.SOFTWARE_FACTORY_BUILD,
          SOFTWARE_FACTORY_PARENT_SOURCE_REVISION: process.env.SOFTWARE_FACTORY_SOURCE_REVISION,
          SOFTWARE_FACTORY_RUN_ID: launch.run, SOFTWARE_FACTORY_TICKET_ID: launch.ticket,
          SOFTWARE_FACTORY_WORKER_NAME: launch.writer, SOFTWARE_FACTORY_ASSIGNMENT_ID: launch.assignment,
          SOFTWARE_FACTORY_ATTEMPT: launch.attempt, SOFTWARE_FACTORY_DELIVERY_RECORD: launch.record,
          SOFTWARE_FACTORY_FEEDBACK_ROOT: launch.feedback, SOFTWARE_FACTORY_UPGRADE: launch.upgrade_sha256,
          ...reservedExecution(dispatch).env,
        };
        const wrapper = join(dirname(factory), 'software-factory-omp');
        const instructions = `Resume the existing factory delivery as its ticket orchestrator. Use the installed sdlc-herdr-orchestrator skill and ${factory}. ` +
          `Run run inspect and run resume-check on ${launch.record} before acting. Never initialize or transfer the delivery. ` +
          'Reconcile outstanding assignments and reviews on this same dispatch, preserving completed work and retry history. ' +
          'Use assignment submit-ticket or block-ticket for the original handoff. Never edit coordination records.';
        const args = [...Object.entries(environment).map(([key, value]) => `${key}=${value}`), wrapper,
          `--resume=${launch.session.path ?? launch.session.id}`, `--append-system-prompt=${instructions}`];
        const quote = (s: string) => {
          if (/[\x00-\x1f\x7f]/.test(s)) throw new Error('Unsafe ticket launch argument');
          return `'${s.replaceAll("'", "'\\''")}'`;
        };
        await startAgent(launch.worktree, pane, launch.writer, `exec env ${args.map(quote).join(' ')}`, launch.session.id);
      }
      const target = await command('prompt');
      await promptAgent(target.worktree, target.pane, target.session.id,
        `Resume the unfinished original dispatch ${dispatch} after the factory upgrade. Reconcile retained work and complete its assigned handoff.`,
        { path: target.session.path, pane: target.pane });
      return { content: [{ type: 'text', text: JSON.stringify({ ...target, action: 'submitted' }) }] };
    },
  });
}
