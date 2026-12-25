import { expect, spyOn, test } from 'bun:test';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { executionCommand, installExecutionGuard, reservedExecution } from './execution';
import { ompHost } from '../omp/host';

test('a reservation binds the exact dispatch, unique execution, generation and absolute outcome', () => {
  const cwd = mkdtempSync(join(tmpdir(), 'execution claim '));
  try {
    const dispatch = join(cwd, 'dispatch');
    const path = `${dispatch}.launch.json`;
    const claim = { dispatch, execution_id: randomUUID(), generation: 1, outcome: join(cwd, 'outcome') };
    for (const bad of [{ dispatch: 'other' }, { execution_id: 'invalid' }, { execution_id: [claim.execution_id] },
      { generation: 0 }, { generation: 1.5 }, { outcome: 'relative' }, { outcome: null }]) {
      writeFileSync(path, JSON.stringify({ ...claim, ...bad }));
      expect(() => reservedExecution(dispatch)).toThrow('invalid execution reservation');
    }
    rmSync(path);
    writeFileSync(dispatch, JSON.stringify(claim));
    symlinkSync(dispatch, path);
    expect(() => reservedExecution(dispatch)).toThrow('Unsafe execution record');
  } finally { rmSync(cwd, { recursive: true, force: true }); }
});

test('a transient ticket guard denial requires fresh authority, but a session switch or release is final', async () => {
  const cwd = mkdtempSync(join(tmpdir(), 'factory execution '));
  const dispatch = join(cwd, 'ticket-dispatch.md');
  const outcome = join(cwd, 'outcome.md');
  const saved = { ...process.env };
  let unique = true, code = 0;
  const actions: string[] = [];
  const spawn = spyOn(Bun, 'spawn').mockImplementation(((args: string[]) => {
    actions.push(args[5]!);
    return { stdout: JSON.stringify({ ok: unique }), stderr: '', exited: Promise.resolve(code) };
  }) as typeof Bun.spawn);
  try {
    const id = randomUUID();
    writeFileSync(`${dispatch}.launch.json`, JSON.stringify({ dispatch, execution_id: randomUUID(), generation: 1, outcome }));
    const execution = reservedExecution(dispatch);
    process.env.SOFTWARE_FACTORY_EXECUTION_ID = 'stale';
    await executionCommand('factory', cwd, 'activate', execution);
    expect(spawn.mock.calls[0]![0]).toEqual(['python3', 'factory', '--root', cwd, 'execution', 'activate', dispatch]);
    expect(spawn.mock.calls[0]![1]?.env).toMatchObject(execution.env);
    await expect(executionCommand('factory', cwd, 'guard', execution)).rejects.toThrow('identity changed');
    Object.assign(process.env, execution.env);
    const ctx = { cwd, agent: { kind: 'main' }, sessionManager: { getSessionId: () => id, getSessionFile: () => '/session' },
      hasPendingMessages: () => false };
    const terminal = { messages: [{ role: 'assistant', stopReason: 'stop', content: [] }] };
    const launch = (binding: { id?: string; path?: string }) => {
      writeFileSync(`${dispatch}.launch.host.json`, JSON.stringify(binding));
      const hooks = new Map<string, Function>();
      const host = { on: (event: string, fn: Function) => hooks.set(event, fn) };
      installExecutionGuard(ompHost(host as never), 'factory', 'ticket_orchestrator', () => dispatch);
      hooks.get('before_agent_start')!({}, ctx);
      return { hooks, call: () => hooks.get('tool_call')!({ toolName: 'bash' }, ctx) };
    };
    for (const binding of [{}, { id: 'other' }, { id, path: '/another' }, { path: '/session' }]) {
      const result = await launch(binding).call();
      if (binding.path === '/session') expect(result).toBeUndefined();
      else expect(result).toMatchObject({ block: true });
    }
    for (const end of ['session_switch', 'session_branch', 'session_tree', 'session_clear', 'session_shutdown', 'agent_end']) {
      const { hooks, call } = launch({ id });
      expect(await call()).toBeUndefined();
      expect(actions.at(-1)).toBe('guard');
      if (end === 'agent_end') {
        unique = false;
        expect(await call()).toMatchObject({ block: true });
        expect(await call()).toMatchObject({ block: true });
        unique = true;
        code = 1;
        expect(await call()).toMatchObject({ block: true });
        code = 0;
        expect(await call()).toBeUndefined();
        const finish = hooks.get(end)!;
        actions.length = 0;
        await finish(terminal, ctx);
        writeFileSync(outcome, 'Published handoff');
        await finish(terminal, { ...ctx, hasPendingMessages: () => true });
        await finish(terminal, { ...ctx, agent: { kind: 'subagent' } });
        for (const partial of [{ willContinue: true }, { awaitingAsyncWork: true }, { messages: [] },
          { messages: [{ ...terminal.messages[0], role: 'user' }] }, { messages: [{ ...terminal.messages[0], stopReason: 'error' }] },
          { messages: [{ ...terminal.messages[0], content: [{ type: 'toolCall' }] }] }]) {
          await finish({ ...terminal, ...partial }, ctx);
        }
        expect(actions).toEqual([]);
        const releasing = finish(terminal, ctx);
        expect(await call()).toMatchObject({ block: true });
        await releasing;
        expect(actions).toEqual(['release']);
      } else {
        const pending = call();
        hooks.get(end)!({}, ctx);
        expect(await pending).toMatchObject({ block: true });
      }
      await hooks.get('before_agent_start')!({}, ctx);
      expect(await call()).toMatchObject({ block: true });
    }
  } finally {
    spawn.mockRestore();
    process.env = saved;
    rmSync(cwd, { recursive: true, force: true });
  }
});
