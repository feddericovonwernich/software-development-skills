import { expect, test } from 'bun:test';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { z } from 'zod';
import type { Host, ToolDefinition } from './host';
import { installUpgrade } from './upgrade';

test('a cancelled resume stops its check and commits no prompt', async () => {
  const root = mkdtempSync(join(tmpdir(), 'upgrade-'));
  try {
    const log = join(root, 'log'), factory = join(root, 'factory');
    // The check of a long delivery: it is still running when the caller gives up.
    writeFileSync(factory, `import json, sys, time
open(${JSON.stringify(log)}, 'a').write(sys.argv[4] + '\\n')
if sys.argv[4] == 'inspect':
    time.sleep(3)
print(json.dumps({'ok': True, 'data': {'action': 'prompt'}}))
`);
    let tool: ToolDefinition | undefined;
    installUpgrade({ zod: z, registerTool: (value: ToolDefinition) => { tool = value; } } as unknown as Host, factory, () => '');
    const caller = new AbortController();
    const refused = Promise.resolve(tool!.execute({ dispatch: '/runs/r/ticket.md' }, { cwd: root, signal: caller.signal }))
      .then(() => 'answered', () => 'refused');
    while (!existsSync(log)) await Bun.sleep(10);
    const cancelled = Date.now();
    caller.abort();
    expect(await refused).toBe('refused');
    expect(Date.now() - cancelled).toBeLessThan(2_000);
    expect(readFileSync(log, 'utf8')).toBe('inspect\n');
    // Cancelled before it starts: nothing runs.
    await expect(Promise.resolve(tool!.execute({ dispatch: '/runs/r/ticket.md' }, { cwd: root, signal: caller.signal }))).rejects.toThrow();
    expect(readFileSync(log, 'utf8')).toBe('inspect\n');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
