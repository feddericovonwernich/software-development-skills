// The whole core on the Claude Code lane host: its guards answer Claude Code's hooks, and a session that is
// cleared or switched is refused rather than continued.
import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { context, trace } from '@opentelemetry/api';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { installFactory } from '../core';
import { claudeLane } from './lane';
import { sample } from './samples.test';

const saved = { ...process.env };
const dirs: string[] = [];
afterEach(() => {
  mock.restore();
  context.disable();
  trace.disable();
  process.env = { ...saved };
  for (const dir of dirs.splice(0)) rmSync(dir, { recursive: true, force: true });
});

function lane(env: Record<string, string> | ((cwd: string) => Record<string, string>)) {
  const cwd = realpathSync(mkdtempSync(join(tmpdir(), 'claude-factory-')));
  dirs.push(cwd);
  for (const key of Object.keys(process.env)) {
    if (key.startsWith('SOFTWARE_FACTORY_') || key.startsWith('HERDR_')) delete process.env[key];
  }
  Object.assign(process.env, typeof env === 'function' ? env(cwd) : env);
  const claude = claudeLane({ server: 'factory', receipt: join(cwd, 'receipt.json'), stopBlocks: 8 });
  installFactory(claude.host);
  const at = (event: string, fields: Record<string, unknown> = {}, session = 'session-1') =>
    claude.handle(event, sample(event, { cwd, transcript_path: join(cwd, `${session}.jsonl`), ...fields }, session));
  return { cwd, at };
}

const denied = (reason: string) => ({ hookSpecificOutput: { hookEventName: 'PreToolUse', permissionDecision: 'deny',
  permissionDecisionReason: expect.stringContaining(reason) } });

test('the write guard denial arrives as the PreToolUse deny, and an unmapped tool is denied', async () => {
  const { cwd, at } = lane({ SOFTWARE_FACTORY_COMPONENT: 'factory_orchestrator' });
  await at('SessionStart');
  expect(await at('PreToolUse', { tool_name: 'Write', tool_input: { file_path: join(cwd, '.software-factory/state.json'), content: '{}' } }))
    .toEqual(denied('Protected factory state'));
  expect(await at('PreToolUse', { tool_name: 'MultiEdit', tool_input: { file_path: join(cwd, '.git/software-factory/x'), edits: [] } }))
    .toEqual(denied('Protected factory state'));
  expect(await at('PreToolUse', { tool_name: 'Write', tool_input: { file_path: join(cwd, 'notes.md'), content: 'x' } })).toEqual({});
  expect(await at('PreToolUse', { tool_name: 'Bash', tool_input: { command: 'true' } })).toEqual({});
  expect(await at('PreToolUse', { tool_name: 'Monitor', tool_input: { command: 'tail -f x' } }))
    .toEqual(denied('Monitor is not a tool this factory lane can guard'));
});

test('a message-only customer channel refuses the native ask', async () => {
  const { at } = lane({ SOFTWARE_FACTORY_COMPONENT: 'factory_orchestrator', SOFTWARE_FACTORY_CUSTOMER_CHANNEL: 'message' });
  await at('SessionStart');
  expect(await at('PreToolUse', { tool_name: 'AskUserQuestion', tool_input: { questions: [{ question: 'Proceed?', header: 'Go',
    options: [{ label: 'Yes', description: '' }, { label: 'No', description: '' }], multiSelect: false }] } }))
    .toEqual(denied('Message-only customer'));
});

test('a startup on another model than the pinned one ends the lane host', async () => {
  const exit = spyOn(process, 'exit').mockImplementation((() => { throw new Error('exited'); }) as never);
  const { at } = lane({ SOFTWARE_FACTORY_COMPONENT: 'factory_orchestrator', SOFTWARE_FACTORY_STARTUP_MODEL: 'anthropic/claude-opus-5-5' });
  // The lane host process ends there; its hook clients then refuse (see socket.test.ts).
  await at('SessionStart');
  expect(exit).toHaveBeenCalledWith(1);
});

// A ticket orchestrator whose execution the launch bound to session-1; the CLI's execution guard admits it.
function boundTicket() {
  const ticket = lane(cwd => {
    const dispatch = join(cwd, 'ticket-dispatch.md');
    const id = randomUUID();
    writeFileSync(`${dispatch}.launch.json`, JSON.stringify({ dispatch, execution_id: id, generation: 1, outcome: join(cwd, 'outcome.md') }));
    writeFileSync(`${dispatch}.launch.host.json`, JSON.stringify({ id: 'session-1' }));
    return { SOFTWARE_FACTORY_COMPONENT: 'ticket_orchestrator', SOFTWARE_FACTORY_EXECUTION_DISPATCH: dispatch,
      SOFTWARE_FACTORY_EXECUTION_ID: id, SOFTWARE_FACTORY_EXECUTION_GENERATION: '1' };
  });
  const guards: string[] = [];
  spyOn(Bun, 'spawn').mockImplementation(((argv: string[]) => {
    guards.push(argv.slice(4, 6).join(' '));
    return { stdout: JSON.stringify({ ok: true, data: {} }), stderr: '', exited: Promise.resolve(0) };
  }) as unknown as typeof Bun.spawn);
  return { ...ticket, guards };
}

test('after /clear the lane refuses instead of continuing on the new session', async () => {
  const { at, guards } = boundTicket();
  await at('SessionStart');
  expect(await at('UserPromptSubmit')).toEqual({});
  expect(await at('PreToolUse', { tool_name: 'Bash', tool_input: { command: 'true' } })).toEqual({});
  expect(guards).toEqual(['execution guard']);
  // /clear ends the session and starts another one with a new id.
  await at('SessionEnd', { reason: 'clear' });
  await at('SessionStart', { source: 'clear', model: undefined }, 'session-2');
  expect(await at('UserPromptSubmit', {}, 'session-2')).toEqual({});
  expect(await at('PreToolUse', { tool_name: 'Bash', tool_input: { command: 'true' } }, 'session-2'))
    .toEqual(denied('Execution is not active for this assignment'));
  expect(guards).toEqual(['execution guard']);
});

test('a hook of another session with no session end is a switch, and is refused too', async () => {
  const { at } = boundTicket();
  await at('SessionStart');
  await at('UserPromptSubmit');
  expect(await at('PreToolUse', { tool_name: 'Read', tool_input: { file_path: '/etc/hostname' } })).toEqual({});
  expect(await at('PreToolUse', { tool_name: 'Read', tool_input: { file_path: '/etc/hostname' } }, 'session-2'))
    .toEqual(denied('Execution is not active for this assignment'));
});
