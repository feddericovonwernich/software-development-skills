import { context, isSpanContextValid, ROOT_CONTEXT, trace } from '@opentelemetry/api';
import type { Span } from '@opentelemetry/api';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { W3CTraceContextPropagator } from '@opentelemetry/core';
import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../../', import.meta.url));
const wrapper = `${root}bin/software-factory-omp`;
const skill = `${root}skills/software-development/sdlc-herdr-orchestrator/SKILL.md`;
const quote = (value: string) => {
  if (/[\x00-\x1f\x7f]/.test(value)) throw new Error('Control characters cannot be sent to a Herdr pane');
  return `'${value.replaceAll("'", "'\\''")}'`;
};
const modelArg = (model?: string) => model === undefined ? '' : ` ${quote(`--model=${model}`)}`;

function parentTrace(): string {
  if (process.env.HERDR_ENV !== '1' || !process.env.SOFTWARE_FACTORY_RUN_ID) throw new Error('Factory Herdr session and run ID are required');
  const span = trace.getSpan(context.active());
  if (!span || !isSpanContextValid(span.spanContext())) throw new Error('No active orchestrator trace span');
  const carrier: Record<string, string> = {};
  propagator.inject(context.active(), carrier, { set: (c: Record<string, string>, k: string, v: string) => { c[k] = v; } });
  if (!carrier.traceparent) throw new Error('Could not propagate orchestrator trace context');
  return carrier.traceparent;
}

async function startAgent(pane: string, name: string, command: string): Promise<void> {
  await herdr(['pane', 'run', pane, command]);
  const deadline = Date.now() + 30_000;
  while (Date.now() < deadline) {
    try {
      const info: { result: { agent: { agent_status: string } } } = JSON.parse(await herdr(['agent', 'get', pane]));
      if (info.result.agent.agent_status === 'blocked') throw new Error('Worker is blocked during startup');
      if (info.result.agent.agent_status === 'idle' || info.result.agent.agent_status === 'done') {
        await herdr(['agent', 'rename', pane, name]);
        return;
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

// A workspace has one ticket orchestrator. Serialize its parallel launches through
// pane creation so a pending agent counts toward the limit before it starts.
let workerLayout = Promise.resolve();
function reserveWorkerPane(role: string | undefined, cwd: string, env: string[]): Promise<string> {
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
    const split: { result: { pane: { pane_id: string } } } = JSON.parse(await herdr([
      'pane', 'split', target, '--direction', panes.length === 1 ? 'right' : 'down', '--cwd', cwd, ...env, '--no-focus',
    ]));
    return split.result.pane.pane_id;
  });
  workerLayout = reserve.then(() => {}, () => {});
  return reserve;
}

export default function (pi: ExtensionAPI) {
  const traceparent = process.env.SOFTWARE_FACTORY_TRACEPARENT;
  let installed = false;
  let workerSpan: Span | undefined;
  if (traceparent) {
    const workerName = process.env.SOFTWARE_FACTORY_WORKER_NAME;
    if (!workerName || !/^[a-z][a-z0-9_-]{0,31}$/.test(workerName)) throw new Error('Invalid software factory worker name');
    const parent = propagator.extract(ROOT_CONTEXT, { traceparent }, getter);
    const remote = trace.getSpanContext(parent);
    if (!remote || !isSpanContextValid(remote)) throw new Error('Invalid software factory trace parent');
    pi.on('before_agent_start', () => {
      if (installed) return;
      workerSpan = trace.getTracer('@software-factory/worker').startSpan(`worker ${workerName}`, {
        attributes: { 'gen_ai.agent.name': workerName, 'software_factory.worker.name': workerName, ...(process.env.SOFTWARE_FACTORY_TICKET_ID ? { 'software_factory.ticket.id': process.env.SOFTWARE_FACTORY_TICKET_ID } : {}) },
      }, parent);
      const workerContext = trace.setSpan(parent, workerSpan);
      // ponytail: process-wide fallback parents every worker turn; replace when OMP supports remote root contexts.
      class RemoteParentManager extends AsyncLocalStorageContextManager {
        active() {
          const active = super.active();
          return trace.getSpanContext(active) ? active : workerContext;
        }
      }
      context.disable();
      if (!context.setGlobalContextManager(new RemoteParentManager().enable())) throw new Error('Could not install worker trace context');
      installed = true;
    });
    pi.on('session_shutdown', () => { workerSpan?.end(); });
  }

  pi.registerTool({
    name: 'herdr_spawn',
    label: 'Start traced Herdr worker',
    description: 'Start a fresh traced OMP worker in a role tab in the current Herdr workspace and prompt it to follow a dispatch file. Role is planning, implementation (default), or review. Each tab holds at most four worker panes.',
    parameters: pi.zod.object({
      name: pi.zod.string().regex(/^[a-z][a-z0-9_-]{0,31}$/),
      dispatch: pi.zod.string().min(1),
      model: pi.zod.string().regex(/^[\w.-]+\/[^\s\x00-\x1f\x7f]+$/).optional(),
      role: pi.zod.string().regex(/^(planning|implementation|review)$/).optional(),
    }),
    async execute(_toolCallId, params, _signal, _update, ctx) {
      const traceparent = parentTrace();
      const command = `exec ${quote(wrapper)}${modelArg(params.model)}`;
      const state = process.env.XDG_STATE_HOME || `${process.env.HOME}/.local/state`;
      const env = ['--env', `XDG_STATE_HOME=${state}`, '--env', `SOFTWARE_FACTORY_RUN_ID=${process.env.SOFTWARE_FACTORY_RUN_ID}`, '--env', `SOFTWARE_FACTORY_TRACEPARENT=${traceparent}`, '--env', `SOFTWARE_FACTORY_WORKER_NAME=${params.name}`];
      if (process.env.SOFTWARE_FACTORY_TICKET_ID) env.push('--env', `SOFTWARE_FACTORY_TICKET_ID=${process.env.SOFTWARE_FACTORY_TICKET_ID}`);
      const pane = await reserveWorkerPane(params.role, ctx.cwd, env);
      let promptAttempted = false;
      try {
        await startAgent(pane, params.name, command);
        promptAttempted = true;
        await herdr(['agent', 'prompt', params.name, prompt(params.dispatch)]);
        return { content: [{ type: 'text', text: JSON.stringify({ name: params.name, pane }) }] };
      } catch (error) {
        if (!promptAttempted) {
          try { await herdr(['pane', 'close', pane]); } catch { /* Preserve the original failure and pane identity. */ }
        }
        throw new Error(`Worker ${params.name} in pane ${pane}: ${detail(error)}${promptAttempted ? '; inspect before retrying' : ''}`);
      }
    },
  });

  pi.registerTool({
    name: 'herdr_ticket_spawn',
    label: 'Start traced ticket orchestrator',
    description: 'Create a worktree-backed Herdr workspace, or retry in a verified existing workspace using all three workspace, pane and worktree identifiers.',
    parameters: pi.zod.object({
      name: pi.zod.string().regex(/^[a-z][a-z0-9_-]{0,31}$/),
      ticket: pi.zod.string().min(1),
      repository: pi.zod.string().min(1),
      branch: pi.zod.string().min(1),
      base: pi.zod.string().min(1),
      dispatch: pi.zod.string().min(1),
      model: pi.zod.string().regex(/^[\w.-]+\/[^\s\x00-\x1f\x7f]+$/).optional(),
      workspace: pi.zod.string().min(1).optional(),
      pane: pi.zod.string().min(1).optional(),
      worktree: pi.zod.string().min(1).optional(),
    }),
    async execute(_toolCallId, params) {
      const identifiers = [params.workspace, params.pane, params.worktree];
      if (identifiers.some(value => value !== undefined) && identifiers.some(value => !value)) throw new Error('Retry requires workspace, pane and worktree together');
      const traceparent = parentTrace();
      const model = modelArg(params.model);
      const state = process.env.XDG_STATE_HOME || `${process.env.HOME}/.local/state`;
      const env = [
        `XDG_STATE_HOME=${state}`,
        `SOFTWARE_FACTORY_RUN_ID=${process.env.SOFTWARE_FACTORY_RUN_ID}`,
        `SOFTWARE_FACTORY_TRACEPARENT=${traceparent}`,
        `SOFTWARE_FACTORY_WORKER_NAME=${params.name}`,
        `SOFTWARE_FACTORY_TICKET_ID=${params.ticket}`,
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
        const splitArgs = ['pane', 'split', '--pane', params.pane, '--direction', 'right', '--cwd', worktree];
        for (const value of env) splitArgs.push('--env', value);
        let split: { result: { pane: { pane_id: string, workspace_id: string } } };
        try {
          split = JSON.parse(await herdr([...splitArgs, '--no-focus']));
        } catch (error) {
          throw new Error(`Could not confirm split in workspace ${workspace}: ${detail(error)}; inspect before retrying`);
        }
        pane = split.result.pane.pane_id;
        if (split.result.pane.workspace_id !== workspace || pane === params.pane) throw new Error(`Unexpected split pane ${pane}; workspace ${workspace} preserved; inspect before retrying`);
      } else {
        const created: { result: { workspace: { workspace_id: string }, root_pane: { pane_id: string }, worktree: { path: string } } } = JSON.parse(await herdr(['worktree', 'create', '--cwd', params.repository, '--branch', params.branch, '--base', params.base, '--label', params.name, '--no-focus']));
        workspace = created.result.workspace.workspace_id;
        pane = created.result.root_pane.pane_id;
        worktree = created.result.worktree.path;
      }
      let promptAttempted = false;
      try {
        const instructions = `Use the sdlc-herdr-orchestrator skill. Read its instructions at ${skill} and follow them for this session.`;
        await startAgent(pane, params.name, `exec env ${env.map(quote).join(' ')} ${quote(wrapper)}${model} --append-system-prompt ${quote(instructions)}`);
        promptAttempted = true;
        await herdr(['agent', 'prompt', params.name, prompt(params.dispatch)]);
        return { content: [{ type: 'text', text: JSON.stringify({ name: params.name, ticket: params.ticket, workspace, pane, worktree }) }] };
      } catch (error) {
        throw new Error(`Ticket ${params.ticket} in workspace ${workspace}, pane ${pane}, worktree ${worktree}: ${detail(error)}${promptAttempted ? '; inspect before retrying' : '; workspace and worktree preserved'}`);
      }
    },
  });
}
