import { afterEach, beforeEach, expect, test } from 'bun:test';
import { mkdirSync, mkdtempSync, realpathSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { installWriteGuard } from './write-guard';
import { ompHost } from '../omp/host';

const state = '.sdlc/orchestrations/run';
const env = {
  SOFTWARE_FACTORY_RUN_ID: 'run', SOFTWARE_FACTORY_ASSIGNMENT_ID: 'author1',
  SOFTWARE_FACTORY_TICKET_ID: 'WCT-1', SOFTWARE_FACTORY_ATTEMPT: '2', SOFTWARE_FACTORY_DELIVERY_RECORD: '',
  SOFTWARE_FACTORY_FEEDBACK_ROOT: '',
};
let cwd: string;
let previous: Record<string, string | undefined>;
beforeEach(() => {
  previous = Object.fromEntries(Object.keys(env).map(key => [key, process.env[key]]));
  Object.assign(process.env, env);
  cwd = realpathSync(mkdtempSync(join(tmpdir(), 'write guard ')));
  mkdirSync(join(cwd, state, 'factory/WCT-1'), { recursive: true });
});
afterEach(() => {
  for (const [key, value] of Object.entries(previous)) {
    if (value === undefined) delete process.env[key]; else process.env[key] = value;
  }
  rmSync(cwd, { recursive: true, force: true });
});

function policy(component = 'worker') {
  let check: (event: unknown, context: unknown) => { block: boolean; reason: string } | undefined;
  installWriteGuard(ompHost({ on: (name: string, fn: typeof check) => { if (name === 'tool_call') check = fn; } } as never), component);
  return (input: Record<string, unknown>, toolName = 'write') => check({ toolName, input }, { cwd });
}

test('block any protected target in a patch before mutation, including aliases and new files', () => {
  const check = policy();
  symlinkSync(join(cwd, state), join(cwd, 'alias'));
  symlinkSync(join(cwd, state, 'factory'), join(cwd, 'nested'));
  for (const path of ['.software-factory/bin/factory', '.git/software-factory/v1/recovery/WCT-1/decision.json',
    `${state}/ticket-run.md`, `${state}/code/round-01/author/attempt-01/outcome.md`,
    'alias/new/record', 'nested/../round.md', pathToFileURL(join(cwd, state, 'receipt')).href, `${state}/feedback/other.md`]) {
    expect(check({ path })?.block).toBe(true);
    expect(check({ input: `@@:open app.py\n@@:find\na\n@@:rep\nb\n@@:open ${path}\n@@:find\nx\n@@:rep\ny` }, 'edit')?.reason).toContain('factory_submit_outcome');
  }
  expect(check({ patch: `*** Update File: ok\n*** Move to: ${state}/verdict.md` }, 'apply_patch')?.block).toBe(true);
  expect(check({ patch: '*** Add File: notes.md' }, 'apply_patch')).toBeUndefined();
  expect(check({ input: '*** Update File: notes.md' }, 'edit')).toBeUndefined();
  expect(check({ files: ['app.ts', { path: 'test.ts' }] }, 'ast_edit')).toBeUndefined();
  for (const target of [`${state}/ticket-run.md`, { path: `${state}/ticket-run.md` }, {}, '']) {
    expect(check({ files: ['app.ts', target] }, 'ast_edit')?.block).toBe(true);
  }
  expect(check({}, 'edit')?.block).toBe(true);
  expect(check({ path: `${state}/ticket-run.md` }, 'read')).toBeUndefined();
  for (const path of ['wordcount.py', 'obsidian-vault/docs/guide.md', `${state}/scratch/author1/log`, `${state}/feedback/author1.md`]) {
    expect(check({ path })).toBeUndefined();
  }
});

test('writable exceptions belong to this run, checkout, role and exact destination', () => {
  const worker = policy();
  for (const path of ['.sdlc/orchestrations', `${state}-old/scratch/author1/log`, `other/${state}/scratch/author1/log`,
    `${state}/scratch/author1`, `${state}/feedback/author1.md/extra`, `${state}/factory/factory-run.md`,
    `${state}/other/author1.md`, `${state}/factory/author1/log`, `other/${state}/feedback/author1.md`, '~/.software-factory/settings']) {
    expect(worker({ path })?.block).toBe(true);
  }
  expect(worker({ path: '.sdlc/orchestrations-notes/draft' })).toBeUndefined();
  expect(worker({ path: pathToFileURL(join(cwd, state, 'scratch/author1/notes')).href })).toBeUndefined();
  expect(policy('ticket_orchestrator')({ path: `${state}/feedback/author1.md` })?.block).toBe(true);
  delete process.env.SOFTWARE_FACTORY_ASSIGNMENT_ID;
  const factory = policy('factory_orchestrator');
  expect(factory({ path: `${state}/scratch/factory_orchestrator/draft` })).toBeUndefined();
  expect(factory({ path: `${state}/feedback/undefined.md` })?.block).toBe(true);
  for (const path of [`other/${state}/factory/factory-run.md`, `${state}/factory/factory-run.md/sub`,
    `${state}/factory/other.md`, `${state}/other/factory-run.md`]) expect(factory({ path })?.block).toBe(true);
});

test('a shared feedback exception is bound to the authorized planning checkout', () => {
  const root = join(cwd, 'planning', state, 'feedback');
  process.env.SOFTWARE_FACTORY_FEEDBACK_ROOT = root;
  for (const role of ['worker', 'ticket_orchestrator']) {
    const check = policy(role);
    expect(check({ path: join(root, 'author1.md') })).toBeUndefined();
    expect(check({ path: `${state}/feedback/author1.md` })?.block).toBe(true);
    expect(check({ path: join(cwd, 'other', state, 'feedback/author1.md') })?.block).toBe(true);
  }
});

test('planning handoffs and scheduling ownership require the CLI even before publication', () => {
  const factory = policy('factory_orchestrator');
  const ticket = policy('ticket_orchestrator');
  const dir = `${state}/factory/WCT-1`;
  process.env.SOFTWARE_FACTORY_DELIVERY_RECORD = join(cwd, dir, 'delivery.json');
  const dispatch = `${dir}/ticket-dispatch.md`;
  const outcome = `${dir}/outcome-02.md`;
  expect(factory({ path: `${state}/factory/factory-run.md` })).toBeUndefined();
  expect(factory({ path: dispatch })?.block).toBe(true);
  expect(factory({ path: `${dir}/ticket-dispatch-02.md` })?.block).toBe(true);
  expect(ticket({ path: dispatch })?.block).toBe(true);
  expect(ticket({ path: outcome })?.block).toBe(true);
  expect(factory({ path: `${state}/factory/owner.lock/owner.json` })?.block).toBe(true);
  expect(ticket({ path: `${dir}/outcome-01.md` })?.block).toBe(true);
  expect(factory({ path: outcome })?.block).toBe(true);
  for (const path of [dispatch, outcome]) {
    writeFileSync(join(cwd, path), 'retained');
    expect(factory({ path })?.block).toBe(true);
    expect(ticket({ path })?.block).toBe(true);
  }
});

test('a refused worker is told its own scratch, and a guessed attempt scratch stays refused', () => {
  // VF-001 (WC-T-001, slice-fixer-03): the fixer never saw scratch_dir, wrote to an attempt-local "scratch"
  // beside its dispatch, and was refused with no path to correct to.
  const guessed = `${state}/tests/slice-01/round-05/fixer/attempt-03/scratch/test_wordcount.py`;
  const own = `${cwd}/${state}/scratch/author1/`;
  const worker = policy()({ input: `@@:open ${guessed}\n@@:find\na\n@@:rep\nb\n` }, 'edit');
  expect(worker?.block).toBe(true);
  expect(worker?.reason).toContain(`Your writable scratch is ${own}.`);
  expect(policy()({ path: `${own}test_wordcount.py` })).toBeUndefined();
  // Another lane, such as the ticket lane probing a worker's scratch, is refused and is not told that scratch.
  const ticket = policy('ticket_orchestrator')({ path: `${state}/scratch/slice-fixer-03/write-probe.txt` });
  expect(ticket?.block).toBe(true);
  expect(ticket?.reason).not.toContain('scratch');
  delete process.env.SOFTWARE_FACTORY_ASSIGNMENT_ID;
  expect(policy()({ path: guessed })?.reason).not.toContain('Your writable scratch');
});
