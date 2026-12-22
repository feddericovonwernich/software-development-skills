// The Claude Code registration maps each recorded Claude Code hook event onto the core's events, in order, and
// each core decision back onto Claude Code's hook output.
import { afterEach, expect, test } from 'bun:test';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { HookEvent } from '../core';
import { claudeLane } from './lane';
import { toolCall, toolResult } from './tools';
import { branch } from './transcript';
import { MODEL, SESSION, mcpCall, sample } from './samples.test';

const dirs: string[] = [];
afterEach(() => { for (const dir of dirs.splice(0)) rmSync(dir, { recursive: true, force: true }); });

function lane(stopBlocks = 8) {
  const dir = mkdtempSync(join(tmpdir(), 'claude-lane-'));
  dirs.push(dir);
  const receipt = join(dir, `${SESSION}.session.json`);
  return { ...claudeLane({ server: 'factory', receipt, stopBlocks }), receipt, dir };
}

test('each Claude Code event reaches the core events it stands for, in order, with the core shapes', async () => {
  const { host, handle, receipt } = lane();
  const seen: [HookEvent, unknown, Record<string, unknown>][] = [];
  const events: HookEvent[] = ['beforeToolCall', 'afterToolResult', 'sessionStart', 'userInput', 'beforeAgentStart',
    'agentStart', 'agentEnd', 'sessionSwitch', 'sessionBranch', 'sessionTree', 'sessionClear', 'sessionShutdown'];
  for (const event of events) {
    host.on(event, ((payload: unknown, ctx: any) => {
      seen.push([event, payload, { cwd: ctx.cwd, model: ctx.model, agentKind: ctx.agentKind, id: ctx.session.id(),
        file: ctx.session.file(), interactive: ctx.interactive, idle: ctx.idle(), pending: ctx.pendingMessages() }]);
    }) as never);
  }
  const file = `/home/user/.claude/projects/-work-lane/${SESSION}.jsonl`;
  const context = { cwd: '/work/lane', model: { provider: 'anthropic', id: MODEL }, agentKind: 'main', id: SESSION, file,
    interactive: false, pending: false };
  expect(await handle('SessionStart', sample('SessionStart'))).toEqual({});
  expect(JSON.parse(readFileSync(receipt, 'utf8'))).toEqual({ harness: 'claude', source: 'startup', session_id: SESSION,
    transcript_path: file, cwd: '/work/lane' });
  expect(await handle('UserPromptSubmit', sample('UserPromptSubmit'))).toEqual({});
  expect(await handle('PreToolUse', sample('PreToolUse'))).toEqual({});
  expect(await handle('PostToolUse', sample('PostToolUse'))).toEqual({});
  expect(await handle('Stop', sample('Stop'))).toEqual({});
  expect(await handle('SessionEnd', sample('SessionEnd'))).toEqual({});
  expect(seen.map(([event]) => event)).toEqual(['sessionStart', 'userInput', 'beforeAgentStart', 'agentStart',
    'beforeToolCall', 'afterToolResult', 'agentEnd', 'sessionShutdown']);
  for (const [event, , ctx] of seen) expect(ctx).toEqual({ ...context, idle: !['beforeAgentStart', 'agentStart', 'beforeToolCall', 'afterToolResult'].includes(event) });
  expect(seen[1]![1]).toEqual({ text: 'Reply with one word.', source: 'interactive', images: [] });
  expect(seen[2]![1]).toEqual({ reason: 'prompt', prompt: 'Reply with one word.', images: [] });
  expect(seen[4]![1]).toEqual({ toolName: 'read', input: { path: '/work/lane/a.txt' } });
  expect(seen[5]![1]).toEqual({ toolName: 'read', isError: false, content: [{ type: 'text', text: 'hello\n' }],
    details: { resolvedPath: '/work/lane/a.txt', displayContent: { text: 'hello\n' } } });
  expect(seen[6]![1]).toEqual({ messages: [{ role: 'assistant', stopReason: 'stop', content: [{ type: 'text' }] }],
    willContinue: false, awaitingAsyncWork: false });
});

test('a session end maps by its reason, and a compaction is no new start', async () => {
  const { host, handle } = lane();
  const seen: string[] = [];
  for (const event of ['sessionStart', 'sessionClear', 'sessionSwitch', 'sessionShutdown'] as HookEvent[]) {
    host.on(event, (() => { seen.push(event); }) as never);
  }
  await handle('SessionStart', sample('SessionStart'));
  await handle('SessionStart', sample('SessionStart', { source: 'compact' }));
  await handle('SessionEnd', sample('SessionEnd', { reason: 'clear' }));
  await handle('SessionStart', sample('SessionStart', { source: 'clear', model: undefined }, 'second'));
  await handle('SessionEnd', sample('SessionEnd', { reason: 'resume' }, 'second'));
  await handle('SessionStart', sample('SessionStart', { source: 'resume' }));
  // A hook of another session with no end in between is a switch, before the hook's own events.
  await handle('Stop', sample('Stop', {}, 'third'));
  await handle('SessionEnd', sample('SessionEnd', { reason: 'logout' }, 'third'));
  expect(seen).toEqual(['sessionStart', 'sessionClear', 'sessionStart', 'sessionSwitch', 'sessionStart', 'sessionSwitch',
    'sessionShutdown']);
});

test('core decisions return as Claude Code hook output', async () => {
  const { host, handle } = lane(2);
  host.on('beforeToolCall', () => undefined);
  host.on('beforeToolCall', async event => event.toolName === 'write' ? { action: 'deny', reason: 'protected' } : undefined);
  host.on('beforeToolCall', event => { if (event.toolName === 'edit') throw new Error('broken'); });
  host.on('userInput', (event, ctx) => { if (event.text === 'stop') { ctx.ui.notify('Not now.', 'warning'); return { action: 'handled' }; } });
  let reached = 0;
  host.on('beforeAgentStart', () => { reached += 1; });
  host.on('agentEnd', () => { host.wake?.('wake', 'Continue the assignment.'); });
  host.on('afterToolResult', (_event, ctx) => { ctx.ui.notify('Audited.', 'info'); });
  await handle('SessionStart', sample('SessionStart'));
  expect(await handle('PreToolUse', sample('PreToolUse', { tool_name: 'Write', tool_input: { file_path: '/x', content: '' } })))
    .toEqual({ hookSpecificOutput: { hookEventName: 'PreToolUse', permissionDecision: 'deny', permissionDecisionReason: 'protected' } });
  expect(await handle('PreToolUse', sample('PreToolUse', { tool_name: 'Edit', tool_input: { file_path: '/x' } })))
    .toMatchObject({ hookSpecificOutput: { permissionDecision: 'deny', permissionDecisionReason: 'Factory hook failed: broken' } });
  expect(await handle('UserPromptSubmit', sample('UserPromptSubmit', { prompt: 'stop' }))).toEqual({ decision: 'block', reason: 'warning: Not now.' });
  expect(reached).toBe(0);
  expect(await handle('PostToolUse', sample('PostToolUse'))).toEqual({ systemMessage: 'Audited.' });
  // A wake continues the turn the Stop hook answers, up to Claude Code's block cap; outside a stop there is none.
  expect(host.wake).toBeUndefined();
  expect(await handle('Stop', sample('Stop'))).toEqual({ decision: 'block', reason: 'Continue the assignment.' });
  expect(await handle('Stop', sample('Stop', { stop_hook_active: true }))).toEqual({ decision: 'block', reason: 'Continue the assignment.' });
  expect(await handle('Stop', sample('Stop', { stop_hook_active: true }))).toEqual({});
  expect(await handle('Stop', sample('Stop'))).toEqual({ decision: 'block', reason: 'Continue the assignment.' });
});

test('a lane that did not see its session start refuses', async () => {
  const { handle } = lane();
  expect(await handle('PreToolUse', sample('PreToolUse'))).toMatchObject({ hookSpecificOutput: { permissionDecision: 'deny' } });
  expect(await handle('UserPromptSubmit', sample('UserPromptSubmit'))).toMatchObject({ decision: 'block' });
  expect(await handle('Stop', sample('Stop'))).toEqual({});
});

test('Claude Code tools map onto the core vocabulary, and a tool without a core name stays unmapped', () => {
  expect(toolCall('Write', { file_path: '/a', content: 'x' }, 'factory')).toEqual({ toolName: 'write', input: { path: '/a', content: 'x' } });
  expect(toolCall('MultiEdit', { file_path: '/a', edits: [] }, 'factory')).toEqual({ toolName: 'edit', input: { path: '/a', edits: [] } });
  expect(toolCall('NotebookEdit', { notebook_path: '/n.ipynb' }, 'factory')).toEqual({ toolName: 'edit', input: { path: '/n.ipynb' } });
  expect(toolCall('Bash', { command: 'true' }, 'factory')).toEqual({ toolName: 'bash', input: { command: 'true' } });
  expect(toolCall('TodoWrite', { todos: [] }, 'factory').toolName).toBe('todo');
  expect(toolCall('AskUserQuestion', { questions: [{ question: '<form></form>', options: [] }] }, 'factory'))
    .toEqual({ toolName: 'ask', input: { questions: [{ question: '<form></form>', options: [] }], html: '<form></form>' } });
  expect(toolCall('AskUserQuestion', { questions: [{ question: 'a' }, { question: 'b' }] }, 'factory').input.html).toBeUndefined();
  expect(toolCall('mcp__factory__factory_telemetry', { kind: 'k' }, 'factory')).toEqual({ toolName: 'factory_telemetry', input: { kind: 'k' } });
  expect(toolCall('mcp__other__factory_telemetry', {}, 'factory')).toEqual({ toolName: 'mcp__other__factory_telemetry', input: {}, unmapped: true });
  expect(toolCall('Monitor', { command: 'x' }, 'factory')).toEqual({ toolName: 'Monitor', input: { command: 'x' }, unmapped: true });
  expect(toolResult('Read', {}, { type: 'image', file: { filePath: '/i.png' } }, 'factory'))
    .toEqual({ toolName: 'read', isError: false, content: [], details: { resolvedPath: '/i.png' } });
  expect(toolResult('Bash', {}, { stdout: 'x' }, 'factory')).toEqual({ toolName: 'bash', isError: false, content: [] });
});

test('the active branch of a Claude Code transcript is its chain of messages, tool calls and results named as the core names them', () => {
  const dir = mkdtempSync(join(tmpdir(), 'claude-transcript-'));
  dirs.push(dir);
  const file = join(dir, `${SESSION}.jsonl`);
  const lines = [
    { type: 'mode', mode: 'default' },
    { type: 'user', uuid: 'u1', parentUuid: null, isSidechain: false, message: { role: 'user', content: 'hi' } },
    { type: 'attachment', uuid: 'a1', parentUuid: 'u1' },
    { type: 'assistant', uuid: 'x1', parentUuid: 'a1', isSidechain: false, message: { role: 'assistant', content: [{ type: 'text', text: 'abandoned' }] } },
    { type: 'assistant', uuid: 'c1', parentUuid: 'a1', isSidechain: false, message: { role: 'assistant', content: [{ type: 'tool_use', id: 't' }] } },
    { type: 'user', uuid: 'r1', parentUuid: 'c1', isSidechain: false, message: { role: 'user', content: [{ type: 'tool_result', tool_use_id: 't' }] } },
    { type: 'user', uuid: 'm1', parentUuid: 'r1', isMeta: true, isSidechain: false, message: { role: 'user', content: 'meta' } },
    { type: 'assistant', uuid: 's1', parentUuid: 'm1', isSidechain: true, message: { role: 'assistant', content: [] } },
    { type: 'assistant', uuid: 'd1', parentUuid: 'm1', isSidechain: false, message: { role: 'assistant', content: [{ type: 'text', text: 'done' }] } },
  ];
  writeFileSync(file, `${lines.map(line => JSON.stringify(line)).join('\n')}\nnot json\n`);
  expect(branch(file)).toEqual([
    { type: 'message', id: 'u1', message: { role: 'user', content: 'hi' } },
    { type: 'message', id: 'c1', message: { role: 'assistant', content: [{ type: 'toolCall' }] } },
    { type: 'message', id: 'r1', message: { role: 'toolResult', content: [{ type: 'tool_result' }] } },
    { type: 'message', id: 'd1', message: { role: 'assistant', content: [{ type: 'text', text: 'done' }] } },
  ]);
  expect(branch(join(dir, 'missing.jsonl'))).toEqual([]);
  expect(branch(undefined)).toEqual([]);
});

test('MCP tool calls of the lane arrive at the core under their own names', async () => {
  const { host, handle } = lane();
  const calls: unknown[] = [];
  host.on('beforeToolCall', event => { calls.push(event); });
  await handle('SessionStart', sample('SessionStart'));
  await handle('PreToolUse', mcpCall('factory_submit_verdict', { verdict: 'x' }));
  expect(calls).toEqual([{ toolName: 'factory_submit_verdict', input: { verdict: 'x' } }]);
});

test('a host that goes away ends the session it holds open, once, before its SessionEnd hook could', async () => {
  const { host, handle, close } = lane();
  const ended: string[] = [];
  host.on('sessionShutdown', ((_payload: unknown, ctx: any) => { ended.push(ctx.session.id()); }) as never);
  await close();
  expect(ended).toEqual([]);
  await handle('SessionStart', sample('SessionStart'));
  await handle('UserPromptSubmit', sample('UserPromptSubmit'));
  await close();
  await close();
  // Claude Code's own SessionEnd, if it still arrives, finds the session ended.
  expect(await handle('SessionEnd', sample('SessionEnd'))).toEqual({});
  expect(ended).toEqual([SESSION]);
});

test("a shell's cd never moves the lane's working directory, so the factory root stays the launch checkout", async () => {
  const { host, handle } = lane();
  const cwds: string[] = [];
  host.on('beforeToolCall', ((_payload: unknown, ctx: any) => { cwds.push(ctx.cwd); }) as never);
  await handle('SessionStart', sample('SessionStart'));
  await handle('PreToolUse', sample('PreToolUse'));
  // Claude Code reports the shell's current directory with every hook; after `cd /elsewhere` it is that directory.
  await handle('PreToolUse', { ...sample('PreToolUse'), cwd: '/work/lane/.software-factory/skills/sdlc-orchestrator' });
  expect(cwds).toEqual(['/work/lane', '/work/lane']);
});

// Recorded live with Claude Code 2.1.354: one reply calls two tools at once. The second call follows the first, but each
// result hangs from its own call, so the newest entry leaves the other call or its result off the branch.
test('parallel tool calls are no rewind, and a rewind past their prompt still is', async () => {
  const { host, handle, dir } = lane();
  const seen: string[] = [];
  host.on('sessionTree', (() => { seen.push('tree'); }) as never);
  const file = join(dir, 'transcript.jsonl');
  const prompt = (uuid: string, parentUuid: string | null) =>
    ({ type: 'user', uuid, parentUuid, message: { role: 'user', content: uuid } });
  const call = (uuid: string, parentUuid: string) =>
    ({ type: 'assistant', uuid, parentUuid, message: { role: 'assistant', content: [{ type: 'tool_use', id: uuid }] } });
  const result = (uuid: string, parentUuid: string) =>
    ({ type: 'user', uuid, parentUuid, message: { role: 'user', content: [{ type: 'tool_result', tool_use_id: parentUuid }] } });
  const at = (name: string) => ({ ...sample(name), transcript_path: file });
  const rows: object[] = [prompt('u1', null)];
  const hook = async (name: string, ...more: object[]) => {
    rows.push(...more);
    writeFileSync(file, rows.map(row => JSON.stringify(row)).join('\n') + '\n');
    await handle(name, at(name));
  };
  await hook('SessionStart');
  await hook('PreToolUse', call('c1', 'u1'), call('c2', 'c1'));
  await hook('PostToolUse', result('r1', 'c1')); // c2 is off the branch.
  await hook('PostToolUse', result('r2', 'c2')); // r1 is off the branch.
  await hook('PreToolUse', call('c3', 'r2'));
  expect(seen).toEqual([]);
  await hook('PreToolUse', prompt('u2', null));
  expect(seen).toEqual(['tree']);
});

// Recorded live in #130: /rewind fires no hook and keeps the session and transcript; the next message forks the chain.
test('a rewind, seen as a fork of the transcript, reaches the core as session tree navigation once; compaction does not', async () => {
  const { host, handle, dir } = lane();
  const seen: string[] = [];
  host.on('sessionTree', (() => { seen.push('tree'); }) as never);
  const file = join(dir, 'transcript.jsonl');
  const user = (uuid: string, parentUuid: string | null, text: string) =>
    ({ type: 'user', uuid, parentUuid, message: { role: 'user', content: text } });
  const said = (uuid: string, parentUuid: string, text: string) =>
    ({ type: 'assistant', uuid, parentUuid, message: { role: 'assistant', content: [{ type: 'text', text }] } });
  const write = (...rows: object[]) => writeFileSync(file, rows.map(row => JSON.stringify(row)).join('\n') + '\n');
  const at = (name: string, extra: Record<string, unknown> = {}) => ({ ...sample(name), transcript_path: file, ...extra });
  const one = [user('u1', null, 'one'), said('a1', 'u1', 'one')];
  const two = [...one, user('u2', 'a1', 'two'), said('a2', 'u2', 'two')];
  write(...two);
  await handle('SessionStart', at('SessionStart'));
  await handle('PreToolUse', at('PreToolUse'));
  expect(seen).toEqual([]);
  // /rewind to before "two", then "three": appended, with the parent "two" had.
  write(...two, user('u3', 'a1', 'three'));
  await handle('PreToolUse', at('PreToolUse'));
  await handle('PreToolUse', at('PreToolUse'));
  expect(seen).toEqual(['tree']);
  // Compaction restarts the chain at its boundary; its session start takes a new baseline.
  write(...two, user('u3', 'a1', 'three'), user('c1', null, 'summary'), said('c2', 'c1', 'go on'));
  await handle('SessionStart', at('SessionStart', { source: 'compact' }));
  await handle('PreToolUse', at('PreToolUse'));
  expect(seen).toEqual(['tree']);
});
