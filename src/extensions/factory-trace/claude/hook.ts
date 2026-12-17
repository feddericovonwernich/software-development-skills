// The Claude Code hook client (ADR-029): run once per hook event as `bun hook.ts <event> <socket> <deadline ms>`.
// It forwards Claude Code's hook JSON to the lane host on the lane's socket and prints the answer. When the host
// does not answer before the deadline, it prints the event's refusal instead: it never decides by itself.
import { createConnection } from 'node:net';
import { refusal, type Output } from './output';

const [event = '', socket = '', limit = ''] = process.argv.slice(2);
const deadline = Date.now() + (Number(limit) || 0);

// One exchange with the lane host: its output, 'absent' when nothing listens yet, or undefined on any failure.
function exchange(input: unknown) {
  return new Promise<Output | 'absent' | undefined>(resolve => {
    let answer = '', connected = false;
    const connection = createConnection(socket);
    const timer = setTimeout(() => { connection.destroy(); resolve(undefined); }, Math.max(0, deadline - Date.now()));
    const done = (value: Output | 'absent' | undefined) => { clearTimeout(timer); resolve(value); };
    connection.setEncoding('utf8');
    connection.on('connect', () => { connected = true; connection.write(`${JSON.stringify({ event, input })}\n`); });
    connection.on('data', chunk => { answer += chunk; });
    connection.on('end', () => {
      try { const output = JSON.parse(answer); done(output && typeof output === 'object' ? output : undefined); }
      catch { done(undefined); }
    });
    connection.on('error', () => done(connected ? undefined : 'absent'));
  });
}

async function answer(): Promise<Output> {
  let input: unknown;
  try { input = JSON.parse(await Bun.stdin.text()); } catch { return refusal(event); }
  for (;;) {
    const output = await exchange(input);
    if (output && output !== 'absent') return output;
    // Claude Code starts the session's hooks and its MCP server together: only a session start waits for the host.
    if (output !== 'absent' || event !== 'SessionStart' || Date.now() >= deadline) return refusal(event);
    await Bun.sleep(100);
  }
}

process.stdout.write(`${JSON.stringify(await answer())}\n`);
