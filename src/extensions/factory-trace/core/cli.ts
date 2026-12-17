// The one client of the factory programs. Native tools pass context in and act on what the CLI returns;
// the CLI owns workflow rules (.agent/skills/domain-model). Herdr is spawned only by runtime.ts.
import { fileURLToPath } from 'node:url';

export const ROOT = fileURLToPath(new URL('../../../', import.meta.url));
export const FACTORY = `${ROOT}bin/factory`;
export const LAYOUT = `${ROOT}bin/factory-run-layout`;

export type Outcome = { code: number; stdout: string; stderr: string; aborted: boolean };
export type Options = {
  cwd?: string;
  env?: Record<string, string | undefined>;
  signal?: AbortSignal;
  timeout?: number;
  stderr?: 'pipe' | 'ignore';
};

// Run a factory program with python3. The signal (or a timeout, 10s by default) bounds the call.
export async function runProgram(program: string, args: string[], options: Options = {}): Promise<Outcome> {
  const signal = options.signal ?? AbortSignal.timeout(options.timeout ?? 10_000);
  const stderr = options.stderr ?? 'pipe';
  const proc = Bun.spawn(['python3', program, ...args], {
    ...(options.cwd ? { cwd: options.cwd } : {}),
    env: options.env ?? { ...process.env }, stdout: 'pipe', stderr, signal });
  const [code, out, err] = await Promise.all([proc.exited, new Response(proc.stdout).text(),
    stderr === 'pipe' ? new Response(proc.stderr).text() : Promise.resolve('')]);
  return { code, stdout: out, stderr: err, aborted: signal.aborted };
}

// `factory --root ROOT ARGS...`: every CLI command, from the worktree the caller works in.
export function factory(root: string, args: string[], options: Options = {}): Promise<Outcome> {
  return runProgram(FACTORY, ['--root', root, ...args], options);
}
