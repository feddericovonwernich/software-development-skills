import { FACTORY, runProgram } from './cli';


type Agent = {
  pane_id: string; workspace_id: string; cwd: string; agent_status: string; focused?: boolean; agent?: string;
  agent_session?: { source: string; agent: string; kind: string; value: string };
};

// A harness as records and the CLI name it: undefined for OMP, the default (ADR-027).
export const nonDefault = (harness?: string) => harness && harness !== 'omp' ? harness : undefined;
// The harness this lane runs on, as its launcher names it.
export const ownHarness = () => nonDefault(process.env.SOFTWARE_FACTORY_HARNESS);
// How messages name a harness.
export const harnessLabel = (harness?: string) => nonDefault(harness) === 'claude' ? 'Claude Code' : nonDefault(harness) ?? 'OMP';

// Whether Herdr's row shows the session: its reference, from Herdr's integration for the harness, names it.
// Herdr reports no reference for a harness whose integration is not installed (Claude Code); the CLI then
// identified the session by its process, and the row must at least show that harness's agent.
function shows(agent: Agent, id: string, path: string | undefined, harness = 'omp') {
  const ref = agent.agent_session;
  if (!ref) return harness !== 'omp' && agent.agent === harness;
  return ref.source === `herdr:${harness}` && ref.agent === harness && !!ref.value &&
    (ref.kind === 'id' ? ref.value === id : ref.kind === 'path' && (!path || ref.value === path));
}

async function herdr(args: string[]): Promise<string> {
  const proc = Bun.spawn(['herdr', ...args], { stdout: 'pipe', stderr: 'pipe', signal: AbortSignal.timeout(30_000) });
  const [stdout, stderr, code] = await Promise.all([new Response(proc.stdout).text(), new Response(proc.stderr).text(), proc.exited]);
  if (code !== 0) throw new Error(`herdr ${args[0]} failed: ${stderr.trim()}`);
  return stdout;
}

// The CLI resolves mixed ID/path references, duplicates, and checkout identity from one inventory.
export async function locate(cwd: string, pane: string, id: string, path?: string, signal?: AbortSignal, harness?: string) {
  const args = ['--root', cwd, 'runtime', 'locate', pane, '--id', id];
  if (path) args.push('--path', path);
  if (harness) args.push('--harness', harness);
  const { stdout, stderr, code } = await runProgram(FACTORY, args, { env: { ...process.env }, signal, timeout: 10_000 });
  if (code !== 0 || signal?.aborted) throw new Error(stderr.trim() || 'Could not resolve the assigned runtime');
  const { ok, data } = JSON.parse(stdout);
  const agent: Agent | null = data?.agent;
  if (!ok || !data || (agent && (agent.cwd !== cwd || agent.pane_id !== data.pane || agent.agent_status !== data.status ||
      !shows(agent, id, path, harness)))) {
    throw new Error('Conflicting runtime observation');
  }
  return { status: data.status as string, agent };
}

export async function idleHost(cwd: string, pane: string, id: string, path?: string, signal?: AbortSignal, harness?: string) {
  const { status, agent } = await locate(cwd, pane, id, path, signal, harness);
  if (!agent || !['idle', 'done'].includes(status)) {
    throw new Error(`No unique idle ${harnessLabel(harness)} session in the assigned checkout`);
  }
  return agent;
}

export async function startAgent(cwd: string, pane: string, name: string, command: string, session?: string, harness?: string) {
  await herdr(['pane', 'run', pane, command]);
  const deadline = Date.now() + 30_000;
  while (Date.now() < deadline) {
    let agent: Agent | null = null;
    if (session) {
      agent = (await locate(cwd, pane, session, undefined, undefined, harness)).agent;
    } else {
      try { agent = JSON.parse(await herdr(['agent', 'get', pane])).result.agent; }
      catch (error) {
        if (!(error instanceof Error) || !error.message.includes('agent_not_found')) throw error;
      }
    }
    if (agent?.agent_status === 'blocked') throw new Error('Worker is blocked during startup');
    if (agent && ['idle', 'done'].includes(agent.agent_status)) {
      const route = session ? agent.pane_id : pane;
      // The session's Herdr name is the name the factory gave it, its writer identity (ADR-044).
      await herdr(['agent', 'rename', route, name]);
      return agent;
    }
    await Bun.sleep(250);
  }
  throw new Error('Worker did not become ready');
}

export async function promptAgent(cwd: string, pane: string, session: string, message: string,
  expected?: { path?: string; pane: string }, harness?: string) {
  const agent = await idleHost(cwd, pane, session, expected?.path, undefined, harness);
  if (expected && agent.pane_id !== expected.pane) {
    throw new Error(`Selected ${harnessLabel(harness)} target changed before submission`);
  }
  await herdr(['agent', 'prompt', agent.pane_id, message]);
  return agent;
}

export function promptLegacy(name: string, message: string) {
  return herdr(['agent', 'prompt', name, message]);
}

// Refuse a name another live Herdr agent holds, before anything is claimed or started: the factory never renames a
// session to make room for another (ADR-044).
export async function requireUnusedName(name: string) {
  let holder: Agent | undefined;
  try {
    holder = JSON.parse(await herdr(['agent', 'get', name])).result.agent;
  } catch (error) {
    if (error instanceof Error && error.message.includes('agent_not_found')) return;
    throw error;
  }
  throw new Error(`Herdr agent ${name} is already live in pane ${holder?.pane_id ?? 'unknown'}; stop that session before starting another under its name`);
}

export async function closeUnsubmitted(cwd: string, pane: string, session?: string, harness?: string) {
  const route = session ? (await idleHost(cwd, pane, session, undefined, undefined, harness)).pane_id : pane;
  await herdr(['pane', 'close', route]);
}

export function waitForAgent(pane: string, timeout: number, signal: AbortSignal) {
  return Bun.spawn(['herdr', 'agent', 'wait', pane, '--timeout', String(timeout)],
    { stdout: 'ignore', stderr: 'ignore', signal }).exited;
}

// A ticket's workspace is labelled with its ticket ID (ADR-044).
// One that starts over names the commit it starts from, and not only the branch it goes into (ADR-047).
export async function createDelivery(params: { repository: string; branch: string; base: string; base_revision?: string; ticket: string }) {
  const { result } = JSON.parse(await herdr(['worktree', 'create', '--cwd', params.repository,
    '--branch', params.branch, '--base', params.base_revision ?? params.base, '--label', params.ticket, '--no-focus']));
  return { workspace: result.workspace.workspace_id, pane: result.root_pane.pane_id, worktree: result.worktree.path };
}

export async function splitDelivery(workspace: string, pane: string, worktree: string, env: string[]) {
  const current = JSON.parse(await herdr(['workspace', 'get', workspace])).result.workspace;
  const parent = JSON.parse(await herdr(['pane', 'get', pane])).result.pane;
  if (current.workspace_id !== workspace || !current.worktree?.is_linked_worktree ||
      current.worktree.checkout_path !== worktree || parent.pane_id !== pane || parent.workspace_id !== workspace) {
    throw new Error('Retry workspace, pane and worktree do not match Herdr metadata');
  }
  const split = JSON.parse(await herdr(['pane', 'split', '--pane', pane, '--direction', 'right', '--cwd', worktree,
    ...env.flatMap(value => ['--env', value]), '--no-focus'])).result.pane;
  if (!split.pane_id || split.workspace_id !== workspace || split.pane_id === pane) throw new Error('Unexpected split pane');
  return split.pane_id;
}

// Serialize parallel launches through pane creation so a pending agent counts toward the tab limit.
let workerLayout = Promise.resolve();
export function reserveWorkerPane(role: string | undefined, cwd: string, workspace: string, beforeCreate: () => Promise<string[]>) {
  const reserve = workerLayout.then(async () => {
    if (!workspace) throw new Error('Herdr caller workspace is required');
    const label = role === 'planning' ? 'Planning' : role === 'review' ? 'Review' : 'Implementation';
    const suffix = new RegExp(`^${label} ([2-9]|[1-9]\\d+)$`);
    const listed: { tabs: { label: string; tab_id: string; pane_count: number }[] } =
      JSON.parse(await herdr(['tab', 'list', '--workspace', workspace])).result;
    const tabs = listed.tabs.flatMap(tab => {
      const number = tab.label === label ? 1 : Number(suffix.exec(tab.label)?.[1]);
      return number ? [{ ...tab, number }] : [];
    }).sort((a, b) => a.number - b.number);
    const available = tabs.find(tab => tab.pane_count > 0 && tab.pane_count < 4);
    if (!available) {
      const next = (tabs.at(-1)?.number ?? 0) + 1;
      const env = await beforeCreate();
      const created = JSON.parse(await herdr([
        'tab', 'create', '--workspace', workspace, '--label', next === 1 ? label : `${label} ${next}`, '--cwd', cwd, ...env, '--no-focus',
      ]));
      return created.result.root_pane.pane_id as string;
    }
    const listedPanes: { panes: { tab_id: string; pane_id: string }[] } =
      JSON.parse(await herdr(['pane', 'list', '--workspace', workspace])).result;
    const first = listedPanes.panes.find(pane => pane.tab_id === available.tab_id);
    if (!first) throw new Error('Worker tab no longer has its expected panes');
    const layout: { panes: { pane_id: string; rect: { x: number; y: number } }[] } =
      JSON.parse(await herdr(['pane', 'layout', '--pane', first.pane_id])).result.layout;
    if (layout.panes.length !== available.pane_count) throw new Error('Worker tab layout changed before reservation');
    const panes = layout.panes.sort((a, b) => a.rect.x - b.rect.x || a.rect.y - b.rect.y);
    const target = (panes.length === 3 ? panes.at(-1)! : panes[0]).pane_id;
    const env = await beforeCreate();
    const split = JSON.parse(await herdr([
      'pane', 'split', target, '--direction', panes.length === 1 ? 'right' : 'down', '--cwd', cwd, ...env, '--no-focus',
    ]));
    return split.result.pane.pane_id as string;
  });
  workerLayout = reserve.then(() => {}, () => {});
  return reserve;
}
