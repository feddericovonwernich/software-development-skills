import { expect, spyOn, test } from 'bun:test';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { installExecutionGuard, reservedExecution } from './execution';

test('a transient ticket guard denial requires fresh authority, but a session switch or release is final', async () => {
  const cwd = mkdtempSync(join(tmpdir(), 'factory execution '));
  const dispatch = join(cwd, 'ticket-dispatch.md');
  const outcome = join(cwd, 'outcome.md');
  const saved = { ...process.env };
  let unique = true;
  const spawn = spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
    const ok = args[5] === 'release' || unique;
    return { stdout: JSON.stringify({ ok, violations: ok ? [] : [{ code: 'execution_stale' }] }),
      stderr: '', exited: Promise.resolve(ok ? 0 : 1) };
  }) as typeof Bun.spawn);
  try {
    const id = randomUUID();
    writeFileSync(`${dispatch}.launch.json`, JSON.stringify({ dispatch, execution_id: randomUUID(), generation: 1, outcome }));
    writeFileSync(`${dispatch}.launch.host.json`, JSON.stringify({ id }));
    Object.assign(process.env, reservedExecution(dispatch).env);
    const ctx = { cwd, agent: { kind: 'main' }, sessionManager: { getSessionId: () => id }, hasPendingMessages: () => false };
    for (const end of ['session_switch', 'agent_end']) {
      const hooks = new Map<string, Function>();
      const host = { on: (event: string, fn: Function) => hooks.set(event, fn) };
      installExecutionGuard(host as unknown as Parameters<typeof installExecutionGuard>[0], 'factory', 'ticket_orchestrator', () => dispatch);
      const call = () => hooks.get('tool_call')!({ toolName: 'bash' }, ctx);
      await hooks.get('before_agent_start')!({}, ctx);
      expect(await call()).toBeUndefined();
      unique = false;
      expect(await call()).toMatchObject({ block: true });
      expect(await call()).toMatchObject({ block: true });
      unique = true;
      expect(await call()).toBeUndefined();
      if (end === 'agent_end') writeFileSync(outcome, 'Published handoff');
      await hooks.get(end)!({ messages: [{ role: 'assistant', stopReason: 'stop', content: [] }] }, ctx);
      await hooks.get('before_agent_start')!({}, ctx);
      expect(await call()).toMatchObject({ block: true });
    }
  } finally {
    spawn.mockRestore();
    process.env = saved;
    rmSync(cwd, { recursive: true, force: true });
  }
});
