import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { createHash } from 'node:crypto';
import { lstatSync, readFileSync, realpathSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { agentName } from './records';

function read(path: string) {
  if (realpathSync(path) !== path || !lstatSync(path).isFile()) throw new Error('Unsafe worker record');
  return readFileSync(path);
}
const sha = (bytes: Buffer) => createHash('sha256').update(bytes).digest('hex');
const absent = (path: string) => !lstatSync(path, { throwIfNoEntry: false });

export function workerPrompt(dispatch: string, reviewer: boolean) {
  const task = reviewer
    ? 'Review only the assigned packet. Submit your decision with factory_submit_verdict.'
    : 'Create or edit the work files authorized by the dispatch. Publish evidence and outcomes only through the factory submission tools.';
  return `Call factory_assignment_context for ${dispatch}. ${task} Reply only with the assigned outcome path and status.`;
}

// Only the successful native complete/block/verdict operation may call the returned function.
export function installRetirement(pi: ExtensionAPI, dispatch: string) {
  const { HERDR_PANE_ID: pane, HERDR_WORKSPACE_ID: workspace, SOFTWARE_FACTORY_WORKER_NAME: name,
    SOFTWARE_FACTORY_ASSIGNMENT_ID: assignment, SOFTWARE_FACTORY_ASSIGNMENT_ROLE: role,
    SOFTWARE_FACTORY_REVIEW_MODE: mode } = process.env;
  const reviewer = role === 'reviewer';
  const lane = reviewer ? (mode === 'fresh' ? 'fresh-b' : mode === 'independent' ? mode : undefined)
    : role === 'planner' ? 'author' : role;
  const ids = process.argv.filter(arg => arg.startsWith('--session-id='));
  const session = ids[0]?.slice('--session-id='.length);
  const outcome = join(dirname(dispatch), reviewer ? 'verdict.md' : 'outcome.md');
  const claim = `${dispatch}.launch.json`, receipt = `${outcome}.receipt.json`;
  let disabled = process.env.HERDR_ENV !== '1' || !pane || !workspace || !name || !assignment ||
    process.env.SOFTWARE_FACTORY_COMPONENT !== 'worker' || process.env.SOFTWARE_FACTORY_DISPATCH !== dispatch ||
    !!process.env.SOFTWARE_FACTORY_REVIEW_START || mode === 'contextual' || !lane ||
    (!reviewer && !['author', 'fixer', 'verifier'].includes(lane)) || ids.length !== 1 ||
    !session || !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(session);
  let file: string | undefined, dispatchHash: string, launch: Buffer;
  let original: { receipt: Buffer; digest: string } | undefined;
  let prompted = false, ending = false;
  const disable = () => { disabled = true; };
  pi.on('session_switch', disable);
  pi.on('session_branch', disable);
  pi.on('session_tree', disable);
  pi.on('session_clear', disable);
  pi.on('session_shutdown', disable);
  pi.on('session_start', (_, ctx) => {
    if (disabled) return;
    try {
      const manager = ctx.sessionManager;
      if (file || ctx.agent.kind !== 'main' || !ctx.hasUI || manager.getSessionId() !== session ||
          manager.getBranch().some(entry => entry.type === 'message') || !absent(outcome) || !absent(receipt)) return disable();
      launch = read(claim);
      const owner = JSON.parse(launch.toString());
      if (owner.dispatch !== dispatch || owner.outcome !== outcome || owner.name !== name || owner.assignment !== assignment ||
          owner.state === 'unknown' || owner.status === 'unknown') return disable();
      dispatchHash = sha(read(dispatch));
      file = manager.getSessionFile();
      if (!file) disable();
    } catch { disable(); }
  });
  pi.on('before_agent_start', (event, ctx) => {
    if (disabled) return;
    if (!file || prompted || event.reason !== 'prompt' || event.images?.length ||
        event.prompt !== workerPrompt(dispatch, reviewer)) return disable();
    // Observe only; never consume or send terminal input.
    ctx.ui.onTerminalInput(() => { disable(); return undefined; });
    prompted = true;
  });
  pi.on('input', () => { if (prompted) disable(); });
  pi.on('agent_start', () => { if (ending) disable(); });
  pi.on('agent_end', (event, ctx) => {
    if (disabled || ending || event.willContinue || event.awaitingAsyncWork) return;
    ending = true;
    const last = event.messages.at(-1);
    if (!original || !pane || last?.role !== 'assistant' || last.stopReason !== 'stop' ||
        last.content.some(part => part.type === 'toolCall') || ctx.hasPendingMessages() !== false) return disable();
    const saved = original;
    // Let the Herdr extension receive this same event and publish its debounced idle state.
    void (async () => {
      const wait = await pi.exec('herdr', ['agent', 'wait', pane, '--timeout', '3000']);
      if (wait.code !== 0 || disabled) return;
      const result = await pi.exec('herdr', ['agent', 'get', pane]);
      if (result.code !== 0 || disabled) return;
      const agent = JSON.parse(result.stdout).result.agent;
      const ref = agent.agent_session;
      if (agent.name !== agentName(name, pane) || agent.pane_id !== pane || agent.workspace_id !== workspace || agent.focused !== false ||
          agent.agent_status !== 'done' || ref.source !== 'herdr:omp' || ref.agent !== 'omp' ||
          !((ref.kind === 'id' && ref.value === session) || (ref.kind === 'path' && ref.value === file))) return;
      const manager = ctx.sessionManager;
      if (manager.getSessionId() !== session || manager.getSessionFile() !== file ||
          !ctx.isIdle() || ctx.hasPendingMessages() !== false || ctx.ui.getEditorText() !== '' ||
          !absent(`${dispatch}.settled.md`) || !launch.equals(read(claim)) || sha(read(dispatch)) !== dispatchHash ||
          !saved.receipt.equals(read(receipt)) || sha(read(outcome)) !== saved.digest) return;
      ctx.shutdown();
    })().catch(disable);
  });
  return (path: string, digest: string) => {
    if (disabled) return;
    try {
      if (!prompted || ending || original || path !== outcome || sha(read(path)) !== digest) return disable();
      const bytes = read(receipt);
      const { identity, operation, dispatch_sha256, outcome_sha256 } = JSON.parse(bytes.toString());
      if (operation !== (reviewer ? 'verdict' : 'outcome') || identity.assignment !== assignment || identity.writer !== name ||
          identity.role !== lane || identity.outcome !== outcome || dispatch_sha256 !== dispatchHash || outcome_sha256 !== digest) return disable();
      original = { receipt: bytes, digest };
    } catch { disable(); }
  };
}
