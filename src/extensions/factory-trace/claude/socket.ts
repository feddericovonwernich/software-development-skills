// The lane's private socket (ADR-029): each hook client sends one line, `{event, input}` with Claude Code's hook
// JSON, and reads one line back, the hook output. The CLI names the socket in the lane's private directory.
import { chmodSync, lstatSync, unlinkSync } from 'node:fs';
import { createConnection, createServer, type Server } from 'node:net';
import { refusal, type Output } from './output';

type Handle = (event: string, input: Record<string, unknown>) => Promise<Output>;

// Whether a lane host already answers on this socket.
function answering(path: string) {
  return new Promise<boolean>(resolve => {
    const socket = createConnection(path, () => { socket.destroy(); resolve(true); });
    socket.on('error', () => resolve(false));
  });
}

async function respond(line: string, handle: Handle): Promise<Output> {
  let request: { event?: unknown; input?: unknown };
  try { request = JSON.parse(line); } catch { return refusal(''); }
  const event = typeof request?.event === 'string' ? request.event : '';
  const input = request?.input && typeof request.input === 'object' ? request.input as Record<string, unknown> : undefined;
  if (!input) return refusal(event);
  try { return await handle(event, input); } catch { return refusal(event); }
}

// Serve the lane's hooks. A socket left by an ended lane host is replaced; a live one is never taken over.
export async function listen(path: string, handle: Handle): Promise<Server> {
  if (lstatSync(path, { throwIfNoEntry: false })) {
    if (await answering(path)) throw new Error(`Another lane host serves ${path}`);
    unlinkSync(path);
  }
  const server = createServer(socket => {
    let buffer = '';
    socket.setEncoding('utf8');
    socket.on('error', () => {});
    socket.on('data', chunk => {
      buffer += chunk;
      const end = buffer.indexOf('\n');
      if (end < 0) return;
      socket.removeAllListeners('data');
      void respond(buffer.slice(0, end), handle).then(output => socket.end(`${JSON.stringify(output)}\n`));
    });
  });
  await new Promise<void>((resolve, reject) => {
    server.once('error', reject);
    server.listen(path, () => { server.off('error', reject); resolve(); });
  });
  chmodSync(path, 0o600);
  return server;
}
