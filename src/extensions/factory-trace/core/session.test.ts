import { afterEach, expect, mock, test } from 'bun:test';
import { z } from 'zod';
import { context, trace } from '@opentelemetry/api';
import factory from '../index';

const saved = { ...process.env };
afterEach(() => {
  mock.restore(); context.disable(); trace.disable(); process.env = { ...saved };
});

test('message-only customer sessions reject arbitrary forms without blocking normal tools', async () => {
  process.env.SOFTWARE_FACTORY_COMPONENT = 'factory_orchestrator';
  delete process.env.SOFTWARE_FACTORY_TRACEPARENT;
  for (const channel of ['message', 'message-reset', 'interactive']) {
    process.env.SOFTWARE_FACTORY_CUSTOMER_CHANNEL = channel;
    const hooks: ((event: { toolName: string; input: object }) => { block: boolean } | undefined)[] = [];
    factory({ on: (name: string, fn: typeof hooks[number]) => { if (name === 'tool_call') hooks.push(fn); },
      registerTool: () => {}, zod: z } as unknown as Parameters<typeof factory>[0]);
    const blocked = async (toolName: string) => {
      for (const hook of hooks) {
        if ((await hook({ toolName, input: { html: '<form>Approve?</form>' } }))?.block) return true;
      }
      return false;
    };
    expect(await blocked('ask')).toBe(channel !== 'interactive');
    expect(await blocked('read')).toBe(false);
  }
});
