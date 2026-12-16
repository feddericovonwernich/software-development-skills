import { createHash } from 'node:crypto';
import { lstatSync, mkdirSync, readFileSync, readlinkSync, realpathSync, writeFileSync } from 'node:fs';
import { dirname, isAbsolute, join } from 'node:path';
import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { digest, fingerprint, id, ordinal } from './records';
import type { Agent } from './runtime';

export type ReviewParams = {
  name: string; assignment_id: string; attempt: string; gate: string; round: string; review_scope: string;
  review_pair_id: string; review_binding_id: string; dispatch: string; verdict: string; audit_manifest?: string;
  restart_from?: string; restart_approval?: string; preceding_verdict_digest?: string;
};
type NextParams = ReviewParams & { pane?: string; host_session_id?: string;
  preceding_assignment_id?: string; preceding_attempt?: string };
type Assignment = ReviewParams & { run: string; ticket: string; series: string; dispatch_digest: string; host_start: string;
  audit_digest?: string; preceding_assignment_id?: string; preceding_attempt?: string; preceding_reservation_digest?: string;
  restart_reason?: 'pane_lost' | 'owner_approved'; restart_approval_digest?: string };
export type Reservation = { path: string; assignment: Assignment; digest: string };
type HostTarget = { pane: string; name: string; session: string; workspace: string };
type ProcessInstance = { pid: number; start: string; scope: string };
type Host = HostTarget & { sessionFile?: string; instance: ProcessInstance; reservationDigest: string };
type Receipt = Host & { assignment: Assignment; hostDigest: string; turn: string; verdictDigest?: string };
type Attributes = Record<string, string | number>;
type Finish = (attributes?: Attributes) => void;
const marker = 'Factory review assignment ';
const hash = (data: string | Buffer) => createHash('sha256').update(data).digest('hex');
const sha = (path: string) => hash(readFileSync(path));
const read = <T>(path: string): T => JSON.parse(readFileSync(path, 'utf8'));
function reserve(path: string, data: unknown) {
  const text = JSON.stringify(data);
  writeFileSync(path, text, { flag: 'wx', mode: 0o600 });
  return text;
}
const settledPath = (dir: string, id: string, attempt: string) => join(dir, `${id}.${attempt}.settled.json`);
const nextPath = (dir: string, id: string, attempt: string) => join(dir, `${id}.${attempt}.next.json`);

function absent(path: string): boolean {
  try { lstatSync(path); return false; } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return true;
    throw error;
  }
}

function fileIn(root: string, path: string, destination = false): string {
  if (!isAbsolute(path) || /[\x00-\x1f\x7f]/.test(path) || !path.startsWith(`${root}/`) ||
      (destination ? join(realpathSync(dirname(path)), path.split('/').at(-1)!) : realpathSync(path)) !== path ||
      (!destination && !lstatSync(path).isFile())) {
    throw new Error('Review paths must be canonical and inside the recorded delivery run');
  }
  return path;
}

function runRoot(cwd: string, run: string) {
  const root = join(realpathSync(cwd), '.sdlc/orchestrations', run);
  if (realpathSync(root) !== root) throw new Error('Review requires the original delivery run root');
  return root;
}

function review(cwd: string, params: ReviewParams) {
  const run = process.env.SOFTWARE_FACTORY_RUN_ID;
  const ticket = process.env.SOFTWARE_FACTORY_TICKET_ID;
  if (!run || !id.test(run) || !ticket || !id.test(ticket)) throw new Error('Factory run and ticket are required for contextual continuity');
  const root = runRoot(cwd, run);
  const { name, assignment_id, attempt, gate, round, review_scope, review_pair_id, review_binding_id } = params;
  if (!name || !/^[a-z][a-z0-9_-]{0,31}$/.test(name) ||
      ![assignment_id, gate, review_scope].every(value => value && id.test(value)) || !ordinal.test(attempt) || !ordinal.test(round) ||
      !digest.test(review_pair_id) || !digest.test(review_binding_id)) throw new Error('Incomplete contextual review assignment');
  const series = fingerprint(run, ticket, gate, review_scope);
  const dir = join(root, 'review-control', series);
  const dispatch = fileIn(root, params.dispatch);
  const verdict = fileIn(root, params.verdict, true);
  const audit_manifest = params.audit_manifest && fileIn(root, params.audit_manifest);
  const assignment: Assignment = { name, assignment_id, attempt, gate, round, review_scope, review_pair_id, review_binding_id,
    run, ticket, series, host_start: join(dir, 'start.json'), dispatch, verdict, dispatch_digest: sha(dispatch),
    ...(audit_manifest ? { audit_manifest, audit_digest: sha(audit_manifest) } : {}) };
  return { assignment, dir, root };
}

function checkInputs(root: string, a: Assignment) {
  if (sha(fileIn(root, a.dispatch)) !== a.dispatch_digest ||
      (a.audit_manifest && sha(fileIn(root, a.audit_manifest)) !== a.audit_digest)) {
    throw new Error('Review dispatch or audit manifest differs from the reservation');
  }
}

function readReservation(dir: string, path: string): Reservation {
  const text = readFileSync(fileIn(dir, path), 'utf8');
  return { path, assignment: JSON.parse(text), digest: hash(text) };
}

function follows(a: Assignment, prior: Assignment) {
  return a.series === prior.series && a.run === prior.run && a.ticket === prior.ticket &&
    (Number(a.round) > Number(prior.round) || (a.round === prior.round && Number(a.attempt) > Number(prior.attempt) &&
      a.review_binding_id === prior.review_binding_id && a.review_pair_id === prior.review_pair_id)) &&
    (a.assignment_id !== prior.assignment_id || a.attempt !== prior.attempt) &&
    a.dispatch !== prior.dispatch && a.verdict !== prior.verdict;
}

function latest(dir: string, a: Assignment) {
  const path = join(dir, 'start.json');
  let previous = readReservation(dir, path);
  let start = previous;
  if (previous.assignment.host_start !== path) throw new Error('Invalid start of contextual review series');
  for (;;) {
    const p = previous.assignment;
    if (p.series !== a.series || p.run !== a.run || p.ticket !== a.ticket ||
        !id.test(p.assignment_id) || !ordinal.test(p.attempt) || !ordinal.test(p.round)) throw new Error('Invalid contextual review reservation');
    const next = nextPath(dir, p.assignment_id, p.attempt);
    if (absent(next)) return { previous, start };
    const candidate = readReservation(dir, next);
    const n = candidate.assignment;
    if (!follows(n, p) || n.preceding_assignment_id !== p.assignment_id || n.preceding_attempt !== p.attempt ||
        n.preceding_reservation_digest !== previous.digest ||
        n.host_start !== (n.restart_reason ? next : p.host_start)) throw new Error('Invalid successor in contextual review series');
    if (n.host_start === next) start = candidate;
    previous = candidate;
  }
}

function checkPredecessor(root: string, previous: Reservation, verdictDigest?: string, allowUnsettledOriginal = false, useSettlement = false) {
  const p = previous.assignment;
  checkInputs(root, p);
  const path = settledPath(dirname(previous.path), p.assignment_id, p.attempt);
  const receipt = absent(path) ? undefined : read<Receipt>(fileIn(dirname(path), path));
  if (receipt && receipt.reservationDigest !== previous.digest) throw new Error('Contextual predecessor reservation did not verify');
  if (useSettlement && verdictDigest === undefined) verdictDigest = receipt?.verdictDigest;
  if (receipt?.verdictDigest || verdictDigest || !absent(p.verdict)) {
    if (!verdictDigest || (receipt ? receipt.verdictDigest !== verdictDigest : !allowUnsettledOriginal) ||
        sha(fileIn(root, p.verdict)) !== verdictDigest) {
      throw new Error('Contextual predecessor original verdict did not verify; reconcile the original');
    }
  }
  return receipt;
}

function linkPredecessor(a: Assignment, previous: Reservation, verdictDigest?: string) {
  a.preceding_assignment_id = previous.assignment.assignment_id;
  a.preceding_attempt = previous.assignment.attempt;
  a.preceding_reservation_digest = previous.digest;
  a.preceding_verdict_digest = verdictDigest;
  return nextPath(dirname(previous.path), a.preceding_assignment_id, a.preceding_attempt);
}

function checkUnwritten(dir: string, a: Assignment) {
  if (!absent(a.verdict) || !absent(settledPath(dir, a.assignment_id, a.attempt))) {
    throw new Error('Review attempt already has an original; reconcile it');
  }
}

// Start ticks disambiguate reused PIDs. Only inspect a process in our own boot and PID namespace.
const processScope = () => `${readFileSync('/proc/sys/kernel/random/boot_id', 'utf8').trim()}/${readlinkSync('/proc/self/ns/pid')}`;
function startTicks(pid: number) {
  const stat = readFileSync(`/proc/${pid}/stat`, 'utf8');
  const ticks = stat.slice(stat.lastIndexOf(') ') + 2).split(' ')[19];
  if (!ticks || !/^\d+$/.test(ticks)) throw new Error('Could not identify the previous reviewer process');
  return ticks;
}

function processState(i: ProcessInstance): 'live' | 'gone' | 'unknown' {
  if (!i || !Number.isSafeInteger(i.pid) || i.pid < 1 || typeof i.start !== 'string' || !/^\d+$/.test(i.start) ||
      i.scope !== processScope()) return 'unknown';
  try { return startTicks(i.pid) === i.start ? 'live' : 'gone'; }
  catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return 'gone';
    throw error;
  }
}

const hostPath = (path: string) => `${path}.host.json`;
const closedPath = (path: string) => `${path}.not-submitted.json`;

function reviewHost(start: Reservation) {
  const path = hostPath(start.path);
  if (absent(path)) return;
  const host = read<Host>(fileIn(dirname(path), path));
  if (host.reservationDigest !== start.digest || host.name !== start.assignment.name ||
      !host.pane || !host.session || !id.test(host.session) || !host.workspace) {
    throw new Error('Contextual review guard acknowledgment did not verify');
  }
  return host;
}

function agentMatches(host: Host, agent: Agent) {
  const ref = agent.agent_session;
  return ['idle', 'done'].includes(agent.agent_status) && ref?.source === 'herdr:omp' && ref.agent === 'omp' &&
    (agent.verifiedSession === host.session || (ref.kind === 'id' && ref.value === host.session) ||
      (ref.kind === 'path' && Boolean(host.sessionFile) && ref.value === host.sessionFile));
}

export function verifyReviewHost(start: Reservation, target: HostTarget, agent: Agent) {
  const host = reviewHost(start);
  if (!host || host.pane !== target.pane || host.session !== target.session || host.name !== target.name ||
      host.workspace !== target.workspace || !agentMatches(host, agent) || processState(host.instance) !== 'live' ||
      !absent(`${start.path}.invalidated`)) throw new Error('Contextual review guard did not acknowledge the expected reservation and host session');
}

export function recordReviewNotSubmitted(start: Reservation, target: HostTarget) {
  reserve(closedPath(start.path), { ...target, reservationDigest: start.digest });
}

function validateApproval(root: string, path: string, a: Assignment, previous: Reservation) {
  const text = readFileSync(fileIn(root, path), 'utf8');
  const decision = JSON.parse(text);
  const expected = { decision: 'approve_contextual_restart', run: a.run, ticket: a.ticket, series: a.series,
    preceding_assignment_id: previous.assignment.assignment_id, preceding_attempt: previous.assignment.attempt,
    preceding_reservation_digest: previous.digest, assignment_id: a.assignment_id, attempt: a.attempt,
    round: a.round, name: a.name, review_binding_id: a.review_binding_id, dispatch_digest: a.dispatch_digest };
  if (!decision || !Object.entries(expected).every(([key, value]) => decision[key] === value)) {
    throw new Error('Owner approval is not bound to this contextual replacement');
  }
  return hash(text);
}

export function reviewPrompt(a: Assignment) {
  return `${marker}${a.assignment_id}/${a.attempt}. Read and follow the dispatch file ${a.dispatch}. Where available, use factory_assignment_context and submit literal Markdown via factory_submit_verdict, not via shell. Reply only with the assigned outcome path and status.`;
}

export function reviewAttributes(a: Assignment): Attributes {
  return { 'ticket.id': a.ticket, assignment_id: a.assignment_id, attempt: Number(a.attempt), gate: a.gate, round: Number(a.round),
    review_mode: 'contextual', assignment_role: 'reviewer', review_series_id: a.series, review_pair_id: a.review_pair_id,
    review_binding_id: a.review_binding_id, ...(a.preceding_assignment_id ? { preceding_assignment_id: a.preceding_assignment_id,
      preceding_attempt: Number(a.preceding_attempt) } : {}),
    ...(a.preceding_verdict_digest ? { preceding_verdict_digest: a.preceding_verdict_digest } : {}),
    ...(a.restart_reason ? { restart_reason: a.restart_reason } : {}),
    ...(a.restart_approval_digest ? { restart_approval_digest: a.restart_approval_digest } : {}) };
}

export async function prepareReview(cwd: string, params: ReviewParams,
  paneLost?: (pane: string, workspace: string, session: string, file?: string) => Promise<boolean>,
  claim?: () => Promise<unknown>): Promise<Reservation> {
  const { assignment: a, dir, root } = review(cwd, params);
  checkUnwritten(dir, a);
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  if (realpathSync(dir) !== dir) throw new Error('Review control directory is not canonical');
  let path = a.host_start;
  if (params.restart_from) {
    const { previous, start } = latest(dir, a);
    if (params.restart_from !== previous.path || !follows(a, previous.assignment) || a.name === previous.assignment.name) {
      throw new Error('Replacement requires the latest reservation, a fresh name, distinct originals, and a new round for a changed pair or binding');
    }
    if (params.restart_approval) {
      a.restart_approval = params.restart_approval;
      a.restart_approval_digest = validateApproval(root, params.restart_approval, a, previous);
    }
    const host = reviewHost(start);
    if (host) {
      const state = processState(host.instance);
      if (state !== 'gone') throw new Error(`Previous contextual reviewer is still live or its writer state is ambiguous (${state})`);
    } else {
      const closed = closedPath(start.path);
      if (!a.restart_approval_digest || previous.path !== start.path || !absent(previous.assignment.verdict) || absent(closed) ||
          read<Host>(fileIn(dir, closed)).reservationDigest !== start.digest) {
        throw new Error('Previous contextual reviewer writer state is ambiguous; inspect before restarting');
      }
    }
    if (!a.restart_approval_digest && (!host || !params.preceding_verdict_digest || !paneLost ||
        !await paneLost(host.pane, host.workspace, host.session, host.sessionFile))) {
      throw new Error('Replacement without owner approval requires a settled original and verified pane loss');
    }
    if (readReservation(dir, previous.path).digest !== previous.digest) throw new Error('Latest contextual reservation changed');
    const receipt = checkPredecessor(root, previous, params.preceding_verdict_digest, Boolean(a.restart_approval_digest));
    if (receipt && (!host || receipt.hostDigest !== hash(JSON.stringify(host)))) throw new Error('Predecessor receipt does not match the recorded host');
    checkInputs(root, a);
    checkUnwritten(dir, a);
    a.restart_from = previous.path;
    a.restart_reason = a.restart_approval_digest ? 'owner_approved' : 'pane_lost';
    path = linkPredecessor(a, previous, params.preceding_verdict_digest);
    a.host_start = path;
  } else if (params.restart_approval || params.preceding_verdict_digest) {
    throw new Error('Replacement evidence requires the exact latest reservation');
  }
  // A failed CLI reservation must not create a hostless review series.
  if (claim) {
    if (!absent(path)) throw new Error('Contextual reservation already exists; reconcile before retrying');
    await claim();
    checkInputs(root, a);
    checkUnwritten(dir, a);
  }
  return { path, assignment: a, digest: hash(reserve(path, a)) };
}

export async function continueReview(cwd: string, params: NextParams,
  getAgent: (pane: string, session: string, file?: string) => Promise<Agent>,
  submit: (a: Assignment, pane: string, session: string, host: Agent) => Promise<void | string>, claim?: () => Promise<unknown>) {
  const { assignment: a, dir, root } = review(cwd, params);
  checkUnwritten(dir, a);
  const { previous, start } = latest(dir, a);
  const p = previous.assignment;
  if ((params.preceding_assignment_id !== undefined && p.assignment_id !== params.preceding_assignment_id) ||
      (params.preceding_attempt !== undefined && p.attempt !== params.preceding_attempt) ||
      a.name !== p.name || p.assignment_id === a.assignment_id || Number(p.round) >= Number(a.round) || !follows(a, p)) {
    throw new Error('Latest contextual predecessor did not verify');
  }
  const host = reviewHost(start);
  const agent = host && await getAgent(host.pane, host.session, host.sessionFile);
  const receipt = checkPredecessor(root, previous, params.preceding_verdict_digest, false, true);
  if (!receipt?.verdictDigest || !digest.test(receipt.verdictDigest) || !host || receipt.hostDigest !== hash(JSON.stringify(host)) ||
      (params.pane !== undefined && host.pane !== params.pane) ||
      (params.host_session_id !== undefined && host.session !== params.host_session_id) ||
      !agent || agent.cwd !== cwd || !agentMatches(host, agent) ||
      processState(host.instance) !== 'live' || !absent(`${start.path}.invalidated`)) {
    throw new Error('Contextual reviewer is not the recorded settled host session');
  }
  checkUnwritten(dir, a);
  a.host_start = start.path;
  // A predecessor is single-use. Keep this reservation even if prompt acceptance is ambiguous.
  const reservation = linkPredecessor(a, previous, receipt.verdictDigest);
  if (claim) {
    await claim();
    checkInputs(root, a);
    checkUnwritten(dir, a);
    checkPredecessor(root, previous, receipt.verdictDigest);
  }
  reserve(reservation, a);
  const routed = await submit(a, agent.pane_id, host.session, agent);
  return { name: host.name, pane: routed ?? agent.pane_id, host_session_id: host.session, review_series_id: a.series,
    review_pair_id: a.review_pair_id, review_reservation: reservation };
}

export function installReviewWorker(pi: ExtensionAPI, startPath: string,
  start: (attributes: Attributes, manifest?: string, digest?: string) => Finish) {
  const initial = readReservation(dirname(startPath), startPath);
  const a = initial.assignment;
  const dir = dirname(startPath);
  const pane = process.env.HERDR_PANE_ID;
  const name = process.env.SOFTWARE_FACTORY_WORKER_NAME;
  const workspace = process.env.HERDR_WORKSPACE_ID;
  const session = process.env.SOFTWARE_FACTORY_REVIEW_SESSION;
  const pin = process.env.SOFTWARE_FACTORY_DISPATCH;
  if (pin && pin !== a.dispatch) throw new Error('Contextual worker dispatch does not match its reservation');
  if (!pane || !workspace || !name || name !== a.name || !session || !id.test(session) ||
      a.host_start !== startPath || a.run !== process.env.SOFTWARE_FACTORY_RUN_ID || a.ticket !== process.env.SOFTWARE_FACTORY_TICKET_ID) {
    throw new Error('Invalid contextual worker identity');
  }
  let host: Host | undefined;
  let root: string;
  let last: { reservation: Reservation; turn: string } | undefined;
  let pending: Reservation | undefined;
  let finish: Finish | undefined;
  let reminded = false;
  let invalidated = false;
  const invalidate = () => {
    if (invalidated) return;
    invalidated = true;
    try { writeFileSync(`${startPath}.invalidated`, '', { mode: 0o600 }); }
    finally { finish?.(); finish = undefined; pending = undefined; }
  };
  pi.on('session_switch', invalidate);
  pi.on('session_branch', invalidate);
  pi.on('session_clear', invalidate);
  pi.on('session_tree', invalidate);
  pi.on('session_shutdown', invalidate);
  pi.on('session_start', (_event, ctx) => {
    const manager = ctx.sessionManager;
    if (invalidated || manager.getSessionId() !== session || manager.getBranch().some(entry => entry.type === 'message')) {
      throw new Error('Contextual guard requires the exact new, empty OMP session');
    }
    root = runRoot(ctx.cwd, a.run);
    if (join(root, 'review-control', a.series, startPath.split('/').at(-1)!) !== startPath) throw new Error('Invalid contextual review start path');
    const ready: Host = { pane, name, workspace, session, sessionFile: manager.getSessionFile(),
      instance: { pid: process.pid, start: startTicks(process.pid), scope: processScope() }, reservationDigest: initial.digest };
    reserve(hostPath(startPath), ready);
    host = ready;
  });
  pi.on('input', (event, ctx) => {
    if (!event.text.startsWith(marker)) { invalidate(); return; }
    try {
      const manager = ctx.sessionManager;
      const p = last?.reservation.assignment;
      const path = p ? nextPath(dir, p.assignment_id, p.attempt) : startPath;
      const current = readReservation(dir, path);
      const a = current.assignment;
      if (!host || invalidated || pending || finish || !ctx.isIdle() || a.host_start !== startPath || a.name !== host.name ||
          (!last && (current.digest !== initial.digest || !absent(nextPath(dir, a.assignment_id, a.attempt))))) {
        throw new Error('reviewer is not ready, not settled, or has been replaced');
      }
      if (event.source !== 'interactive' || event.images?.length || event.text !== reviewPrompt(a)) throw new Error('unexpected prompt');
      const branch = manager.getBranch();
      const lastUser = branch.findLast(entry => entry.type === 'message' && entry.message.role === 'user');
      // OMP can append maintenance entries after agent_end; the preceding user entry must still be current.
      if (manager.getSessionId() !== host.session || (last ? lastUser?.id !== last.turn : branch.some(entry => entry.type === 'message'))) {
        throw new Error('session or preceding dispatch changed');
      }
      checkInputs(root, a);
      checkUnwritten(dir, a);
      const previousPath = a.restart_from ?? last?.reservation.path;
      if (previousPath) {
        const previous = readReservation(dir, previousPath);
        if (previous.digest !== a.preceding_reservation_digest || !follows(a, previous.assignment)) {
          throw new Error('preceding reservation changed');
        }
        checkPredecessor(root, previous, a.preceding_verdict_digest, a.restart_reason === 'owner_approved');
      }
      pending = current;
    } catch (error) {
      const reason = error instanceof Error && !(error as NodeJS.ErrnoException).code ? error.message : 'reservation unavailable';
      ctx.ui.notify(`Contextual review prompt not accepted (${reason}); inspect the recorded attempt.`, 'error');
      return { handled: true };
    }
  });
  pi.on('before_agent_start', (event, ctx) => {
    if (!pending || finish || event.reason !== 'prompt' || event.prompt !== reviewPrompt(pending.assignment)) return;
    const a = pending.assignment;
    if (pin) {
      Object.assign(process.env, {
        SOFTWARE_FACTORY_DISPATCH: a.dispatch, SOFTWARE_FACTORY_ASSIGNMENT_ID: a.assignment_id,
        SOFTWARE_FACTORY_ROUND: a.round, SOFTWARE_FACTORY_ATTEMPT: a.attempt,
        SOFTWARE_FACTORY_REVIEW_PAIR_ID: a.review_pair_id,
      });
      if (a.audit_manifest) process.env.SOFTWARE_FACTORY_AUDIT_MANIFEST = a.audit_manifest;
      else delete process.env.SOFTWARE_FACTORY_AUDIT_MANIFEST;
    }
    reminded = false;
    finish = start({ ...reviewAttributes(a), host_session_id: ctx.sessionManager.getSessionId(),
      session_start_mode: last ? 'resumed' : a.restart_reason ? 'restarted' : 'new' }, a.audit_manifest, a.audit_digest);
  });
  pi.on('agent_end', (event, ctx) => {
    if (!host || !pending || !finish || event.willContinue || event.awaitingAsyncWork) return;
    const a = pending.assignment;
    const manager = ctx.sessionManager;
    const response = event.messages?.at(-1);
    // Keep this exact assignment active for one clean stop without a publication.
    if (!reminded && response?.role === 'assistant' && response.stopReason === 'stop' &&
        !response.content.some(part => part.type === 'toolCall') && ctx.hasPendingMessages() === false &&
        manager.getSessionId() === host.session && absent(a.verdict) && absent(`${a.verdict}.receipt.json`) &&
        absent(`${a.dispatch}.settled.md`)) {
      reminded = true;
      pi.sendMessage({ customType: 'factory-review-publication', display: true,
        content: 'No verdict original or receipt was published. Use factory_submit_verdict for your independent decision on this assignment. Chat is not a verdict. If publication is uncertain, stop and report it.' },
        { triggerTurn: true });
      return;
    }
    let dispatchTurn: string | undefined;
    try {
      // The exact prompt occurs once. Use its persisted user entry ID, not a timestamp or assistant-loop index.
      const matches = manager.getBranch().filter(entry => entry.type === 'message' && entry.message.role === 'user' &&
        (typeof entry.message.content === 'string' ? entry.message.content : entry.message.content.map(c => c.type === 'text' ? c.text : '').join('')) === reviewPrompt(a));
      const turn = matches.length === 1 ? matches[0]!.id : undefined;
      if (!turn) { invalidate(); return; }
      const verdictDigest = absent(a.verdict) ? undefined : sha(fileIn(root, a.verdict));
      reserve(settledPath(dir, a.assignment_id, a.attempt), { ...host, assignment: a, turn, verdictDigest,
        hostDigest: hash(JSON.stringify(host)), reservationDigest: pending.digest } satisfies Receipt);
      last = { reservation: pending, turn };
      dispatchTurn = turn;
    } finally {
      finish?.(dispatchTurn ? { dispatch_turn_id: dispatchTurn } : undefined);
      finish = undefined; pending = undefined;
    }
  });
  return () => finish ? pending?.assignment.dispatch : undefined;
}
