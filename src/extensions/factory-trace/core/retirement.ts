import { createHash } from 'node:crypto';
import { lstatSync, readFileSync, realpathSync } from 'node:fs';
import type { Host } from './host';
import { idleHost, waitForAgent } from './runtime';
import { components, isChecker, laneFor, launchClaim, outcomeFor, receiptPath, roles, settlementPath, writerLanes } from './vocabulary';

function read(path: string) {
  if (realpathSync(path) !== path || !lstatSync(path).isFile()) throw new Error('Unsafe worker record');
  return readFileSync(path);
}
const sha = (bytes: Buffer) => createHash('sha256').update(bytes).digest('hex');
const absent = (path: string) => !lstatSync(path, { throwIfNoEntry: false });

export function workerPrompt(dispatch: string, reviewer: boolean, mode?: string) {
  const task = isChecker(mode)
    ? 'Rule on the assigned packet only. Submit one state for every claim with factory_submit_ruling.'
    : reviewer
    ? 'Review only the assigned packet. Submit your decision with factory_submit_verdict.'
    : 'It returns your task: carry it out, then use factory_submit_outcome, or factory_report_blocker if you cannot.';
  return `Call factory_assignment_context for ${dispatch}. ${task} Reply only with the assigned outcome path and status.`;
}

// Only the successful native complete/block/verdict operation may call the returned function.
export function installRetirement(host: Host, dispatch: string) {
  const { HERDR_PANE_ID: pane, HERDR_WORKSPACE_ID: workspace, SOFTWARE_FACTORY_WORKER_NAME: name,
    SOFTWARE_FACTORY_ASSIGNMENT_ID: assignment, SOFTWARE_FACTORY_ASSIGNMENT_ROLE: role,
    SOFTWARE_FACTORY_REVIEW_MODE: mode } = process.env;
  const reviewer = role === roles.reviewer;
  const lane = laneFor(role, mode);
  const ids = process.argv.filter(arg => arg.startsWith('--session-id='));
  const session = ids[0]?.slice('--session-id='.length);
  const outcome = outcomeFor(dispatch, reviewer);
  const claim = launchClaim(dispatch), receipt = receiptPath(outcome);
  let disabled = process.env.HERDR_ENV !== '1' || !pane || !workspace || !name || !assignment ||
    process.env.SOFTWARE_FACTORY_COMPONENT !== components.worker || process.env.SOFTWARE_FACTORY_DISPATCH !== dispatch ||
    !!process.env.SOFTWARE_FACTORY_REVIEW_START || mode === 'contextual' || !lane ||
    (!reviewer && !writerLanes.includes(lane)) || ids.length !== 1 ||
    !session || !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(session);
  let file: string | undefined, dispatchHash: string, launch: Buffer;
  let original: { receipt: Buffer; digest: string } | undefined;
  let prompted = false, ending = false;
  const disable = () => { disabled = true; };
  host.on('sessionSwitch', disable);
  host.on('sessionBranch', disable);
  host.on('sessionTree', disable);
  host.on('sessionClear', disable);
  host.on('sessionShutdown', disable);
  host.on('sessionStart', (_, ctx) => {
    if (disabled) return;
    try {
      const manager = ctx.session;
      if (file || ctx.agentKind !== 'main' || !ctx.interactive || manager.id() !== session ||
          manager.branch().some(entry => entry.type === 'message') || !absent(outcome) || !absent(receipt)) return disable();
      launch = read(claim);
      const owner = JSON.parse(launch.toString());
      if (owner.dispatch !== dispatch || owner.outcome !== outcome || owner.name !== name || owner.assignment !== assignment ||
          owner.state === 'unknown' || owner.status === 'unknown') return disable();
      dispatchHash = sha(read(dispatch));
      file = manager.file();
      if (!file) disable();
    } catch { disable(); }
  });
  host.on('beforeAgentStart', (event, ctx) => {
    if (disabled) return;
    if (!file || prompted || event.reason !== 'prompt' || event.images?.length ||
        event.prompt !== workerPrompt(dispatch, reviewer, mode)) return disable();
    // Observe only; never consume or send terminal input.
    ctx.ui.onTerminalInput!(() => { disable(); return undefined; });
    prompted = true;
  });
  host.on('userInput', () => { if (prompted) disable(); });
  host.on('agentStart', () => { if (ending) disable(); });
  host.on('agentEnd', (event, ctx) => {
    if (disabled || ending || event.willContinue || event.awaitingAsyncWork) return;
    ending = true;
    const last = event.messages.at(-1);
    if (!original || !pane || last?.role !== 'assistant' || last.stopReason !== 'stop' ||
        last.content.some(part => part.type === 'toolCall') || ctx.pendingMessages() !== false) return disable();
    const saved = original;
    // Let the Herdr extension receive this same event and publish its debounced idle state.
    void (async () => {
      const signal = AbortSignal.timeout(10_000);
      await waitForAgent(pane, 3000, signal);
      if (disabled || !session || !file) return;
      const agent = await idleHost(ctx.cwd, pane, session, file, signal);
      if (disabled || agent.focused !== false || agent.agent_status !== 'done') return;
      const manager = ctx.session;
      if (manager.id() !== session || manager.file() !== file ||
          !ctx.idle() || ctx.pendingMessages() !== false || ctx.ui.editorText() !== '' ||
          !absent(settlementPath(dispatch)) || !launch.equals(read(claim)) || sha(read(dispatch)) !== dispatchHash ||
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
