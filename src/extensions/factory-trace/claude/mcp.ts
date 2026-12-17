// The Claude Code registration's lane host (ADR-029): the stdio MCP server Claude Code starts once per session.
// It installs the core, serves its tools over MCP and its hooks on the lane's socket, for the whole session.
// Run as `bun mcp.ts --socket <path> --receipt <path> --server <name> --stop-blocks <n> [--wake pane] [--tools a,b]`;
// the CLI writes this command into the lane's MCP configuration (`factory runtime claude-lane`).
import { unlinkSync } from 'node:fs';
import { installFactory, installTraceExport } from '../core';
import { claudeLane } from './lane';
import { lines, mcpServer } from './server';
import { listen } from './socket';

const options = new Map<string, string>();
const argv = process.argv.slice(2);
for (let index = 0; index + 1 < argv.length; index += 2) options.set(argv[index]!, argv[index + 1]!);
const socket = options.get('--socket'), receipt = options.get('--receipt'), server = options.get('--server');
const stopBlocks = Number(options.get('--stop-blocks'));
const wake = options.get('--wake'), exposed = options.get('--tools');
if (!socket || !receipt || !server || !Number.isSafeInteger(stopBlocks) || (wake !== undefined && wake !== 'pane')) {
  throw new Error('Usage: mcp.ts --socket <path> --receipt <path> --server <name> --stop-blocks <n> [--wake pane] [--tools a,b]');
}

const lane = claudeLane({ server, receipt, stopBlocks, ...(wake ? { wake } : {}), ...(exposed ? { tools: exposed.split(',') } : {}) });
// The factory's spans leave through this host's own exporter: Claude Code exports only its own (ADR-031).
const stop = installTraceExport(lane.close);
installFactory(lane.host);
const send = (message: Record<string, unknown>) => { process.stdout.write(`${JSON.stringify(message)}\n`); };
const receive = mcpServer(lane.tools, lane.toolContext, send, { name: server, version: '1' });
const hooks = await listen(socket, lane.handle);
process.stdin.setEncoding('utf8');
process.stdin.on('data', lines(receive, send));
// Claude Code closes stdin when the session ends: stop serving its hooks.
process.stdin.on('end', () => {
  hooks.close();
  try { unlinkSync(socket); } catch { /* Already removed with the server. */ }
  void stop?.();
});
