import { lstatSync, realpathSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { deny, type Host } from './host';
import { emit } from './records';
import { components } from './vocabulary';

// Only structured file tools expose destinations. Shell commands and arbitrary code are not a sandbox.
function destinations(tool: string, input: Record<string, unknown>): string[] | undefined {
  if (!['write', 'edit', 'apply_patch', 'ast_edit'].includes(tool)) return;
  const paths: string[] = [];
  if (typeof input.path === 'string') paths.push(input.path);
  if (Array.isArray(input.files)) {
    for (const file of input.files) {
      const path = typeof file === 'string' ? file : file?.path;
      if (typeof path !== 'string') return [];
      paths.push(path);
    }
  }
  const patch = input.input ?? input.patch;
  if (typeof patch === 'string') {
    for (const match of patch.matchAll(/^(?:@@:open\s+|\*\*\* (?:Add File|Delete File|Update File|Move to):\s*)(.+)$/gm)) {
      paths.push(match[1]!.trim());
    }
  }
  return paths;
}

function canonical(path: string): string {
  // Resolve existing ancestors before considering a new file, including symlinks followed by '..'.
  let current = '/';
  for (const part of path.split('/')) {
    if (!part || part === '.') continue;
    current = join(current, part);
    const entry = lstatSync(current, { throwIfNoEntry: false });
    if (entry?.isSymbolicLink()) current = realpathSync(current);
  }
  return current;
}

function protectedPath(path: string, cwd: string, component: string): boolean {
  if (/(?:^|\/)(?:\.software-factory|\.git\/software-factory)(?:\/|$)/.test(path)) return true;
  const marker = '/.sdlc/orchestrations';
  const position = path.indexOf(marker);
  if (position < 0 || (path.length > position + marker.length && path[position + marker.length] !== '/')) return false;
  const [run, ...parts] = path.slice(position + marker.length + 1).split('/');
  if (!run || run !== process.env.SOFTWARE_FACTORY_RUN_ID) return true;
  const local = path.slice(0, position) === cwd;
  const [area, owner] = parts;
  const assignment = process.env.SOFTWARE_FACTORY_ASSIGNMENT_ID;
  if (local && area === 'scratch' && parts.length >= 3 && owner === (assignment || component)) return false;
  if (area === 'feedback' && parts.length === 2 && assignment && owner === `${assignment}.md`) {
    const pinned = process.env.SOFTWARE_FACTORY_FEEDBACK_ROOT;
    return pinned ? dirname(path) !== pinned : !local || component === components.ticket_orchestrator;
  }
  if (area !== 'factory') return true;
  return !(component === components.factory_orchestrator && local && parts.length === 2 && owner === 'factory-run.md');
}

// The owner's standing permissions change only through the owner's own form (ADR-045).
const permissionRecord = (path: string) => /\/tickets-system\/[^/]+\/standing-permissions\.md$/i.test(path);

// Where a named target really is: as written, and through its symlinks.
function located(raw: string, cwd: string): string[] {
  if (raw.startsWith('file://')) raw = fileURLToPath(raw);
  if (raw.startsWith('~/')) raw = `${homedir()}/${raw.slice(2)}`;
  const absolute = raw.startsWith('/') ? raw : `${cwd}/${raw}`;
  return [resolve(absolute), canonical(absolute)];
}

function denied(raw: string, cwd: string, component: string): boolean {
  return located(raw, cwd).some(path => protectedPath(path, cwd, component));
}

export function installWriteGuard(host: Host, component: string) {
  host.on('beforeToolCall', (event, ctx) => {
    // A tool the core has no name for may write anywhere; it is refused, never assumed harmless (ADR-029).
    if (event.unmapped) {
      emit('write_denied', { component, tool: event.toolName, reason_code: 'unmapped_tool' });
      return deny(`${event.toolName} is not a tool this factory lane can guard. Use the file and factory tools instead.`);
    }
    const paths = destinations(event.toolName, event.input);
    if (!paths) return;
    let scratch = '';
    try {
      const cwd = realpathSync(ctx.cwd);
      if (paths.some(path => path && located(path, cwd).some(permissionRecord))) {
        emit('write_denied', { component, tool: event.toolName, reason_code: 'permission_record' });
        return deny("Only the owner's form changes this record: `factory permission request` grants and `factory permission withdraw` takes back.");
      }
      if (paths.length && paths.every(path => path && !denied(path, cwd, component))) return;
      const { SOFTWARE_FACTORY_RUN_ID: run, SOFTWARE_FACTORY_ASSIGNMENT_ID: assignment } = process.env;
      // The one scratch this guard admits for the assignment, named so a refused worker can find it.
      if (run && assignment) scratch = ` Your writable scratch is ${cwd}/.sdlc/orchestrations/${run}/scratch/${assignment}/.`;
    } catch { /* An unresolved target is not permission to mutate it. */ }
    emit('write_denied', { component, tool: event.toolName, reason_code: 'managed_or_unresolved_path' });
    const remedy = component === components.worker
      ? `Use factory_assignment_context, factory_capture_evidence and your assigned submission tool (factory_submit_outcome, factory_report_blocker, factory_submit_verdict or factory_submit_ruling).${scratch}`
      : 'Use the installed factory CLI for scheduling, runs and reports; use assignment submit-ticket or block-ticket for the ticket handoff.';
    return deny(`Protected factory state or unresolved write target. ${remedy} Keep drafts outside managed paths; do not bypass the guard with a shell.`);
  });
}
