import { afterEach, beforeEach, expect, spyOn, test } from 'bun:test';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { z } from 'zod';
import type { Host, ToolDefinition } from './host';
import * as runtime from './runtime';
import { installUpgrade } from './upgrade';

let root: string, log: string;
beforeEach(() => { root = mkdtempSync(join(tmpdir(), 'upgrade-')); log = join(root, 'log'); });
afterEach(() => rmSync(root, { recursive: true, force: true }));

// The resume tool over a factory program that notes each step and takes its time over the slow one.
function resumeTool(slow: string, seconds: number) {
  const factory = join(root, 'factory');
  writeFileSync(factory, `import json, sys, time
open(${JSON.stringify(log)}, 'a').write(sys.argv[4] + '\\n')
if sys.argv[4] == '${slow}':
    time.sleep(${seconds})
print(json.dumps({'ok': True, 'data': {'action': 'prompt', 'worktree': '/w', 'pane': 'w1:p1', 'session': {'id': 's'}}}))
`);
  let tool: ToolDefinition | undefined;
  installUpgrade({ zod: z, registerTool: (value: ToolDefinition) => { tool = value; } } as unknown as Host, factory, () => '');
  return tool!;
}
const steps = () => existsSync(log) ? readFileSync(log, 'utf8') : '';

test('a cancelled resume stops its check and commits no prompt', async () => {
  const tool = resumeTool('inspect', 3);
  const caller = new AbortController();
  const refused = Promise.resolve(tool.execute({ dispatch: '/runs/r/ticket.md' }, { cwd: root, signal: caller.signal }))
    .then(() => 'answered', () => 'refused');
  while (steps() !== 'inspect\n') await Bun.sleep(10);
  const cancelled = Date.now();
  caller.abort();
  expect(await refused).toBe('refused');
  expect(Date.now() - cancelled).toBeLessThan(2_000);
  expect(steps()).toBe('inspect\n');
  // Cancelled before it starts: nothing runs.
  await expect(Promise.resolve(tool.execute({ dispatch: '/runs/r/ticket.md' }, { cwd: root, signal: caller.signal }))).rejects.toThrow();
  expect(steps()).toBe('inspect\n');
});

test('a prompt being committed when the caller gives up is still sent', async () => {
  const sent = spyOn(runtime, 'promptAgent').mockResolvedValue(undefined as never);
  try {
    const caller = new AbortController();
    const result = Promise.resolve(resumeTool('prompt', 0.3).execute({ dispatch: '/runs/r/ticket.md' }, { cwd: root, signal: caller.signal }));
    while (steps() !== 'inspect\nprompt\n') await Bun.sleep(10);
    caller.abort();
    expect(JSON.parse((await result).content[0]!.text).action).toBe('submitted');
    expect(sent).toHaveBeenCalledTimes(1);
  } finally {
    sent.mockRestore();
  }
});
