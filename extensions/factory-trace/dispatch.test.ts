import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { appendFileSync, existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { context, trace } from '@opentelemetry/api';
import { TracerProvider } from '@opentelemetry/sdk-trace';
import factory from './index';

const saved = { ...process.env };
const bin = fileURLToPath(new URL('../../bin/', import.meta.url));
const cli = join(bin, 'factory');
const layout = join(bin, 'factory-run-layout');
const cwd = mkdtempSync(join(tmpdir(), 'factory dispatch '));

afterEach(() => {
  mock.restore();
  context.disable();
  process.env = { ...saved };
  rmSync(cwd, { recursive: true, force: true });
});

function command(...args: string[]) {
  const child = Bun.spawnSync(args, { cwd });
  if (!child.success) throw new Error(child.stdout.toString() + child.stderr.toString());
  return child.stdout.toString();
}

test('herdr_spawn checks structured identity and round before reserving a worker', async () => {
  const run = 'run-1';
  const ticket = 'DEM-T-001';
  const record = join(cwd, '.sdlc/orchestrations', run, 'layout.json');
  const instructions = join(cwd, 'instructions.md');
  command('git', 'init', '-q');
  writeFileSync(join(cwd, '.gitignore'), '.sdlc/orchestrations/\n');
  writeFileSync(instructions, 'Implement AC1.\n');
  const data = (...args: string[]) => JSON.parse(command(cli, '--root', cwd, ...args)).data;
  data('run', 'init', run, ticket);
  const [round_record, otherRound] = ['code', 'tests'].map(gate =>
    data('round', 'create', record, gate, '1', '--mode', 'full',
      '--decision', 'Does the change satisfy AC1?', '--binding', 'a'.repeat(64)).round);
  const { dispatch } = data('dispatch', 'prepare', round_record, 'author', '--assignment', 'code-author',
    '--attempt', '1', '--writer', 'implementer', '--body', instructions);

  Object.assign(process.env, { HERDR_ENV: '1', HERDR_WORKSPACE_ID: 'w7', SOFTWARE_FACTORY_RUN_ID: run,
    SOFTWARE_FACTORY_TICKET_ID: ticket, SOFTWARE_FACTORY_DELIVERY_RECORD: record });
  delete process.env.SOFTWARE_FACTORY_TRACEPARENT;
  type Tool = { name: string; execute: (id: string, params: Record<string, string>, signal: undefined,
    update: undefined, ctx: { cwd: string }) => Promise<unknown> };
  const tools = new Map<string, Tool>();
  const stringSchema = { regex: () => stringSchema, min: () => stringSchema, optional: () => stringSchema };
  const host = { on: () => {}, registerTool: (tool: Tool) => tools.set(tool.name, tool),
    zod: { object: () => ({}), string: () => stringSchema } };
  factory(host as unknown as Parameters<typeof factory>[0]);
  context.setGlobalContextManager(new AsyncLocalStorageContextManager().enable());
  const span = new TracerProvider().getTracer('test').startSpan('factory');
  const execute = (params: Record<string, string>) => context.with(trace.setSpan(context.active(), span), () =>
    tools.get('herdr_spawn')!.execute('call', { dispatch, ...params }, undefined, undefined, { cwd }));

  // Run trusted helpers normally, but stop even a valid request at the first Herdr operation.
  const external: string[][] = [];
  const spawn = Bun.spawn;
  spyOn(Bun, 'spawn').mockImplementation(((args: string[], options: Bun.SpawnOptions) => {
    if (args[0] === cli || (args[0] === 'python3' && [cli, layout].includes(args[1]))) return spawn(args, options);
    external.push(args);
    throw new Error('external operation blocked');
  }) as typeof Bun.spawn);
  const identity = { name: 'implementer', assignment_id: 'code-author', gate: 'code', round: '1',
    attempt: '1', assignment_role: 'author' };
  await expect(execute({ ...identity, round_record, assignment_id: 'another-author' })).rejects.toThrow();
  await expect(execute({ ...identity, round_record: otherRound })).rejects.toThrow();
  expect(external).toEqual([]);
  await expect(execute({ round_record })).rejects.toThrow('external operation blocked');
  expect(external.map(args => args.slice(0, 3))).toEqual([['herdr', 'tab', 'list']]);
  external.length = 0;
  appendFileSync(dispatch, 'Changed instructions.\n');
  await expect(execute({ round_record })).rejects.toThrow();
  await expect(execute(identity)).rejects.toThrow();
  expect(external).toEqual([]);
  expect(existsSync(`${dispatch}.launch.json`)).toBe(false);
  span.end();
}, 10_000);
