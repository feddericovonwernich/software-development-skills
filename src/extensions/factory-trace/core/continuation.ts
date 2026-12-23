import { createHash } from 'node:crypto';
import { lstatSync, mkdirSync, readFileSync, readlinkSync, realpathSync, writeFileSync } from 'node:fs';
import { dirname, isAbsolute, join } from 'node:path';
import { handled, type Host as NativeHost } from './host';
import { digest, fingerprint, id, ordinal } from './records';
import { harnessLabel, ownHarness } from './runtime';
import { executionEvent, launchHost, receiptPath, reviewHostPath, reviewSettlementPath, settlementPath } from './vocabulary';

export type ReviewParams = {
  name: string; assignment_id: string; attempt: string; gate: string; round: string; review_scope: string;
  review_pair_id: string; review_binding_id: string; dispatch: string; verdict: string; audit_manifest?: string;
};
type Restart = { restart_reason: 'pane_lost' | 'owner_approved' | 'retired'; restart_approval_digest?: string };
type Predecessor = { restart_from: string; preceding_reservation_digest: string; host_start: string };
type Hosted = { host_digest: string; session: string; settlement_digest?: string };
type Reviewed = Hosted & { preceding_verdict_digest: string; retirement_digest?: never };
type Unstarted = { unstarted: true; host_digest?: never; session?: never; settlement_digest?: never };
type Retired = (Hosted | Unstarted) & { retirement_digest: string; preceding_verdict_digest?: never };
export type ReviewDecision = { name: string; token: string } & ({ action: 'start' } |
  (Predecessor & (({ action: 'continue'; pane: string; session_file?: string; harness?: string; settlement_digest: string } & Reviewed) |
    ({ action: 'replace' } & Restart & (Reviewed | Retired)))));
type Assignment = ReviewParams & Partial<Restart> & { run: string; ticket: string; series: string; dispatch_digest: string;
  host_start: string; audit_digest?: string; restart_from?: string; preceding_assignment_id?: string; preceding_attempt?: string;
  preceding_reservation_digest?: string; preceding_verdict_digest?: string; preceding_host_digest?: string;
  preceding_settlement_digest?: string; preceding_retirement_digest?: string; review_token: string };
export type Reservation = { path: string; assignment: Assignment; digest: string };
type HostTarget = { pane: string; name: string; session: string; workspace: string };
type ProcessInstance = { pid: number; start: string; scope: string };
type Host = HostTarget & { sessionFile?: string; harness?: string; instance: ProcessInstance; reservationDigest: string };
type Receipt = Host & { assignment: Assignment; hostDigest: string; turn: string; verdictDigest?: string };
type Attributes = Record<string, string | number>;
type Finish = (attributes?: Attributes) => void;
const marker = 'Factory review assignment ';
const hash = (data: string | Buffer) => createHash('sha256').update(data).digest('hex');
const sha = (path: string) => hash(readFileSync(path));
const read = <T>(path: string): T => JSON.parse(readFileSync(path, 'utf8'));
function reserve(path: string, data: unknown) {
  const text = JSON.stringify(data);
  writeFileSync(path, text, { flag: 'wx', mode: 0o600, flush: true });
  return text;
}
const settledPath = reviewSettlementPath;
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

function review(cwd: string, params: ReviewParams, review_token: string) {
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
    run, ticket, series, review_token, host_start: join(dir, 'start.json'), dispatch, verdict, dispatch_digest: sha(dispatch),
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

// Pin the bytes the CLI selected across reservation, startup and the worker's actual input.
function checkPredecessor(root: string, previous: Reservation, a: Assignment) {
  const p = previous.assignment;
  const dir = dirname(previous.path);
  if (previous.digest !== a.preceding_reservation_digest || p.series !== a.series || p.run !== a.run || p.ticket !== a.ticket ||
      p.assignment_id !== a.preceding_assignment_id || p.attempt !== a.preceding_attempt) {
    throw new Error('Contextual predecessor reservation changed');
  }
  checkInputs(root, p);
  const receipt = settledPath(dir, p.assignment_id, p.attempt);
  const hostChanged = a.preceding_host_digest
    ? sha(fileIn(dir, hostPath(p.host_start))) !== a.preceding_host_digest
    : !a.preceding_retirement_digest || p.host_start !== previous.path || !absent(hostPath(previous.path)) ||
      !absent(closedPath(previous.path)) || !absent(`${previous.path}.invalidated`) ||
      !absent(launchHost(p.dispatch)) || !absent(executionEvent(p.dispatch, 'active'));
  if (hostChanged ||
      (a.preceding_settlement_digest ? sha(fileIn(dir, receipt)) !== a.preceding_settlement_digest : !absent(receipt))) {
    throw new Error('Contextual predecessor host or settlement changed');
  }
  if (a.preceding_retirement_digest) {
    if (a.restart_from !== previous.path || a.host_start === p.host_start || a.preceding_verdict_digest ||
        sha(fileIn(root, settlementPath(p.dispatch))) !== a.preceding_retirement_digest ||
        !absent(p.verdict) || !absent(receiptPath(p.verdict))) {
      throw new Error('Contextual predecessor retirement or publication changed');
    }
  } else if ((!a.preceding_settlement_digest && !a.restart_from) || sha(fileIn(root, p.verdict)) !== a.preceding_verdict_digest) {
    throw new Error('Contextual predecessor verdict changed');
  }
}

function checkUnwritten(dir: string, a: Assignment) {
  if (!absent(a.verdict) || !absent(settledPath(dir, a.assignment_id, a.attempt))) {
    throw new Error('Review attempt already has an original; reconcile it');
  }
}

// Capture the worker's own identity; only the CLI reconciles writer authority.
function processInstance(): ProcessInstance {
  const stat = readFileSync('/proc/self/stat', 'utf8');
  const start = stat.slice(stat.lastIndexOf(') ') + 2).split(' ')[19];
  if (!start || !/^\d+$/.test(start)) throw new Error('Could not identify this reviewer process');
  return { pid: process.pid, start, scope: processScope() };
}

// Where this process runs, as `process` in runtime/_herdr.py reads it. In a factory's container the scope also
// names the factory and this start of its container (ADR-042).
export function processScope(identity = '/run/software-factory/identity') {
  const scope = `${readFileSync('/proc/sys/kernel/random/boot_id', 'utf8').trim()}/${readlinkSync('/proc/self/ns/pid')}`;
  if (absent(identity)) return scope;
  const container = readFileSync(identity, 'utf8').trim();
  if (!/^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}\/[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(container)) {
    throw new Error('Malformed container identity');
  }
  return `${scope}/${container}`;
}

const hostPath = reviewHostPath;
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

export function verifyReviewHost(start: Reservation, target: HostTarget) {
  const host = reviewHost(start);
  if (!host || host.pane !== target.pane || host.session !== target.session || host.name !== target.name ||
      host.workspace !== target.workspace || !absent(`${start.path}.invalidated`)) {
    throw new Error('Contextual review guard did not acknowledge the expected reservation and host session');
  }
  return host;
}

export function recordReviewNotSubmitted(start: Reservation, target: HostTarget) {
  reserve(closedPath(start.path), { ...target, reservationDigest: start.digest });
}

export function reviewPrompt(a: Pick<Assignment, 'assignment_id' | 'attempt' | 'dispatch'>) {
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

export function reviewDecision(data: Record<string, unknown>, name: string): ReviewDecision {
  if (data.action !== 'start' && data.action !== 'continue' && data.action !== 'replace') {
    throw new Error(`Contextual review not launched: ${JSON.stringify(data)}`);
  }
  const isDigest = (value: unknown) => typeof value === 'string' && digest.test(value);
  const incomplete = () => { throw new Error('Incomplete contextual review resolution'); };
  if (data.name !== name || !isDigest(data.token)) incomplete();
  if (data.action !== 'start') {
    if (typeof data.restart_from !== 'string' || typeof data.host_start !== 'string' ||
        !isDigest(data.preceding_reservation_digest)) incomplete();
    if (data.unstarted === true) {
      if (data.restart_from !== data.host_start || data.retirement_digest === undefined ||
          data.session !== undefined || data.host_digest !== undefined || data.settlement_digest !== undefined) incomplete();
    } else if (data.unstarted !== undefined || typeof data.session !== 'string' || !id.test(data.session) ||
        !isDigest(data.host_digest)) incomplete();
    if (data.retirement_digest === undefined) {
      // Only a replacement may follow a verdict whose turn was interrupted before its settlement (ADR-043).
      if (!isDigest(data.preceding_verdict_digest) || (!isDigest(data.settlement_digest) &&
          (data.action !== 'replace' || data.settlement_digest !== undefined))) incomplete();
    } else if (data.action !== 'replace' || !isDigest(data.retirement_digest) || data.preceding_verdict_digest !== undefined ||
        (data.settlement_digest !== undefined && !isDigest(data.settlement_digest))) incomplete();
    if (data.action === 'continue') {
      if (typeof data.pane !== 'string' || !data.pane || (data.session_file !== undefined &&
          (typeof data.session_file !== 'string' || !isAbsolute(data.session_file))) ||
          (data.harness !== undefined && typeof data.harness !== 'string')) incomplete();
    } else if (data.retirement_digest !== undefined) {
      if (data.restart_reason !== 'retired' || data.restart_approval_digest !== undefined) incomplete();
    } else if (data.restart_reason !== 'pane_lost' &&
        (data.restart_reason !== 'owner_approved' || !isDigest(data.restart_approval_digest))) incomplete();
  }
  return data as ReviewDecision;
}

export async function prepareReview(cwd: string, params: ReviewParams, decision: ReviewDecision,
  claim: () => Promise<unknown>): Promise<Reservation> {
  const { assignment: a, dir, root } = review(cwd, params, decision.token);
  checkUnwritten(dir, a);
  let path = a.host_start;
  if (decision.action !== 'start') {
    const previous = readReservation(dir, decision.restart_from);
    const p = previous.assignment;
    if (previous.digest !== decision.preceding_reservation_digest || p.host_start !== decision.host_start ||
        !id.test(p.assignment_id) || !ordinal.test(p.attempt)) throw new Error('Contextual predecessor changed');
    path = nextPath(dir, p.assignment_id, p.attempt);
    a.preceding_assignment_id = p.assignment_id;
    a.preceding_attempt = p.attempt;
    a.preceding_reservation_digest = previous.digest;
    a.preceding_verdict_digest = decision.preceding_verdict_digest;
    a.preceding_host_digest = decision.host_digest;
    a.preceding_settlement_digest = decision.settlement_digest;
    a.preceding_retirement_digest = decision.retirement_digest;
    a.host_start = p.host_start;
    if (decision.action === 'replace') {
      a.host_start = path;
      a.restart_from = previous.path;
      a.restart_reason = decision.restart_reason;
      a.restart_approval_digest = decision.restart_approval_digest;
    }
  }
  if (!absent(path)) throw new Error('Contextual reservation already exists; reconcile before retrying');
  // The CLI compares the token under its launch lock. Never consume a predecessor on a rejected claim.
  await claim();
  checkInputs(root, a);
  checkUnwritten(dir, a);
  if (decision.action === 'start') {
    mkdirSync(dir, { recursive: true, mode: 0o700 });
    if (realpathSync(dir) !== dir) throw new Error('Review control directory is not canonical');
  } else {
    checkPredecessor(root, readReservation(dir, decision.restart_from), a);
    if (decision.action === 'continue' && !absent(`${a.host_start}.invalidated`)) {
      throw new Error('Contextual review session changed after reservation');
    }
  }
  if (decision.action !== 'continue' && (!absent(hostPath(path)) || !absent(closedPath(path)) || !absent(`${path}.invalidated`))) {
    throw new Error('Contextual host slot already exists; reconcile before retrying');
  }
  // One exclusive successor, retained even if pane creation or prompt acceptance is ambiguous.
  return { path, assignment: a, digest: hash(reserve(path, a)) };
}

export function installReviewWorker(native: NativeHost, startPath: string,
  start: (attributes: Attributes, manifest?: string, digest?: string) => Finish,
  deferSettlement: (dispatch: string, settle: () => void) => void) {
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
  let invalidated = false;
  const invalidate = () => {
    if (invalidated) return;
    invalidated = true;
    try { writeFileSync(`${startPath}.invalidated`, '', { mode: 0o600 }); }
    finally { finish?.(); finish = undefined; pending = undefined; }
  };
  native.on('sessionSwitch', invalidate);
  native.on('sessionBranch', invalidate);
  native.on('sessionClear', invalidate);
  native.on('sessionTree', invalidate);
  native.on('sessionShutdown', invalidate);
  native.on('sessionStart', (_event, ctx) => {
    const manager = ctx.session;
    if (invalidated || manager.id() !== session || manager.branch().some(entry => entry.type === 'message')) {
      throw new Error(`Contextual guard requires the exact new, empty ${harnessLabel(ownHarness())} session`);
    }
    root = runRoot(ctx.cwd, a.run);
    if (join(root, 'review-control', a.series, startPath.split('/').at(-1)!) !== startPath) throw new Error('Invalid contextual review start path');
    // A host on another harness than OMP names it, as launch records do (ADR-027).
    const harness = ownHarness();
    const ready: Host = { pane, name, workspace, session, sessionFile: manager.file(), ...(harness ? { harness } : {}),
      instance: processInstance(), reservationDigest: initial.digest };
    reserve(hostPath(startPath), ready);
    host = ready;
  });
  native.on('userInput', (event, ctx) => {
    if (!event.text.startsWith(marker)) { invalidate(); return; }
    try {
      const manager = ctx.session;
      const p = last?.reservation.assignment;
      const path = p ? nextPath(dir, p.assignment_id, p.attempt) : startPath;
      const current = readReservation(dir, path);
      const a = current.assignment;
      if (!host || invalidated || pending || finish || !ctx.idle() || a.host_start !== startPath || a.name !== host.name ||
          (!last && (current.digest !== initial.digest || !absent(nextPath(dir, a.assignment_id, a.attempt))))) {
        throw new Error('reviewer is not ready, not settled, or has been replaced');
      }
      if (event.source !== 'interactive' || event.images?.length || event.text !== reviewPrompt(a)) throw new Error('unexpected prompt');
      const branch = manager.branch();
      const lastUser = branch.findLast(entry => entry.type === 'message' && entry.message!.role === 'user');
      // The harness can append maintenance entries after agent_end; the preceding user entry must still be current.
      if (manager.id() !== host.session || (last ? lastUser?.id !== last.turn : branch.some(entry => entry.type === 'message'))) {
        throw new Error('session or preceding dispatch changed');
      }
      checkInputs(root, a);
      checkUnwritten(dir, a);
      const previousPath = a.restart_from ?? last?.reservation.path;
      if (previousPath) {
        const previous = readReservation(dir, previousPath);
        if (last && previous.digest !== last.reservation.digest) throw new Error('preceding reservation changed');
        checkPredecessor(root, previous, a);
      }
      pending = current;
    } catch (error) {
      const reason = error instanceof Error && !(error as NodeJS.ErrnoException).code ? error.message : 'reservation unavailable';
      ctx.ui.notify(`Contextual review prompt not accepted (${reason}); inspect the recorded attempt.`, 'error');
      return handled;
    }
  });
  native.on('beforeAgentStart', (event, ctx) => {
    if (!pending || finish || event.reason !== 'prompt' || event.prompt !== reviewPrompt(pending.assignment)) return;
    const a = pending.assignment;
    if (pin) {
      Object.assign(process.env, {
        SOFTWARE_FACTORY_DISPATCH: a.dispatch, SOFTWARE_FACTORY_ASSIGNMENT_ID: a.assignment_id,
        SOFTWARE_FACTORY_ROUND: a.round, SOFTWARE_FACTORY_ATTEMPT: a.attempt,
        SOFTWARE_FACTORY_REVIEW_PAIR_ID: a.review_pair_id,
      });
      if (a.audit_manifest && a.audit_digest) {
        process.env.SOFTWARE_FACTORY_AUDIT_MANIFEST = a.audit_manifest;
        process.env.SOFTWARE_FACTORY_AUDIT_SHA256 = a.audit_digest;
      } else {
        delete process.env.SOFTWARE_FACTORY_AUDIT_MANIFEST;
        delete process.env.SOFTWARE_FACTORY_AUDIT_SHA256;
      }
    }
    finish = start({ ...reviewAttributes(a), host_session_id: ctx.session.id(),
      session_start_mode: last ? 'resumed' : a.restart_reason ? 'restarted' : 'new' }, a.audit_manifest, a.audit_digest);
  });
  native.on('agentEnd', (event, ctx) => {
    if (!host || !pending || !finish || event.willContinue || event.awaitingAsyncWork) return;
    const a = pending.assignment;
    const manager = ctx.session;
    deferSettlement(a.dispatch, () => {
      if (!host || !pending || !finish || pending.assignment !== a) return;
      let dispatchTurn: string | undefined;
      try {
        // The persisted user entry identifies the dispatch across internal continuation turns.
        const matches = manager.branch().filter(entry => entry.type === 'message' && entry.message!.role === 'user' &&
          (typeof entry.message!.content === 'string' ? entry.message!.content : entry.message!.content.map(c => c.type === 'text' ? c.text : '').join('')) === reviewPrompt(a));
        const turn = matches.length === 1 ? matches[0]!.id : undefined;
        if (!turn || manager.id() !== host.session) { invalidate(); return; }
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
  });
  return () => finish ? pending?.assignment.dispatch : undefined;
}
