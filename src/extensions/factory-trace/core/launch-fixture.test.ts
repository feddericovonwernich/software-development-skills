// Fixtures shared by the launch tests: a planning checkout, a delivery worktree and a pinned run layout.
// Named .test.ts so the native-client guards treat it as test code; it holds no tests of its own.
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

// Directories made by setupLayout; each test file removes them after every test with removeScratch.
const scratch: string[] = [];

export function removeScratch() {
  for (const path of scratch.splice(0)) rmSync(path, { recursive: true, force: true });
}

export function acquireSchedule(planning: string) {
  Object.assign(process.env, { HERDR_WORKSPACE_ID: 'w7', HERDR_PANE_ID: 'w7:p1',
    SOFTWARE_FACTORY_COMPONENT: 'factory_orchestrator', SOFTWARE_FACTORY_TICKET_ID: '', SOFTWARE_FACTORY_WORKER_NAME: '' });
  const result = Bun.spawnSync(['python3', fileURLToPath(new URL('../../../bin/factory', import.meta.url)),
    '--root', planning, 'schedule', 'acquire'], { env: process.env });
  if (!result.success) throw new Error(result.stdout.toString() + result.stderr.toString());
}

const startable = `
import sys
from pathlib import Path
tests, planning, run, ticket = sys.argv[1:]
sys.path.insert(0, tests)
from support.permission_ledger import record_grant
from support.vault import INTAKE, TICKET, ticket_project
folder = ticket_project(Path(planning))
(folder / 'intakes').mkdir()
(folder / 'intakes/DEM-R-001-run-summary.md').write_text(INTAKE)
(folder / 'tickets' / (ticket + '.md')).write_text(TICKET.replace('DEM-T-001', ticket))
record_grant(planning, run, [ticket], 'next-ticket')
`;

// What a ticket needs before it may start (ADR-045): its note, the intake it comes from and the owner's permission.
export function allowStart(fixture: { planning: string; ticket: string }) {
  const written = Bun.spawnSync(['python3', '-c', startable, fileURLToPath(new URL('../../../../tests', import.meta.url)),
    fixture.planning, process.env.SOFTWARE_FACTORY_RUN_ID!, fixture.ticket]);
  if (!written.success) throw new Error(written.stderr.toString());
}

export function setupLayout(attempt = 1) {
  const directory = mkdtempSync(join(tmpdir(), 'factory-launch-'));
  scratch.push(directory);
  const planning = join(directory, 'planning checkout');
  const worktree = join(directory, 'delivery checkout');
  const repository = join(directory, 'service');
  for (const path of [planning, repository]) {
    mkdirSync(path);
    const git = Bun.spawnSync(['git', 'init', '-q', path]);
    if (!git.success) throw new Error(git.stderr.toString());
    writeFileSync(join(path, '.gitignore'), '/.sdlc/orchestrations/\n');
  }
  for (const args of [['add', '.gitignore'], ['-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
    'commit', '--no-gpg-sign', '-qm', 'fixture'], ['worktree', 'add', '-qb', 'feature/pay', worktree]]) {
    const git = Bun.spawnSync(['git', '-C', repository, ...args]);
    if (!git.success) throw new Error(git.stderr.toString());
  }
  const run = process.env.SOFTWARE_FACTORY_RUN_ID!;
  const factoryDir = join(planning, '.sdlc/orchestrations', run, 'factory');
  const ticket = 'PAY-1';
  const ticketDir = join(factoryDir, ticket);
  mkdirSync(ticketDir, { recursive: true });
  const factory_run = join(factoryDir, 'factory-run.md');
  const dispatch = join(ticketDir, attempt === 1 ? 'ticket-dispatch.md' : `ticket-dispatch-0${attempt}.md`);
  writeFileSync(factory_run, 'round-first-v1');
  if (attempt === 1) writeFileSync(dispatch, 'ticket instructions');
  const record = join(ticketDir, 'delivery.json');
  if (attempt > 1) {
    const pin = Bun.spawnSync(['python3', fileURLToPath(new URL('../../../bin/factory-run-layout', import.meta.url)),
      'pin', run, ticket, worktree, '--factory-run', factory_run]);
    if (!pin.success) throw new Error(pin.stderr.toString());
  }
  return { planning, repository, worktree, ticket, factory_run, dispatch, record, root: join(worktree, '.sdlc/orchestrations', run) };
}

type TicketFixture = { ticket: string; factory_run: string; record: string; dispatch: string; repository: string };

export function writeTicketDispatch(fixture: TicketFixture, name: string, overrides: Record<string, string | number | object> = {}) {
  const metadata: Record<string, string | number | object> = {
    run: process.env.SOFTWARE_FACTORY_RUN_ID!,
    ticket: fixture.ticket,
    assignment: 'ticket-1',
    attempt: 1,
    orchestrator: name,
    writer: 'factory',
    factory_run: fixture.factory_run,
    record: fixture.record,
    outcome: join(dirname(fixture.record), 'outcome-01.md'),
    question: join(dirname(fixture.record), 'question-01.md'),
    answer: join(dirname(fixture.record), 'answer-01.md'),
    repository: fixture.repository,
    branch: 'feature/pay',
    base: 'main',
    ...overrides,
  };
  writeFileSync(fixture.dispatch, ['---', ...Object.entries(metadata)
    .map(([key, value]) => `${key}: ${typeof value === 'number' ? value : JSON.stringify(value)}`),
  '---', 'Implement the assigned ticket.', ''].join('\n'));
}

// Herdr refuses `agent get NAME` for a name no live agent holds; a launch asks it first (ADR-044).
export function unheldName(args: string[]) {
  if (args[0] !== 'herdr' || args[1] !== 'agent' || args[2] !== 'get' || /^w[^:]+:p[^:]+$/.test(args[3]!)) return undefined;
  return { stdout: '', stderr: JSON.stringify({ error: { code: 'agent_not_found' } }), exited: Promise.resolve(1) };
}

export function idleAgent(calls: string[][], pane: string) {
  const command = calls.findLast(call => call[2] === 'run' && call[3] === pane)![4];
  const value = /--session-id=([a-f0-9-]+)/.exec(command)![1];
  return { agent: { agent_status: 'idle', pane_id: pane, workspace_id: 'w7',
    agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'id', value } } };
}

export function layoutProcess(args: string[], options?: { env?: typeof process.env }) {
  if (args[4] === 'runtime' && args[5] !== 'lane') {
    const pane = args[6];
    const agent = { cwd: args[3], pane_id: pane, workspace_id: 'w7', agent_status: 'idle',
      agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'id', value: args[8] } };
    return { stdout: JSON.stringify({ ok: true, data: { status: 'idle', pane, agent } }), stderr: '', exited: Promise.resolve(0) };
  }
  const child = Bun.spawnSync(args, { env: options?.env });
  return { stdout: child.stdout, stderr: child.stderr, exited: Promise.resolve(child.exitCode) };
}
