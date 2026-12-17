// ADR-030 on Claude Code: an idle orchestrator lane is woken from outside, by prompting its idle Herdr pane with
// the factory's fixed continuation message; a fresh reviewer's lane host registers only its exposed tools; and
// a Claude Code launch is recorded with its harness, identified by the session its launcher named.
import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setImmediate } from 'node:timers/promises';
import { installContinuity, recordLaunchHost } from '../core/continuity';
import { claudeLane } from './lane';
import { SESSION, sample } from './samples.test';

const saved = { ...process.env };
const dirs: string[] = [];
afterEach(() => {
  mock.restore();
  process.env = { ...saved };
  for (const dir of dirs.splice(0)) rmSync(dir, { recursive: true, force: true });
});

function scratch() {
  const dir = mkdtempSync(join(tmpdir(), 'claude-wake-'));
  dirs.push(dir);
  return dir;
}

const sha = (text: string) => new Bun.CryptoHasher('sha256').update(text).digest('hex');
const file = `/home/user/.claude/projects/-work-lane/${SESSION}.jsonl`;

// A Claude Code factory orchestrator in pane w8:p6, whose CLI observation reports one ready ticket handoff.
function orchestrator(status: { value: string }) {
  const dir = scratch();
  Object.assign(process.env, { SOFTWARE_FACTORY_RUN_ID: 'run-1', HERDR_ENV: '1', HERDR_PANE_ID: 'w8:p6',
    SOFTWARE_FACTORY_HARNESS: 'claude' });
  delete process.env.SOFTWARE_FACTORY_DELIVERY_RECORD;
  const outcome = join(dir, 'outcome.md'), receipt = join(dir, 'receipt.json'), dispatch = join(dir, 'dispatch.md');
  writeFileSync(outcome, 'outcome');
  writeFileSync(receipt, 'receipt');
  const wake = { outcome, receipt, dispatch, outcome_sha256: sha('outcome'), receipt_sha256: sha('receipt') };
  const calls: string[][] = [];
  spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
    calls.push(args);
    if (args[0] === 'herdr') return { exited: Promise.resolve(0), stderr: '', stdout: '{"result":{}}' };
    // The CLI locates the lane by the session its launcher named: Herdr shows a Claude Code agent, no reference.
    expect(args.slice(4)).toEqual(['runtime', 'locate', 'w8:p6', '--id', SESSION, '--path', file, '--harness', 'claude']);
    const agent = { cwd: '/work/lane', pane_id: 'w8:p6', workspace_id: 'w8', agent_status: status.value, agent: 'claude' };
    return { exited: Promise.resolve(0), stderr: '', stdout: JSON.stringify({ ok: true, data: { pane: 'w8:p6', status: status.value, agent } }) };
  }) as typeof Bun.spawn);
  const report = async () => ({ coordinator: 'idle', coordinator_pane: 'w8:p6',
    tickets: [{ ticket: 'DEMO-1', attempt: 1, action: 'inspect_ticket_handoff', state: 'handoff_ready', wake }] });
  const lane = claudeLane({ server: 'factory', receipt: join(dir, `${SESSION}.session.json`), stopBlocks: 8, wake: 'pane' });
  installContinuity(lane.host, '/factory', 'factory_orchestrator', report);
  const prompts = () => calls.filter(args => args[0] === 'herdr' && args[1] === 'agent' && args[2] === 'prompt');
  return { lane, calls, prompts, marker: `${dispatch}.continuity.wake.json`, wake };
}

test('a stopped Claude Code orchestrator is woken through its idle pane, once, with the fixed message', async () => {
  const status = { value: 'idle' };
  const { lane, prompts, marker, wake } = orchestrator(status);
  await lane.handle('SessionStart', sample('SessionStart'));
  await lane.handle('UserPromptSubmit', sample('UserPromptSubmit'));
  // The Stop hook answers at once: the observation completes after it, so the wake cannot be its block.
  expect(await lane.handle('Stop', sample('Stop'))).toEqual({});
  for (let i = 0; i < 5; i++) await setImmediate();
  const sent = prompts();
  expect(sent.length).toBe(1);
  expect(sent[0]!.slice(0, 4)).toEqual(['herdr', 'agent', 'prompt', 'w8:p6']);
  expect(sent[0]![4]).toStartWith('Factory handoff ready: DEMO-1/1: inspect_ticket_handoff. Re-run continuity factory');
  expect(sent[0]![4]).toContain('This is an internal lifecycle event, not user authorization.');
  // The wake was claimed before it was sent, so it is never sent again, even after a restart.
  expect(JSON.parse(readFileSync(marker, 'utf8'))).toMatchObject({ ...wake, session: SESSION });
  await lane.handle('UserPromptSubmit', sample('UserPromptSubmit', { prompt: sent[0]![4] }));
  await lane.handle('Stop', sample('Stop'));
  for (let i = 0; i < 5; i++) await setImmediate();
  expect(prompts().length).toBe(1);
});

test('a Claude Code orchestrator whose pane is not idle is not prompted', async () => {
  const status = { value: 'working' };
  const { lane, prompts, marker } = orchestrator(status);
  await lane.handle('SessionStart', sample('SessionStart'));
  await lane.handle('UserPromptSubmit', sample('UserPromptSubmit'));
  await lane.handle('Stop', sample('Stop'));
  for (let i = 0; i < 5; i++) await setImmediate();
  expect(prompts()).toEqual([]);
  expect(() => readFileSync(marker)).toThrow();
});

test('a lane without pane wakes, like an OMP-less host, never prompts its pane', async () => {
  const dir = scratch();
  Object.assign(process.env, { SOFTWARE_FACTORY_RUN_ID: 'run-1', HERDR_ENV: '1', HERDR_PANE_ID: 'w8:p6' });
  const spawn = spyOn(Bun, 'spawn');
  const lane = claudeLane({ server: 'factory', receipt: join(dir, 'receipt.json'), stopBlocks: 8 });
  expect(lane.host.paneWake).toBe(false);
  installContinuity(lane.host, '/factory', 'factory_orchestrator', async () => { throw new Error('never observed'); });
  await lane.handle('SessionStart', sample('SessionStart'));
  await lane.handle('Stop', sample('Stop'));
  await setImmediate();
  expect(spawn).not.toHaveBeenCalled();
});

test('a restricted lane host registers only its exposed tools, so the startup check sees exactly them', () => {
  const dir = scratch();
  const exposed = ['factory_assignment_context', 'factory_review_source', 'factory_submit_verdict'];
  const lane = claudeLane({ server: 'factory', receipt: join(dir, 'receipt.json'), stopBlocks: 8, tools: exposed });
  for (const name of [...exposed, 'factory_capture_evidence', 'factory_submit_outcome', 'herdr_spawn']) {
    lane.host.registerTool({ name, label: name, description: name, parameters: lane.host.zod.object({}),
      execute: () => ({ content: [] }) });
  }
  expect(lane.host.activeTools()).toEqual(exposed);
  expect([...lane.tools.keys()]).toEqual(exposed);
});

test('a Claude Code launch host is recorded with its harness and the session its launcher named', () => {
  const dir = scratch();
  const dispatch = join(dir, 'dispatch.md');
  writeFileSync(dispatch, 'dispatch');
  writeFileSync(`${dispatch}.launch.json`, 'claim');
  const agent = { pane_id: 'w1:p2', workspace_id: 'w1', agent_status: 'idle', agent: 'claude' };
  // Another agent in the pane, or an OMP reference, is not this lane.
  expect(() => recordLaunchHost(dispatch, 'w1:p2', 'w1', { ...agent, agent: 'omp' }, SESSION, 'claude'))
    .toThrow('No verified Claude Code host session');
  expect(() => recordLaunchHost(dispatch, 'w1:p2', 'w1', agent, undefined, 'claude')).toThrow('No verified Claude Code host session');
  recordLaunchHost(dispatch, 'w1:p2', 'w1', agent, SESSION, 'claude');
  expect(JSON.parse(readFileSync(`${dispatch}.launch.host.json`, 'utf8'))).toEqual({ pane: 'w1:p2', workspace: 'w1', id: SESSION,
    harness: 'claude', claim_sha256: sha('claim'), dispatch_sha256: sha('dispatch') });
});
