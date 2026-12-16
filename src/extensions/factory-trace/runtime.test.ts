import { expect, mock, spyOn, test } from 'bun:test';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { closeUnsubmitted, promptAgent, startAgent } from './runtime';

test('the shared resolver routes a moved nameless session but holds duplicates, pane reuse and checkout drift', async () => {
  const cwd = mkdtempSync(join(tmpdir(), 'factory-runtime-'));
  const saved = { ...process.env };
  try {
    writeFileSync(join(cwd, 'herdr'), `#!/bin/sh
case "$1 $2" in
  'pane list'|'agent list') printf '%s\\n' "$INVENTORY" ;;
  *) exit 1 ;;
esac\n`, { mode: 0o700 });
    const file = join(cwd, 'session.jsonl');
    writeFileSync(file, '{"type":"session","id":"worker-1"}\n');
    Object.assign(process.env, { HERDR_ENV: '1', PATH: `${cwd}:${saved.PATH}` });
    const spawn = Bun.spawn, sends: string[][] = [];
    spyOn(Bun, 'spawn').mockImplementation(((args: string[], options: Bun.SpawnOptions) => {
      if (args[0] === 'python3') return spawn(args, options);
      sends.push(args);
      return { exited: Promise.resolve(0), stdout: '{}', stderr: '' };
    }) as typeof Bun.spawn);
    const old = { pane_id: 'w1:p1', workspace_id: 'w1', cwd, name: 'old-name', agent_status: 'idle',
      agent_session: { source: 'herdr:omp', agent: 'omp', kind: 'id', value: 'impostor' } };
    const moved = { ...old, name: '', pane_id: 'w2:p2', workspace_id: 'w2',
      agent_session: { ...old.agent_session, kind: 'path', value: file } };
    const inventory = (...agents: typeof old[]) => {
      process.env.INVENTORY = JSON.stringify({ result: { agents, panes: agents } });
    };
    inventory({ ...old, agent_status: 'blocked' }, moved);
    const started = await startAgent(cwd, old.pane_id, 'reviewer', 'launch worker', 'worker-1');
    expect(started.pane_id).toBe(moved.pane_id);
    expect(sends[1].slice(0, 4)).toEqual(['herdr', 'agent', 'rename', moved.pane_id]);
    sends.length = 0;
    await promptAgent(cwd, old.pane_id, 'worker-1', 'next review');
    expect(sends).toEqual([['herdr', 'agent', 'prompt', moved.pane_id, 'next review']]);
    await expect(promptAgent(cwd, old.pane_id, 'worker-1', 'do not send', { path: file, pane: old.pane_id }))
      .rejects.toThrow('target changed');
    await expect(promptAgent(cwd, moved.pane_id, 'worker-1', 'do not send', { path: join(cwd, 'another.jsonl'), pane: moved.pane_id }))
      .rejects.toThrow('unique idle');
    for (const rows of [[old], [old, { ...moved, cwd: '/unrelated' }],
      [moved, { ...old, agent_session: { ...old.agent_session, value: 'worker-1' } }]]) {
      inventory(...rows);
      await expect(promptAgent(cwd, old.pane_id, 'worker-1', 'do not send')).rejects.toThrow('unique idle');
      await expect(closeUnsubmitted(cwd, old.pane_id, 'worker-1')).rejects.toThrow('unique idle');
    }
    expect(sends).toHaveLength(1);
  } finally {
    mock.restore();
    process.env = saved;
    rmSync(cwd, { recursive: true, force: true });
  }
});
