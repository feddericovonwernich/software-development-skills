// The core's native tools as MCP tools (ADR-029): JSON-RPC 2.0 over stdio, one message per line. Only what
// Claude Code asks of a tool server is answered: initialize, ping, tools/list, tools/call and cancellation.
import { z } from 'zod';
import { inToolSpan } from '../core';
import type { ToolContext, ToolDefinition } from '../core';

type Message = { jsonrpc?: string; id?: string | number; method?: string; params?: any };
export type Send = (message: Record<string, unknown>) => void;

const text = (value: string) => ({ content: [{ type: 'text', text: value }] });
const failed = (value: string) => ({ ...text(value), isError: true });

export function mcpServer(tools: Map<string, ToolDefinition>, context: (signal: AbortSignal) => ToolContext, send: Send,
  info = { name: 'factory', version: '1' }) {
  const running = new Map<string | number, AbortController>();
  const reply = (id: string | number, result: unknown) => send({ jsonrpc: '2.0', id, result });

  async function call(id: string | number, params: any) {
    const tool = typeof params?.name === 'string' ? tools.get(params.name) : undefined;
    if (!tool) return reply(id, failed(`Unknown tool: ${String(params?.name)}`));
    const parsed = tool.parameters.safeParse(params.arguments ?? {});
    if (!parsed.success) return reply(id, failed(`Invalid arguments for ${tool.name}: ${parsed.error.message}`));
    const controller = new AbortController();
    running.set(id, controller);
    try {
      // Each call runs in its own tool span: the active span a spawn hands to the lane it launches (ADR-031).
      const result = await inToolSpan(tool.name, () => tool.execute(parsed.data, context(controller.signal)));
      reply(id, { content: result.content });
    } catch (error) {
      reply(id, failed(error instanceof Error ? error.message : String(error)));
    } finally {
      running.delete(id);
    }
  }

  // One JSON-RPC message from Claude Code.
  return async function receive(message: Message) {
    const { id, method, params } = message;
    if (method === 'notifications/cancelled') { running.get(params?.requestId)?.abort(); return; }
    if (id === undefined || id === null) return;
    if (method === 'initialize') {
      return reply(id, { protocolVersion: params?.protocolVersion ?? '2025-06-18', capabilities: { tools: {} }, serverInfo: info });
    }
    if (method === 'ping') return reply(id, {});
    if (method === 'tools/list') {
      return reply(id, { tools: [...tools.values()].map(tool => ({ name: tool.name, title: tool.label,
        description: tool.description, inputSchema: z.toJSONSchema(tool.parameters, { io: 'input' }) })) });
    }
    if (method === 'tools/call') return call(id, params);
    send({ jsonrpc: '2.0', id, error: { code: -32601, message: `Method not found: ${String(method)}` } });
  };
}

// Newline-delimited JSON-RPC messages from a stream; a line that is not JSON is answered with a parse error.
export function lines(onMessage: (message: Message) => unknown, send: Send) {
  let buffer = '';
  return (chunk: string) => {
    buffer += chunk;
    for (let end = buffer.indexOf('\n'); end >= 0; end = buffer.indexOf('\n')) {
      const line = buffer.slice(0, end).trim();
      buffer = buffer.slice(end + 1);
      if (!line) continue;
      let message: Message;
      try { message = JSON.parse(line); }
      catch { send({ jsonrpc: '2.0', id: null, error: { code: -32700, message: 'Parse error' } }); continue; }
      void onMessage(message);
    }
  };
}
