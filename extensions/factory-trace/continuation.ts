import { createHash } from 'node:crypto';
import { lstatSync, mkdirSync, readFileSync, realpathSync, writeFileSync } from 'node:fs';
import { dirname, isAbsolute, join } from 'node:path';
import { digest, fingerprint, id, ordinal } from './records';

export type ReviewParams = {
  assignment_id: string; attempt: string; gate: string; round: string; review_scope: string;
  review_pair_id: string; review_binding_id: string; dispatch: string; verdict: string; audit_manifest?: string;
  restart_from?: string; restart_approval?: string;
};
type NextParams = ReviewParams & { name: string; pane: string; host_session_id: string;
  preceding_assignment_id: string; preceding_attempt: string; preceding_verdict_digest: string };
type Assignment = ReviewParams & { run: string; ticket: string; series: string; dispatch_digest: string;
  audit_digest?: string; preceding_assignment_id?: string; preceding_attempt?: string;
  host_start?: string; restart_approval_digest?: string };
type Receipt = { assignment: Assignment; pane: string; name: string; session: string; sessionFile?: string;
  instance: string; turn: string; verdictDigest?: string };
type Identity = { pane_id: string; workspace_id: string; name: string; agent_status: string;
  agent_session?: { source: string; agent: string; kind: string; value: string } };
type Attributes = Record<string, string | number>;
type Finish = (attributes?: Attributes) => void;
const marker = 'Factory review assignment ';
const sha = (path: string) => createHash('sha256').update(readFileSync(path)).digest('hex');
const read = <T>(path: string): T => JSON.parse(readFileSync(path, 'utf8'));
const reserve = (path: string, data: unknown) => writeFileSync(path, JSON.stringify(data), { flag: 'wx', mode: 0o600 });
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
      (destination ? join(realpathSync(dirname(path)), path.split('/').at(-1)!) : realpathSync(path)) !== path) {
    throw new Error('Review paths must be canonical and inside the recorded delivery run');
  }
  return path;
}

function review(cwd: string, params: ReviewParams) {
  const run = process.env.SOFTWARE_FACTORY_RUN_ID;
  const ticket = process.env.SOFTWARE_FACTORY_TICKET_ID;
  if (!run || !id.test(run) || !ticket || !id.test(ticket)) throw new Error('Factory run and ticket are required for contextual continuity');
  const root = join(realpathSync(cwd), '.sdlc/orchestrations', run);
  if (realpathSync(root) !== root) throw new Error('Review requires the original delivery run root');
  const { assignment_id, attempt, gate, round, review_scope, review_pair_id, review_binding_id } = params;
  if (![assignment_id, gate, review_scope].every(value => value && id.test(value)) || !ordinal.test(attempt) || !ordinal.test(round) ||
      !digest.test(review_pair_id) || !digest.test(review_binding_id)) throw new Error('Incomplete contextual review assignment');
  const series = fingerprint(run, ticket, gate, review_scope);
  const dispatch = fileIn(root, params.dispatch);
  const verdict = fileIn(root, params.verdict, true);
  const audit_manifest = params.audit_manifest && fileIn(root, params.audit_manifest);
  const assignment: Assignment = { assignment_id, attempt, gate, round, review_scope, review_pair_id, review_binding_id,
    run, ticket, series, dispatch, verdict, dispatch_digest: sha(dispatch), ...(audit_manifest ? { audit_manifest, audit_digest: sha(audit_manifest) } : {}) };
  return { assignment, dir: join(root, 'review-control', series) };
}

export function reviewPrompt(a: Assignment) {
  return `${marker}${a.assignment_id}/${a.attempt}. Read and follow the dispatch file ${a.dispatch}. Reply only with its assigned outcome path and status.`;
}

export function reviewAttributes(a: Assignment): Attributes {
  return { 'ticket.id': a.ticket, assignment_id: a.assignment_id, attempt: Number(a.attempt), gate: a.gate, round: Number(a.round),
    review_mode: 'contextual', assignment_role: 'reviewer', review_series_id: a.series, review_pair_id: a.review_pair_id,
    review_binding_id: a.review_binding_id, ...(a.preceding_assignment_id ? { preceding_assignment_id: a.preceding_assignment_id,
      preceding_attempt: Number(a.preceding_attempt) } : {}), ...(a.restart_approval_digest ? { restart_approval_digest: a.restart_approval_digest } : {}) };
}

export function prepareReview(cwd: string, params: ReviewParams) {
  const { assignment, dir } = review(cwd, params);
  if (!absent(assignment.verdict)) throw new Error('Review verdict already exists; reconcile the original');
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  if (realpathSync(dir) !== dir) throw new Error('Review control directory is not canonical');
  let path = join(dir, 'start.json');
  if (params.restart_from || params.restart_approval) {
    if (!params.restart_from || !params.restart_approval) throw new Error('Restart requires the previous reservation and recorded owner approval');
    const previousPath = fileIn(dir, params.restart_from);
    if (dirname(previousPath) !== dir || (previousPath !== path && !previousPath.endsWith('.next.json'))) {
      throw new Error('Restart must reference a reservation in this review series');
    }
    const previous = read<Assignment>(previousPath);
    if (previous.series !== assignment.series || !previous.host_start || !id.test(previous.assignment_id) || !ordinal.test(previous.attempt) ||
        Number(previous.round) > Number(assignment.round) || (previous.round === assignment.round && Number(previous.attempt) >= Number(assignment.attempt)) ||
        previous.dispatch === assignment.dispatch || previous.verdict === assignment.verdict ||
        !absent(settledPath(dir, assignment.assignment_id, assignment.attempt))) throw new Error('Restart requires a new attempt or round and distinct originals');
    const host = fileIn(dir, previous.host_start) + '.host.json';
    if (!absent(host) && absent(`${previous.host_start}.invalidated`) && liveInstance(read<string>(host))) {
      throw new Error('Previous contextual reviewer is still live; retire it before restarting');
    }
    const approval = params.restart_approval;
    if (!isAbsolute(approval) || realpathSync(approval) !== approval || !lstatSync(approval).isFile()) {
      throw new Error('Restart approval must be a retained canonical file');
    }
    assignment.preceding_assignment_id = previous.assignment_id;
    assignment.preceding_attempt = previous.attempt;
    assignment.restart_from = previousPath;
    assignment.restart_approval = approval;
    assignment.restart_approval_digest = sha(approval);
    // A predecessor has exactly one successor, whether that successor continues or restarts.
    path = nextPath(dir, previous.assignment_id, previous.attempt);
  }
  assignment.host_start = path;
  reserve(path, assignment);
  return { path, assignment };
}

// Linux process start ticks disambiguate a reused PID. Herdr separately verifies the pane's host session.
function instance(pid: number): string {
  const stat = readFileSync(`/proc/${pid}/stat`, 'utf8');
  return `${pid}:${stat.slice(stat.lastIndexOf(')') + 2).split(' ')[19]}`;
}

export async function continueReview(cwd: string, params: NextParams, getAgent: () => Promise<Identity>, submit: (a: Assignment) => Promise<void>) {
  const { assignment: a, dir } = review(cwd, params);
  const { preceding_assignment_id: previous, preceding_attempt: attempt } = params;
  if (!id.test(previous) || !ordinal.test(attempt) || previous === a.assignment_id) throw new Error('Continuation requires a new assignment and a distinct predecessor');
  const receipt = read<Receipt>(settledPath(dir, previous, attempt));
  const p = receipt.assignment;
  if (receipt.name !== params.name || receipt.pane !== params.pane || receipt.session !== params.host_session_id ||
      p.series !== a.series || p.assignment_id !== previous || p.attempt !== attempt || Number(p.round) >= Number(a.round) ||
      p.dispatch === a.dispatch || p.verdict === a.verdict || !receipt.verdictDigest || receipt.verdictDigest !== params.preceding_verdict_digest ||
      sha(p.verdict) !== receipt.verdictDigest) throw new Error('Contextual predecessor, session, or original verdict did not verify');
  if (!absent(a.verdict) || !absent(settledPath(dir, a.assignment_id, a.attempt))) throw new Error('Review attempt already has an original; reconcile it');
  const agent = await getAgent();
  const ref = agent.agent_session;
  if (agent.name !== receipt.name || agent.pane_id !== receipt.pane || agent.workspace_id !== process.env.HERDR_WORKSPACE_ID ||
      !['idle', 'done'].includes(agent.agent_status) || ref?.source !== 'herdr:omp' || ref.agent !== 'omp' ||
      !((ref.kind === 'id' && ref.value === receipt.session) || (ref.kind === 'path' && ref.value === receipt.sessionFile)) ||
      !p.host_start || !liveInstance(receipt.instance) || !absent(`${p.host_start}.invalidated`)) throw new Error('Contextual reviewer is not the recorded settled host session');
  // A predecessor is single-use. Keep this reservation even if prompt acceptance is ambiguous.
  const next = { ...a, host_start: p.host_start, preceding_assignment_id: previous, preceding_attempt: attempt };
  const reservation = nextPath(dir, previous, attempt);
  reserve(reservation, next);
  await submit(next);
  return { name: receipt.name, pane: receipt.pane, host_session_id: receipt.session, review_series_id: a.series, review_reservation: reservation };
}

function liveInstance(value: string) {
  try { return instance(Number(value.split(':')[0])) === value; } catch { return false; }
}

export function installReviewWorker(pi: ExtensionAPI, startPath: string,
  start: (attributes: Attributes, manifest?: string, digest?: string) => Finish) {
  const initial = read<Assignment>(startPath);
  const dir = dirname(startPath);
  const pane = process.env.HERDR_PANE_ID!;
  const name = process.env.SOFTWARE_FACTORY_WORKER_NAME!;
  if (!pane || !name || initial.host_start !== startPath || initial.run !== process.env.SOFTWARE_FACTORY_RUN_ID || initial.ticket !== process.env.SOFTWARE_FACTORY_TICKET_ID) throw new Error('Invalid contextual worker identity');
  let last: { assignment: Assignment; session: string; turn: string } | undefined;
  let pending: Assignment | undefined;
  let finish: Finish | undefined;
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
  pi.on('input', (event, ctx) => {
    if (!event.text.startsWith(marker)) { invalidate(); return; }
    try {
      const manager = ctx.sessionManager;
      const path = last ? nextPath(dir, last.assignment.assignment_id, last.assignment.attempt) : startPath;
      const a = read<Assignment>(path);
      if (invalidated || pending || finish || !ctx.isIdle() || a.host_start !== startPath ||
          (!last && !absent(nextPath(dir, a.assignment_id, a.attempt)))) throw new Error('reviewer is not settled or has been replaced');
      if (event.source !== 'interactive' || event.images?.length || event.text !== reviewPrompt(a)) throw new Error('unexpected prompt');
      const branch = manager.getBranch();
      const lastUser = branch.findLast(entry => entry.type === 'message' && entry.message.role === 'user');
      // OMP can append maintenance entries after agent_end; the preceding user entry must still be current.
      if (last ? manager.getSessionId() !== last.session || lastUser?.id !== last.turn
        : manager.getSessionId() !== process.env.SOFTWARE_FACTORY_REVIEW_SESSION || branch.some(entry => entry.type === 'message')) {
        throw new Error('session or preceding dispatch changed');
      }
      if (sha(a.dispatch) !== a.dispatch_digest || !absent(a.verdict)) throw new Error('dispatch or verdict differs from the reservation');
      if (!last) reserve(`${startPath}.host.json`, instance(process.pid));
      pending = a;
    } catch (error) {
      const reason = error instanceof Error && !(error as NodeJS.ErrnoException).code ? error.message : 'reservation unavailable';
      ctx.ui.notify(`Contextual review prompt not accepted (${reason}); inspect the recorded attempt.`, 'error');
      return { handled: true };
    }
  });
  pi.on('before_agent_start', (event, ctx) => {
    if (!pending || finish || event.reason !== 'prompt' || event.prompt !== reviewPrompt(pending)) return;
    finish = start({ ...reviewAttributes(pending), host_session_id: ctx.sessionManager.getSessionId(),
      session_start_mode: last ? 'resumed' : pending.restart_approval_digest ? 'restarted' : 'new' }, pending.audit_manifest, pending.audit_digest);
  });
  pi.on('agent_end', (event, ctx) => {
    if (!pending || !finish || event.willContinue || event.awaitingAsyncWork) return;
    const a = pending;
    const manager = ctx.sessionManager;
    const session = manager.getSessionId();
    let dispatchTurn: string | undefined;
    try {
      // The exact prompt occurs once. Use its persisted user entry ID, not a timestamp or assistant-loop index.
      const matches = manager.getBranch().filter(entry => entry.type === 'message' && entry.message.role === 'user' &&
        (typeof entry.message.content === 'string' ? entry.message.content : entry.message.content.map(c => c.type === 'text' ? c.text : '').join('')) === reviewPrompt(a));
      const turn = matches.length === 1 ? matches[0]!.id : undefined;
      if (!turn) { invalidate(); return; }
      const verdictDigest = absent(a.verdict) ? undefined : sha(a.verdict);
      reserve(settledPath(dir, a.assignment_id, a.attempt), { assignment: a, name, pane, session, sessionFile: manager.getSessionFile(),
        turn, verdictDigest, instance: instance(process.pid) } satisfies Receipt);
      last = { assignment: a, session, turn };
      dispatchTurn = turn;
    } finally {
      finish?.(dispatchTurn ? { dispatch_turn_id: dispatchTurn } : undefined);
      finish = undefined; pending = undefined;
    }
  });
}
