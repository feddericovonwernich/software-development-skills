// The lane host and its hook client as separate processes, as Claude Code runs them: each recorded hook event
// goes from the hook client over the lane's socket to the core and back as Claude Code's hook output.
import { afterEach, expect, test } from 'bun:test';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { Subprocess } from 'bun';
import { SESSION, sample } from './samples.test';

const dirs: string[] = [];
const hosts: Subprocess[] = [];
afterEach(() => {
  for (const host of hosts.splice(0)) host.kill();
  for (const dir of dirs.splice(0)) rmSync(dir, { recursive: true, force: true });
});

function lane() {
  // A short directory: a Unix socket path has a length limit.
  const root = realpathSync(mkdtempSync('/tmp/cl-'));
  dirs.push(root);
  const directory = join(root, 'lane');
  mkdirSync(directory, { mode: 0o700 });
  const cwd = join(root, 'work');
  mkdirSync(cwd);
  return { cwd, socket: join(directory, `${SESSION}.sock`), receipt: join(directory, `${SESSION}.session.json`) };
}

function start(socket: string, receipt: string, cwd: string) {
  const env: Record<string, string> = {};
  for (const [key, value] of Object.entries(process.env)) {
    if (value !== undefined && !key.startsWith('SOFTWARE_FACTORY_') && !key.startsWith('HERDR_')) env[key] = value;
  }
  const host = Bun.spawn(['bun', join(import.meta.dir, 'mcp.ts'), '--socket', socket, '--receipt', receipt, '--server', 'factory',
    '--stop-blocks', '8'], { cwd, env: { ...env, SOFTWARE_FACTORY_COMPONENT: 'factory_orchestrator' },
    stdin: 'pipe', stdout: 'pipe', stderr: 'pipe' });
  hosts.push(host);
  return host;
}

async function hook(event: string, input: unknown, socket: string, deadline = 5000) {
  const client = Bun.spawn(['bun', join(import.meta.dir, 'hook.ts'), event, socket, String(deadline)],
    { stdin: new TextEncoder().encode(JSON.stringify(input)), stdout: 'pipe', stderr: 'pipe' });
  const [code, out] = await Promise.all([client.exited, new Response(client.stdout).text()]);
  expect(code).toBe(0);
  return JSON.parse(out);
}

async function listening(socket: string) {
  for (let tries = 0; tries < 100 && !existsSync(socket); tries++) await Bun.sleep(50);
  expect(existsSync(socket)).toBe(true);
}

test('each recorded hook event round-trips from the hook client through the lane socket to the core', async () => {
  const { cwd, socket, receipt } = lane();
  const at = (event: string, fields: Record<string, unknown> = {}) => sample(event, { cwd, transcript_path: join(cwd, 's.jsonl'), ...fields });
  // Claude Code runs the session start hook while it starts the MCP server: the client waits for the host.
  const started = hook('SessionStart', at('SessionStart'), socket);
  await Bun.sleep(300);
  const host = start(socket, receipt, cwd);
  expect(await started).toEqual({});
  expect(statSync(socket).mode & 0o777).toBe(0o600);
  expect(JSON.parse(readFileSync(receipt, 'utf8'))).toEqual({ harness: 'claude', source: 'startup', session_id: SESSION,
    transcript_path: join(cwd, 's.jsonl'), cwd });
  expect(statSync(receipt).mode & 0o777).toBe(0o600);
  expect(await hook('UserPromptSubmit', at('UserPromptSubmit'), socket)).toEqual({});
  expect(await hook('PreToolUse', at('PreToolUse'), socket)).toEqual({});
  expect(await hook('PreToolUse', at('PreToolUse', { tool_name: 'Write',
    tool_input: { file_path: join(cwd, '.software-factory/state.json'), content: '{}' } }), socket))
    .toMatchObject({ hookSpecificOutput: { hookEventName: 'PreToolUse', permissionDecision: 'deny',
      permissionDecisionReason: expect.stringContaining('Protected factory state') } });
  expect(await hook('PostToolUse', at('PostToolUse'), socket)).toEqual({});
  expect(await hook('Stop', at('Stop'), socket)).toEqual({});
  expect(await hook('SessionEnd', at('SessionEnd'), socket)).toEqual({});

  // The same process serves the session's MCP tools on stdio.
  host.stdin.write(`${JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-06-18' } })}\n`);
  host.stdin.write(`${JSON.stringify({ jsonrpc: '2.0', id: 2, method: 'tools/list' })}\n`);
  host.stdin.flush();
  const reader = host.stdout.getReader();
  let text = '';
  while (text.split('\n').length < 3) text += new TextDecoder().decode((await reader.read()).value);
  const [init, list] = text.trim().split('\n').map(line => JSON.parse(line));
  expect(init.result).toMatchObject({ protocolVersion: '2025-06-18', capabilities: { tools: {} }, serverInfo: { name: 'factory' } });
  expect(list.result.tools.map((tool: { name: string }) => tool.name).sort()).toEqual(['factory_bind_delivery', 'factory_resume_ticket',
    'factory_telemetry', 'herdr_review_continue', 'herdr_spawn', 'herdr_ticket_spawn']);
  for (const tool of list.result.tools) expect(tool.inputSchema.type).toBe('object');
  reader.releaseLock();

  // When Claude Code closes its stdin the host stops serving the lane.
  host.stdin.end();
  await host.exited;
  expect(existsSync(socket)).toBe(false);
}, 30_000);

test('with no lane host the hook client fails closed', async () => {
  const { cwd, socket } = lane();
  const at = (event: string) => sample(event, { cwd });
  expect(await hook('PreToolUse', at('PreToolUse'), socket)).toMatchObject({ hookSpecificOutput: { hookEventName: 'PreToolUse',
    permissionDecision: 'deny', permissionDecisionReason: expect.stringContaining('lane host is not answering') } });
  expect(await hook('UserPromptSubmit', at('UserPromptSubmit'), socket)).toMatchObject({ decision: 'block' });
  expect(await hook('PostToolUse', at('PostToolUse'), socket)).toMatchObject({ decision: 'block' });
  // A stop is let through (no decision), a session start or end only shows the failure.
  for (const event of ['Stop', 'SessionEnd']) {
    expect(await hook(event, at(event), socket)).toEqual({ systemMessage: expect.stringContaining('lane host is not answering') });
  }
  const started = Date.now();
  expect(await hook('SessionStart', at('SessionStart'), socket, 600)).toEqual({ systemMessage: expect.stringContaining('not answering') });
  expect(Date.now() - started).toBeGreaterThanOrEqual(500);
  // Input that is not hook JSON is refused too.
  const client = Bun.spawn(['bun', join(import.meta.dir, 'hook.ts'), 'PreToolUse', socket, '1000'],
    { stdin: new TextEncoder().encode('not json'), stdout: 'pipe' });
  expect(JSON.parse(await new Response(client.stdout).text())).toMatchObject({ hookSpecificOutput: { permissionDecision: 'deny' } });
}, 30_000);

test('a lane host that ended mid-session leaves the lane refusing, and a second host never takes over a live one', async () => {
  const { cwd, socket, receipt } = lane();
  const host = start(socket, receipt, cwd);
  await listening(socket);
  const second = start(socket, receipt, cwd);
  expect(await second.exited).not.toBe(0);
  expect(await hook('SessionStart', sample('SessionStart', { cwd }), socket)).toEqual({});
  host.kill();
  await host.exited;
  expect(await hook('PreToolUse', sample('PreToolUse', { cwd }), socket)).toMatchObject({ hookSpecificOutput: { permissionDecision: 'deny' } });
  // A new host replaces the stale socket, but has not seen the session start: it refuses until one arrives.
  start(socket, receipt, cwd);
  for (let tries = 0; tries < 100; tries++) {
    const answer = await hook('PreToolUse', sample('PreToolUse', { cwd }), socket);
    expect(answer.hookSpecificOutput.permissionDecision).toBe('deny');
    if (!answer.hookSpecificOutput.permissionDecisionReason.includes('not answering')) {
      expect(answer.hookSpecificOutput.permissionDecisionReason).toContain('did not see this session start');
      return;
    }
    await Bun.sleep(50);
  }
  throw new Error('The new lane host never answered');
}, 30_000);
