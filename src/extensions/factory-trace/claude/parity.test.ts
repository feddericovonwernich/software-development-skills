// Every native tool through the Claude Code registration (MCP) makes the same CLI and Herdr calls, and gets the
// same answers and refusals, as through the OMP registration: both install the same core.
import { afterEach, expect, mock, spyOn, test } from 'bun:test';
import { context, trace } from '@opentelemetry/api';
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { z } from 'zod';
import omp from '../index';
import { installFactory } from '../core';
import { claudeLane } from './lane';
import { mcpServer } from './server';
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

const digest = 'a'.repeat(64);
// Inputs for each tool: one the schema accepts, and one it refuses.
const inputs: Record<string, Record<string, unknown>[]> = {
  factory_assignment_context: [{}, { extra: 1 }],
  factory_review_source: [{ source: 'S1' }, { source: 'nope' }],
  factory_capture_evidence: [{ content: 'Observed output' }, { evidence: '-x' }],
  factory_submit_outcome: [{ body: 'Done', evidence_files: ['notes.md'] }, { body: 'Done', handoff: { category: 'resource_limit', reason: 'r' } }],
  factory_run_check: [{}, { now: true }],
  factory_report_blocker: [{ body: 'Blocked', impediment: { category: 'environment', operation: 'o', observation: 'b', impact: 'i', resolution: 'r' } }, { body: '' }],
  factory_submit_verdict: [{ body: 'Looks right', verdict: 'APPROVED', evidence_refs: ['notes.md'] }, { verdict: 'APPROVED' }],
  factory_submit_ruling: [{ body: 'One blocks', items: [{ id: 'T1', state: 'WRONG', title: 't', why: 'w', places: 'a.py:1', fix: '', from: ['ab:F1'],
    data_risk: false, untestable: false, serious: false }], issues: [] }, { body: 'One blocks', items: [], issues: [{ title: 't' }] }],
  factory_bind_delivery: [{ record: '/runs/r/delivery.json' }, { record: 'relative' }],
  factory_telemetry: [{ kind: 'review_pair', record: '{}' }, { kind: 'invented', record: '{}' }],
  factory_resume_ticket: [{ dispatch: '/runs/r/ticket.md' }, { dispatch: 'x', more: 1 }],
  herdr_spawn: [{ name: 'counter', dispatch: '/runs/r/work.md' }, { name: 'Bad Name', dispatch: '' }],
  herdr_ticket_spawn: [{ ticket: 'T-1', factory_run: '/runs/r/factory-run.md' }, { ticket: '' }],
  herdr_review_continue: [{ dispatch: '/runs/r/review.md' }, { dispatch: 'x' }],
};

// The environments that select each component's tools.
function components(cwd: string): Record<string, Record<string, string>> {
  const worker = { SOFTWARE_FACTORY_COMPONENT: 'worker', SOFTWARE_FACTORY_WORKER_NAME: 'counter',
    SOFTWARE_FACTORY_TRACEPARENT: '00-1234567890abcdef1234567890abcdef-1234567890abcdef-01',
    SOFTWARE_FACTORY_DISPATCH: join(cwd, 'dispatch.md') };
  return {
    author: { ...worker, SOFTWARE_FACTORY_ASSIGNMENT_ROLE: 'author' },
    reviewer: { ...worker, SOFTWARE_FACTORY_ASSIGNMENT_ROLE: 'reviewer' },
    checker: { ...worker, SOFTWARE_FACTORY_ASSIGNMENT_ROLE: 'reviewer', SOFTWARE_FACTORY_REVIEW_MODE: 'checker' },
    factory: { SOFTWARE_FACTORY_COMPONENT: 'factory_orchestrator', SOFTWARE_FACTORY_RUN_ID: 'run-1' },
    ticket: { SOFTWARE_FACTORY_COMPONENT: 'ticket_orchestrator', SOFTWARE_FACTORY_RUN_ID: 'run-1',
      SOFTWARE_FACTORY_TICKET_ID: 'T-1', SOFTWARE_FACTORY_DELIVERY_RECORD: '/runs/r/delivery.json' },
  };
}

type Answer = { text?: string; error?: string };
type Calls = { argv: string[]; env: Record<string, string | undefined> }[];

// Record each spawned program (body files by their content) and answer as the CLI would, or refuse.
function recordSpawns(refuse: boolean): Calls {
  const calls: Calls = [];
  spyOn(Bun, 'spawn').mockImplementation(((argv: string[], options: { env?: Record<string, string> }) => {
    calls.push({ argv: argv.map(arg => arg.includes('factory-body-') && existsSync(arg) ? `<${readFileSync(arg, 'utf8')}>` : arg),
      env: Object.fromEntries(Object.entries(options?.env ?? {}).filter(([key]) => key.startsWith('SOFTWARE_FACTORY_'))) });
    const body = refuse ? { ok: false, violations: [{ code: 'refused' }] }
      : { ok: true, data: { outcome: '/runs/r/outcome.md', sha256: digest, review_sources: [] } };
    return { stdout: JSON.stringify(body), stderr: refuse ? 'refused by the CLI' : '', exited: Promise.resolve(refuse ? 1 : 0),
      pid: 1, kill() {} };
  }) as unknown as typeof Bun.spawn);
  return calls;
}

function setEnv(cwd: string, env: Record<string, string>) {
  for (const key of Object.keys(process.env)) {
    if (key.startsWith('SOFTWARE_FACTORY_') || key.startsWith('HERDR_')) delete process.env[key];
  }
  Object.assign(process.env, env, { HOME: cwd, XDG_STATE_HOME: join(cwd, 'state') });
}

// The tools as OMP registers them, called as OMP calls them.
function throughOmp(cwd: string) {
  const tools = new Map<string, { parameters: z.ZodType; execute: Function }>();
  omp({ zod: z, on() {}, registerTool: (tool: { name: string; parameters: z.ZodType; execute: Function }) => tools.set(tool.name, tool),
    getActiveTools: () => [...tools.keys()] } as never);
  const manager = { getSessionId: () => 'session-1', getSessionFile: () => join(cwd, 's.jsonl'), getBranch: () => [] };
  return { names: [...tools.keys()].sort(), call: async (name: string, input: Record<string, unknown>): Promise<Answer> => {
    const tool = tools.get(name)!;
    try {
      const parsed = tool.parameters.safeParse(input);
      if (!parsed.success) return { error: 'invalid' };
      const result = await tool.execute('call', parsed.data, undefined, undefined, { cwd, sessionManager: manager });
      return { text: result.content[0].text };
    } catch (error) { return { error: (error as Error).message }; }
  } };
}

// The tools as the Claude Code lane host serves them over MCP, after its session started in `cwd`.
async function throughClaude(cwd: string) {
  const lane = claudeLane({ server: 'factory', receipt: join(cwd, 'receipt.json'), stopBlocks: 8 });
  installFactory(lane.host);
  await lane.handle('SessionStart', sample('SessionStart', { cwd, transcript_path: join(cwd, 's.jsonl') }, 'session-1'));
  const replies: any[] = [];
  const receive = mcpServer(lane.tools, lane.toolContext, message => { replies.push(message); });
  await receive({ jsonrpc: '2.0', id: 0, method: 'tools/list' });
  const names = replies.pop().result.tools.map((tool: { name: string }) => tool.name).sort();
  let id = 0;
  return { names, call: async (name: string, input: Record<string, unknown>): Promise<Answer> => {
    await receive({ jsonrpc: '2.0', id: ++id, method: 'tools/call', params: { name, arguments: input } });
    const { result } = replies.pop();
    if (result.isError && result.content[0].text.startsWith(`Invalid arguments for ${name}`)) return { error: 'invalid' };
    return result.isError ? { error: result.content[0].text } : { text: result.content[0].text };
  } };
}

for (const component of ['author', 'reviewer', 'checker', 'factory', 'ticket']) {
  for (const refuse of [false, true]) {
    test(`${component} tools make the same calls through MCP as through OMP${refuse ? ', and get the same CLI refusals' : ''}`, async () => {
      const cwd = mkdtempSync(join(tmpdir(), 'claude-parity-'));
      dirs.push(cwd);
      const env = components(cwd)[component]!;
      const run = async (through: (cwd: string) => Promise<{ names: string[]; call: (name: string, input: Record<string, unknown>) => Promise<Answer> }>) => {
        setEnv(cwd, env);
        const calls = recordSpawns(refuse);
        const { names, call } = await through(cwd);
        const answers: [string, Answer, Calls][] = [];
        for (const name of names) {
          for (const input of inputs[name] ?? [{}]) {
            const answer = await Promise.race([call(name, input),
              Bun.sleep(5000).then(() => ({ error: 'timed out' }))]);
            answers.push([name, answer, calls.splice(0)]);
          }
        }
        mock.restore();
        context.disable();
        trace.disable();
        return { names, answers };
      };
      const viaOmp = await run(async dir => throughOmp(dir));
      const viaClaude = await run(throughClaude);
      expect(viaOmp.names.length).toBeGreaterThan(0);
      expect(viaClaude.names).toEqual(viaOmp.names);
      expect(viaClaude.answers).toEqual(viaOmp.answers);
      expect(viaOmp.answers.some(([, , calls]) => calls.length > 0)).toBe(true);
    }, 60_000);
  }
}
